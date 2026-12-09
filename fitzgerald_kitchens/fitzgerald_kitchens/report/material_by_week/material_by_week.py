# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Material by Week: how much of each material the chosen plans' units need, week by week, and the stock
left after each week (stock + open orders and requests - what's needed so far). It's the Material Order
Plan spread over time: the same demand (each unit's manifests, needed the manufacturing / bought-in days
before its Delivery Date), the same supply, and its status, Runs Out On and Order By."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from fitzgerald_kitchens.fitzgerald_kitchens.report.material_order_plan.material_order_plan import (
	STATUS_ORDER,
	get_demand,
	get_plan,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	as_on = getdate(filters.get("as_on") or nowdate())
	start = add_days(as_on, -as_on.weekday())
	weeks = [add_days(start, 7 * i) for i in range(max(1, min(cint(filters.get("weeks") or 12), 52)))]
	end = add_days(weeks[-1], 6)
	balance_view = (filters.get("show") or "Needed") == "Balance"

	plan_rows = {r["item_code"]: r for r in get_plan(filters)}
	needs: dict[str, dict] = defaultdict(lambda: defaultdict(float))
	for d in get_demand(filters):
		date = getdate(d["need_date"]) if d["need_date"] else None
		if not date:
			bucket = "undated"
		elif date < start:
			bucket = "before"
		elif date > end:
			bucket = "later"
		else:
			bucket = _week_key(add_days(date, -date.weekday()))
		needs[d["item_code"]][bucket] += flt(d["qty"])

	rows = []
	for item_code, buckets in needs.items():
		p = plan_rows.get(item_code)
		if not p:
			continue
		if filters.get("item_group") and p["item_group"] != filters.item_group:
			continue
		if filters.get("status"):
			statuses = filters.status if isinstance(filters.status, list) else frappe.parse_json(filters.status) if str(filters.status).startswith("[") else [filters.status]
			if statuses and p["status"] not in statuses:
				continue
		incoming = flt(p["on_order"]) + flt(p["requested"])
		row = {k: p[k] for k in ("status", "item_code", "item_name", "item_group", "uom", "available", "lead_time_days", "runs_out_on", "order_by", "to_order")}
		row["incoming"] = incoming
		# what's needed in each column; with Balance, the stock left after it
		left = flt(p["available"]) + incoming
		for key in ["before", *[_week_key(w) for w in weeks], "later"]:
			need = buckets.get(key, 0.0)
			left -= need
			row[key] = left if balance_view else need
		row["total"] = sum(buckets.values())
		rows.append(row)

	rank = {s: i for i, s in enumerate(STATUS_ORDER)}
	rows.sort(key=lambda r: (rank.get(r["status"], 99), r["runs_out_on"] or getdate("2999-12-31"), r["item_code"]))
	return _columns(weeks, balance_view), rows


def _week_key(week) -> str:
	return "w_" + week.strftime("%Y%m%d")


def _columns(weeks, balance_view) -> list[dict]:
	qty = "Float"
	cols = [
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 110},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 170},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 170},
		{"fieldname": "uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 70},
		{"fieldname": "available", "label": _("In Stock"), "fieldtype": qty, "width": 85},
		{"fieldname": "incoming", "label": _("On Order / Requested"), "fieldtype": qty, "width": 105},
		{"fieldname": "lead_time_days", "label": _("Lead Days"), "fieldtype": "Int", "width": 75},
		{"fieldname": "runs_out_on", "label": _("Runs Out On"), "fieldtype": "Date", "width": 105},
		{"fieldname": "order_by", "label": _("Order By"), "fieldtype": "Date", "width": 100},
		{"fieldname": "before", "label": _("Left Now") if balance_view else _("Overdue Need"), "fieldtype": qty, "width": 95},
	]
	cols += [{"fieldname": _week_key(w), "label": w.strftime("%d %b"), "fieldtype": qty, "width": 80} for w in weeks]
	cols += [
		{"fieldname": "later", "label": _("Left After") if balance_view else _("Later"), "fieldtype": qty, "width": 85},
		{"fieldname": "total", "label": _("Total Needed"), "fieldtype": qty, "width": 100},
		{"fieldname": "to_order", "label": _("To Order"), "fieldtype": qty, "width": 90},
		{"fieldname": "item_group", "label": _("Item Group"), "fieldtype": "Link", "options": "Item Group", "width": 120},
	]
	return cols
