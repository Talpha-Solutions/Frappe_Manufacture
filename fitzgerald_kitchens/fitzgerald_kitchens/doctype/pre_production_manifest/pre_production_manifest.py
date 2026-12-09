# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Pre Production Manifest: what one fitted unit type needs (its rows: an Item per line, with a
quantity per unit) and, optionally, what it costs. Picking a template copies the template's rows in;
after that the rows are the manifest's own, like a Spec Sheet's lines. Each row is costed from a BOM
(manufactured items), a price or the last purchase rate (bought-in items)."""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, flt, fmt_money

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan import update_tender_totals
from fitzgerald_kitchens.fitzgerald_kitchens.utils.item_groups import item_in_group
from fitzgerald_kitchens.setup.project_unit_fields import SITE_PROJECT_TYPE

# what a manifest row takes from its template row
TEMPLATE_ROW_FIELDS = ("section", "tag", "label", "subtitle", "item_group", "qty_label")
# what costing sets on a row
COSTING_FIELDS = ("item_code", "cost_from", "bom", "price_row", "price_list", "uom", "currency", "list_rate", "rate", "rate_override", "amount")

# where a row's rate comes from: a manufactured item (Default Material Request Type "Manufacture")
# costs what one of its BOMs costs; any other item is bought in and costs a price from any price list,
# or its last purchase rate
MANUFACTURE_REQUEST_TYPE = "Manufacture"
COST_FROM_BOM = "BOM"
COST_FROM_PRICE_LIST = "Price List"
COST_FROM_LAST_PURCHASE = "Last Purchase Rate"


class PreProductionManifest(Document):
	def before_insert(self):
		if not self.naming_series:
			self.naming_series = "KC-.YYYY.-.#####"

	def validate(self):
		if self.project_type == SITE_PROJECT_TYPE:
			frappe.throw(_("A manifest is for a unit's room, so its Project Type can't be Site."))
		if self.is_new() and self.template and not self.rows:
			for row in get_template_rows(self.template):
				self.append("rows", row)
		self.validate_cabinet_vision_job()
		self.calculate_costs()

	def validate_cabinet_vision_job(self):
		"""The Cabinet Vision job must be drawn for this manifest's plan (or not be given a plan yet)."""
		if not self.cabinet_vision_job:
			return
		job_plan = frappe.db.get_value("Cabinet Vision Job", self.cabinet_vision_job, "pre_production_plan")
		if job_plan and job_plan != self.pre_production_plan:
			frappe.throw(
				_("Cabinet Vision Job {0} is for Pre Production Plan {1}, not this manifest's plan.").format(
					frappe.bold(self.cabinet_vision_job), frappe.bold(job_plan)
				)
			)

	def calculate_costs(self):
		"""Cost every row and charge, and work out the totals and tender price."""
		rows_total = 0.0
		for row in self.rows:
			row.label = cstr(row.label).strip()
			row.remark = cstr(row.remark).strip()
			if flt(row.qty) < 0:
				frappe.throw(_("Row {0} ({1}): Qty can't be negative.").format(row.idx, row.label))
			values = row.as_dict()
			_apply_costing(values)
			row.update({field: values.get(field) for field in COSTING_FIELDS})
			rows_total += flt(row.amount)
		self.other_costs_total = _calculate_other_costs(self)
		self.total_cost_per_kitchen = rows_total + self.other_costs_total
		self.grand_total_cost = self.total_cost_per_kitchen * flt(self.kitchens_to_tender or 0)
		_apply_tender_pricing(self)

	def on_update(self):
		# keep the tender's totals in step; if the manifest moved, the old tender loses it
		previous = self.get_doc_before_save()
		update_tender_totals(self.pre_production_plan)
		if previous and previous.pre_production_plan and previous.pre_production_plan != self.pre_production_plan:
			update_tender_totals(previous.pre_production_plan)

		# a Cabinet Vision job without a plan takes this manifest's
		if self.cabinet_vision_job and self.pre_production_plan:
			if not frappe.db.get_value("Cabinet Vision Job", self.cabinet_vision_job, "pre_production_plan"):
				frappe.db.set_value(
					"Cabinet Vision Job", self.cabinet_vision_job, "pre_production_plan", self.pre_production_plan
				)

	def on_trash(self):
		# its fitted unit points back at it: unlinked, so the manifest can be deleted (and rebuilt)
		frappe.db.set_value("Fitted Unit Type", {"manifest": self.name}, "manifest", None, update_modified=False)
		# a unit's final manifest: its rows go back to their unit type's manifest
		frappe.db.set_value("Unit Manifest", {"final_manifest": self.name}, "final_manifest", None, update_modified=False)

	def after_delete(self):
		update_tender_totals(self.pre_production_plan)

	def get_print_summary(self) -> dict:
		"""Pre-computed values for custom Print Format."""
		rows = [row.as_dict() for row in self.rows]
		cabinets_builder_total = 0.0
		hardware_total = 0.0
		worktops_total = 0.0
		appliances_total = 0.0
		direct_labour_total = 0.0
		indirect_total = 0.0
		other_total = 0.0

		for row in rows:
			amount = flt(row.get("amount"))
			section = row.get("section") or ""
			item_group = (row.get("item_group") or "").strip()

			if item_group == "Hardware":
				hardware_total += amount
			elif section == "CABINETS":
				cabinets_builder_total += amount
			elif section == "WORKTOPS":
				worktops_total += amount
			elif section == "APPLIANCES":
				appliances_total += amount
			elif section == "DIRECT LABOUR":
				direct_labour_total += amount
			elif section == "INDIRECT & FIXED COSTS":
				indirect_total += amount
			else:
				other_total += amount

		# charges from the Other Costs section (per unit)
		other_total += flt(self.other_costs_total)

		# Cabinets line = the CABINETS builder rows (excluding Hardware)
		cabinets_total = cabinets_builder_total

		kitchens = flt(self.kitchens_to_tender or 0)
		total_material = cabinets_total + worktops_total + hardware_total + appliances_total
		total_labour_direct = direct_labour_total
		total_indirect = indirect_total
		display_total_per_kitchen = (
			cabinets_total
			+ worktops_total
			+ hardware_total
			+ appliances_total
			+ direct_labour_total
			+ indirect_total
			+ other_total
		)
		total_cost_per_kitchen = flt(self.total_cost_per_kitchen) or display_total_per_kitchen
		total_cost = total_material + total_labour_direct + total_indirect + other_total
		grand_total_cost = flt(self.grand_total_cost) or total_cost * kitchens
		cost_base = flt(self.cost_base) or grand_total_cost
		margin_pct = flt(self.target_margin_pct)
		margin_amount = flt(self.margin_amount) or cost_base * (margin_pct / 100.0)
		tender_price_total = flt(self.tender_price_total) or cost_base + margin_amount
		tender_price_per_kitchen = (
			flt(self.tender_price_per_kitchen) or (tender_price_total / kitchens if kitchens else 0)
		)

		return {
			"tender_name": self.tender_name,
			"kitchens": kitchens,
			"cabinets_total": cabinets_total,
			"worktops_total": worktops_total,
			"hardware_total": hardware_total,
			"appliances_total": appliances_total,
			"direct_labour_total": direct_labour_total,
			"indirect_total": indirect_total,
			"total_cost_per_kitchen": total_cost_per_kitchen,
			"other_total": other_total,
			"total_material": total_material,
			"total_labour_direct": total_labour_direct,
			"total_indirect": total_indirect,
			"total_cost": total_cost,
			"total_material_tender": total_material * kitchens,
			"total_labour_tender": total_labour_direct * kitchens,
			"total_indirect_tender": total_indirect * kitchens,
			"grand_total_cost": grand_total_cost,
			"target_margin_pct": margin_pct,
			"cost_base": cost_base,
			"margin_amount": margin_amount,
			"tender_price_total": tender_price_total,
			"tender_price_per_kitchen": tender_price_per_kitchen,
		}


