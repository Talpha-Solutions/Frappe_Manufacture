# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The material a factory stage used, reported when it's completed (My Tasks asks: the stage's lines from the
unit's Work Order, Cut the boards, Edge the edging, Assembly the hardware, the planned quantity filled in, and
anything else used added). It comes out of stock at that stage: moved from the Work Order's stores to its site's
Factory Floor (the Work In Progress warehouse), linked to the task. A stage completed without a report (the
desk form) moves its planned quantities.

Assembly then makes the unit from what was moved to the floor for it (make_unit), so the kitchen costs what it
really used. ERPNext's own per-stage consumption entry needs every operation done first, so the floor holds
each stage's material until then."""

import json

import frappe
from frappe import _
from frappe.utils import flt


def floor_warehouse(source: str | None) -> str | None:
	"""The Factory Floor (Work In Progress) of the stores' site: its sibling with that role, else named so."""
	if not source:
		return None
	parent = frappe.db.get_value("Warehouse", source, "parent_warehouse")
	siblings = frappe.get_all("Warehouse", filters={"parent_warehouse": parent, "is_group": 0, "disabled": 0},
	                          fields=["name", "fk_warehouse_role"]) if parent else []
	return (next((w.name for w in siblings if w.fk_warehouse_role == "Work In Progress"), None)
	        or next((w.name for w in siblings if "factory floor" in w.name.lower() or "work in progress" in w.name.lower()), None))


def _work_order(task) -> frappe._dict | None:
	job_card = task.get("fk_job_card") or frappe.db.get_value("Task", task.get("name"), "fk_job_card")
	work_order = job_card and frappe.db.get_value("Job Card", job_card, "work_order")
	return frappe.db.get_value("Work Order", work_order, ["name", "project", "company", "source_warehouse", "status"], as_dict=True) if work_order else None


def planned_lines(task) -> list[dict]:
	"""The stage's lines from the unit's Work Order: what its BOM puts on this operation."""
	wo = _work_order(task)
	if not wo:
		return []
	rows = frappe.get_all("Work Order Item", filters={"parent": wo.name, "parenttype": "Work Order", "operation": task.get("type")},
	                      fields=["item_code", "item_name", "required_qty", "stock_uom", "source_warehouse"], order_by="idx")
	return [{"item_code": r.item_code, "item_name": r.item_name, "planned": flt(r.required_qty), "qty": flt(r.required_qty),
	         "uom": r.stock_uom} for r in rows]


@frappe.whitelist()
def get_stage_materials(task: str) -> dict:
	"""For My Tasks' Material used step: the stage's planned lines, and where they come from and go to."""
	doc = frappe.get_doc("Task", task)
	doc.check_permission("read")
	wo = _work_order(doc)
	if not wo:
		return {"lines": [], "stage": doc.type}
	lines = planned_lines(doc)
	for l in lines:
		l["in_stock"] = flt(frappe.db.get_value("Bin", {"item_code": l["item_code"], "warehouse": wo.source_warehouse}, "actual_qty"))
	return {"lines": lines, "stage": doc.type, "from": wo.source_warehouse, "to": floor_warehouse(wo.source_warehouse)}


def parse_report(materials) -> list[dict]:
	"""My Tasks' report: [{item_code, qty}], the Items checked, nothing negative."""
	rows = json.loads(materials) if isinstance(materials, str) else (materials or [])
	out = []
	for r in rows:
		code, qty = (r.get("item_code") or "").strip(), flt(r.get("qty"))
		if not code or qty <= 0:
			continue
		if not frappe.db.exists("Item", {"name": code, "disabled": 0, "is_stock_item": 1}):
			frappe.throw(_("{0} isn't a stock Item, so it can't be reported as used.").format(frappe.bold(code)))
		out.append({"item_code": code, "qty": qty})
	return out


def move_to_floor(task, reported: list[dict] | None = None, note: str | None = None) -> str | None:
	"""The stage's material out of stores onto the Factory Floor: what was reported (else what was planned),
	linked to the task. Returns the Stock Entry, or None when there's nothing to move."""
	wo = _work_order(task)
	if not wo:
		return None
	lines = reported if reported is not None else [{"item_code": l["item_code"], "qty": l["planned"]} for l in planned_lines(task)]
	lines = [l for l in lines if flt(l["qty"]) > 0]
	floor = floor_warehouse(wo.source_warehouse)
	if not lines or not floor:
		return None
	entry = frappe.get_doc({
		"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": wo.company,
		"project": wo.project, "fk_task": task.get("name"),
		"remarks": note or _("Material used at {0} ({1}), reported when it was completed.").format(_(task.get("type")), task.get("name")),
		"items": [{"item_code": l["item_code"], "qty": flt(l["qty"]), "s_warehouse": wo.source_warehouse, "t_warehouse": floor} for l in lines],
	})
	entry.flags.ignore_permissions = True
	entry.insert()
	entry.submit()
	return entry.name


def moved_for(work_order: str) -> list[dict]:
	"""What the unit's stages moved onto the Factory Floor for it: [{item_code, qty, warehouse}], per item."""
	tasks = frappe.get_all("Task", filters={"fk_job_card": ["in", frappe.get_all("Job Card", filters={"work_order": work_order}, pluck="name") or [""]]},
	                       pluck="name")
	if not tasks:
		return []
	return frappe.db.sql(
		"""select sed.item_code, sed.t_warehouse as warehouse, sum(sed.transfer_qty) as qty
		from `tabStock Entry Detail` sed join `tabStock Entry` se on se.name = sed.parent
		where se.docstatus = 1 and se.purpose = 'Material Transfer' and se.fk_task in %s and sed.t_warehouse is not null
		group by sed.item_code, sed.t_warehouse""", (tuple(tasks),), as_dict=True)
