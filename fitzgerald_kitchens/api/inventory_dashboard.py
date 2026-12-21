# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Inventory dashboard page: what the stock is worth and where (Tinahely, Coolboy, Hacketstown, in transit),
the inventory KPIs Fitzgerald ranked Important (inventory accuracy from stock counts, stock turnover),
finished goods waiting to go out, items below their reorder level, inspections still open, and the
latest stock movements.

Reads go through frappe.get_list (api/common.py), so each user sees only what they may read."""

from collections import defaultdict

import frappe
from frappe.utils import add_days, flt, getdate, today

from fitzgerald_kitchens.api.common import company, get_list, warehouse_roles

MOVEMENT_DAYS = 7
KPI_DAYS = 90  # inventory accuracy and turnover look back this far
# stock moved between the company's own warehouses: not used up, so not turnover
TRANSFERS = ("Material Transfer", "Material Transfer for Manufacture", "Send to Subcontractor")
# stock going out that isn't used: a return to the supplier, a count correction
NOT_USED = ("Purchase Receipt", "Purchase Invoice", "Stock Reconciliation", "Subcontracting Receipt")


@frappe.whitelist()
def get() -> dict:
	name, currency = company()
	warehouses = {w.name: w for w in get_list("Warehouse", filters={"is_group": 0, **({"company": name} if name else {})},
	                                          fields=["name", "warehouse_name", "parent_warehouse", "warehouse_type"])}
	bins = get_list("Bin", filters={"warehouse": ["in", list(warehouses) or [""]]},
	                fields=["item_code", "warehouse", "actual_qty", "projected_qty", "stock_value"])
	items = {i.name: i for i in get_list("Item", filters={"name": ["in", list({b.item_code for b in bins}) or [""]]},
	                                    fields=["name", "item_name", "item_group", "stock_uom"])}

	roles = warehouse_roles(name)
	transit, finished = roles.get("Transit", set()), roles.get("Finished Goods", set())
	value = lambda rows: sum(flt(b.stock_value) for b in rows)

	by_site, by_group = defaultdict(float), defaultdict(float)
	for b in bins:
		w = warehouses.get(b.warehouse)
		by_site[_site(w, transit)] += flt(b.stock_value)
		by_group[(items.get(b.item_code) or {}).get("item_group") or "Not set"] += flt(b.stock_value)
	low = _below_reorder(bins, items)
	day = getdate(today())

	return {
		"currency": currency,
		"cards": {
			"value": value(bins),
			"items_in_stock": len({b.item_code for b in bins if flt(b.actual_qty) > 0}),
			"transit": value(b for b in bins if b.warehouse in transit),
			"finished": value(b for b in bins if b.warehouse in finished),
			"finished_units": sum(flt(b.actual_qty) for b in bins if b.warehouse in finished),
			# None when no item has a reorder level: nothing is being watched, so "0 below" would mislead
			"below_reorder": len(low) if frappe.db.exists("Item Reorder", {"parenttype": "Item", "warehouse_reorder_level": [">", 0]}) else None,
			"inspections_open": len(get_list("Quality Inspection", filters={"docstatus": 0}, fields=["name"])),
			"movements": len(get_list("Stock Entry", filters={"docstatus": 1, "posting_date": [">=", add_days(getdate(today()), -MOVEMENT_DAYS)]},
			                          fields=["name"])),
		},
		"accuracy": _accuracy(name, day, value(bins)),
		"turnover": _turnover(list(warehouses), value(bins), day),
		"kpi_days": KPI_DAYS,
		"by_site": sorted(({"site": k, "value": round(v, 2)} for k, v in by_site.items() if v), key=lambda r: -r["value"]),
		"by_group": _top(by_group, 6),
		"below_reorder": low[:8],
		"movements": _movements(),
		"movement_days": MOVEMENT_DAYS,
	}


def _accuracy(company_name, day, stock_value) -> dict:
	"""Inventory accuracy: physical stock vs system stock, from the stock counts (Stock Reconciliations, not
	opening stock) of the last KPI_DAYS. A count keeps only the lines that differed (ERPNext drops the ones
	that matched), so it's by value: 100% less the value of the differences found, as a share of the stock."""
	counts = [r.name for r in get_list("Stock Reconciliation", filters={"docstatus": 1, "purpose": "Stock Reconciliation",
	                                                                     "posting_date": [">=", add_days(day, -KPI_DAYS)],
	                                                                     **({"company": company_name} if company_name else {})},
	                                   fields=["name"])]
	if not counts or not stock_value:
		return {"pct": None, "counts": len(counts)}
	lines = frappe.get_all("Stock Reconciliation Item", filters={"parent": ["in", counts], "parenttype": "Stock Reconciliation"},
	                       fields=["amount_difference"])
	off = sum(abs(flt(l.amount_difference)) for l in lines)
	return {"pct": round(max(0, 100 - 100 * off / stock_value), 1), "counts": len(counts), "differences": len(lines), "value_off": round(off, 2)}


