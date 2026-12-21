# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Procurement dashboard page, for the purchase manager's morning: what to order now (the Material Order
Plan), requests to action, what's due in this week, what's late, materials that can't be ordered until
they're mapped to an Item, and the procurement KPIs Fitzgerald ranked Important: supplier delivery
performance (on time and in full), supplier quality (rejected at receipt) and procurement cost variance
(paid vs the Standard Buying price); and how each supplier delivers.

Reads go through frappe.get_list (api/common.py), so each user sees only what they may read; the supplier
figures join receipts to their orders, so they need both read. Values are in the company currency."""

import frappe
from frappe.utils import add_days, flt, getdate, today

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
		"otif": suppliers["otif"],
		"quality": suppliers["quality"],
		"variance": _cost_variance(f, day),
		"suppliers": suppliers["rows"],
		"days": SUPPLIER_DAYS,
	}


def _order_now(company_name) -> dict:
	"""The Material Order Plan's rows that need ordering: Overdue and Order Now first, then Order Soon."""
	# the plan reads the Pre Production Plans and their manifests, so it needs both
	if not (frappe.has_permission("Material Request", "read") and frappe.has_permission("Pre Production Plan", "read")):
		return {"count": 0, "soon": 0, "unmapped": 0, "rows": []}
	from fitzgerald_kitchens.fitzgerald_kitchens.report.material_order_plan.material_order_plan import get_plan

	plan = get_plan(frappe._dict({"company": company_name}))
	rows = [r for r in plan if r["status"] in (*ORDER_NOW, "Order Soon") and flt(r["to_order"]) > 0]
	keep = ("item_code", "item_name", "uom", "to_order", "order_by", "status", "lead_time_days")
	return {
		"count": sum(1 for r in rows if r["status"] in ORDER_NOW),
		"soon": sum(1 for r in rows if r["status"] == "Order Soon"),
		# manifest materials with no Item: they can't be ordered until they're mapped
		"unmapped": sum(1 for r in plan if r["status"] == "Unmapped"),
		"rows": [{k: r.get(k) for k in keep} for r in rows[:8]],
	}


def _cost_variance(f, day) -> dict:
	"""Procurement cost variance: what was paid on the last SUPPLIER_DAYS days' purchase orders against the
	Standard Buying price of the same items (per stock unit), weighted by quantity: + is over standard.
	Only lines whose item has a Standard Buying price count."""
	if not frappe.has_permission("Purchase Order", "read"):
		return {"pct": None, "lines": 0}
	since = add_days(day, -SUPPLIER_DAYS)
	orders = [o.name for o in get_list("Purchase Order", filters={**f, "docstatus": 1, "transaction_date": [">=", since]}, fields=["name"])]
	lines = frappe.get_all("Purchase Order Item", filters={"parent": ["in", orders or [""]], "parenttype": "Purchase Order"},
	                       fields=["item_code", "stock_qty", "base_amount"]) if orders else []
	# the Standard Buying price per stock unit (a price can be set per box, roll...: divided by that UOM's factor).
	# The item's first one: with Stock Settings' "auto insert price list rate if missing", a purchase in another
	# UOM adds a Standard Buying price at what was paid, which isn't the standard.
	codes = list({l.item_code for l in lines}) or [""]
	stock_uom = dict(frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", "stock_uom"], as_list=True))
	factors = {(c.parent, c.uom): flt(c.conversion_factor) for c in frappe.get_all(
		"UOM Conversion Detail", filters={"parenttype": "Item", "parent": ["in", codes]}, fields=["parent", "uom", "conversion_factor"])}
	standard = {}
	for price in frappe.get_all("Item Price", filters={"price_list": "Standard Buying", "item_code": ["in", codes]},
	                            fields=["item_code", "price_list_rate", "uom"], order_by="creation asc"):
		factor = 1 if not price.uom or price.uom == stock_uom.get(price.item_code) else factors.get((price.item_code, price.uom))
		if factor and price.item_code not in standard:
			standard[price.item_code] = flt(price.price_list_rate) / factor
	paid = expected = 0.0
	counted = 0
	for l in lines:
		if flt(standard.get(l.item_code)) and flt(l.stock_qty):
			paid += flt(l.base_amount)
			expected += flt(standard[l.item_code]) * flt(l.stock_qty)
			counted += 1
	return {"pct": round(100 * (paid - expected) / expected, 1) if expected else None, "lines": counted,
	        "paid": round(paid, 2), "expected": round(expected, 2)}


def _supplier_performance(f, day, late_open) -> dict:
	"""Each supplier over the last SUPPLIER_DAYS days of receipts. An order counts once it's fully received:
	on time when its last receipt came by its required date, delivered late otherwise, and in full when
	nothing on it was rejected at receipt (on time and in full together: the OTIF KPI). Orders still
	outstanding past their date are counted apart (late now), and the share of what arrived that was
	rejected at receipt is shown too (overall: the supplier quality KPI)."""
	if not (frappe.has_permission("Purchase Receipt", "read") and frappe.has_permission("Purchase Order", "read")):
		return {"otif": None, "quality": None, "rows": []}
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
	rejected_on = {}
	for l in lines:
		o = orders.get(l.purchase_order)
		if not o:
			continue
		when = getdate(receipts[l.parent])
		last_receipt[o.name] = max(last_receipt.get(o.name, when), when)
		s = supplier(o.supplier, o.supplier_name)
		s["received"] += flt(l.received_qty)
		s["rejected"] += flt(l.rejected_qty)
		rejected_on[o.name] = rejected_on.get(o.name, 0) + flt(l.rejected_qty)
	otif = 0
	for po, when in last_receipt.items():
		o = orders[po]
		if flt(o.per_received) < 100 or not o.schedule_date:
			continue  # still coming in: judged once it's all here
		s = supplier(o.supplier, o.supplier_name)
		s["received_orders"].add(po)
		if when <= getdate(o.schedule_date):
			s["on_time"] += 1
			if not rejected_on.get(po):
				otif += 1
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
	received, rejected = sum(s["received"] for s in by.values()), sum(s["rejected"] for s in by.values())
	return {
		"otif": {"pct": round(100 * otif / total) if total else None, "orders": total, "otif": otif},
		"quality": {"pct": round(100 * rejected / received, 1) if received else None, "received": received, "rejected": rejected},
		"rows": rows[:8],
	}
