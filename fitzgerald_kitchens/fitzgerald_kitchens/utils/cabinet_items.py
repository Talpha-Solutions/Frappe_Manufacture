# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""An Item for each cabinet and piece a Cabinet Vision drawing lists (its Cabinets sheet or report): one per
name and size, in the Cabinet Part group, so the labels, despatch and assembly name a real Item. A cabinet is
CAB-<code>-<W>X<H>X<D> ("B40 · 400 × 870 × 570"); a filler, plinth, gable or panel is PNL-...; the same piece at
the same size on another drawing takes the same Item. Rows with no size (appliances, accessories: Items from the
spec sheet already) and pieces by others get none.

They're stock items: when Assembly makes a unit, its Fitted Kitchen (the Work Order's item) is repacked straight
into its pieces (kitchen_production.split_into_pieces), so Finished Goods holds the pieces, which are despatched
and delivered by their labels."""

import re

import frappe
from frappe.utils import cint, flt
from frappe.utils.nestedset import get_root_of

GROUP = "Cabinet Part"


def _dims(c) -> list[float]:
	return [flt(c.get("width_mm")), flt(c.get("height_mm")), flt(c.get("depth_mm"))]


def item_code_for(c) -> str | None:
	dims = _dims(c)
	name = (c.get("cabinet_name") or c.get("description") or "").strip()
	if not name or not all(dims):
		return None
	prefix = "CAB" if c.get("category") == "Cabinet" else "PNL"
	slug = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:60]
	return f"{prefix}-{slug}-{'X'.join(f'{d:g}' for d in dims)}"


def _ensure_group():
	if not frappe.db.exists("Item Group", GROUP):
		parent = "Manufactured goods" if frappe.db.exists("Item Group", "Manufactured goods") else get_root_of("Item Group")
		frappe.get_doc({"doctype": "Item Group", "item_group_name": GROUP, "parent_item_group": parent}).insert(ignore_permissions=True)


def ensure_item(c) -> str | None:
	"""The Item for a cabinet or piece (made the first time it's seen)."""
	code = item_code_for(c)
	if not code or frappe.db.exists("Item", code):
		return code
	_ensure_group()
	name = (c.get("cabinet_name") or c.get("description") or "").strip()
	size = " × ".join(f"{d:g}" for d in _dims(c))
	kind = c.get("cabinet_type") if c.get("category") == "Cabinet" and c.get("cabinet_type") not in (None, "", "Other") else c.get("category")
	frappe.get_doc({
		"doctype": "Item", "item_code": code, "item_name": f"{name} · {size}"[:140], "item_group": GROUP,
		"stock_uom": "Nos", "is_stock_item": 1, "include_item_in_manufacturing": 0,
		"description": f"{name}: {kind or ''} {size} mm (W × H × D), from Cabinet Vision{f' ({c.catalog})' if c.get('catalog') else ''}.",
	}).insert(ignore_permissions=True)
	return code


def ensure_cabinet_items(job: str) -> int:
	"""Each of a drawing's cabinets and pieces without an Item gets its Item. Returns how many were set."""
	accessories = lambda room: "accessor" in (room or "").lower()
	rows = frappe.get_all("Cabinet Vision Job Cabinet", filters={"parent": job, "parenttype": "Cabinet Vision Job"},
	                      fields=["name", "cabinet_name", "description", "room", "category", "cabinet_type", "catalog",
	                              "width_mm", "height_mm", "depth_mm", "by_others", "item"])
	set_ = 0
	for c in rows:
		if c.item or cint(c.by_others) or accessories(c.room):
			continue
		code = ensure_item(c)
		if code:
			frappe.db.set_value("Cabinet Vision Job Cabinet", c.name, "item", code, update_modified=False)
			set_ += 1
	return set_
