# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Unit: one house or apartment on a Pre Production Plan (the schedule of accommodation): its number, where
it is, its Unit Type (so its spec sheet), when it's due, and a row per fitted unit it gets (Kitchen, Robe 1,
Robe 2, Utility...) with that row's manifest and, once the unit has a Delivery Date, its project. It keeps its
own Cabinet Vision drawings (the one after its site survey). The Tender Units page edits a plan's Units."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate, today

from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import final_manifest_pending
from fitzgerald_kitchens.setup.project_unit_fields import KITCHEN_PROJECT_TYPE


class Unit(Document):
	def validate(self):
		for field in ("number", "block", "core", "floor", "unit_name"):
			self.set(field, " ".join((self.get(field) or "").split()))
		type_plan, type_name = frappe.db.get_value("Unit Type", self.unit_type, ["pre_production_plan", "unit_type_name"]) or (None, None)
		if type_plan != self.pre_production_plan:
			frappe.throw(_("Unit Type {0} isn't one of Pre Production Plan {1}'s.").format(frappe.bold(type_name or self.unit_type), self.pre_production_plan))
		taken = frappe.db.sql(
			"""select name from `tabUnit` where pre_production_plan = %s and upper(number) = %s and name != %s limit 1""",
			(self.pre_production_plan, self.number.upper(), self.name or ""),
		)
		if taken:
			frappe.throw(_("Pre Production Plan {0} already has a unit {1} ({2}).").format(self.pre_production_plan, frappe.bold(self.number), taken[0][0]))
		self.title = f"{self.number} · {type_name}"
		self._validate_manifests()

	def _validate_manifests(self):
		"""Each row's manifest is the plan's; its project type comes from it; a unit's rows of a project type
		are numbered 1, 2... in row order (Robe 1, Robe 2). A unit needn't have a kitchen: wardrobes only is fine."""
		counters: dict[str, int] = {}
		for row in self.manifests:
			plan, project_type = frappe.db.get_value("Pre Production Manifest", row.manifest, ["pre_production_plan", "project_type"]) or (None, None)
			if plan != self.pre_production_plan:
				frappe.throw(_("Row {0}: manifest {1} isn't one of this plan's.").format(row.idx, frappe.bold(row.manifest)))
			row.project_type = project_type or KITCHEN_PROJECT_TYPE
			if row.final_manifest and frappe.db.get_value("Pre Production Manifest", row.final_manifest, "unit") != self.name:
				frappe.throw(_("Row {0}: final manifest {1} isn't this unit's own.").format(row.idx, frappe.bold(row.final_manifest)))
			counters[row.project_type] = counters.get(row.project_type, 0) + 1
			row.unit_no = counters[row.project_type]

	def on_update(self):
		# a new Delivery Date moves its projects' tasks (those still Open) to match
		if self.has_value_changed("delivery_date") and not self.is_new():
			reschedule_unit_projects(self)
			# and its row on the plan's rough-cut schedule shows it as the actual date (it takes over from the planned one)
			frappe.db.set_value("Pre Production Plan Schedule", {"unit": self.name}, "delivery_date", self.delivery_date, update_modified=False)
		self._queue_projects()
		# the type's Units count; the Tender Units page saves many at once and refreshes once itself
		if not self.flags.from_unit_editor:
			from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

			refresh_unit_types(self.pre_production_plan)

	def _queue_projects(self):
		"""A unit gets its projects once it has a Delivery Date (none before: the rough-cut schedule plans its
		materials until then). Any save of a dated unit, or of one that already has projects, queues its
		plan's job, which makes what's missing and brings changed projects up to date."""
		has_projects = any(r.project for r in self.manifests)
		if not (self.delivery_date or has_projects):
			return
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import queue_unit_projects

		if not queue_unit_projects(self.pre_production_plan):
			frappe.msgprint(_("Unit {0} gets its projects once Pre Production Plan {1} has a Company.").format(
				frappe.bold(self.number), self.pre_production_plan), alert=True)
		elif not has_projects and self.manifests and not self.flags.from_unit_editor:
			frappe.msgprint(_("Making unit {0}'s projects in the background.").format(frappe.bold(self.number)), alert=True)

	def after_delete(self):
		if not self.flags.from_unit_editor:
			from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

			refresh_unit_types(self.pre_production_plan)


