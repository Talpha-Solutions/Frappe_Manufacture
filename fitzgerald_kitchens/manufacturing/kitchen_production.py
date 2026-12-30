# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Making a fitted unit (a kitchen, a robe...) through ERPNext's Manufacturing module, without anyone filling
in its documents: the unit's tasks drive them.

- Released to production = its Programming task completed (the drawing is posted to the saw).
  The unit must have its final manifest (its own Cabinet Vision drawing, after the survey). The release makes
  the unit's own BOM from that manifest (one BOM per fitted unit, all on the project type's one item, e.g.
  Fitted Kitchen), with the operations Cut, Edge, Drill (the Skipper: labour only) and Assembly, each material on the stage that uses it (its
  Item Group's Factory Stage: boards at Cut, edging at Edge, the rest at Assembly; appliances, sinks and the
  like aren't made in the factory and stay off it), then submits a Work Order for it, whose Job Cards are
  linked to the unit's Cut, Edge, Drill and Assembly tasks.
- The BOM itself starts earlier, as a draft: when the unit's final manifest is made (Create Manifests on its own
  Cabinet Vision job), so its material cost shows straight away. A redraw remakes the draft; the release
  submits it, refreshed from the manifest as it is then.
- A manifest changed after the release: while no stage has started, Re-release on the Project cancels the
  Work Order and BOM and makes them again; once one has, the Project only warns that they differ.
- Operators keep timing their task in My Tasks (timesheets). When a Cut, Edge or Assembly task is completed,
  the time booked on it is copied onto its Job Card, which is submitted: the Work Order carries the labour.
- Assembly completed = the unit is made: a Manufacture stock entry takes its materials from stores and puts
  the finished unit into Finished Goods.

Stock bookkeeping never stops the floor: a Job Card or stock entry that can't go through (a stage done out of
order, materials not in stock) is left as a draft, logged and flagged, and the task still completes.
"""

import re
from contextlib import contextmanager

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime, time_diff_in_seconds
from frappe.utils.nestedset import get_ancestors_of, get_root_of

# the factory's operations in order, and the kind of workstation each runs on
OPERATIONS = [("Cut", "Saw"), ("Edge", "Edge Bander"), ("Drill", "Drill"), ("Assembly", "Assembly Bench")]
# the factory's machines, by workstation type: (name, production capacity, what it's for). A type with no
# workstation yet gets these. The first of a type is the one a stage's Job Card takes when nobody's time says
# which machine it was made on: so the carcass edge banders come first.
FACTORY_WORKSTATIONS = {
	"Saw": [(f"Beamsaw {n}", 4, "Cuts the sheets and chipboard; batches up to four kitchens at a time.") for n in (1, 2, 3)],
	"Edge Bander": [
		("Edge Bander 3", 1, "Carcasses (the kitchen itself)."),
		("Edge Bander 4", 1, "Carcasses (the kitchen itself)."),
		("Edge Bander 1", 1, "Doors and worktops: the high-end machine, mainly for doors."),
		("Edge Bander 2", 1, "Doors and worktops."),
	],
	"Drill": [("Skipper", 1, "NESS Skipper: drills the gables and components so the units can be assembled.")],
	"Assembly Bench": [(f"Assembly Line {n}", 1, "Cabinet assembly.") for n in (1, 2, 3, 4)],
	# not a stage of the unit's BOM: the door team's station for bought-in (Chinese and five-piece Italian)
	# doors: drills the two hinge holes following the drawing, fits the hinges, and loads the door trolley
	"Door Drill": [("Door Drilling Station", 1, "Door team: drills bought-in doors following the drawing, fits the hinges, loads the door trolley for the cabinet makers.")],
}
# operations a unit can go without: a project made before Drill was added has no Drill task, so its BOM skips it
OPTIONAL_STAGES = {"Drill"}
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


def ensure_factory_workstations():
	"""The factory's machines (FACTORY_WORKSTATIONS), for each workstation type that has none yet."""
	for workstation_type, machines in FACTORY_WORKSTATIONS.items():
		if not frappe.db.exists("Workstation Type", workstation_type):
			frappe.get_doc({"doctype": "Workstation Type", "workstation_type": workstation_type}).insert(ignore_permissions=True)
		if frappe.db.exists("Workstation", {"workstation_type": workstation_type}):
			continue
		for name, capacity, description in machines:
			frappe.get_doc({"doctype": "Workstation", "workstation_name": name, "workstation_type": workstation_type,
			                "production_capacity": capacity, "description": description}).insert(ignore_permissions=True)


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

	ensure_factory_workstations()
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
	"""Task on_update: Programming completed releases the unit; Cut, Edge, Drill or Assembly completed completes its
	Job Card (and Assembly makes the unit)."""
	if not doc.project or doc.status != "Completed" or not doc.has_value_changed("status"):
		return
	# the BOM, Work Order, Job Cards and stock entries are the system's part of completing the task, not the
	# person's: a designer completing Programming, or a machinist Cut, has no rights on them, and needn't
	with as_system():
		if doc.type == "Programming":
			work_order = release_to_production(doc.project)
			release_house(doc.project)
			if work_order:
				frappe.get_doc("Work Order", work_order).add_comment(
					"Info", _("Released by {0} completing {1}.").format(frappe.utils.get_fullname(doc.modified_by), doc.name))
		elif doc.type in STAGES and doc.get("fk_job_card"):
			complete_stage(doc)
	if doc.type in ("Programming", "Delivery"):
		advance_unit_status(doc.project)


