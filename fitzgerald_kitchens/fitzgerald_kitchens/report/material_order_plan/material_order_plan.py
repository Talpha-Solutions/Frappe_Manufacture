# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""What to order now so it arrives in time, across every Pre Production Plan, or only the plans chosen
in the filter.

Demand is each plan's type manifests x its units: each of a plan's Units brings its type's manifests and its
delivery date (else its rough-cut planned one). Planning From "Actual where surveyed", a surveyed unit brings
its own final manifests instead, and Change vs Type shows where that differs; a plan without Units counts each manifest x its Fitted Units for Tender, needed on the
report's fallback delivery date. Manufactured items (Default Material Request Type "Manufacture") are
exploded through their BOM and are needed a few days before delivery (for manufacturing); bought-in
items are needed in the warehouse two weeks before delivery. Each item's need is covered earliest-first by stock, open purchase orders
and open material requests; what isn't covered must be ordered by (date first needed - the Item's Lead
Time in Days). Placeholder components (item group "Placeholders", e.g. "Carcass Board - per finish")
can't be ordered: they show the date the real item has to be chosen by. Manifest material lines not mapped
to an Item (e.g. a Cabinet Vision material with no Item yet) can't be planned at all: they show as Unmapped,
with what's needed, from when, and the manifests to map them on.
"""

import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.rough_cut import planned_delivery_dates

from fitzgerald_kitchens.manufacturing.project_manifest import get_active_bom_no

MANUFACTURE = "Manufacture"
BOUGHT_IN_DAYS = 14
# what a unit's demand comes from: always its type's manifests, or its own final ones once it's been surveyed
TYPE_MANIFESTS, ACTUAL = "Type manifests", "Actual where surveyed"
PLACEHOLDER_GROUP = "Placeholders"

OVERDUE, ORDER_NOW, ORDER_SOON, LATER, COVERED = "Overdue", "Order Now", "Order Soon", "Later", "Covered"
CHOOSE_ITEM, UNMAPPED, NO_BOM, NO_DATE, NOT_STOCKED = "Choose Item", "Unmapped", "No BOM", "No Date", "Not Stocked"
# statuses that need someone to act, most urgent first
STATUS_ORDER = [OVERDUE, ORDER_NOW, CHOOSE_ITEM, UNMAPPED, NO_BOM, NO_DATE, ORDER_SOON, LATER, COVERED, NOT_STOCKED]
TO_ORDER_STATUSES = (OVERDUE, ORDER_NOW, ORDER_SOON)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	rows = get_plan(filters)
	statuses = filters.get("status")
	if isinstance(statuses, str):
		statuses = frappe.parse_json(statuses) if statuses.startswith("[") else [statuses]
	if statuses:
		rows = [r for r in rows if r["status"] in statuses]
	return get_columns(_actual(filters)), rows, None, None, get_summary(rows)


def _actual(filters) -> bool:
	return filters.get("plan_from") == ACTUAL


def get_plan(filters) -> list[dict]:
	as_on = getdate(filters.get("as_on") or nowdate())
	demand = get_demand(frappe._dict({**filters, "with_unmapped": 1}))
	unmapped = [d for d in demand if not d["item_code"]]
	demand = [d for d in demand if d["item_code"]]
	items = _item_details({d["item_code"] for d in demand})
	stock = _stock(set(items), filters.get("warehouse"), filters.get("company"))
	# stock this plan's own released units have reserved (their Work Orders) is theirs: their need is in the
	# demand already, so it isn't taken off what's available as well
	for item_code, qty in _reserved_by_plans(_plans(filters), set(items)).items():
		if item_code in stock:
			stock[item_code]["available"] += qty
	window_end = add_days(as_on, 7 * cint(filters.get("window_weeks") or 4))

	by_item = defaultdict(list)
	for d in demand:
		by_item[d["item_code"]].append(d)

	rows = []
	for item_code, lines in by_item.items():
		item = items.get(item_code)
		if not item:
			continue
		dated = sorted((l for l in lines if l["need_date"]), key=lambda l: l["need_date"])
		needed = sum(l["qty"] for l in lines)
		s = stock.get(item_code, {})
		available = max(flt(s.get("available")), 0)
		# open orders / requests only add supply (stale Bin figures can be negative)
		on_order, requested = max(flt(s.get("ordered")), 0), max(flt(s.get("requested")), 0)
		supply = available + on_order + requested
		lead = cint(item.lead_time_days)  # the Item's Lead Time in Days

		# cover the earliest needs first; the first date that isn't covered drives the order date
		first_short = None
		cover = supply
		for l in dated:
			cover -= l["qty"]
			if cover < -1e-9:
				first_short = l["need_date"]
				break
		undated = sum(l["qty"] for l in lines if not l["need_date"])
		to_order = max(needed - supply, 0)
		if to_order and item.must_be_whole_number:
			to_order = math.ceil(to_order - 1e-9)
		first_need = dated[0]["need_date"] if dated else None
		order_by = add_days(first_short, -lead) if first_short else None

		placeholder = item.item_group == PLACEHOLDER_GROUP
		if any(l.get("no_bom") for l in lines):
			status = NO_BOM
		elif placeholder:
			status = CHOOSE_ITEM
			order_by = add_days(first_need, -lead) if first_need else None
			to_order = 0
		elif not item.is_stock_item:
			status, to_order = NOT_STOCKED, 0
		elif not to_order:
			status = COVERED
		elif not first_short and undated:
			status = NO_DATE
		elif getdate(order_by) < as_on:
			status = OVERDUE
		elif getdate(order_by) == as_on:
			status = ORDER_NOW
		elif getdate(order_by) <= getdate(window_end):
			status = ORDER_SOON
		else:
			status = LATER

		plans = sorted({l["plan"] for l in lines})
		units = {}
		for l in lines:
			units[l["unit"]] = l["units"]
		rows.append({
			"status": status,
			"item_code": item_code,
			"item_name": item.item_name,
			"item_group": item.item_group,
			"uom": item.stock_uom,
			"needed": needed,
			"first_need": first_need,
			# the first need that stock, open orders and requests don't cover
			"runs_out_on": first_short if item.is_stock_item and not placeholder else None,
			"lead_time_days": lead,
			"order_by": order_by,
			"available": available,
			"on_order": on_order,
			"requested": requested,
			"to_order": to_order,
			"units": sum(units.values()),
			"plans": ", ".join(plans),
		})

	rows += _unmapped_rows(unmapped)
	if _actual(filters):
		rows += _changes(rows, filters)
	rank = {s: i for i, s in enumerate(STATUS_ORDER)}
	rows.sort(key=lambda r: (rank[r["status"]], r["order_by"] or getdate("2999-12-31"), r["item_code"] or "", r["item_name"] or ""))
	return rows


def _key(item_code, label, uom) -> tuple:
	return ("item", item_code) if item_code else ("unmapped", label, uom or "")


def _changes(rows: list[dict], filters) -> list[dict]:
	"""Planning from the actual: each row's Change against what the type manifests alone need (+ where a
	unit's survey drawing needs more), and a row for anything the type needs that no unit needs any more."""
	type_need = defaultdict(float)
	for d in get_demand(frappe._dict({**filters, "plan_from": TYPE_MANIFESTS, "with_unmapped": 1})):
		type_need[_key(d["item_code"], d.get("unmapped"), d.get("uom"))] += flt(d["qty"])
	seen = set()
	for r in rows:
		key = _key(r["item_code"], r["item_name"], r["uom"])
		seen.add(key)
		r["change"] = flt(flt(r["needed"]) - type_need.get(key, 0), 6)
	gone = [k for k in type_need if k not in seen and type_need[k]]
	items = _item_details({k[1] for k in gone if k[0] == "item"})
	extra = []
	for k in gone:
		item = items.get(k[1]) if k[0] == "item" else None
		if k[0] == "item" and not item:
			continue
		extra.append({"status": COVERED, "item_code": item.name if item else None, "item_name": item.item_name if item else k[1],
		              "item_group": item.item_group if item else None, "uom": item.stock_uom if item else (k[2] or None),
		              "needed": 0, "change": flt(-type_need[k], 6), "to_order": 0})
	return extra