def reschedule_unit_projects(unit) -> int:
	"""Put a Unit's projects' Open tasks back on its Delivery Date (working days). Returns how many moved."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import schedule_unit_tasks

	moved = 0
	for project in {r.project for r in unit.manifests if r.project}:
		if frappe.db.exists("Project", project):
			moved += schedule_unit_tasks(project, unit.delivery_date)
	if moved:
		frappe.msgprint(_("{0} tasks of unit {1} moved to its new Delivery Date.").format(moved, frappe.bold(unit.number)), alert=True)
	return moved


def plan_units(plan: str | None) -> list:
	"""A plan's Units in their order, each with its manifest rows (as `rows`)."""
	if not plan:
		return []
	units = frappe.get_all("Unit", filters={"pre_production_plan": plan},
	                       fields=["name", "number", "unit_type", "block", "core", "floor", "unit_name", "delivery_date", "status", "sort_order"],
	                       order_by="sort_order asc, creation asc")
	rows: dict[str, list] = {}
	for r in frappe.get_all("Unit Manifest", filters={"parenttype": "Unit", "parent": ["in", [u.name for u in units] or [""]]},
	                        fields=["name", "parent", "idx", "manifest", "final_manifest", "project_type", "unit_no", "project"], order_by="parent, idx"):
		rows.setdefault(r.parent, []).append(r)
	for u in units:
		u.rows = rows.get(u.name, [])
	return units


def unit_count(plan: str | None) -> int:
	return frappe.db.count("Unit", {"pre_production_plan": plan}) if plan else 0


@frappe.whitelist()
def get_unit_jobs(unit: str) -> dict:
	"""The Cabinet Vision section of a Unit: its own drawings, and its type's (which it uses until it has one)."""
	doc = frappe.get_doc("Unit", unit)
	doc.check_permission("read")
	if not frappe.has_permission("Cabinet Vision Job", "read"):
		return {"jobs": [], "type_jobs": [], "can_read": False}
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import _job_rows

	return {
		"jobs": _job_rows({"unit": unit}),
		"type_jobs": _job_rows({"unit_type": doc.unit_type, "unit": ["is", "not set"]}),
		"can_read": True,
		"can_create": bool(frappe.has_permission("Cabinet Vision Job", "create")),
	}


@frappe.whitelist()
def get_type_units(unit_type: str) -> dict:
	"""The Units section of a Unit Type: its units in the plan's order, each with its fitted units and own drawings."""
	type_doc = frappe.get_doc("Unit Type", unit_type)
	type_doc.check_permission("read")
	if not frappe.has_permission("Unit", "read"):
		return {"units": [], "can_read": False}
	units = [u for u in plan_units(type_doc.pre_production_plan) if u.unit_type == unit_type]
	drawings = {}
	for job, unit in frappe.get_all("Cabinet Vision Job", filters={"unit": ["in", [u.name for u in units] or [""]]}, fields=["name", "unit"], as_list=True):
		drawings.setdefault(unit, []).append(job)
	return {
		"units": [{"name": u.name, "number": u.number, "block": u.block, "core": u.core, "floor": u.floor, "unit_name": u.unit_name,
		           "delivery_date": u.delivery_date, "status": u.status, "manifests": len(u.rows),
		           "projects": sum(1 for r in u.rows if r.project), "drawings": drawings.get(u.name, [])} for u in units],
		"can_read": True,
	}


@frappe.whitelist()
def get_unit_manifest_lines(unit: str) -> dict:
	"""The Manifest Contents section of a Unit: for each of its fitted units (Kitchen, Robe 1...) the manifest it's
	made from (its own final one, from its drawing, else its type's), laid out by section: each line's Item
	and quantity. Shown to anyone who can read the Unit."""
	doc = frappe.get_doc("Unit", unit)
	doc.check_permission("read")
	out = []
	for row in doc.manifests:
		manifest = row.final_manifest or row.manifest
		if not manifest:
			continue
		lines = frappe.db.sql(
			"""select r.section, r.label, r.subtitle, r.item_code, i.item_name, r.qty, coalesce(r.uom, i.stock_uom) as uom, r.remark
			from `tabPre Production Manifest Row` r left join `tabItem` i on i.name = r.item_code
			where r.parent = %s and r.parenttype = 'Pre Production Manifest' order by r.idx""", manifest, as_dict=True)
		out.append({
			"fitted_unit": f"{row.project_type or ''} {row.unit_no or ''}".strip(), "manifest": manifest,
			"title": frappe.db.get_value("Pre Production Manifest", manifest, "tender_name"),
			"final": bool(row.final_manifest), "project": row.project, "lines": lines,
		})
	return {"manifests": out}


