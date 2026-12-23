# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Making a fitted unit (a kitchen, a robe...) through ERPNext's Manufacturing module, without anyone filling
in its documents: the unit's tasks drive them.

- Released to production = its Programming task completed (the drawing is posted to the saw; Theo, 21 Dec).
  The unit must have its final manifest (its own Cabinet Vision drawing, after the survey). The release makes
  the unit's own BOM from that manifest (one BOM per fitted unit, all on the project type's one item, e.g.
  Fitted Kitchen), with the operations Cut, Edge and Assembly, each material on the stage that uses it (its
  Item Group's Factory Stage: boards at Cut, edging at Edge, the rest at Assembly; appliances, sinks and the
  like aren't made in the factory and stay off it), then submits a Work Order for it, whose Job Cards are
  linked to the unit's Cut, Edge and Assembly tasks.
- Operators keep timing their task in My Tasks (timesheets). When a Cut, Edge or Assembly task is completed,
  the time booked on it is copied onto its Job Card, which is submitted: the Work Order carries the labour.
- Assembly completed = the unit is made: a Manufacture stock entry takes its materials from stores and puts
  the finished unit into Finished Goods.

Stock bookkeeping never stops the floor: a Job Card or stock entry that can't go through (a stage done out of
order, materials not in stock) is left as a draft, logged and flagged, and the task still completes.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime, time_diff_in_seconds
from frappe.utils.nestedset import get_ancestors_of, get_root_of

# the factory's operations in order, the kind of workstation each runs on, and the workstation made for
# that kind when there's none yet (until the factory's own machines are entered: 3 saws, 4 edgers...)
OPERATIONS = [("Cut", "Saw"), ("Edge", "Edge Bander"), ("Assembly", "Assembly Bench")]
FIRST_WORKSTATIONS = {"Saw": "Tinahely Saw", "Edge Bander": "Tinahely Edge Bander", "Assembly Bench": "Tinahely Assembly"}
STAGES = [op for op, _wt in OPERATIONS]
NOT_MADE = "Not made in the factory"
FITTED_ITEM_GROUP = "Fitted Units"
# a project type -> the item its Work Orders make (every unit has its own BOM on it)
FITTED_ITEMS = {"Kitchen": "Fitted Kitchen", "Robe": "Fitted Robe", "Utility": "Fitted Utility",
                "Vanity Unit": "Fitted Vanity Unit", "Pantry": "Fitted Pantry"}
# a nominal standard time per operation, until the factory's standard times are set (actual time comes
# from the Job Cards)
OPERATION_MINUTES = 60


# ------------------------------------------------------------------ setup (install and migrate)


def ensure_manufacturing_setup():
	"""Operations and Job Cards on (capacity planning off: the unit's tasks are its schedule), the operations
	and their workstation types, and the items fitted units are made as. Only what's missing is made."""
	if not cint(frappe.db.get_single_value("Manufacturing Settings", "enable_operations_and_job_cards")):
		frappe.db.set_single_value("Manufacturing Settings", "enable_operations_and_job_cards", 1)
	if not cint(frappe.db.get_single_value("Manufacturing Settings", "disable_capacity_planning")):
		frappe.db.set_single_value("Manufacturing Settings", "disable_capacity_planning", 1)
	for operation, workstation_type in OPERATIONS:
		if not frappe.db.exists("Workstation Type", workstation_type):
			frappe.get_doc({"doctype": "Workstation Type", "workstation_type": workstation_type}).insert(ignore_permissions=True)
		if not frappe.db.exists("Operation", operation):
			frappe.get_doc({"doctype": "Operation", "name": operation, "__newname": operation}).insert(ignore_permissions=True)
		if not frappe.db.exists("Workstation", {"workstation_type": workstation_type}):
			frappe.get_doc({"doctype": "Workstation", "workstation_name": FIRST_WORKSTATIONS[workstation_type],
			                "workstation_type": workstation_type}).insert(ignore_permissions=True)
	root = get_root_of("Item Group")
	if root and not frappe.db.exists("Item Group", FITTED_ITEM_GROUP):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": FITTED_ITEM_GROUP, "parent_item_group": root,
		                "fk_factory_stage": NOT_MADE}).insert(ignore_permissions=True)
	for project_type, item in FITTED_ITEMS.items():
		if not frappe.db.exists("Item", item) and frappe.db.exists("Item Group", FITTED_ITEM_GROUP):
			frappe.get_doc({"doctype": "Item", "item_code": item, "item_name": item, "item_group": FITTED_ITEM_GROUP,
			                "stock_uom": "Nos", "is_stock_item": 1, "include_item_in_manufacturing": 0,
			                "description": _("A {0} made for one unit: each unit's own BOM is on this item.").format(project_type)}
			               ).insert(ignore_permissions=True)