def _apply_costing(row: dict):
	"""Check the row's item and where its cost comes from, and set its rate and amount.

	The row is costed by what it has chosen: a BOM (its unit cost), else an Item Price (any price
	list), else the item's Last Purchase Rate. The choice has to suit the item: a manufactured item
	(Default Material Request Type "Manufacture") is costed from a BOM and a bought-in item isn't, so
	a row whose item has changed type is moved to the item's default source first (see
	_match_cost_source).
	"""
	item_code = row.get("item_code") or ""
	if not item_code:
		row.update(item_code="", cost_from="", bom="", price_row="", price_list="", uom="", currency="")
		_apply_rate(row, 0)
		return

	item = frappe.db.get_value(
		"Item", item_code, ["item_group", "stock_uom", "last_purchase_rate", "default_material_request_type"], as_dict=True
	)
	if not item:
		frappe.throw(_("Item {0} not found for row {1}.").format(item_code, row.get("label")))
	if row.get("item_group") and not item_in_group(item_code, row["item_group"]):
		frappe.throw(_("{0} isn't in Item Group {1} (row {2}).").format(frappe.bold(item_code), row["item_group"], row.get("label")))

	_match_cost_source(row, item_code, item)

	# rows saved before costing sources had a Standard Selling price only
	cost_from = row.get("cost_from") or (COST_FROM_PRICE_LIST if row.get("price_row") else "")
	if row.get("bom"):
		cost_from = COST_FROM_BOM
	row.update(cost_from=cost_from, uom=item.stock_uom, currency=_default_currency())

	if cost_from == COST_FROM_BOM and row.get("bom"):
		bom = frappe.db.get_value(
			"BOM", row["bom"], ["item", "docstatus", "is_active", "total_cost", "quantity", "currency"], as_dict=True
		)
		if not bom or bom.docstatus != 1 or not bom.is_active:
			frappe.throw(_("BOM {0} for row {1} isn't a submitted, active BOM.").format(frappe.bold(row["bom"]), row.get("label")))
		if bom.item != item_code:
			frappe.throw(
				_("BOM {0} is for {1}, not {2} (row {3}).").format(frappe.bold(row["bom"]), bom.item, item_code, row.get("label"))
			)
		row.update(price_row="", price_list="", currency=bom.currency or row["currency"])
		_apply_rate(row, _bom_unit_cost(bom))
		return

	row["bom"] = ""
	if cost_from == COST_FROM_PRICE_LIST and row.get("price_row"):
		price = frappe.db.get_value(
			"Item Price", row["price_row"], ["item_code", "price_list", "price_list_rate", "currency", "uom"], as_dict=True
		)
		if not price or price.item_code != item_code:
			frappe.throw(_("Invalid price selection for row {0}.").format(row.get("label")))
		row.update(price_list=price.price_list, uom=price.uom or item.stock_uom, currency=price.currency)
		_apply_rate(row, price.price_list_rate)
		return

	row.update(price_row="", price_list="")
	if cost_from == COST_FROM_LAST_PURCHASE:
		_apply_rate(row, item.last_purchase_rate)
		return

	# an item with no cost source yet: 0, unless a rate was typed in for this tender
	row["cost_from"] = ""
	_apply_rate(row, 0)


