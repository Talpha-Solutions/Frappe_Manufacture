# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Pre Production dashboard page, for the people setting plans up: what stops each plan being ready for
production. The pre-production KPIs Fitzgerald ranked Very Important (production readiness of the units
delivering soon, and the pre-production lead time; see api/kpis.py), spec sheets the client hasn't signed
off, house or apartment types without a Cabinet Vision drawing, manifest lines still without an Item (the
yellow lines), units still to get their final drawing (soonest delivery first), and units not yet set up as
projects.

Everything is read through frappe.get_list (api/common.py), so each user sees only what they may read."""

from collections import Counter, defaultdict

import frappe
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.api import kpis
from fitzgerald_kitchens.api.common import get_list
from fitzgerald_kitchens.api.planning_dashboard import TASK_FIELDS

UNIT_STATUSES = ["Planned", "Surveyed", "In Production", "Delivered"]
FINAL_DRAWING_WEEKS = 8  # a unit delivering within this many weeks needs its final drawing now


@frappe.whitelist()
def get() -> dict:
	day = getdate(today())
	soon = add_days(day, 7 * FINAL_DRAWING_WEEKS)

	units = get_list("Unit", fields=["name", "number", "status", "delivery_date", "unit_type", "pre_production_plan"])
	# a plan is active until every one of its units is delivered (a plan with no units yet is being set up)
	delivered = defaultdict(lambda: True)
	for u in units:
		delivered[u.pre_production_plan] &= u.status == "Delivered"
	plans = [p for p in get_list("Pre Production Plan", fields=["name", "tender_name", "party_name", "number_of_units"], order_by="creation desc")
	         if not (p.name in delivered and delivered[p.name])]
	active = {p.name for p in plans}
	units = [u for u in units if u.pre_production_plan in active]

	types = [t for t in get_list("Unit Type", fields=["name", "unit_type_name", "pre_production_plan", "spec_sheet"]) if t.pre_production_plan in active]
	specs = [s for s in get_list("Spec Sheet", fields=["name", "spec_name", "pre_production_plan", "revision", "sign_off_date", "modified"])
	         if s.pre_production_plan in active]
	jobs = [j for j in get_list("Cabinet Vision Job", fields=["name", "job_name", "unit_type", "unit", "pre_production_plan", "import_status"])
	        if j.pre_production_plan in active]
	drawn_types = {j.unit_type for j in jobs if j.unit_type and not j.unit and j.import_status == "Imported"}
	final_units = {j.unit for j in jobs if j.unit and j.import_status == "Imported"}
	with_projects = {p.fk_unit for p in get_list("Project", filters={"fk_unit": ["is", "set"]}, fields=["fk_unit"])}
	lines = _open_lines(active)
	type_names = {t.name: t.unit_type_name for t in types}

	unsigned = [s for s in specs if not s.sign_off_date]
	undrawn = [t for t in types if t.name not in drawn_types]
	awaiting_final = sorted((u for u in units if u.name not in final_units and u.status != "Delivered"),
	                        key=lambda u: getdate(u.delivery_date) if u.delivery_date else getdate("2999-12-31"))
	no_project = [u for u in units if u.name not in with_projects]
	tasks = get_list("Task", filters={"is_template": 0, "project": ["is", "set"], "type": ["in", ["Survey", "Programming"]]}, fields=TASK_FIELDS)

	return {
		"today": day,
		"kpis": {
			"readiness": _production_readiness(units, types, specs, final_units, lines, day, soon),
			"lead_time": kpis.lead_time(tasks, "Survey", "Programming", day),
			"days": kpis.KPI_DAYS,
		},
		"cards": {
			"specs_unsigned": len(unsigned),
			"specs": len(specs),
			"types_undrawn": len(undrawn),
			"types": len(types),
			# a unit's final manifest feeds production, so its open lines block it; a type's are a forecast
			"blocking_lines": sum(m["lines"] for m in lines if m["blocking"]),
			"blocking_manifests": sum(1 for m in lines if m["blocking"]),
			"forecast_lines": sum(m["lines"] for m in lines if not m["blocking"]),
			"awaiting_final": len(awaiting_final),
			"final_due_soon": sum(1 for u in awaiting_final if u.delivery_date and getdate(u.delivery_date) <= soon),
			"no_project": len(no_project),
			"units": len(units),
		},
		"unit_status": [{"status": s, "units": Counter(u.status for u in units).get(s, 0)} for s in UNIT_STATUSES],
		"plans": [_readiness(p, units, types, specs, drawn_types, final_units, with_projects, lines) for p in plans[:10]],
		"specs_to_sign": [{"name": s.name, "spec_name": s.spec_name, "plan": s.pre_production_plan, "revision": s.revision,
		                   "since": s.modified} for s in sorted(unsigned, key=lambda s: s.modified)[:8]],
		"types_to_draw": [{"name": t.name, "type": t.unit_type_name, "plan": t.pre_production_plan, "spec_sheet": t.spec_sheet}
		                  for t in undrawn[:8]],
		"lines": sorted(lines, key=lambda m: (not m["blocking"], -m["lines"]))[:8],
		"final_due": [{"name": u.name, "number": u.number, "type": type_names.get(u.unit_type) or u.unit_type,
		               "plan": u.pre_production_plan, "delivery_date": u.delivery_date,
		               "days": (getdate(u.delivery_date) - day).days if u.delivery_date else None} for u in awaiting_final[:8]],
		"final_weeks": FINAL_DRAWING_WEEKS,
	}


def _production_readiness(units, types, specs, final_units, lines, day, soon) -> dict:
	"""Production readiness: of the units going on site by `soon` (their delivery date, else their rough-cut
	planned one), how many are ready for the factory: their type's spec sheet signed off, their own final
	drawing imported, and no material line on their final manifests still without an Item."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.rough_cut import planned_delivery_dates

	planned = planned_delivery_dates(list({u.pre_production_plan for u in units}))
	signed = {s.name for s in specs if s.sign_off_date}
	type_signed = {t.name for t in types if t.spec_sheet in signed}
	blocked = {m["unit"] for m in lines if m["blocking"]}
	due = [u for u in units if u.status in ("Planned", "Surveyed")
	       and (d := getdate(u.delivery_date) if u.delivery_date else planned.get(u.name)) and day <= d <= getdate(soon)]
	if not due:
		return {"pct": None, "ready": 0, "units": 0, "weeks": FINAL_DRAWING_WEEKS}
	ready = [u for u in due if u.unit_type in type_signed and u.name in final_units and u.name not in blocked]
	return {"pct": round(100 * len(ready) / len(due)), "ready": len(ready), "units": len(due), "weeks": FINAL_DRAWING_WEEKS,
	        "unsigned": sum(1 for u in due if u.unit_type not in type_signed), "no_drawing": sum(1 for u in due if u.name not in final_units),
	        "blocked": sum(1 for u in due if u.name in blocked)}


