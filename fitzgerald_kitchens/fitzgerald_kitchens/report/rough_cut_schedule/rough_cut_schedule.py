# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Rough Cut Schedule: when each unit (a house / apartment) is ordered for, made and on site, week by week,
across the chosen Pre Production Plans. A unit's job starts on its Delivery Date (it goes on site), or,
until the job is scheduled, its planned one from the plan's rough-cut schedule (ticked Planned); the rest
is worked back from it, as the Material Order Plan does:

- made from: Delivery Date - the manufacturing days;
- materials in by: when its first material is needed (manufactured items: the manufacturing days before
  delivery; bought-in items: the bought-in days before);
- order by: the latest date its materials can be ordered and still arrive: each material's need date - its
  Lead Time in Days, the earliest of them (stock isn't counted here: the Material Order Plan does that).

Units are worked on in any order, so the schedule is per unit; it can be grouped by block, unit type or plan.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, nowdate

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.rough_cut import planned_delivery_dates
from fitzgerald_kitchens.fitzgerald_kitchens.report.material_order_plan.material_order_plan import (
	PLACEHOLDER_GROUP,
	_item_details,
	_plans,
	get_demand,
)

GROUPS = {"Unit": None, "Block": "block", "Unit Type": "unit_type_name", "Plan": "pre_production_plan"}
OVERDUE, ORDER_NOW, ORDER_SOON, LATER, NO_DATE, ON_SITE = "Overdue", "Order Now", "Order Soon", "Later", "No Date", "On Site"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	as_on = getdate(filters.get("as_on") or nowdate())
	units = _schedule(filters, as_on)
	weeks = _weeks(filters, as_on)
	group = filters.get("group_by") or "Unit"
	rows = _unit_rows(units, weeks) if group == "Unit" else _group_rows(units, weeks, GROUPS[group])
	return _columns(group, weeks), rows, None, None, _summary(units)


def _schedule(filters, as_on) -> list[dict]:
	"""The chosen plans' units, each with its dates."""
	plans = _plans(filters)
	unit_filters = {"pre_production_plan": ["in", plans or [""]]}
	if filters.get("unit_type"):
		unit_filters["unit_type"] = filters.unit_type
	if filters.get("unit_status"):
		unit_filters["status"] = filters.unit_status
	units = frappe.get_all("Unit", filters=unit_filters,
	                       fields=["name", "number", "unit_type", "block", "floor", "pre_production_plan", "delivery_date", "status"],
	                       order_by="pre_production_plan, sort_order")
	type_names = dict(frappe.get_all("Unit Type", filters={"name": ["in", list({u.unit_type for u in units}) or [""]]},
	                                 fields=["name", "unit_type_name"], as_list=True))
	manufacturing_days = cint(filters.get("manufacturing_days") if filters.get("manufacturing_days") is not None else 14)

	# each unit's materials: when the first is needed, and the latest it can be ordered
	demand = get_demand(frappe._dict({**filters, "pre_production_plan": plans}))
	items = _item_details({d["item_code"] for d in demand})
	needs: dict[tuple, dict] = defaultdict(lambda: {"need": None, "order_by": None})
	for d in demand:
		plan, number = d["unit"].split(":")[:2]
		item = items.get(d["item_code"])
		if not (item and d["need_date"]):
			continue
		n = needs[(plan, number.upper())]
		n["need"] = min(filter(None, [n["need"], d["need_date"]]))
		if item.is_stock_item and item.item_group != PLACEHOLDER_GROUP:
			order_by = add_days(d["need_date"], -cint(item.lead_time_days))
			n["order_by"] = min(filter(None, [n["order_by"], order_by]))

	window = add_days(as_on, 7 * cint(filters.get("window_weeks") or 4))
	planned = planned_delivery_dates(plans)
	out = []
	for u in units:
		if filters.get("block") and (u.block or "") != filters.block:
			continue
		# its own Delivery Date once the job is scheduled, else its planned one from the plan's rough-cut schedule
		delivery = getdate(u.delivery_date) if u.delivery_date else planned.get(u.name)
		n = needs.get((u.pre_production_plan, (u.number or "").upper()), {})
		order_by = getdate(n["order_by"]) if n.get("order_by") else None
		if not delivery:
			status = NO_DATE
		elif delivery < as_on or u.status in ("In Production", "Delivered"):
			status = ON_SITE if delivery < as_on else u.status
		elif order_by and order_by < as_on:
			status = OVERDUE
		elif order_by and order_by <= add_days(as_on, 7):
			status = ORDER_NOW
		elif order_by and order_by <= window:
			status = ORDER_SOON
		else:
			status = LATER
		if filters.get("from_date") and delivery and delivery < getdate(filters.from_date):
			continue
		if filters.get("to_date") and delivery and delivery > getdate(filters.to_date):
			continue
		out.append({
			"unit": u.name, "number": u.number, "unit_type_name": type_names.get(u.unit_type, u.unit_type), "block": u.block or "",
			"floor": u.floor or "", "pre_production_plan": u.pre_production_plan, "unit_status": u.status,
			"order_by": order_by, "materials_in": getdate(n["need"]) if n.get("need") else None,
			"make_from": add_days(delivery, -manufacturing_days) if delivery else None, "delivery_date": delivery,
			"planned": 0 if u.delivery_date or not delivery else 1, "status": status,
		})
	order = {OVERDUE: 0, ORDER_NOW: 1, ORDER_SOON: 2, LATER: 3, NO_DATE: 4}
	out.sort(key=lambda u: (order.get(u["status"], 5), u["order_by"] or u["delivery_date"] or getdate("2999-12-31"), u["number"] or ""))
	return out


def _weeks(filters, as_on) -> list:
	"""The timeline's weeks (each its Monday), from the From Week (default: this week)."""
	start = getdate(filters.get("timeline_from") or as_on)
	start = add_days(start, -start.weekday())
	return [add_days(start, 7 * i) for i in range(max(1, min(cint(filters.get("weeks") or 16), 52)))]


def _marks(u, week) -> str:
	"""O: its order-by date is this week; M: it's being made; S: it goes on site."""
	end = add_days(week, 6)
	marks = []
	if u["order_by"] and week <= u["order_by"] <= end:
		marks.append("O")
	if u["make_from"] and u["delivery_date"] and u["make_from"] <= end and u["delivery_date"] > week and not (week <= u["delivery_date"] <= end):
		marks.append("M")
	if u["delivery_date"] and week <= u["delivery_date"] <= end:
		marks.append("S")
	return " ".join(marks)


def _week_key(week) -> str:
	return "w_" + week.strftime("%Y%m%d")


def _unit_rows(units, weeks) -> list[dict]:
	rows = []
	for u in units:
		row = {**u, "units": 1}
		for w in weeks:
			row[_week_key(w)] = _marks(u, w)
		rows.append(row)
	return rows


def _group_rows(units, weeks, key) -> list[dict]:
	groups: dict[str, list] = {}
	for u in units:
		groups.setdefault(u.get(key) or _("(none)"), []).append(u)
	rank = {OVERDUE: 0, ORDER_NOW: 1, ORDER_SOON: 2, LATER: 3, NO_DATE: 4}
	rows = []
	for name, members in groups.items():
		dated = [m for m in members if m["delivery_date"]]
		row = {
			"group": name, "units": len(members),
			"pre_production_plan": ", ".join(sorted({m["pre_production_plan"] for m in members})),
			"status": min((m["status"] for m in members), key=lambda s: rank.get(s, 5)),
			"order_by": min((m["order_by"] for m in members if m["order_by"]), default=None),
			"materials_in": min((m["materials_in"] for m in members if m["materials_in"]), default=None),
			"make_from": min((m["make_from"] for m in members if m["make_from"]), default=None),
			"delivery_date": min((m["delivery_date"] for m in dated), default=None),
			"last_delivery": max((m["delivery_date"] for m in dated), default=None),
		}
		for w in weeks:
			count = defaultdict(int)
			for m in members:
				for mark in _marks(m, w).split():
					count[mark] += 1
			row[_week_key(w)] = " ".join(f"{mark}{count[mark]}" for mark in ("O", "M", "S") if count[mark])
		rows.append(row)
	rows.sort(key=lambda r: (rank.get(r["status"], 5), r["order_by"] or r["delivery_date"] or getdate("2999-12-31")))
	return rows


def _columns(group, weeks) -> list[dict]:
	if group == "Unit":
		cols = [
			{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 105},
			{"fieldname": "unit", "label": _("Apt / House No"), "fieldtype": "Link", "options": "Unit", "width": 110},
			{"fieldname": "unit_type_name", "label": _("Unit Type"), "fieldtype": "Data", "width": 95},
			{"fieldname": "block", "label": _("Block"), "fieldtype": "Data", "width": 70},
			{"fieldname": "floor", "label": _("Level"), "fieldtype": "Data", "width": 70},
		]
	else:
		cols = [
			{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 105},
			{"fieldname": "group", "label": _(group), "fieldtype": "Data", "width": 150},
			{"fieldname": "units", "label": _("Units"), "fieldtype": "Int", "width": 65},
		]
	cols += [
		{"fieldname": "order_by", "label": _("Order By"), "fieldtype": "Date", "width": 100},
		{"fieldname": "materials_in", "label": _("Materials In By"), "fieldtype": "Date", "width": 115},
		{"fieldname": "make_from", "label": _("Make From"), "fieldtype": "Date", "width": 100},
		{"fieldname": "delivery_date", "label": _("On Site") if group == "Unit" else _("First On Site"), "fieldtype": "Date", "width": 100},
	]
	if group == "Unit":
		cols.append({"fieldname": "planned", "label": _("Planned"), "fieldtype": "Check", "width": 75})
	if group != "Unit":
		cols.append({"fieldname": "last_delivery", "label": _("Last On Site"), "fieldtype": "Date", "width": 100})
	cols += [{"fieldname": _week_key(w), "label": w.strftime("%d %b"), "fieldtype": "Data", "width": 62 if group == "Unit" else 90} for w in weeks]
	if group == "Unit":
		cols.append({"fieldname": "pre_production_plan", "label": _("Pre Production Plan"), "fieldtype": "Link", "options": "Pre Production Plan", "width": 140})
	return cols


def _summary(units) -> list[dict]:
	count = defaultdict(int)
	for u in units:
		count[u["status"]] += 1
	colour = {OVERDUE: "Red", ORDER_NOW: "Orange", ORDER_SOON: "Yellow", LATER: "Blue", NO_DATE: "Grey"}
	return [{"value": count[s], "label": _(s), "indicator": colour.get(s, "Green"), "datatype": "Int"}
	        for s in (OVERDUE, ORDER_NOW, ORDER_SOON, LATER, NO_DATE) if count[s]] + [
		{"value": len(units), "label": _("Units"), "datatype": "Int"}]