def _match_cost_source(row: dict, item_code: str, item) -> bool:
	"""Move a row to the item's default cost source if its current one doesn't suit the item: a
	manufactured item costed from a price or its last purchase rate, or a bought-in item costed
	from a BOM. Returns whether the row changed. A rate typed in for the old source is dropped.

	Defaults (the same as the builder's): a manufactured item's default BOM, else its newest active
	BOM, else nothing (not costed until it has one); a bought-in item's price in a buying price
	list, else its last purchase rate if it has one, else any price, else its last purchase rate.
	"""
	manufactured = item.default_material_request_type == MANUFACTURE_REQUEST_TYPE
	if manufactured:
		if row.get("bom"):
			return False
		bom = frappe.get_all(
			"BOM",
			filters={"item": item_code, "docstatus": 1, "is_active": 1},
			order_by="is_default desc, creation desc",
			pluck="name",
			limit=1,
		)
		source = {"cost_from": COST_FROM_BOM, "bom": bom[0]} if bom else {"cost_from": ""}
		if not bom and not (row.get("price_row") or row.get("cost_from")):
			return False  # already not costed
	else:
		if not row.get("bom"):
			return False
		source = _default_bought_in_source(item_code, item)

	row.update(cost_from="", bom="", price_row="", price_list="", rate_override=0)
	row.update(source)
	return True