UNIT_STATUS_ORDER = ["Planned", "Surveyed", "In Production", "Delivered"]


def advance_unit_status(project: str) -> str | None:
	"""The house / apartment's status moved on from its fitted units: In Production once any of them is released
	(has a Work Order), Delivered once every one's Delivery task is completed. Never moved back (a status set by
	hand that's further on stays). Returns the new status, if it changed."""
	unit = frappe.db.get_value("Project", project, "fk_unit")
	if not unit:
		return None
	projects = frappe.get_all("Project", filters={"fk_unit": unit, "status": ["!=", "Cancelled"]}, pluck="name")
	deliveries = frappe.get_all("Task", filters={"project": ["in", projects], "type": "Delivery"}, fields=["status"])
	if deliveries and all(t.status == "Completed" for t in deliveries):
		target = "Delivered"
	elif frappe.db.exists("Work Order", {"project": ["in", projects], "docstatus": 1}):
		target = "In Production"
	else:
		return None
	current = frappe.db.get_value("Unit", unit, "status") or "Planned"
	rank = lambda s: UNIT_STATUS_ORDER.index(s) if s in UNIT_STATUS_ORDER else 0
	if rank(target) <= rank(current):
		return None
	frappe.db.set_value("Unit", unit, "status", target)
	return target


def release_house(project: str) -> list[str]:
	"""The house's other fitted units released with its main one: Survey, Drawing and Programming are done once
	for a house, on its main fitted unit, and its Programming covers them all. A unit that can't be released
	yet (no final manifest, nothing made in the factory) is said so and skipped; it never stops the
	Programming being completed. Returns the Work Orders made."""
	from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import final_manifest_pending

	house = frappe.db.get_value("Project", project, "fk_unit")
	if not house:
		return []
	made = []
	for other in frappe.get_all("Project", filters={"fk_unit": house, "name": ["!=", project], "status": ["!=", "Cancelled"]},
	                            pluck="name", order_by="creation"):
		# one with its own Programming (made before the house tasks moved to the main unit) waits for that
		if frappe.db.exists("Task", {"project": other, "type": "Programming"}):
			continue
		p = _project(other)
		if not FITTED_ITEMS.get(p.project_type) or not p.fk_pre_production_manifest or _released(p):
			continue
		if final_manifest_pending(other):
			frappe.msgprint(_("{0} isn't released yet: it's still waiting for its final manifest.").format(frappe.bold(p.project_name)),
			                indicator="orange", alert=True)
			continue
		if not _bom_lines(p.fk_pre_production_manifest):
			frappe.msgprint(_("{0} has nothing made in the factory, so there's nothing to release.").format(frappe.bold(p.project_name)),
			                indicator="blue", alert=True)
			continue
		frappe.db.savepoint("fk_release_house")
		try:
			made.append(release_to_production(other))
		except Exception:
			frappe.db.rollback(save_point="fk_release_house")
			_flag(_("{0} couldn't be released to production; release it from its project.").format(frappe.bold(p.project_name)),
			      f"Release {other} with its house")
	return made


