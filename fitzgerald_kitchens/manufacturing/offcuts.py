# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""What a Cut machine job used, and the offcuts it left (23 Dec).

- At the end of every Cut machine job the operator records the sheets used per board, and measures each offcut
  big enough to keep; the offcuts go in the offcut store beside the saw (an Offcut each).
- The job's Machine Job Sheet Usage sets the sheets used against the sheets its kitchens needed (the Cut
  quantity of each board on their Work Orders, or on their BOMs before release): the difference is the waste,
  shown in the Cutting Waste report.
- A later job can cut from an offcut instead of a new sheet: available_offcuts finds one that fits, use_offcut
  takes a piece off the store.
- Edging stays at its Cabinet Vision quantity for now, so only boards are recorded.

Offcuts are a register, not stock: the sheet an offcut came from was already taken from stores by its kitchen's
Work Order (the Manufacture entry), so booking the offcut back in, or out again when it's used, would count that
board twice.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, today

CUT = "Cut"


def _has_machine_job() -> bool:
	return bool(frappe.db.exists("DocType", "Machine Job"))


def _job(machine_job: str) -> dict:
	"""The machine job's machine and operation (nothing known while the Machine Job doctype isn't installed)."""
	if not _has_machine_job():
		return frappe._dict(name=machine_job, workstation=None, operation=None)
	job = frappe.db.get_value("Machine Job", machine_job, ["name", "workstation", "operation"], as_dict=True)
	if not job:
		frappe.throw(_("Machine Job {0} not found.").format(machine_job), frappe.DoesNotExistError)
	return job


def _job_sources(machine_job: str) -> dict:
	"""The Work Orders (or, for a kitchen not yet released, BOMs) of the kitchens on the machine job."""
	work_orders, boms = set(), set()
	if not _has_machine_job():
		return {"work_orders": work_orders, "boms": boms}
	units = frappe.get_all("Machine Job Unit", filters={"parent": machine_job, "parenttype": "Machine Job"},
	                       fields=["project", "job_card"])
	for unit in units:
		wo = frappe.db.get_value("Job Card", unit.job_card, "work_order") if unit.job_card else None
		p = frappe.db.get_value("Project", unit.project, ["fk_work_order", "fk_bom"], as_dict=True) if unit.project else None
		if not wo and p and p.fk_work_order and frappe.db.get_value("Work Order", p.fk_work_order, "docstatus") == 1:
			wo = p.fk_work_order
		if wo:
			work_orders.add(wo)
		elif p and p.fk_bom and frappe.db.get_value("BOM", p.fk_bom, "docstatus") < 2:
			boms.add(p.fk_bom)
	return {"work_orders": work_orders, "boms": boms}


def planned_sheets(sources: dict, also: set | None = None) -> dict:
	"""{board: sheets needed (stock units)}: the Cut lines of these Work Orders and BOMs (on the Cut operation, or
	in an Item Group whose Factory Stage is Cut), and any line of the items in `also` (the boards recorded)."""
	from fitzgerald_kitchens.manufacturing.kitchen_production import _stage_of_groups

	lines = []
	if sources.get("work_orders"):
		lines += frappe.get_all("Work Order Item", filters={"parent": ["in", list(sources["work_orders"])], "parenttype": "Work Order"},
		                        fields=["item_code", "operation", "required_qty as qty"])
	if sources.get("boms"):
		lines += frappe.get_all("BOM Item", filters={"parent": ["in", list(sources["boms"])], "parenttype": "BOM"},
		                        fields=["item_code", "operation", "stock_qty as qty"])
	groups = dict(frappe.get_all("Item", filters={"name": ["in", list({l.item_code for l in lines}) or [""]]},
	                             fields=["name", "item_group"], as_list=True))
	stage_of = _stage_of_groups(set(groups.values()))
	also = also or set()
	planned = {}
	for line in lines:
		if line.operation == CUT or stage_of.get(groups.get(line.item_code)) == CUT or line.item_code in also:
			planned[line.item_code] = planned.get(line.item_code, 0) + flt(line.qty)
	return planned


def _employee() -> str | None:
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")