@frappe.whitelist()
def get_unit_progress(unit: str) -> dict:
	"""The Progress section of a Unit: each of its projects (Kitchen, Robe 1...) with its tasks in the
	template's order, each task's state, the next one to do, and whether it's waiting for the unit's final
	drawing."""
	doc = frappe.get_doc("Unit", unit)
	doc.check_permission("read")
	names = [r.project for r in doc.manifests if r.project]
	if not names or not frappe.has_permission("Project", "read"):
		return {"projects": [], "can_read": frappe.has_permission("Project", "read")}
	projects = {p.name: p for p in frappe.get_list(
		"Project", filters={"name": ["in", names]},
		fields=["name", "project_name", "project_type", "status", "percent_complete", "fk_pre_production_manifest"])}
	tasks: dict[str, list] = {}
	for t in frappe.db.sql(
		"""select t.name, t.project, t.subject, t.type, t.status, t.exp_start_date, t.exp_end_date, t.completed_on, t.progress,
			ifnull(tt.start, 999) as template_start
		from `tabTask` t left join `tabTask` tt on tt.name = t.template_task
		where t.project in %s and t.status not in ('Cancelled', 'Template')
		order by template_start, t.exp_start_date, t.creation""", (list(projects),), as_dict=True):
		tasks.setdefault(t.project, []).append(t)

	now = getdate(today())

	def state(t) -> str:
		if t.status == "Completed":
			return "done"
		end = getdate(t.exp_end_date) if t.exp_end_date else None
		if t.status == "Overdue" or (end and end < now):
			return "overdue"
		if end and end == now:
			return "due_today"
		if t.status in ("Working", "Pending Review") or cint(t.progress):
			return "working"
		return "waiting"

	out = []
	for row in doc.manifests:
		p = projects.get(row.project)
		if not p:
			continue
		rows = [{"name": t.name, "type": t.type or t.subject, "status": t.status, "state": state(t),
		         "start": t.exp_start_date, "end": t.exp_end_date, "completed_on": t.completed_on}
		        for t in tasks.get(p.name, [])]
		nxt = next((t for t in rows if t["state"] != "done"), None)
		# "Unit 101 | Robe 1 | Site" -> "Robe 1"
		parts = [s.strip() for s in (p.project_name or "").split("|")]
		out.append({
			"project": p.name,
			"label": parts[1] if len(parts) > 2 else (p.project_type or p.name),
			"status": p.status,
			"percent": round(float(p.percent_complete or 0)),
			"pending_final": final_manifest_pending(p),
			"tasks": rows,
			"done": sum(1 for t in rows if t["state"] == "done"),
			"next": nxt,
		})
	return {"projects": out, "can_read": True}


# ---------------------------------------------------------------- Production tab

PRODUCTION_STAGES = ["Cut", "Edge", "Drill", "Assembly"]
SCAN_STAGES = ["Assembly", "Despatch", "Delivery"]


@frappe.whitelist()
def get_unit_production(unit: str) -> dict:
	"""The Production tab of a Unit: for each of its fitted units (Kitchen, Robe 1...) where it is, each factory
	stage (who, when, hours, machine, material, Job Card), its cost against budget, and its pieces (scanned at each
	stage, and where they are)."""
	doc = frappe.get_doc("Unit", unit)
	doc.check_permission("read")
	out = []
	for row in doc.manifests:
		if row.project and frappe.db.exists("Project", row.project):
			out.append(_fitted_unit_production(row.project))
	return {"fitted_units": out}