def _unmapped_rows(lines: list[dict]) -> list[dict]:
	"""One Unmapped row per material (its manifest line's name and UOM): what's needed, from when (map it to
	an Item by then), and the manifests to map it on."""
	groups = defaultdict(list)
	for l in lines:
		groups[(l["unmapped"], l["uom"] or "")].append(l)
	rows = []
	for (label, uom), members in groups.items():
		dates = [l["need_date"] for l in members if l["need_date"]]
		units = {}
		for l in members:
			units[l["unit"]] = l["units"]
		rows.append({
			"status": UNMAPPED, "item_code": None, "item_name": label, "item_group": None, "uom": uom or None,
			"needed": sum(l["qty"] for l in members), "first_need": min(dates) if dates else None,
			"order_by": min(dates) if dates else None, "to_order": 0, "units": sum(units.values()),
			"plans": ", ".join(sorted({l["plan"] for l in members})),
			"manifests": ", ".join(sorted({l["manifest"] for l in members})),
		})
	return rows


# ------------------------------------------------------------------ demand


def get_demand(filters) -> list[dict]:
	"""One line per item per unit: {item_code, qty (stock UOM), need_date, unit, units, plan}."""
	actual = _actual(filters)
	manufacturing_days = cint(filters.get("manufacturing_days") if filters.get("manufacturing_days") is not None else 14)
	# bought-in material is in the warehouse two weeks before the unit's delivery (its rough-cut planned date
	# until it has one); an Item's Lead Time in Days then moves its order date that much earlier
	bought_in_days = cint(filters.get("bought_in_days") if filters.get("bought_in_days") is not None else BOUGHT_IN_DAYS)
	fallback = getdate(filters.get("default_delivery_date")) if filters.get("default_delivery_date") else None

	units = []  # (unit key, units it stands for, plan, delivery date, [(item_code, qty, uom, bom)], manifest)
	plans = _plans(filters)
	planned = planned_delivery_dates(plans)
	made = made_projects()
	lines_of: dict[str, list] = {}

	def manifest_lines(manifest):
		if manifest not in lines_of:
			lines_of[manifest] = _tender_manifest_lines(manifest)
		return lines_of[manifest]

	for plan in plans:
		plan_units = frappe.get_all("Unit", filters={"pre_production_plan": plan}, fields=["name", "number", "unit_type", "delivery_date"])
		if plan_units:
			# the plan's units, each needed by its delivery date (its planned one, from the plan's rough-cut
			# schedule, until the job is scheduled): each of a unit's manifest rows brings its type's manifest (not
			# the unit's own final one: material is planned and ordered from the type's drawing); a unit with no rows
			# yet brings its type's too (the manifests its type's Cabinet Vision drawing made, one per fitted unit, x its qty)
			dates = {u.name: (u.number, u.delivery_date or planned.get(u.name)) for u in plan_units}
			with_rows = set()
			for r in frappe.get_all("Unit Manifest", filters={"parenttype": "Unit", "parent": ["in", list(dates)]},
			                        fields=["parent", "project_type", "unit_no", "manifest", "final_manifest", "project"]):
				with_rows.add(r.parent)
				if r.project and r.project in made:
					continue  # its kitchen / wardrobe is made: its material's been used, it needs none
				number, delivery_date = dates[r.parent]
				# the type's manifest; planning from the actual, the unit's own final one once it's been surveyed
				manifest = (r.final_manifest if actual and r.final_manifest else None) or r.manifest
				if manifest:
					units.append((f"{plan}:{number}:{r.project_type}:{r.unit_no}", 1, plan, delivery_date or fallback,
					              manifest_lines(manifest), manifest))
			type_manifests: dict[str, list] = {}
			for f in frappe.get_all("Fitted Unit Type", filters={"pre_production_plan": plan, "manifest": ["is", "set"]},
			                        fields=["unit_type", "fitted_unit_name", "project_type", "manifest", "qty"]):
				type_manifests.setdefault(f.unit_type, []).append(f)
			for u in plan_units:
				if u.name in with_rows:
					continue
				number, delivery_date = dates[u.name]
				for f in type_manifests.get(u.unit_type, []):
					count = cint(f.qty) or 1
					lines = [(code, qty * count, uom, bom) for code, qty, uom, bom in manifest_lines(f.manifest)]
					units.append((f"{plan}:{number}:{f.project_type}:{f.fitted_unit_name}", count, plan, delivery_date or fallback, lines,
					              f.manifest))
		else:
			# no Units yet: each manifest x its units to tender
			for m in frappe.get_all("Pre Production Manifest", filters={"pre_production_plan": plan, "unit": ["is", "not set"]},
			                        fields=["name", "kitchens_to_tender"]):
				count = cint(m.kitchens_to_tender)
				if count > 0:
					lines = [(code, qty * count, uom, bom) for code, qty, uom, bom in _tender_manifest_lines(m.name)]
					units.append((f"{plan}:{m.name}", count, plan, fallback, lines, m.name))

	manufactured = set(frappe.get_all("Item", filters={"default_material_request_type": MANUFACTURE}, pluck="name"))
	explosion_cache = {}
	demand = []
	unmapped_of: dict[str, list] = {}
	for unit, count, plan, delivery, lines, manifest in units:
		delivery = getdate(delivery) if delivery else None
		if filters.get("with_unmapped"):
			# the manifest's material lines with no Item: needed like a bought-in item (what it'll be isn't known)
			if manifest not in unmapped_of:
				unmapped_of[manifest] = _unmapped_lines(manifest)
			need = add_days(delivery, -bought_in_days) if delivery else None
			for label, qty, uom in unmapped_of[manifest]:
				demand.append({"unit": unit, "units": count, "plan": plan, "item_code": None, "unmapped": label, "uom": uom,
				               "qty": qty * count, "need_date": need, "manifest": manifest})
		for item_code, qty, uom, bom in lines:
			qty *= _conversion(item_code, uom)
			base = {"unit": unit, "units": count, "plan": plan}
			if item_code in manufactured:
				need = add_days(delivery, -manufacturing_days) if delivery else None
				bom = get_active_bom_no(item_code, bom)
				if not bom:
					# can't be exploded: shown as the item itself, flagged
					demand.append({**base, "item_code": item_code, "qty": qty, "need_date": need, "no_bom": True})
					continue
				for component, per_unit in _explode(bom, explosion_cache):
					demand.append({**base, "item_code": component, "qty": qty * per_unit, "need_date": need})
			else:
				need = add_days(delivery, -bought_in_days) if delivery else None
				demand.append({**base, "item_code": item_code, "qty": qty, "need_date": need})
	return demand