@contextmanager
def as_system():
	"""Run as Administrator, then back to the user (whose name is kept on the task that did it)."""
	user = frappe.session.user
	if user == "Administrator":
		yield
		return
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		frappe.set_user(user)


def _project(project: str):
	return frappe.db.get_value("Project", project, ["name", "project_name", "project_type", "company", "fk_pre_production_manifest",
	                                               "fk_work_order", "fk_bom"], as_dict=True)


def _released(p) -> bool:
	return bool(p.fk_work_order and frappe.db.get_value("Work Order", p.fk_work_order, "docstatus") == 1)


def draft_bom(project: str) -> str | None:
	"""The unit's draft BOM from its final manifest (remade when the manifest is redrawn), so its material cost
	shows before it's released. Nothing for a unit already released (see bom_state), still on its type's
	estimate, or with nothing made in the factory. Never stops the manifest being made."""
	from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import final_manifest_pending

	p = _project(project)
	item = FITTED_ITEMS.get(p.project_type) if p else None
	if not item or not p.fk_pre_production_manifest or _released(p) or final_manifest_pending(project):
		return None
	lines = _bom_lines(p.fk_pre_production_manifest)
	if not lines:
		return None
	frappe.db.savepoint("fk_draft_bom")
	try:
		bom = _make_bom(p, item, lines, submit=False)
	except Exception:
		frappe.db.rollback(save_point="fk_draft_bom")
		_flag(_("{0}'s draft BOM couldn't be made from its final manifest; it'll be made when it's released to production.").format(
			frappe.bold(p.project_name)), f"Draft BOM for {project}")
		return None
	frappe.db.set_value("Project", project, "fk_bom", bom, update_modified=False)
	return bom


def release_to_production(project: str) -> str | None:
	"""The fitted unit's BOM (its draft submitted, or made) and Work Order, from its final manifest. Returns the
	Work Order (None for a project that isn't a unit made in the factory). Releasing twice does nothing."""
	from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import check_final_manifest

	p = _project(project)
	item = FITTED_ITEMS.get(p.project_type) if p else None
	if not item or not p.fk_pre_production_manifest:
		return None
	if _released(p):
		return p.fk_work_order
	check_final_manifest(project, _("release it to production"))

	lines = _bom_lines(p.fk_pre_production_manifest)
	if not lines:
		frappe.throw(_("{0}'s final manifest {1} has nothing made in the factory to put on its BOM.").format(
			frappe.bold(p.project_name), p.fk_pre_production_manifest), title=_("Nothing to make"))
	bom = _make_bom(p, item, lines)
	work_order = _make_work_order(p, item, bom)
	_link_job_cards(project, work_order)
	frappe.db.set_value("Project", project, {"fk_work_order": work_order, "fk_bom": bom}, update_modified=False)
	frappe.msgprint(_("{0} released to production: Work Order {1}.").format(frappe.bold(p.project_name), work_order),
	                alert=True, indicator="green")
	return work_order


def _line_key(line) -> tuple:
	return (line["item_code"], line["uom"], line["operation"], round(flt(line["qty"]), 6))