def _fitted_unit_production(project: str) -> dict:
	from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.label_scan import get_task_label_scan_state
	from fitzgerald_kitchens.fitzgerald_kitchens.report.kitchen_cost_vs_budget.kitchen_cost_vs_budget import _made_on, _row

	p = frappe.db.get_value("Project", project, ["name", "project_name", "project_type", "status", "fk_unit"], as_dict=True)
	parts = [s.strip() for s in (p.project_name or "").split("|")]
	label = parts[1] if len(parts) > 2 else (p.project_type or p.name)
	tasks = frappe.get_all("Task", filters={"project": project, "status": ["not in", ["Cancelled", "Template"]]},
	                       fields=["name", "type", "status", "completed_on", "exp_start_date", "exp_end_date", "fk_job_card", "modified_by"])
	by_type = {t.type: t for t in tasks}
	wo = frappe.db.get_value("Work Order", {"project": project, "docstatus": 1},
	                         ["name", "project", "status", "bom_no", "qty", "produced_qty", "production_item"], as_dict=True)

	# who worked on each task, and how long (submitted and draft timesheets)
	who, hours = {}, {}
	for l in frappe.db.sql("""select td.task, td.hours, ts.employee_name from `tabTimesheet Detail` td
		join `tabTimesheet` ts on ts.name = td.parent where ts.docstatus < 2 and td.project = %s""", project, as_dict=True):
		who.setdefault(l.task, set()).add(l.employee_name)
		hours[l.task] = hours.get(l.task, 0) + (l.hours or 0)

	# stock moved for each stage (Material Transfer onto the factory floor, linked to its task)
	moved = {}
	for se in frappe.get_all("Stock Entry", filters={"project": project, "docstatus": 1, "purpose": "Material Transfer"},
	                         fields=["name", "fk_task", "total_outgoing_value", "posting_date"], order_by="posting_date, creation"):
		stage = next((t.type for t in tasks if t.name == se.fk_task), None) or "Other"
		m = moved.setdefault(stage, {"value": 0.0, "entries": [], "date": se.posting_date})
		m["value"] += se.total_outgoing_value or 0
		m["entries"].append(se.name)

	stages = []
	for stage in PRODUCTION_STAGES:
		t = by_type.get(stage)
		if not t:
			continue
		jc = frappe.db.get_value("Job Card", t.fk_job_card, ["name", "workstation", "status", "total_time_in_mins"], as_dict=True) if t.fk_job_card else None
		stages.append({
			"stage": stage, "task": t.name, "status": t.status, "completed_on": t.completed_on,
			"who": ", ".join(sorted(who.get(t.name, []))), "hours": round(hours.get(t.name, 0), 2),
			"machine": jc.workstation if jc else None, "job_card": jc.name if jc else None, "job_card_status": jc.status if jc else None,
			"material": round(moved.get(stage, {}).get("value", 0), 2), "entries": moved.get(stage, {}).get("entries", []),
		})

	usage = _usage(project, wo, tasks) if wo else []
	piece_times = _piece_times(project, by_type.get("Assembly"))
	cost, made = None, None
	if wo:
		made = _made_on([wo.name]).get(wo.name)
		cost = _row(wo, p, frappe._dict(), "Made" if wo.status == "Completed" else "In Production", made)
		cost = {k: cost[k] for k in ("budget", "actual", "variance", "variance_pct", "material", "labour_hours", "labour_cost", "machine_cost")}

	pieces = []
	for stage in SCAN_STAGES:
		t = by_type.get(stage)
		if t:
			s = get_task_label_scan_state(t.name)
			pieces.append({"stage": stage, "task": t.name, "scanned": s.get("scanned", 0), "total": s.get("total_labels", 0)})
	in_stock = frappe.db.sql("""select sle.warehouse, sum(sle.actual_qty) qty from `tabStock Ledger Entry` sle
		join `tabItem` i on i.name = sle.item_code where sle.project = %s and sle.is_cancelled = 0 and i.item_group = 'Cabinet Part'
		group by sle.warehouse having sum(sle.actual_qty) > 0""", project, as_dict=True)

	return {
		"project": project, "label": label, "status": _where(by_type, wo, made),
		"pending_final": final_manifest_pending(project),
		"work_order": wo.name if wo else None, "work_order_status": wo.status if wo else None, "made_on": made,
		"stages": stages, "cost": cost, "pieces": pieces, "usage": usage, "piece_times": piece_times,
		"in_stock": [{"warehouse": r.warehouse, "qty": r.qty} for r in in_stock],
	}