def _plans(filters) -> list[str]:
	"""The plans chosen in the filter; with none chosen, every plan (of the filter's company, or with no
	company). Only plans the user can read."""
	value = filters.get("pre_production_plan")
	if isinstance(value, str):
		value = frappe.parse_json(value) if value.startswith("[") else [value]
	chosen = [v for v in (value or []) if v]
	if chosen:
		for plan in chosen:
			frappe.has_permission("Pre Production Plan", "read", plan, throw=True)
		return chosen
	company = filters.get("company")
	return [p.name for p in frappe.get_list("Pre Production Plan", fields=["name", "company"], order_by="name")
	        if not company or p.company in (company, None, "")]


def _tender_manifest_lines(manifest: str) -> list[tuple]:
	"""A Pre Production Manifest's item rows: (item_code, qty, uom, BOM it was costed from)."""
	rows = frappe.get_all("Pre Production Manifest Row", filters={"parent": manifest, "parenttype": "Pre Production Manifest"},
	                      fields=["item_code", "qty", "uom", "bom"], order_by="idx")
	return [(r.item_code, flt(r.qty), r.uom, r.bom or None) for r in rows if r.item_code and flt(r.qty) > 0]


def _unmapped_lines(manifest: str) -> list[tuple]:
	"""A Pre Production Manifest's material rows with a quantity but no Item: (name, qty, uom)."""
	rows = frappe.get_all("Pre Production Manifest Row", filters={"parent": manifest, "parenttype": "Pre Production Manifest", "tag": "MATERIAL"},
	                      fields=["item_code", "label", "subtitle", "qty", "uom"], order_by="idx")
	return [(r.label or r.subtitle or _("(unnamed)"), flt(r.qty), r.uom) for r in rows if not r.item_code and flt(r.qty) > 0]


