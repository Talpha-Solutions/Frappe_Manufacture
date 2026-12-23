# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""A plan's rough-cut schedule: when each of its units is assumed to go on site, for planning stock, in the
way ERPNext's Maintenance Schedule spreads each item's visits between its start and end dates.

Each unit type has its own row (Units per Week): its first delivery (the plan's First Delivery Date unless
it has its own) and its rate per week, and every type must finish by the plan's Development End Date. Two of
those give the third: a rate gives the type's last delivery; no rate is worked out so the type finishes by
the end date; a rate and the end date with no start give the start. A type's units are spread evenly over
its weeks, in the plan's order, each on its week's weekday (the working day before, if it isn't one, or
after, if that's before the type's first delivery). A unit's own Delivery Date, once the job is scheduled,
takes over from its planned one (see `planned_delivery_dates`).
"""

import math

import frappe
from frappe import _
from frappe.utils import add_days, cint, formatdate, getdate

START, END = "first_delivery_date", "development_end_date"
# a row's worked-out fields, and the flag that says so (so it's worked out again on the next save)
WORKED_OUT = (("units_per_week", "rate_worked_out"), ("first_delivery_date", "start_worked_out"))


def update_rough_cut(doc, regenerate: bool = False):
	"""On save: a rate row per unit type, each type's dates and rate worked out, then the schedule generated
	again when any of that or the plan's units changed (or `regenerate`); otherwise rows changed by hand
	are kept."""
	if doc.is_new():
		return
	units = frappe.get_all("Unit", filters={"pre_production_plan": doc.name}, fields=["name", "unit_type", "delivery_date"],
	                       order_by="sort_order asc, creation asc")
	before = doc.get_doc_before_save()
	_sync_rates(doc, units)
	spans = _work_out(doc, before)
	if regenerate or not before or _inputs(doc) != _inputs(before) or \
			sorted(r.unit for r in doc.rough_cut_schedule) != sorted(u.name for u in units):
		old_dates = {r.unit: str(r.scheduled_date or "") for r in doc.rough_cut_schedule}
		_generate(doc, units, spans)
		_reschedule_planned_units(doc, units, old_dates)


def _sync_rates(doc, units):
	"""One row per unit type with units, in the plan's order, keeping each type's own dates and rate."""
	counts: dict[str, int] = {}
	for u in units:
		counts[u.unit_type] = counts.get(u.unit_type, 0) + 1
	kept = {r.unit_type: r for r in doc.get("rough_cut_rates")}
	rows = []
	for unit_type, count in counts.items():
		row = kept.get(unit_type) or frappe._dict(unit_type=unit_type)
		row.units = count
		rows.append(row)
	doc.set("rough_cut_rates", rows)


def _work_out(doc, before) -> dict:
	"""Each type's rate, first delivery, weeks and last delivery; returns {unit type: (first day, weeks)}."""
	before_rows = {r.unit_type: r for r in before.get("rough_cut_rates")} if before else {}
	plan_start = getdate(doc.get(START)) if doc.get(START) else None
	end = getdate(doc.get(END)) if doc.get(END) else None
	if plan_start and end and end < plan_start:
		frappe.throw(_("The Development End Date can't be before the First Delivery Date."))

	spans = {}
	for row in doc.rough_cut_rates:
		old = before_rows.get(row.unit_type)
		for field, flag in WORKED_OUT:
			if row.get(flag):
				# worked out last time: again now, unless it's just been typed over (then it's one of the inputs)
				if old and str(row.get(field) or "") != str(old.get(field) or ""):
					row.set(flag, 0)
				else:
					row.set(field, None)
					row.set(flag, 0)
		row.weeks, row.last_delivery_date = 0, None
		count, rate = cint(row.units), cint(row.units_per_week)
		start = getdate(row.get(START)) if row.get(START) else plan_start
		label = frappe.get_cached_value("Unit Type", row.unit_type, "unit_type_name") or row.unit_type
		if start and end and end < start:
			frappe.throw(_("{0}: its First Delivery is after the Development End Date.").format(frappe.bold(label)))

		if rate and start:
			weeks = math.ceil(count / rate)
			last = add_days(start, 7 * (weeks - 1))
			if end and getdate(last) > end:
				frappe.throw(_("{0}: at {1} a week, its {2} units take {3} weeks, so the last goes on site on {4}, after the "
				               "Development End Date. Raise its Per Week, start it earlier, move the Development End Date, "
				               "or clear its Per Week to have it worked out.").format(
					frappe.bold(label), rate, count, weeks, formatdate(last)))
		elif rate and end:
			weeks = math.ceil(count / rate)
			start = getdate(add_days(end, -7 * (weeks - 1)))
			row.set(START, start)
			row.start_worked_out = 1
		elif start and end:
			weeks = (end - start).days // 7 + 1
			row.units_per_week = math.ceil(count / weeks)
			row.rate_worked_out = 1
		else:
			continue
		row.weeks = weeks
		row.last_delivery_date = add_days(start, 7 * ((count - 1) * weeks // count))
		spans[row.unit_type] = (start, weeks)

	if spans:
		first = min(s for s, _w in spans.values())
		last = max(getdate(r.last_delivery_date) for r in doc.rough_cut_rates if r.last_delivery_date)
		doc.schedule_weeks = (last - first).days // 7 + 1
	else:
		doc.schedule_weeks = 0
	return spans


def _inputs(doc) -> tuple:
	"""What the schedule is generated from."""
	return (str(doc.get(START) or ""), str(doc.get(END) or ""),
	        tuple((r.unit_type, cint(r.units), str(r.get(START) or ""), cint(r.units_per_week)) for r in doc.get("rough_cut_rates")))


def _generate(doc, units, spans: dict):
	"""One row per unit: a type's unit i of n in its week floor(i × weeks / n); all types together, by date."""
	doc.set("rough_cut_schedule", [])
	if not spans:
		return
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import (
		_holidays,
		_is_working_day,
	)

	holidays = _holidays(doc.company)
	first = min(s for s, _w in spans.values())
	by_type: dict[str, list] = {}
	for position, u in enumerate(units):
		by_type.setdefault(u.unit_type, []).append((position, u))
	rows = []
	for unit_type, members in by_type.items():
		if unit_type not in spans:
			continue
		start, weeks = spans[unit_type]
		for i, (position, u) in enumerate(members):
			day = getdate(add_days(start, 7 * (i * weeks // len(members))))
			rows.append((day, position, u, _working_day(day, getdate(start), holidays, _is_working_day)))
	rows.sort(key=lambda r: (r[0], r[1]))
	for day, _position, u, scheduled in rows:
		doc.append("rough_cut_schedule", {
			"week": (day - first).days // 7 + 1, "scheduled_date": scheduled, "unit": u.name,
			"unit_type": u.unit_type, "delivery_date": u.delivery_date,
		})


def _reschedule_planned_units(doc, units, old_dates: dict):
	"""A unit still on its planned date (no Delivery Date of its own) whose planned date moved: its projects'
	open tasks move to the new date, as a new Delivery Date moves them."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import schedule_unit_tasks

	own_date = {u.name for u in units if u.delivery_date}
	for r in doc.rough_cut_schedule:
		if r.unit in own_date or str(r.scheduled_date or "") == old_dates.get(r.unit, ""):
			continue
		for project in frappe.get_all("Project", filters={"fk_unit": r.unit}, pluck="name"):
			schedule_unit_tasks(project, r.scheduled_date)


def _working_day(day, start, holidays, is_working_day):
	"""`day`, or the working day before it; the working day after, when that would be before `start`."""
	back = day
	while not is_working_day(back, holidays):
		back = add_days(back, -1)
	if back >= start:
		return back
	while not is_working_day(day, holidays):
		day = add_days(day, 1)
	return day


def planned_delivery_dates(plans: list[str] | None = None) -> dict:
	"""{unit: its planned delivery date} from the plans' rough-cut schedules (every plan's, without `plans`)."""
	filters = {"parenttype": "Pre Production Plan", "parentfield": "rough_cut_schedule"}
	if plans is not None:
		filters["parent"] = ["in", list(plans) or [""]]
	return {r.unit: getdate(r.scheduled_date) for r in frappe.get_all(
		"Pre Production Plan Schedule", filters=filters, fields=["unit", "scheduled_date"]) if r.unit and r.scheduled_date}