def _open_lines(active) -> list[dict]:
	"""Each manifest of an active plan with material lines still without an Item."""
	if not frappe.has_permission("Pre Production Manifest", "read"):
		return []
	manifests = {m.name: m for m in get_list("Pre Production Manifest", fields=["name", "pre_production_plan", "unit", "fitted_unit_type",
	                                                                          "cabinet_vision_job", "project_type"])
	             if m.pre_production_plan in active}
	if not manifests:
		return []
	rows = frappe.get_all("Pre Production Manifest Row", filters={"parent": ["in", list(manifests)], "parenttype": "Pre Production Manifest",
	                                                              "tag": "MATERIAL", "item_code": ["is", "not set"]},
	                      fields=["parent", "label"])
	by = defaultdict(list)
	for r in rows:
		by[r.parent].append(r.label)
	out = []
	for name, labels in by.items():
		m = manifests[name]
		out.append({"manifest": name, "plan": m.pre_production_plan, "unit": m.unit, "blocking": bool(m.unit), "job": m.cabinet_vision_job,
		            "project_type": m.project_type, "lines": len(labels), "examples": [l for l in labels if l][:3]})
	return out


def _readiness(plan, units, types, specs, drawn_types, final_units, with_projects, lines) -> dict:
	mine = lambda rows: [r for r in rows if r.pre_production_plan == plan.name]
	u, t, s = mine(units), mine(types), mine(specs)
	return {
		"name": plan.name,
		"title": plan.tender_name or plan.name,
		"party": plan.party_name,
		"units": len(u),
		"specs_signed": sum(1 for x in s if x.sign_off_date),
		"specs": len(s),
		"types_drawn": sum(1 for x in t if x.name in drawn_types),
		"types": len(t),
		"blocking_lines": sum(m["lines"] for m in lines if m["plan"] == plan.name and m["blocking"]),
		"forecast_lines": sum(m["lines"] for m in lines if m["plan"] == plan.name and not m["blocking"]),
		"final_drawings": sum(1 for x in u if x.name in final_units),
		"projects": sum(1 for x in u if x.name in with_projects),
	}