# ------------------------------------------------------------------ the unit's tasks drive it


def on_task_update(doc, method=None):
	"""Task on_update: Programming completed releases the unit; Cut, Edge or Assembly completed completes its
	Job Card (and Assembly makes the unit)."""
	if not doc.project or doc.status != "Completed" or not doc.has_value_changed("status"):
		return
	if doc.type == "Programming":
		release_to_production(doc.project)
	elif doc.type in STAGES and doc.get("fk_job_card"):
		complete_stage(doc)


def release_to_production(project: str) -> str | None:
	"""The fitted unit's BOM and Work Order, from its final manifest. Returns the Work Order (None for a
	project that isn't a unit made in the factory). Releasing twice does nothing."""
	from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import check_final_manifest

	p = frappe.db.get_value("Project", project, ["name", "project_name", "project_type", "company", "fk_pre_production_manifest",
	                                            "fk_work_order"], as_dict=True)
	item = FITTED_ITEMS.get(p.project_type) if p else None
	if not item or not p.fk_pre_production_manifest:
		return None
	if p.fk_work_order and frappe.db.get_value("Work Order", p.fk_work_order, "docstatus") == 1:
		return p.fk_work_order
	check_final_manifest(project, _("release it to production"))
	if not frappe.db.exists("Item", item):
		ensure_manufacturing_setup()

	lines = _bom_lines(p.fk_pre_production_manifest)
	if not lines:
		frappe.throw(_("{0}'s final manifest {1} has nothing made in the factory to put on its BOM.").format(
			frappe.bold(p.project_name), p.fk_pre_production_manifest), title=_("Nothing to make"))
	bom = _make_bom(p, item, lines)
	work_order = _make_work_order(p, item, bom)
	_link_job_cards(project, work_order)
	frappe.db.set_value("Project", project, "fk_work_order", work_order, update_modified=False)
	frappe.msgprint(_("{0} released to production: Work Order {1}.").format(frappe.bold(p.project_name), work_order),
	                alert=True, indicator="green")
	return work_order


def _stage_of_groups(groups) -> dict:
	"""{item group: its Factory Stage}, a group without one taking its nearest parent's; Assembly if none."""
	stages = dict(frappe.get_all("Item Group", fields=["name", "fk_factory_stage"], as_list=True))
	out = {}
	for group in groups:
		stage = stages.get(group)
		if not stage:
			stage = next((stages.get(a) for a in get_ancestors_of("Item Group", group) if stages.get(a)), None)
		out[group] = stage or "Assembly"
	return out