@frappe.whitelist()
def bom_state(project: str) -> dict:
	"""For the Project form: the unit's BOM and Work Order, whether the BOM still matches its final manifest,
	and whether it can be re-released (released, and no stage started yet)."""
	frappe.has_permission("Project", "read", project, throw=True)
	p = _project(project)
	state = {"bom": p.fk_bom if p else None, "work_order": p.fk_work_order if p else None, "released": False,
	         "out_of_date": False, "started": False, "can_re_release": False}
	if not p or not p.fk_bom or not p.fk_pre_production_manifest:
		return state
	state["released"] = _released(p)
	bom_items = frappe.get_all("BOM Item", filters={"parent": p.fk_bom, "parenttype": "BOM"},
	                           fields=["item_code", "uom", "operation", "qty"])
	state["out_of_date"] = sorted(map(_line_key, bom_items)) != sorted(map(_line_key, _bom_lines(p.fk_pre_production_manifest)))
	if state["released"]:
		state["started"] = bool(frappe.db.exists("Job Card", {"work_order": p.fk_work_order, "docstatus": 1})
		                        or frappe.db.get_value("Work Order", p.fk_work_order, "produced_qty")
		                        or frappe.db.exists("Stock Entry", {"work_order": p.fk_work_order, "docstatus": 1}))
		state["can_re_release"] = not state["started"]
	return state


@frappe.whitelist(methods=["POST"])
def re_release(project: str) -> str | None:
	"""A released unit whose manifest changed before any stage started: its Work Order and BOM cancelled (the
	draft Job Cards go with the Work Order), then released again from the manifest as it is now."""
	frappe.has_permission("Project", "write", project, throw=True)
	frappe.has_permission("Work Order", "cancel", throw=True)
	state = bom_state(project)
	if not state["released"]:
		frappe.throw(_("This unit hasn't been released to production yet."), title=_("Not released"))
	if state["started"]:
		frappe.throw(_("A stage of this unit has already started, so its Work Order can't be remade; change it by hand."),
		             title=_("Already started"))
	wo = frappe.get_doc("Work Order", state["work_order"])
	wo.flags.ignore_permissions = True
	wo.cancel()
	bom = frappe.get_doc("BOM", state["bom"])
	if bom.docstatus == 1:
		bom.flags.ignore_permissions = True
		bom.cancel()
	for task in frappe.get_all("Task", filters={"project": project, "fk_job_card": ["is", "set"]}, pluck="name"):
		frappe.db.set_value("Task", task, "fk_job_card", None, update_modified=False)
	frappe.db.set_value("Project", project, {"fk_work_order": None, "fk_bom": None}, update_modified=False)
	return release_to_production(project)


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


def _make_bom(p, item: str, lines: list[dict], submit: bool = True) -> str:
	"""The unit's BOM: its draft (p.fk_bom) refreshed with these lines, else a new one; submitted if asked."""
	if not frappe.db.exists("Item", item):
		ensure_manufacturing_setup()
	if p.get("fk_bom") and frappe.db.get_value("BOM", p.fk_bom, "docstatus") == 0:
		bom = frappe.get_doc("BOM", p.fk_bom)
	else:
		bom = frappe.new_doc("BOM")
	bom.update({"item": item, "company": p.company, "quantity": 1, "project": p.name, "is_active": 1, "is_default": 0,
	            "with_operations": 1, "rm_cost_as_per": "Valuation Rate", "allow_alternative_item": 0})
	bom.set("operations", [])
	has = set(frappe.get_all("Task", filters={"project": p.name, "type": ["in", list(OPTIONAL_STAGES)]}, pluck="type"))
	operations = [(op, wt) for op, wt in OPERATIONS if op not in OPTIONAL_STAGES or op in has]
	for seq, (operation, workstation_type) in enumerate(operations, start=1):
		bom.append("operations", {"operation": operation, "workstation_type": workstation_type,
		                          "time_in_mins": OPERATION_MINUTES, "sequence_id": seq})
	bom.set("items", [])
	for line in lines:
		bom.append("items", line)
	bom.flags.ignore_permissions = True
	bom.save()
	if submit:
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
		logs = stage_time_logs(task.name)
		# the machine it was actually made on (when a time source says), else the stage's first workstation
		machine = next((l["workstation"] for l in logs if l.get("workstation")), None)
		if machine:
			jc.workstation = machine
		if not jc.workstation:
			# the stage's kind of workstation (the first of them, until each operator picks their machine)
			jc.workstation = frappe.db.get_value("Workstation", {"workstation_type": jc.workstation_type, "disabled": 0}, "name",
			                                     order_by="creation asc")
		jc.set("time_logs", [])
		for log in logs:
			jc.append("time_logs", {"employee": log.get("employee"), "from_time": log["from_time"], "to_time": log["to_time"],
			                        "time_in_mins": flt(time_diff_in_seconds(log["to_time"], log["from_time"])) / 60, "completed_qty": 0})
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
	# the stage's material out of stock: what was reported when it was completed (My Tasks), else what was planned
	_move_stage_materials(task)
	# a later stage already done but held back by this one (done out of order) catches up now
	for later in STAGES[STAGES.index(task.type) + 1:]:
		done = frappe.db.get_value("Task", {"project": task.project, "type": later, "status": "Completed"}, ["name", "fk_job_card"], as_dict=True)
		if done and done.fk_job_card and frappe.db.get_value("Job Card", done.fk_job_card, "docstatus") == 0:
			complete_stage(frappe.get_doc("Task", done.name))
			return
	if task.type == STAGES[-1]:
		make_unit(jc.work_order)