def _explode(bom: str, cache: dict) -> list[tuple]:
	"""(raw material, stock qty per one of the BOM's item), from the BOM's exploded items."""
	if bom not in cache:
		quantity = flt(frappe.db.get_value("BOM", bom, "quantity")) or 1
		cache[bom] = [(e.item_code, flt(e.stock_qty) / quantity)
		              for e in frappe.get_all("BOM Explosion Item", filters={"parent": bom, "parenttype": "BOM"},
		                                      fields=["item_code", "stock_qty"])]
	return cache[bom]


def _conversion(item_code: str, uom: str | None) -> float:
	if not uom:
		return 1
	stock_uom = frappe.get_cached_value("Item", item_code, "stock_uom")
	if not stock_uom or uom == stock_uom:
		return 1
	factor = frappe.db.get_value("UOM Conversion Detail", {"parent": item_code, "uom": uom}, "conversion_factor")
	return flt(factor) or 1


# ------------------------------------------------------------------ items and stock


def _item_details(item_codes: set) -> dict:
	if not item_codes:
		return {}
	items = {i.name: i for i in frappe.get_all(
		"Item", filters={"name": ["in", list(item_codes)]},
		fields=["name", "item_name", "item_group", "stock_uom", "is_stock_item", "lead_time_days", "default_material_request_type"])}
	whole = set(frappe.get_all("UOM", filters={"must_be_whole_number": 1}, pluck="name"))
	for i in items.values():
		i.must_be_whole_number = i.stock_uom in whole
	return items