@frappe.whitelist(methods=["POST"])
def record_cut_result(machine_job: str, sheets: list | str, offcuts: list | str, employee: str | None = None) -> dict:
	"""The end of a Cut machine job: the sheets used, sheets = [{"item_code", "qty"}], and the offcuts kept,
	offcuts = [{"item_code", "length", "width", "qty"}] (mm). Recording again replaces the job's usage and its
	offcuts still in the store (one already used or scrapped stays). Returns the job's waste summary."""
	frappe.has_permission("Machine Job Sheet Usage", "create", throw=True)
	sheets = frappe.parse_json(sheets) or []
	offcuts = frappe.parse_json(offcuts) or []
	job = _job(machine_job)
	if job.operation and job.operation != CUT:
		frappe.throw(_("Machine Job {0} is a {1} job: sheets and offcuts are recorded on Cut jobs.").format(machine_job, job.operation))

	used = {}
	for s in sheets:
		code, qty = (s.get("item_code") or "").strip(), flt(s.get("qty"))
		if not code:
			continue
		if qty < 0:
			frappe.throw(_("Sheets used of {0} can't be negative.").format(code))
		used[code] = used.get(code, 0) + qty
	kept = []
	for o in offcuts:
		code = (o.get("item_code") or "").strip()
		if not code:
			continue
		if flt(o.get("length")) <= 0 or flt(o.get("width")) <= 0:
			frappe.throw(_("Enter the length and width (mm) of each {0} offcut.").format(code), title=_("Offcut size missing"))
		kept.append(frappe._dict(item_code=code, length=flt(o.get("length")), width=flt(o.get("width")), qty=max(cint(o.get("qty")), 1)))
	missing = [c for c in {*used, *(o.item_code for o in kept)} if not frappe.db.exists("Item", c)]
	if missing:
		frappe.throw(_("Not an item: {0}").format(", ".join(missing)), title=_("Unknown board"))

	employee = employee or _employee()
	ignore_links = not _has_machine_job()

	# the job's offcuts still in the store are replaced by these
	for name in frappe.get_all("Offcut", filters={"machine_job": machine_job, "status": "Available"}, pluck="name"):
		frappe.delete_doc("Offcut", name, ignore_permissions=True, force=True)
	names = dict(frappe.get_all("Item", filters={"name": ["in", list({*used, *(o.item_code for o in kept)}) or [""]]},
	                            fields=["name", "item_name"], as_list=True))
	kept_names, kept_count = [], {}
	for o in kept:
		doc = frappe.get_doc({"doctype": "Offcut", "item_code": o.item_code, "item_name": names.get(o.item_code), "length": o.length, "width": o.width, "qty": o.qty,
		                      "status": "Available", "machine_job": machine_job, "workstation": job.workstation,
		                      "recorded_by": employee, "recorded_on": today()})
		doc.flags.ignore_permissions = True
		doc.flags.ignore_links = ignore_links
		doc.insert()
		kept_names.append(doc.name)
		kept_count[o.item_code] = kept_count.get(o.item_code, 0) + o.qty

	planned = planned_sheets(_job_sources(machine_job), set(used))
	if frappe.db.exists("Machine Job Sheet Usage", machine_job):
		usage = frappe.get_doc("Machine Job Sheet Usage", machine_job)
	else:
		usage = frappe.get_doc({"doctype": "Machine Job Sheet Usage", "machine_job": machine_job, "posting_date": today()})
	usage.workstation = job.workstation or usage.workstation
	usage.recorded_by = employee or usage.recorded_by
	usage.set("items", [])
	for code in sorted({*used, *kept_count}):
		usage.append("items", {"item_code": code, "item_name": names.get(code), "uom": frappe.get_cached_value("Item", code, "stock_uom"), "qty_used": used.get(code, 0), "qty_planned": planned.get(code, 0),
		                       "offcuts_kept": kept_count.get(code, 0)})
	usage.flags.ignore_permissions = True
	usage.flags.ignore_links = ignore_links
	usage.save()

	return {
		"machine_job": machine_job,
		"usage": usage.name,
		"items": [{"item_code": r.item_code, "item_name": r.item_name, "qty_planned": r.qty_planned, "qty_used": r.qty_used,
		           "waste_qty": r.waste_qty, "waste_pct": r.waste_pct, "offcuts_kept": r.offcuts_kept} for r in usage.items],
		"total_planned": usage.total_planned,
		"total_used": usage.total_used,
		"total_waste": usage.total_waste,
		"waste_pct": usage.waste_pct,
		"offcuts": kept_names,
		# boards the kitchens needed cut but no sheets were recorded for (likely missed)
		"not_recorded": sorted(c for c, q in planned.items() if q and c not in used),
	}


@frappe.whitelist()
def available_offcuts(item_code: str | None = None, min_length: float | None = None, min_width: float | None = None) -> list[dict]:
	"""Offcuts in the store that a part of this size fits (either way round), smallest first."""
	frappe.has_permission("Offcut", "read", throw=True)
	long_side, short_side = sorted((flt(min_length), flt(min_width)), reverse=True)
	filters = {"status": "Available"}
	if item_code:
		filters["item_code"] = item_code
	if long_side:
		filters["length"] = [">=", long_side]
	if short_side:
		filters["width"] = [">=", short_side]
	return frappe.get_all("Offcut", filters=filters, order_by="area asc, creation asc",
	                      fields=["name", "item_code", "item_name", "length", "width", "area", "qty", "location",
	                              "machine_job", "workstation", "recorded_on"])


def _take_piece(offcut: str, status: str, **values) -> str:
	"""One piece of the offcut marked Used or Scrapped: the record itself when it's the last piece, else a copy of
	one piece, the rest staying in the store. Returns the record marked."""
	frappe.has_permission("Offcut", "write", offcut, throw=True)
	doc = frappe.get_doc("Offcut", offcut, for_update=True)
	if doc.status != "Available":
		frappe.throw(_("Offcut {0} is already {1}.").format(offcut, _(doc.status).lower()), title=_("Not in the store"))
	ignore_links = not _has_machine_job()
	values = {"status": status, "used_on": getdate(today()), **{k: v for k, v in values.items() if v}}
	if cint(doc.qty) > 1:
		piece = frappe.copy_doc(doc)
		piece.update({**values, "qty": 1})
		piece.flags.ignore_permissions = True
		piece.flags.ignore_links = ignore_links
		piece.insert()
		doc.qty = cint(doc.qty) - 1
		doc.add_comment("Info", _("One piece {0}: {1}").format(_(status).lower(), piece.name))
	else:
		doc.update(values)
		piece = doc
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = ignore_links
	doc.save()
	return piece.name


@frappe.whitelist(methods=["POST"])
def use_offcut(offcut: str, project: str | None = None, machine_job: str | None = None) -> str:
	"""A piece of the offcut taken from the store to be cut (on this project / machine job)."""
	return _take_piece(offcut, "Used", used_on_project=project, used_on_machine_job=machine_job)


@frappe.whitelist(methods=["POST"])
def scrap_offcut(offcut: str) -> str:
	"""A piece of the offcut thrown out (damaged, or no longer worth keeping)."""
	return _take_piece(offcut, "Scrapped")
