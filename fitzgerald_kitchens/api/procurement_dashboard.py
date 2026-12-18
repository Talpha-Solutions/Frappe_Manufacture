# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Procurement dashboard page, for the purchase manager's morning: what to order now (the Material Order
Plan), requests to action, what's due in this week, what's late, and how each supplier delivers (on time,
and how much is rejected at receipt).

Reads go through frappe.get_list (api/common.py), so each user sees only what they may read; the supplier
figures join receipts to their orders, so they need both read. Values are in the company currency."""

import frappe
from frappe.utils import add_days, flt, get_first_day, getdate, today

from fitzgerald_kitchens.api.common import company, get_list

OPEN_PO = ["To Receive and Bill", "To Receive"]
PENDING_MR = ["Pending", "Partially Ordered"]
ORDER_NOW = ("Overdue", "Order Now")
SUPPLIER_DAYS = 90  # the supplier figures look back this far


@frappe.whitelist()
def get() -> dict:
	name, currency = company()
	f = {"company": name} if name else {}
	day = getdate(today())
	week_end = add_days(day, 6 - day.weekday())

	open_orders = get_list("Purchase Order", filters={**f, "docstatus": 1, "status": ["in", OPEN_PO]},
	                       fields=["name", "supplier", "supplier_name", "schedule_date", "per_received", "base_grand_total"],
	                       order_by="schedule_date asc")
	for o in open_orders:
		o.to_receive = flt(o.base_grand_total) * (1 - flt(o.per_received) / 100)
		o.days_late = (day - getdate(o.schedule_date)).days if o.schedule_date else 0
	late = [o for o in open_orders if o.days_late > 0]
	arriving = [o for o in open_orders if o.schedule_date and day <= getdate(o.schedule_date) <= week_end]

	requests = get_list("Material Request", filters={**f, "docstatus": ["<", 2], "material_request_type": "Purchase",
	                                                  "status": ["in", ["Draft", *PENDING_MR]]},
	                    fields=["name", "docstatus"])
	suppliers = _supplier_performance(f, day, late)

	return {
		"currency": currency,
		"today": day,
		"order_now": _order_now(name),
		"requests": {
			"to_approve": sum(1 for r in requests if r.docstatus == 0),
			"to_order": sum(1 for r in requests if r.docstatus == 1),
		},
		"arriving": arriving[:8],
		"arriving_count": len(arriving),
		"late_orders": late[:8],
		"late_count": len(late),
		"late_value": sum(o.to_receive for o in late),
		"on_time": suppliers["on_time"],
		"suppliers": suppliers["rows"],
		"ordered": _ordered_this_month(f, day),
	}


def _order_now(company_name) -> dict:
	"""The Material Order Plan's rows that need ordering: Overdue and Order Now first, then Order Soon."""
	# the plan reads the Pre Production Plans and their manifests, so it needs both
	if not (frappe.has_permission("Material Request", "read") and frappe.has_permission("Pre Production Plan", "read")):
		return {"count": 0, "soon": 0, "rows": []}
	from fitzgerald_kitchens.fitzgerald_kitchens.report.material_order_plan.material_order_plan import get_plan

	rows = [r for r in get_plan(frappe._dict({"company": company_name}))
	        if r["status"] in (*ORDER_NOW, "Order Soon") and flt(r["to_order"]) > 0]
	keep = ("item_code", "item_name", "uom", "to_order", "order_by", "status", "lead_time_days")
	return {
		"count": sum(1 for r in rows if r["status"] in ORDER_NOW),
		"soon": sum(1 for r in rows if r["status"] == "Order Soon"),
		"rows": [{k: r.get(k) for k in keep} for r in rows[:8]],
	}


def _ordered_this_month(f, day) -> dict:
	"""Ordered so far this month, and over the same days of last month."""
	start = get_first_day(day)
	prev_start = get_first_day(add_days(start, -1))
	prev_end = min(add_days(prev_start, (day - start).days), add_days(start, -1))

	def total(a, b):
		return sum(flt(o.base_grand_total) for o in get_list(
			"Purchase Order", filters={**f, "docstatus": 1, "transaction_date": ["between", [a, b]]}, fields=["base_grand_total"]))

	return {"current": total(start, day), "previous": total(prev_start, prev_end)}


def _supplier_performance(f, day, late_open) -> dict:
	"""Each supplier over the last SUPPLIER_DAYS days of receipts. An order counts once it's fully received:
	on time when its last receipt came by its required date, delivered late otherwise. Orders still
	outstanding past their date are counted apart (late now), and the share of what arrived that was
	rejected at receipt is shown too."""
	if not (frappe.has_permission("Purchase Receipt", "read") and frappe.has_permission("Purchase Order", "read")):
		return {"on_time": None, "rows": []}
	since = add_days(day, -SUPPLIER_DAYS)
	receipts = {r.name: r.posting_date for r in get_list("Purchase Receipt", filters={**f, "docstatus": 1, "is_return": 0,
	                                                                                   "posting_date": [">=", since]},
	                                                     fields=["name", "posting_date"])}
	lines = frappe.get_all("Purchase Receipt Item", filters={"parent": ["in", list(receipts)], "purchase_order": ["is", "set"]},
	                       fields=["parent", "purchase_order", "received_qty", "rejected_qty"]) if receipts else []
	orders = {o.name: o for o in get_list("Purchase Order", filters={"name": ["in", list({l.purchase_order for l in lines}) or [""]]},
	                                      fields=["name", "supplier", "supplier_name", "schedule_date", "per_received"])}

	by = {}
	def supplier(code, name):
		return by.setdefault(code, {"supplier": code, "supplier_name": name or code, "received_orders": set(), "on_time": 0,
		                            "delivered_late": 0, "late_now": 0, "received": 0.0, "rejected": 0.0})
	last_receipt = {}
	for l in lines:
		o = orders.get(l.purchase_order)
		if not o:
			continue
		when = getdate(receipts[l.parent])
		last_receipt[o.name] = max(last_receipt.get(o.name, when), when)
		s = supplier(o.supplier, o.supplier_name)
		s["received"] += flt(l.received_qty)
		s["rejected"] += flt(l.rejected_qty)
	for po, when in last_receipt.items():
		o = orders[po]
		if flt(o.per_received) < 100 or not o.schedule_date:
			continue  # still coming in: judged once it's all here
		s = supplier(o.supplier, o.supplier_name)
		s["received_orders"].add(po)
		if when <= getdate(o.schedule_date):
			s["on_time"] += 1
		else:
			s["delivered_late"] += 1
	for o in late_open:
		supplier(o.supplier, o.supplier_name)["late_now"] += 1

	rows = []
	for s in by.values():
		n = len(s["received_orders"])
		rows.append({"supplier": s["supplier"], "supplier_name": s["supplier_name"], "orders": n,
		             "on_time": round(100 * s["on_time"] / n) if n else None, "delivered_late": s["delivered_late"],
		             "late_now": s["late_now"], "rejected": round(100 * s["rejected"] / s["received"], 1) if s["received"] else 0})
	# the ones to talk to first: late now, then the worst on-time record
	rows.sort(key=lambda r: (-r["late_now"], r["on_time"] if r["on_time"] is not None else 101, -r["rejected"]))
	total = sum(len(s["received_orders"]) for s in by.values())
	return {"on_time": round(100 * sum(s["on_time"] for s in by.values()) / total) if total else None, "rows": rows[:8]}