def _scanned(task) -> bool:
	"""Assembly done by scanning pieces: its material is reported (and taken) cabinet by cabinet."""
	return frappe.db.get_value("Task", task.get("name") if hasattr(task, "get") else task, "fk_completion") == "Cabinet scans"


def _move_stage_materials(task):
	from fitzgerald_kitchens.manufacturing.stage_materials import move_to_floor

	if _scanned(task):
		return

	reported = (frappe.flags.fk_stage_materials or {}).get(task.name)
	frappe.db.savepoint("fk_stage_materials")
	try:
		move_to_floor(task, reported)
	except Exception:
		frappe.db.rollback(save_point="fk_stage_materials")
		_flag(_("{0} is done, but its material couldn't be taken out of stock (usually not enough in stores); Assembly will take it "
		        "from stores at the planned quantities.").format(frappe.bold(task.get("subject") or task.name)), f"Materials for task {task.name}")


# where a stage's time is booked besides My Tasks timesheets: each returns the task's time as
# [{"employee", "from_time", "to_time", "workstation" (optional)}]. None at present: all time is booked in My Tasks
TIME_SOURCES: list[str] = []

# how many units' Job Cards can run on an Assembly workstation at once (benches in use at the same time)
ASSEMBLY_CAPACITY = 20


def ensure_assembly_capacity(capacity: int = ASSEMBLY_CAPACITY):
	"""Let several units' Assembly Job Cards overlap on the Assembly workstation(s): each Assembly Bench
	workstation's production capacity raised to `capacity` (a higher one already set is kept). ERPNext otherwise
	refuses a workstation's time logs that overlap another Job Card's."""
	for ws in frappe.get_all("Workstation", filters={"workstation_type": "Assembly Bench"}, fields=["name", "production_capacity"]):
		if cint(ws.production_capacity) < capacity:
			frappe.db.set_value("Workstation", ws.name, "production_capacity", capacity)


def stage_time_logs(task: str) -> list[dict]:
	"""All the time booked on a stage's task: its submitted timesheet lines (My Tasks), then each TIME_SOURCE's."""
	logs = frappe.db.sql(
		"""select ts.employee, td.from_time, td.to_time
		from `tabTimesheet Detail` td join `tabTimesheet` ts on ts.name = td.parent
		where td.task = %s and ts.docstatus = 1 and td.from_time is not null and td.to_time is not null
		order by td.from_time""", (task,), as_dict=True)
	for path in TIME_SOURCES:
		try:
			source = frappe.get_attr(path)
		except (ImportError, AttributeError):
			continue
		logs.extend(source(task) or [])
	return sorted((l for l in logs if l.get("from_time") and l.get("to_time")), key=lambda l: get_datetime(l["from_time"]))