def _bom_lines(manifest: str) -> list[dict]:
	"""The manifest's stock items made into the unit, totalled per item, unit and stage."""
	rows = frappe.get_all("Pre Production Manifest Row", filters={"parent": manifest, "parenttype": "Pre Production Manifest"},
	                      fields=["item_code", "qty", "uom"], order_by="idx")
	codes = list({r.item_code for r in rows if r.item_code})
	items = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", codes or [""]]},
	                                          fields=["name", "item_group", "is_stock_item", "stock_uom", "disabled"])}
	stage_of = _stage_of_groups({i.item_group for i in items.values()})
	totals = {}
	for r in rows:
		item = items.get(r.item_code)
		if not item or not item.is_stock_item or item.disabled or flt(r.qty) <= 0:
			continue
		stage = stage_of.get(item.item_group)
		if stage == NOT_MADE:
			continue
		key = (r.item_code, r.uom or item.stock_uom, stage)
		totals[key] = totals.get(key, 0) + flt(r.qty)
	return [{"item_code": code, "uom": uom, "operation": stage, "qty": qty} for (code, uom, stage), qty in totals.items()]


def _make_bom(p, item: str, lines: list[dict]) -> str:
	bom = frappe.new_doc("BOM")
	bom.update({"item": item, "company": p.company, "quantity": 1, "project": p.name, "is_active": 1, "is_default": 0,
	            "with_operations": 1, "rm_cost_as_per": "Valuation Rate", "allow_alternative_item": 0})
	for seq, (operation, workstation_type) in enumerate(OPERATIONS, start=1):
		bom.append("operations", {"operation": operation, "workstation_type": workstation_type,
		                          "time_in_mins": OPERATION_MINUTES, "sequence_id": seq})
	for line in lines:
		bom.append("items", line)
	bom.flags.ignore_permissions = True
	bom.insert()
	bom.submit()
	return bom.name


def _warehouses(company: str) -> dict:
	"""Where a unit's materials come from and where it goes: the Company's default warehouse (its stores), and
	its default Work In Progress and Finished Goods warehouses."""
	source, wip, fg = frappe.get_cached_value("Company", company, ["default_warehouse", "default_wip_warehouse", "default_fg_warehouse"]) or (None, None, None)
	missing = [label for label, value in ((_("Company {0}: Default Warehouse (the stores materials come from)").format(company), source),
	                                      (_("Company {0}: Default Work In Progress Warehouse").format(company), wip),
	                                      (_("Company {0}: Default Finished Goods Warehouse").format(company), fg)) if not value]
	if missing:
		frappe.throw(_("Set these before releasing units to production:") + "<ul>" + "".join(f"<li>{m}</li>" for m in missing) + "</ul>",
		             title=_("Warehouses not set"))
	return {"source": source, "wip": wip, "fg": fg}


def _make_work_order(p, item: str, bom: str) -> str:
	where = _warehouses(p.company)
	start = frappe.db.get_value("Task", {"project": p.name, "type": STAGES[0]}, "exp_start_date")
	wo = frappe.new_doc("Work Order")
	wo.update({"production_item": item, "bom_no": bom, "qty": 1, "company": p.company, "project": p.name,
	           "source_warehouse": where["source"], "wip_warehouse": where["wip"], "fg_warehouse": where["fg"],
	           # materials are taken from stores when the unit is made (staged transfers per Job Card come later)
	           "skip_transfer": 1, "use_multi_level_bom": 1,
	           "planned_start_date": get_datetime(start) if start else now_datetime(),
	           "description": _("{0}, released to production").format(p.project_name)})
	wo.set_work_order_operations()
	wo.flags.ignore_permissions = True
	wo.insert()
	wo.submit()
	return wo.name


def _link_job_cards(project: str, work_order: str):
	"""Each Job Card of the Work Order on the unit's task of the same stage."""
	for jc in frappe.get_all("Job Card", filters={"work_order": work_order, "docstatus": ["<", 2]}, fields=["name", "operation"]):
		task = frappe.db.get_value("Task", {"project": project, "type": jc.operation}, "name")
		if task:
			frappe.db.set_value("Task", task, "fk_job_card", jc.name, update_modified=False)