def made_projects() -> set:
	"""Fitted-unit projects whose kitchen / wardrobe is made (its Work Order completed): they need no material."""
	return set(frappe.get_all("Work Order", filters={"docstatus": 1, "status": "Completed", "project": ["is", "set"]},
	                          pluck="project", distinct=True))


def _reserved_by_plans(plans: list[str], item_codes: set) -> dict:
	"""Per item: what the plans' units' open Work Orders have reserved and not used yet."""
	if not plans or not item_codes:
		return {}
	rows = frappe.db.sql(
		"""select woi.item_code, sum(greatest(woi.required_qty - ifnull(woi.consumed_qty, 0), 0)) as qty
		from `tabWork Order Item` woi
		join `tabWork Order` wo on wo.name = woi.parent and wo.docstatus = 1 and wo.status not in ('Completed', 'Stopped', 'Closed', 'Cancelled')
		join `tabProject` p on p.name = wo.project
		join `tabUnit` u on u.name = p.fk_unit and u.pre_production_plan in %(plans)s
		where woi.item_code in %(items)s
		group by woi.item_code""",
		{"plans": tuple(plans), "items": tuple(item_codes)}, as_dict=True)
	return {r.item_code: flt(r.qty) for r in rows}


def _stock(item_codes: set, warehouse: str | None, company: str | None) -> dict:
	"""Per item: available (actual - reserved), ordered (open POs), requested (open MRs)."""
	if not item_codes:
		return {}
	filters = {"item_code": ["in", list(item_codes)]}
	if warehouse:
		lft, rgt = frappe.db.get_value("Warehouse", warehouse, ["lft", "rgt"])
		filters["warehouse"] = ["in", frappe.get_all("Warehouse", filters={"lft": [">=", lft], "rgt": ["<=", rgt]}, pluck="name")]
	elif company:
		filters["warehouse"] = ["in", frappe.get_all("Warehouse", filters={"company": company}, pluck="name")]
	reserved = [f for f in ("reserved_qty", "reserved_qty_for_production", "reserved_qty_for_sub_contract",
	                        "reserved_qty_for_production_plan", "reserved_stock") if frappe.db.has_column("Bin", f)]
	out = defaultdict(lambda: {"available": 0.0, "ordered": 0.0, "requested": 0.0})
	for b in frappe.get_all("Bin", filters=filters, fields=["item_code", "actual_qty", "ordered_qty", "indented_qty", *reserved]):
		s = out[b.item_code]
		s["available"] += flt(b.actual_qty) - sum(flt(b.get(f)) for f in reserved if f != "reserved_stock")
		s["ordered"] += flt(b.ordered_qty)
		s["requested"] += flt(b.indented_qty)
	return out


# ------------------------------------------------------------------ output


def get_columns(actual: bool = False) -> list[dict]:
	return [
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 120},
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 200},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "item_group", "label": _("Item Group"), "fieldtype": "Link", "options": "Item Group", "width": 120},
		{"fieldname": "uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 80},
		{"fieldname": "needed", "label": _("Needed"), "fieldtype": "Float", "width": 90},
		# planning from the actual: needed against the type manifests alone
		*([{"fieldname": "change", "label": _("Change vs Type"), "fieldtype": "Float", "width": 110}] if actual else []),
		{"fieldname": "first_need", "label": _("First Needed"), "fieldtype": "Date", "width": 105},
		{"fieldname": "runs_out_on", "label": _("Runs Out On"), "fieldtype": "Date", "width": 105},
		{"fieldname": "lead_time_days", "label": _("Lead Days"), "fieldtype": "Int", "width": 80},
		{"fieldname": "order_by", "label": _("Order / Choose By"), "fieldtype": "Date", "width": 125},
		{"fieldname": "available", "label": _("In Stock"), "fieldtype": "Float", "width": 85},
		{"fieldname": "on_order", "label": _("On Order"), "fieldtype": "Float", "width": 85},
		{"fieldname": "requested", "label": _("Requested"), "fieldtype": "Float", "width": 90},
		{"fieldname": "to_order", "label": _("To Order"), "fieldtype": "Float", "width": 90},
		{"fieldname": "units", "label": _("Units"), "fieldtype": "Int", "width": 65},
		{"fieldname": "plans", "label": _("Pre Production Plans"), "fieldtype": "Data", "width": 170},
		{"fieldname": "manifests", "label": _("Manifests to Map"), "fieldtype": "Data", "width": 170},
	]