def make_unit(work_order: str) -> str | None:
	"""The Manufacture stock entry for the unit: its materials out of stores, the finished unit into Finished
	Goods. Left as a draft (and flagged) when it can't go through, e.g. materials not in stock."""
	from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

	if frappe.db.get_value("Work Order", work_order, "produced_qty"):
		return None
	frappe.db.savepoint("fk_make")
	try:
		entry = frappe.get_doc(make_stock_entry(work_order, "Manufacture", 1))
		_use_what_was_moved(entry, work_order)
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
	# what the factory hands on is the unit's pieces: the kitchen split into them straight away
	split_into_pieces(work_order, entry)
	return entry.name


def _face_area(size: str | None) -> float:
	"""Roughly the board a piece is made of, from its size ("W × H × D"): a cabinet (a box, every side over 25mm)
	its back, two sides, top and bottom; a panel, filler or plinth (one side its thickness) its face."""
	dims = [flt(x) for x in re.split(r"[x×X]", size or "") if flt(x) > 0]
	if len(dims) == 3 and min(dims) > 25:
		w, h, d = dims
		return w * h + 2 * h * d + 2 * w * d
	dims = sorted(dims)
	return dims[-1] * dims[-2] if len(dims) >= 2 else 0.0


def _hardware_by_item(project: str, item_of_label: dict) -> dict:
	"""{piece Item: value of the material its cabinets' makers reported using on them}."""
	out = {}
	# reported as each cabinet was scanned on the Assembly task's Scan page
	logs = frappe.get_all("Task Label Scan Log", filters={"project": project, "status": "Scanned", "stock_entry": ["is", "set"]},
	                       fields=["item_instance_code as label_code", "stock_entry"])
	seen = set()
	for log in logs:
		item = item_of_label.get(log.label_code)
		if item and log.stock_entry not in seen:
			seen.add(log.stock_entry)
			out[item] = out.get(item, 0) + flt(frappe.db.get_value("Stock Entry", log.stock_entry, "total_outgoing_value"))
	return out


def split_into_pieces(work_order: str, made) -> str | None:
	"""The unit's Fitted Kitchen repacked into its pieces (the Delivery Manifest lines with their own Item: cabinets,
	fillers, panels...), each valued by its share of the board (its size: a cabinet's box, a panel's face) in the
	kitchen's value, so the shares add up to it
	and nothing is written off; Finished Goods then holds the pieces, not a kitchen. A unit it can't be done for
	(no labelled pieces with Items) stays a Fitted Kitchen and is flagged. Returns the Repack entry."""
	wo = frappe.db.get_value("Work Order", work_order, ["production_item", "project", "fg_warehouse", "company"], as_dict=True)
	fg = next((r for r in made.items if r.is_finished_item and r.item_code == wo.production_item and r.t_warehouse), None)
	manifest = frappe.db.get_value("Delivery Manifest", {"project": wo.project}, "name") if wo.project else None
	lines = frappe.get_all("Delivery Manifest Line", filters={"parent": manifest, "parenttype": "Delivery Manifest", "item": ["is", "set"]},
	                       fields=["item", "size"], order_by="idx") if manifest else []
	if not fg or not lines:
		if fg:
			_flag(_("{0} is made, but it has no labelled pieces with Items to split it into, so it stays in stock as a {1}.").format(
				frappe.bold(wo.project), wo.production_item), f"Pieces for {work_order}")
		return None
	value = flt(fg.basic_amount) or flt(fg.amount)
	by_item, areas = {}, {}
	for l in lines:
		by_item[l.item] = by_item.get(l.item, 0) + 1
		areas[l.item] = areas.get(l.item, 0) + (_face_area(l.size) or 1)
	# the hardware each cabinet used (its clock-off report) stays with it; the rest (the board) is shared by size
	own = _hardware_by_item(wo.project, {l.label_code: l.item for l in frappe.get_all(
		"Delivery Manifest Line", filters={"parent": manifest, "parenttype": "Delivery Manifest", "item": ["is", "set"]}, fields=["label_code", "item"])})
	if sum(own.values()) > value:
		own = {}
	shared = value - sum(own.values())
	total_area = sum(areas.values())
	items = list(by_item)
	rows, given = [], 0.0
	for i, code in enumerate(items):
		# the last piece takes what rounding leaves, so the pieces add up to the kitchen exactly
		amount = flt(shared * areas[code] / total_area + own.get(code, 0), 2) if i < len(items) - 1 else flt(value - given, 2)
		given += amount
		rows.append({"item_code": code, "qty": by_item[code], "t_warehouse": fg.t_warehouse, "is_finished_item": 1,
		             "set_basic_rate_manually": 1, "basic_rate": flt(amount / by_item[code], 6)})
	assembly = frappe.db.get_value("Task", {"project": wo.project, "type": STAGES[-1]}, "name")
	frappe.db.savepoint("fk_pieces")
	try:
		# a second after the Manufacture: posted in the same second, the stock ledger can't always tell the kitchen
		# was made first, and finds no value for it
		after = get_datetime(f"{made.posting_date} {made.posting_time}") + timedelta(seconds=1)
		repack = frappe.get_doc({
			"doctype": "Stock Entry", "stock_entry_type": "Repack", "purpose": "Repack", "company": wo.company, "project": wo.project,
			"set_posting_time": 1, "posting_date": after.date(), "posting_time": after.strftime("%H:%M:%S.%f"),
			"fk_task": assembly,
			"remarks": _("{0} made by {1}, split into its {2} pieces for despatch.").format(wo.production_item, work_order, len(lines)),
			"items": [{"item_code": wo.production_item, "qty": flt(fg.qty), "s_warehouse": fg.t_warehouse}, *rows],
		})
		repack.flags.ignore_permissions = True
		repack.insert()
		repack.submit()
	except Exception:
		frappe.db.rollback(save_point="fk_pieces")
		_flag(_("{0} is made, but it couldn't be split into its pieces, so it stays in stock as a {1}.").format(
			frappe.bold(wo.project), wo.production_item), f"Pieces for {work_order}")
		return None
	return repack.name