def complete_stage(task):
	"""The stage's Job Card completed with the time booked on its task (each submitted timesheet line, with
	its employee), then submitted; Assembly then makes the unit. Never stops the task completing."""
	job_card = task.get("fk_job_card")
	if not job_card or frappe.db.get_value("Job Card", job_card, "docstatus") != 0:
		return
	frappe.db.savepoint("fk_stage")
	try:
		jc = frappe.get_doc("Job Card", job_card)
		if not jc.workstation:
			# the stage's kind of workstation (the first of them, until each operator picks their machine)
			jc.workstation = frappe.db.get_value("Workstation", {"workstation_type": jc.workstation_type, "disabled": 0}, "name",
			                                     order_by="creation asc")
		jc.set("time_logs", [])
		logs = frappe.db.sql(
			"""select ts.employee, td.from_time, td.to_time, td.hours
			from `tabTimesheet Detail` td join `tabTimesheet` ts on ts.name = td.parent
			where td.task = %s and ts.docstatus = 1 and td.from_time is not null and td.to_time is not null
			order by td.from_time""", (task.name,), as_dict=True)
		for log in logs:
			jc.append("time_logs", {"employee": log.employee, "from_time": log.from_time, "to_time": log.to_time,
			                        "time_in_mins": flt(time_diff_in_seconds(log.to_time, log.from_time)) / 60, "completed_qty": 0})
		if not jc.time_logs:
			# completed without time booked: a zero-length log carries the completed quantity
			moment = now_datetime()
			jc.append("time_logs", {"from_time": moment, "to_time": moment, "time_in_mins": 0, "completed_qty": 0})
		jc.time_logs[-1].completed_qty = flt(jc.for_quantity) or 1
		jc.flags.ignore_permissions = True
		jc.save()
		jc.submit()
	except Exception:
		frappe.db.rollback(save_point="fk_stage")
		_flag(_("{0} is done, but its Job Card {1} couldn't be completed; it's left as a draft to finish by hand.").format(
			frappe.bold(task.subject or task.name), job_card), f"Job Card {job_card} for task {task.name}")
		return
	# a later stage already done but held back by this one (done out of order) catches up now
	for later in STAGES[STAGES.index(task.type) + 1:]:
		done = frappe.db.get_value("Task", {"project": task.project, "type": later, "status": "Completed"}, ["name", "fk_job_card"], as_dict=True)
		if done and done.fk_job_card and frappe.db.get_value("Job Card", done.fk_job_card, "docstatus") == 0:
			complete_stage(frappe.get_doc("Task", done.name))
			return
	if task.type == STAGES[-1]:
		make_unit(jc.work_order)


def make_unit(work_order: str) -> str | None:
	"""The Manufacture stock entry for the unit: its materials out of stores, the finished unit into Finished
	Goods. Left as a draft (and flagged) when it can't go through, e.g. materials not in stock."""
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	if frappe.db.get_value("Work Order", work_order, "produced_qty"):
		return None
	frappe.db.savepoint("fk_make")
	try:
		entry = frappe.get_doc(make_stock_entry(work_order, "Manufacture", 1))
		entry.flags.ignore_permissions = True
		entry.insert()
	except Exception:
		frappe.db.rollback(save_point="fk_make")
		_flag(_("Assembly is done, but the stock entry for Work Order {0} couldn't be made; make it from the Work Order.").format(work_order),
		      f"Manufacture entry for {work_order}")
		return None
	frappe.db.savepoint("fk_submit")
	try:
		entry.submit()
	except Exception:
		frappe.db.rollback(save_point="fk_submit")
		_flag(_("Assembly is done. Stock entry {0} (the unit made, its materials used) is saved as a draft: it couldn't be "
		        "submitted, usually because materials aren't in stock yet.").format(entry.name), f"Manufacture entry {entry.name}")
	return entry.name


def _flag(message: str, title: str):
	frappe.log_error(title=title, message=frappe.get_traceback())
	frappe.msgprint(message, indicator="orange", alert=True)