def _where(by_type: dict, wo, made) -> str:
	"""Where the fitted unit is, in words."""
	for stage in ("Sign-off", "Fitting", "Delivery", "Despatch"):
		t = by_type.get(stage)
		if t and t.status == "Completed":
			return _("Signed off") if stage == "Sign-off" else _("{0} done").format(_(stage))
	if made:
		return _("Made, ready for despatch")
	if wo:
		current = next((s for s in PRODUCTION_STAGES if by_type.get(s) and by_type[s].status != "Completed"), None)
		return _("In production: {0}").format(_(current)) if current else _("In production")
	for stage in ("Programming", "Drawing", "Survey"):
		t = by_type.get(stage)
		if t and t.status == "Completed":
			return _("{0} done").format(_(stage))
	return _("Not started")


def _usage(project: str, wo, tasks) -> list[dict]:
	"""Planned vs used, per stage and item: the Work Order's lines (what its BOM puts on each operation) against
	what was reported and moved onto the floor for that stage, with the difference in qty and value (at the rate
	it moved at, else the item's valuation rate). Items used but not planned show with 0 planned."""
	stage_of = {t.name: t.type for t in tasks}
	planned = {}
	for r in frappe.get_all("Work Order Item", filters={"parent": wo.name, "parenttype": "Work Order"},
	                        fields=["item_code", "item_name", "operation", "required_qty", "stock_uom", "rate"]):
		k = (r.operation or "", r.item_code)
		row = planned.setdefault(k, {"stage": r.operation or "", "item_code": r.item_code, "item_name": r.item_name, "uom": r.stock_uom,
		                             "planned": 0.0, "used": 0.0, "used_value": 0.0, "rate": r.rate or 0})
		row["planned"] += r.required_qty or 0
	for d in frappe.db.sql("""select se.fk_task, sed.item_code, sed.item_name, sed.stock_uom, sed.transfer_qty, sed.amount
		from `tabStock Entry Detail` sed join `tabStock Entry` se on se.name = sed.parent
		where se.project = %s and se.docstatus = 1 and se.purpose = 'Material Transfer'""", project, as_dict=True):
		stage = stage_of.get(d.fk_task) or ""
		k = (stage, d.item_code)
		row = planned.setdefault(k, {"stage": stage, "item_code": d.item_code, "item_name": d.item_name, "uom": d.stock_uom,
		                             "planned": 0.0, "used": 0.0, "used_value": 0.0, "rate": 0})
		row["used"] += d.transfer_qty or 0
		row["used_value"] += d.amount or 0
	order = {s: i for i, s in enumerate(PRODUCTION_STAGES)}
	out = []
	for row in planned.values():
		rate = row["used_value"] / row["used"] if row["used"] else (row["rate"] or frappe.db.get_value("Item", row["item_code"], "valuation_rate") or 0)
		diff = row["used"] - row["planned"]
		out.append({**row, "difference": round(diff, 3), "difference_value": round(diff * rate, 2),
		            "pct": round(diff / row["planned"] * 100, 1) if row["planned"] else None})
	return sorted(out, key=lambda r: (order.get(r["stage"], 99), r["item_code"]))


def _piece_times(project: str, assembly) -> list[dict]:
	"""Each piece's Assembly time, from its scan (time since the maker's previous scan, while the timer ran)."""
	if not assembly:
		return []
	from fitzgerald_kitchens.setup.project_qr_labels import expand_manifest_item_instances

	category = {r["item_instance_code"]: r.get("category") for r in expand_manifest_item_instances(project)}
	names = {}
	out = []
	for l in frappe.get_all("Task Label Scan Log", filters={"task": assembly.name, "status": "Scanned"},
	                        fields=["item_instance_code", "item_name", "scanned_by", "scan_datetime", "piece_minutes"], order_by="scan_datetime"):
		if l.scanned_by not in names:
			names[l.scanned_by] = frappe.db.get_value("User", l.scanned_by, "full_name") or l.scanned_by
		out.append({"code": l.item_instance_code, "name": l.item_name, "cabinet": category.get(l.item_instance_code) == "Cabinet",
		            "minutes": l.piece_minutes or 0, "who": names[l.scanned_by], "at": l.scan_datetime})
	return out