def _default_bought_in_source(item_code: str, item) -> dict:
	ItemPrice = frappe.qb.DocType("Item Price")
	PriceList = frappe.qb.DocType("Price List")
	prices = (
		frappe.qb.from_(ItemPrice)
		.inner_join(PriceList)
		.on(PriceList.name == ItemPrice.price_list)
		.select(ItemPrice.name, PriceList.buying)
		.where(ItemPrice.item_code == item_code)
		.where(PriceList.enabled == 1)
		.orderby(PriceList.buying, order=frappe.qb.desc)
		.orderby(ItemPrice.price_list)
		.orderby(ItemPrice.uom)
		.run(as_dict=True)
	)
	if prices and prices[0].buying:
		return {"cost_from": COST_FROM_PRICE_LIST, "price_row": prices[0].name}
	if flt(item.last_purchase_rate) or not prices:
		return {"cost_from": COST_FROM_LAST_PURCHASE}
	return {"cost_from": COST_FROM_PRICE_LIST, "price_row": prices[0].name}


def _bom_unit_cost(bom) -> float:
	"""What one of the BOM's item costs to make: its total cost (materials, operations, less scrap)
	over its quantity."""
	return flt(bom.total_cost) / (flt(bom.quantity) or 1)


def _default_currency() -> str:
	return frappe.db.get_default("currency") or ""


def _calculate_other_costs(doc) -> float:
	"""Per-unit charges in the Other Costs table: blank ones are dropped; returns their total."""
	doc.set("other_costs", [c for c in doc.other_costs if cstr(c.description).strip() or c.item_code])
	total = 0.0
	for i, charge in enumerate(doc.other_costs, start=1):
		charge.idx = i
		charge.description = cstr(charge.description).strip()
		charge.remark = cstr(charge.remark).strip()
		if charge.item_code and not charge.description:
			charge.description = frappe.db.get_value("Item", charge.item_code, "item_name") or charge.item_code
		if flt(charge.qty) < 0 or flt(charge.rate) < 0:
			frappe.throw(_("Qty and rate can't be negative for {0} in Other Costs.").format(charge.description))
		charge.amount = flt(charge.qty) * flt(charge.rate)
		total += charge.amount
	return total


def _apply_rate(row: dict, list_rate: float):
	"""Use the rate from the cost source, unless the rate was changed on the tender (rate_override)."""
	row["list_rate"] = flt(list_rate)
	if cint(row.get("rate_override")) and row.get("item_code"):
		row["rate"] = flt(row.get("rate"))
		if row["rate"] < 0:
			frappe.throw(_("Rate cannot be negative for row {0}.").format(row.get("label")))
		# set back to the list price = no longer an override
		row["rate_override"] = 0 if row["rate"] == row["list_rate"] else 1
	else:
		row["rate"] = row["list_rate"]
		row["rate_override"] = 0
	row["amount"] = flt(row["qty"]) * flt(row["rate"])


def _apply_tender_pricing(doc: PreProductionManifest):
	doc.cost_base = flt(doc.grand_total_cost)
	doc.target_margin_pct = flt(doc.target_margin_pct)
	doc.margin_amount = flt(doc.cost_base) * (flt(doc.target_margin_pct) / 100.0)
	doc.tender_price_total = flt(doc.cost_base) + flt(doc.margin_amount)
	kitchens = flt(doc.kitchens_to_tender or 0)
	doc.tender_price_per_kitchen = flt(doc.tender_price_total) / kitchens if kitchens else 0