def _turnover(warehouses, stock_value, day) -> dict:
	"""Inventory turnover: how many times a year the stock is used, from the value that went out of stock in the
	last KPI_DAYS (issued, used in manufacture and repack, delivered; not moved between the company's
	warehouses, returned to a supplier or corrected by a count), a year's worth of it against today's value."""
	if not (warehouses and stock_value and frappe.has_permission("Stock Ledger Entry", "read")):
		return {"times": None}
	out = frappe.get_all("Stock Ledger Entry", filters={"is_cancelled": 0, "actual_qty": ["<", 0], "warehouse": ["in", warehouses],
	                                                    "posting_date": [">=", add_days(day, -KPI_DAYS)]},
	                     fields=["voucher_type", "voucher_no", "stock_value_difference"])
	entries = list({e.voucher_no for e in out if e.voucher_type == "Stock Entry"})
	moved = set(frappe.get_all("Stock Entry", filters={"name": ["in", entries or [""]], "purpose": ["in", list(TRANSFERS)]}, pluck="name"))
	used = sum(-flt(e.stock_value_difference) for e in out
	           if e.voucher_type not in NOT_USED and not (e.voucher_type == "Stock Entry" and e.voucher_no in moved))
	if used <= 0:
		return {"times": None, "used": 0}
	return {"times": round(used * 365 / KPI_DAYS / stock_value, 1), "used": round(used, 2)}


def _site(warehouse, transit) -> str:
	"""A warehouse's site: its parent group (Tinahely - FK -> Tinahely), or In transit."""
	if not warehouse:
		return "Other"
	if warehouse.name in transit:
		return "In transit"
	parent = (warehouse.parent_warehouse or "").rsplit(" - ", 1)[0]
	return parent if parent and not parent.startswith("All Warehouses") else warehouse.warehouse_name


def _top(totals, n) -> list[dict]:
	rows = sorted(((k, v) for k, v in totals.items() if v), key=lambda r: -r[1])
	top = [{"group": k, "value": round(v, 2)} for k, v in rows[:n]]
	rest = sum(v for _, v in rows[n:])
	return top + ([{"group": "Other", "value": round(rest, 2)}] if rest else [])


def _below_reorder(bins, items) -> list[dict]:
	"""Items whose projected stock in a warehouse is at or under that warehouse's reorder level."""
	if not frappe.has_permission("Item", "read"):
		return []
	levels = frappe.get_all("Item Reorder", filters={"parenttype": "Item", "warehouse_reorder_level": [">", 0]},
	                        fields=["parent", "warehouse", "warehouse_reorder_level", "warehouse_reorder_qty"])
	projected = {(b.item_code, b.warehouse): flt(b.projected_qty) for b in bins}
	out = []
	for l in levels:
		qty = projected.get((l.parent, l.warehouse), 0)
		if qty <= flt(l.warehouse_reorder_level):
			item = items.get(l.parent) or frappe.get_cached_value("Item", l.parent, ["item_name", "stock_uom"], as_dict=True) or {}
			out.append({"item_code": l.parent, "item_name": item.get("item_name"), "uom": item.get("stock_uom"), "warehouse": l.warehouse,
			            "projected": qty, "level": flt(l.warehouse_reorder_level), "reorder_qty": flt(l.warehouse_reorder_qty)})
	return sorted(out, key=lambda r: r["projected"] - r["level"])


def _movements() -> list[dict]:
	"""The latest submitted stock entries and purchase receipts."""
	rows = [{"doctype": "Stock Entry", "name": e.name, "type": e.stock_entry_type, "date": e.posting_date, "value": flt(e.total_outgoing_value or e.total_incoming_value),
	         "from": e.from_warehouse, "to": e.to_warehouse}
	        for e in get_list("Stock Entry", filters={"docstatus": 1}, order_by="posting_date desc, creation desc", limit_page_length=8,
	                          fields=["name", "stock_entry_type", "posting_date", "total_outgoing_value", "total_incoming_value", "from_warehouse", "to_warehouse"])]
	rows += [{"doctype": "Purchase Receipt", "name": r.name, "type": "Purchase Receipt", "date": r.posting_date, "value": flt(r.base_grand_total),
	          "from": r.supplier_name, "to": r.set_warehouse}
	         for r in get_list("Purchase Receipt", filters={"docstatus": 1}, order_by="posting_date desc, creation desc", limit_page_length=8,
	                           fields=["name", "posting_date", "base_grand_total", "supplier_name", "set_warehouse"])]
	return sorted(rows, key=lambda r: str(r["date"]), reverse=True)[:8]