def get_summary(rows: list[dict]) -> list[dict]:
	count = defaultdict(int)
	for r in rows:
		count[r["status"]] += 1
	cards = [(OVERDUE, "red"), (ORDER_NOW, "orange"), (ORDER_SOON, "yellow"), (CHOOSE_ITEM, "purple"), (UNMAPPED, "red"),
	         (NO_BOM, "grey"), (NO_DATE, "grey")]
	# the last three only when there are any
	return [{"label": _(s), "value": count[s], "indicator": colour, "datatype": "Int"}
	        for s, colour in cards if count[s] or s not in (UNMAPPED, NO_BOM, NO_DATE)]


# units bought in any amount (a length, an area, a volume, a weight); every other unit is bought whole
CONTINUOUS_UOMS = {"meter", "metre", "m", "mtr", "sq m", "square meter", "square metre", "m2", "litre", "liter", "l", "kg", "kilogram", "gram", "g"}


def _purchase_qty(item, stock_qty: float) -> tuple[str, float, float]:
	"""(unit, qty, conversion factor) to buy `stock_qty` in: the Item's Purchase UOM (43.2 m of edging bought by
	the 300 m Box: 1 Box), rounded up to whole units unless it's a measure (7.26 Sheets: 8; 12.5 m stays 12.5 m)."""
	uom, factor = item.stock_uom, 1.0
	if item.purchase_uom and item.purchase_uom != item.stock_uom:
		f = flt(frappe.db.get_value("UOM Conversion Detail", {"parent": item.name, "parenttype": "Item", "uom": item.purchase_uom},
		                            "conversion_factor"))
		if f > 0:
			uom, factor = item.purchase_uom, f
	qty = stock_qty / factor
	# boards, boxes, rolls, pieces are bought whole (the BOM may use part of a sheet; the supplier sells sheets)
	if (uom or "").strip().lower() not in CONTINUOUS_UOMS or cint(frappe.get_cached_value("UOM", uom, "must_be_whole_number")):
		qty = math.ceil(qty - 1e-9)
	return uom, flt(qty, 6), factor


@frappe.whitelist()
def create_material_request(filters: str | dict, items: str | list) -> str:
	"""A draft Purchase Material Request for the chosen rows: [{item_code, qty, schedule_date}], each in the Item's
	purchase unit, rounded up to whole units."""
	frappe.has_permission("Material Request", "create", throw=True)
	filters = frappe._dict(frappe.parse_json(filters) or {})
	items = frappe.parse_json(items) or []
	company = filters.get("company") or frappe.defaults.get_user_default("Company")
	warehouse = filters.get("warehouse")
	if not warehouse or frappe.db.get_value("Warehouse", warehouse, "is_group"):
		# the company's own default warehouse (ERPNext keeps it on the Company)
		warehouse = frappe.get_cached_value("Company", company, "default_warehouse") if company else None
	if not warehouse:
		frappe.throw(_("Pick a warehouse (not a group) in the filters, or set a Default Warehouse on Company {0}.").format(company))

	today = getdate(nowdate())
	lines = []
	for row in items:
		item = frappe.db.get_value("Item", row.get("item_code"), ["name", "is_stock_item", "item_group", "stock_uom", "purchase_uom"], as_dict=True)
		if not item or not item.is_stock_item or item.item_group == PLACEHOLDER_GROUP or flt(row.get("qty")) <= 0:
			continue
		uom, qty, factor = _purchase_qty(item, flt(row["qty"]))
		lines.append({"item_code": item.name, "qty": qty, "uom": uom, "conversion_factor": factor, "warehouse": warehouse,
		              "schedule_date": max(getdate(row.get("schedule_date") or today), today)})
	if not lines:
		frappe.throw(_("None of the chosen rows can be ordered (placeholders and non-stock items are left out)."))

	mr = frappe.get_doc({
		"doctype": "Material Request",
		"material_request_type": "Purchase",
		"company": company,
		"transaction_date": today,
		"schedule_date": min(l["schedule_date"] for l in lines),
		"set_warehouse": warehouse,
		"items": lines,
	})
	mr.insert()
	return mr.name