@frappe.whitelist()
def get_template_rows(template: str) -> list[dict]:
	"""A template's rows as manifest rows, in order, each with its default quantity."""
	if not template:
		return []
	doc = frappe.get_doc("Pre Production Manifest Template", template)
	doc.check_permission("read")
	return [{**{field: row.get(field) for field in TEMPLATE_ROW_FIELDS}, "qty": flt(row.default_qty or 1)} for row in doc.rows]


@frappe.whitelist()
def cost_row(row: str | dict, pick_default: int | bool = 0) -> dict:
	"""A row's costing (rate, amount, where it comes from) for the form, without saving. With
	pick_default (a newly picked item), the item's default cost source is chosen."""
	frappe.has_permission("Pre Production Manifest", "read", throw=True)
	row = frappe._dict(json.loads(row) if isinstance(row, str) else row)
	if cint(pick_default):
		row.update(cost_from="", bom="", price_row="", price_list="", rate_override=0)
		if row.get("item_code"):
			item = frappe.db.get_value("Item", row.item_code, ["default_material_request_type", "last_purchase_rate"], as_dict=True)
			if item and item.default_material_request_type != MANUFACTURE_REQUEST_TYPE:
				row.update(_default_bought_in_source(row.item_code, item))
	row.qty = flt(row.get("qty"))
	_apply_costing(row)
	return {field: row.get(field) for field in COSTING_FIELDS}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def bom_query(doctype, txt, searchfield, start, page_len, filters):
	"""Cost From for a manufactured item: its submitted, active BOMs, default first, each with its
	unit cost."""
	item = filters.get("item")
	if not item:
		return []
	stock_uom = frappe.db.get_value("Item", item, "stock_uom")
	boms = frappe.get_all(
		"BOM",
		filters={"item": item, "docstatus": 1, "is_active": 1, "name": ["like", f"%{txt}%"]},
		fields=["name", "is_default", "total_cost", "quantity", "currency"],
		order_by="is_default desc, creation desc",
		limit_start=start,
		limit_page_length=page_len,
	)
	return [
		(
			bom.name,
			" · ".join(
				filter(None, [_("Default") if bom.is_default else "", _money(_bom_unit_cost(bom), bom.currency, stock_uom)])
			),
		)
		for bom in boms
	]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def item_price_query(doctype, txt, searchfield, start, page_len, filters):
	"""Cost From for a bought-in item: its prices in any enabled price list, buying lists first."""
	item_code = filters.get("item_code")
	if not item_code:
		return []
	ItemPrice = frappe.qb.DocType("Item Price")
	PriceList = frappe.qb.DocType("Price List")
	prices = (
		frappe.qb.from_(ItemPrice)
		.inner_join(PriceList)
		.on(PriceList.name == ItemPrice.price_list)
		.select(ItemPrice.name, ItemPrice.price_list, ItemPrice.price_list_rate, ItemPrice.currency, ItemPrice.uom)
		.where(ItemPrice.item_code == item_code)
		.where(PriceList.enabled == 1)
		# typed text matches the price list; Frappe also re-runs this query with the chosen Item Price's
		# name to validate the pick, so the name has to match too
		.where(ItemPrice.price_list.like(f"%{txt}%") | ItemPrice.name.like(f"%{txt}%"))
		.orderby(PriceList.buying, order=frappe.qb.desc)
		.orderby(ItemPrice.price_list)
		.orderby(ItemPrice.uom)
		.limit(page_len)
		.offset(start)
		.run(as_dict=True)
	)
	return [(p.name, f"{p.price_list} · {_money(p.price_list_rate, p.currency, p.uom)}") for p in prices]


def _money(rate: float, currency: str | None, uom: str | None) -> str:
	return fmt_money(flt(rate), currency=currency) + (f" / {uom}" if uom else "")