def _use_what_was_moved(entry, work_order: str):
	"""The unit made from what its stages took out of stock (moved onto the Factory Floor, as reported), not
	the BOM's quantities; a stage that moved nothing (its move failed) still takes its lines from stores."""
	from fitzgerald_kitchens.manufacturing.stage_materials import moved_for

	moved = moved_for(work_order)
	assembly = frappe.db.get_value("Task", {"fk_job_card": ["in", frappe.get_all("Job Card", filters={"work_order": work_order, "operation": STAGES[-1]},
	                                                                            pluck="name") or [""]]}, "name")
	scanned = bool(assembly and _scanned(assembly))
	if not moved and not scanned:
		return
	stages_moved = set(frappe.db.sql_list(
		"""select distinct t.type from `tabStock Entry` se join `tabTask` t on t.name = se.fk_task
		join `tabJob Card` jc on jc.name = t.fk_job_card
		where se.docstatus = 1 and se.purpose = 'Material Transfer' and jc.work_order = %s""", work_order))
	if scanned:
		# reported cabinet by cabinet: only what was reported is used, nothing planned is added at the end
		stages_moved.add(STAGES[-1])
	operation_of = dict(frappe.get_all("Work Order Item", filters={"parent": work_order, "parenttype": "Work Order"},
	                                   fields=["item_code", "operation"], as_list=True))
	# what it makes (the unit, any scrap or by-product: rows with no source) stays, and a stage's lines that
	# were never moved still come from stores
	keep = [r.as_dict() for r in entry.items if r.get("is_finished_item") or not r.s_warehouse
	        or operation_of.get(r.item_code) not in stages_moved]
	entry.set("items", [])
	for m in moved:
		entry.append("items", {"item_code": m.item_code, "qty": flt(m.qty), "s_warehouse": m.warehouse})
	for r in keep:
		r.pop("name", None)
		entry.append("items", r)
	entry.from_bom = 0


def _flag(message: str, title: str):
	frappe.log_error(title=title, message=frappe.get_traceback())
	frappe.msgprint(message, indicator="orange", alert=True)
