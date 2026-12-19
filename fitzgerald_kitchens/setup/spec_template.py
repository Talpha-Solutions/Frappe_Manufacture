# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The standard Spec Template: the client's spec sheet categories and lines (their own spec sheet as of
2026-12, with the door grid). Not made on install: run create_standard_template once the site's Item Groups
exist, so each line gets its group. update_to_standard_layout brings an older template up to it."""

import frappe
from frappe.model.document import Document

STANDARD_SPEC_TEMPLATE = "FK Standard"

M, G, A = "Material", "Goods for Resale", "Attribute"

# the door grid: per position, which cabinets its colour and handle apply to in Cabinet Vision
DOOR_GRID = [
	("Wall units", "Wall", "Door colour"),
	("Base units", "Base", "Base / tall colour"),
	("Tall units", "Tall", "Base / tall colour"),
	("Drawer fronts", "All", "Base / tall colour"),
	("Island", "Island", "Door colour"),
	("Peninsula", "Peninsula", "Door colour"),
]

# (category, line, kind, picks from: Item Group, CV role, applies to, attribute type, door grid position)
STANDARD_LINES = [
	("Kitchen", "Kitchen carcass", M, "Carcass", "Carcass", "All", None, None),
	*[
		line
		for position, applies_to, colour_group in DOOR_GRID
		for line in (
			("Kitchen", "Door type", A, None, None, "All", "Text", position),
			("Kitchen", "Colour", M, colour_group, "Drawer Front" if position == "Drawer fronts" else "Door", applies_to, None, position),
			("Kitchen", "Handle", M, "Handles", "Pull", applies_to, None, position),
		)
	],
	("Kitchen", "Island unit", M, "Island unit", "Panel", "Island", None, None),
	("Kitchen", "Island or peninsula back panel", M, None, "Panel", "Island", None, None),
	("Kitchen", "Wall panelling", M, None, "Panel", "All", None, None),
	("Accessories", "Sink", G, "Sinks", None, "All", None, None),
	("Accessories", "Sink fitted under or on top of the worktop", A, None, None, "All", "Text", None),
	("Accessories", "Sink width", A, None, None, "All", "Text", None),
	("Accessories", "Tap", G, "Taps", None, "All", None, None),
	("Accessories", "Bin", G, "Bin", None, "All", None, None),
	("Accessories", "Cutlery insert", G, "Cutlery insert", None, "All", None, None),
	("Accessories", "Canopy fan or extractor hood", G, "Fans", None, "All", None, None),
	("Accessories", "Backsplash", M, "Backsplash", "Backsplash", "All", None, None),
	("Accessories", "Vent", G, "Vent", None, "All", None, None),
	("Accessories", "Flow restrictor", G, "Flow restrictor", None, "All", None, None),
	("Worktop", "Worktop type", M, None, "Worktop", "All", None, None),
	("Worktop", "Worktop colour", M, "Worktop colour", "Worktop", "All", None, None),
	("Worktop", "Upstand", M, "Upstand", "Upstand", "All", None, None),
	("Worktop", "Worktop edge", M, None, "Worktop", "All", None, None),
	("Worktop", "Draining flutes cut into the worktop", A, None, None, "All", "Yes/No", None),
	("Worktop", "Waterfall end on the worktop", A, None, None, "All", "Yes/No", None),
	("Appliances", "Hob", G, "Hob", None, "All", None, None),
	("Appliances", "Oven", G, "Oven", None, "All", None, None),
	("Appliances", "Microwave", G, "Microwave", None, "All", None, None),
	("Appliances", "Fridge / freezer", G, "Fridge / freezer", None, "All", None, None),
	("Appliances", "Dishwasher", G, "Dishwasher", None, "All", None, None),
	("Appliances", "Washing machine", G, "Washing machine", None, "All", None, None),
	("Appliances", "Dryer", G, "Dryer", None, "All", None, None),
	("Appliances", "Washer / dryer combi", G, "Washer / dryer combi", None, "All", None, None),
	("Appliances", "Wine cooler", G, None, None, "All", None, None),
	("Wardrobe", "Wardrobe carcass", M, "Robe carcass", "Carcass", "All", None, None),
	("Wardrobe", "Wardrobe door type", A, None, None, "All", "Text", None),
	("Wardrobe", "Wardrobe door colour", M, "Robe door", "Door", "All", None, None),
	("Wardrobe", "Wardrobe gables", M, None, "Gable", "All", None, None),
	("Wardrobe", "Wardrobe handles", M, "Handles", "Pull", "All", None, None),
	("Utility", "Utility worktop", M, "Utility worktop", "Worktop", "All", None, None),
	("Utility", "Utility upstand", M, "Utility upstand", "Upstand", "All", None, None),
	("Utility", "Utility unit", M, "Utility unit", "Carcass", "All", None, None),
	("Utility", "Heat pump unit boxed in", A, None, None, "All", "Yes/No", None),
	("Other rooms", "Pantry", M, "Pantry", "Carcass", "All", None, None),
	("Other rooms", "Bathroom", A, None, None, "All", "Yes/No", None),
	("Other rooms", "Work-from-home desk", A, None, None, "All", "Yes/No", None),
	("Other rooms", "Landing unit", M, None, "Carcass", "All", None, None),
	("Other rooms", "Media unit", M, None, "Carcass", "All", None, None),
	("Other rooms", "Bathroom and WC units", M, None, "Carcass", "All", None, None),
	("Other rooms", "Lighting", G, None, None, "All", None, None),
]

# the template's kitchen door lines before the door grid, which the grid replaces
OLD_DOOR_LINES = {"door type", "door colour", "handle / knob", "wall unit colour", "base / tall unit colour"}
# lines the client's sheet has renamed: old name -> new
RENAMED_LINES = {"canopy fan": "Canopy fan or extractor hood"}

# as on the client's spec sheet: the factory doesn't see the accessories, the appliances, the utility
# worktop and upstand, or the bathroom / desk questions
NOT_SHOWN_TO_FACTORY = {"Utility worktop", "Utility upstand", "Bathroom", "Work-from-home desk", "Lighting"}
NOT_SHOWN_CATEGORIES = {"Accessories", "Appliances"}
# only the wardrobe handles are counted on the sheet
QTY_LABELS = {"Wardrobe handles": "per wardrobe"}
# the appliances list their fitting, model number and energy rating
APPLIANCE_CATEGORY = "Appliances"


def standard_settings(category: str, line: str, kind: str) -> dict:
	"""How a standard line behaves on the sheet: shown to the factory, counted, an appliance."""
	return {
		"show_to_factory": 0 if category in NOT_SHOWN_CATEGORIES or line in NOT_SHOWN_TO_FACTORY else 1,
		"qty_label": QTY_LABELS.get(line) if kind != A else None,
		"default_qty": None,
		"appliance_details": 1 if category == APPLIANCE_CATEGORY and kind != A else 0,
	}


def create_standard_template(template_name: str = STANDARD_SPEC_TEMPLATE) -> str:
	"""A new Spec Template with the standard lines (the client's sheet with the door grid), leaving the
	site's other templates as they are. Run it after the Item Groups are set up: a line only gets its
	Item Group if the group exists.

	bench --site <site> execute fitzgerald_kitchens.setup.spec_template.create_standard_template
	bench --site <site> execute fitzgerald_kitchens.setup.spec_template.create_standard_template --args "['<name>']"
	"""
	if frappe.db.exists("Spec Template", {"template_name": template_name}):
		frappe.throw(f"Spec Template {template_name} already exists.")
	doc = frappe.new_doc("Spec Template")
	doc.template_name = template_name
	doc.description = (
		"The client's spec sheet with the door grid (Wall, Base, Tall, Drawer fronts, Island, Peninsula × Door type, "
		"Colour, Handle) and Other rooms. Picks From points at the Item Group (or Spec Group) each line's Item is chosen from."
	)
	for line in STANDARD_LINES:
		doc.append("lines", standard_row(*line))
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return doc.name


def standard_row(category, line, kind, item_group, cv_role, applies_to, attribute_type, position) -> dict:
	return {
		"category": category,
		"line": line,
		"kind": kind,
		# a group this site doesn't have is left blank, for the client to pick
		**({"picks_from_type": "Item Group", "picks_from": item_group} if item_group and frappe.db.exists("Item Group", item_group) else {}),
		"attribute_type": attribute_type,
		"applies_to": applies_to,
		"cv_role": cv_role,
		"position": position,
		**standard_settings(category, line, kind),
	}


def update_to_standard_layout(template: str) -> dict:
	"""Bring a template made before the door grid up to the standard layout: the old kitchen door lines
	give way to the grid, Extras become Other rooms, renamed lines take their new name, the new lines are added, and everything goes in the
	standard order. A standard line the template already has keeps its own settings (Item Group, factory,
	quantity) and only moves category; lines of the template's own are kept, at the end of their category.
	Spec sheets already made aren't changed.

	bench --site <site> execute fitzgerald_kitchens.setup.spec_template.update_to_standard_layout --args "['<template>']"
	"""
	doc = frappe.get_doc("Spec Template", template)
	existing = list(doc.lines)
	removed = [r for r in existing if r.category == "Kitchen" and not r.position and r.line.lower() in OLD_DOOR_LINES]
	names = {r.line.lower() for r in existing}
	for r in existing:
		new_name = RENAMED_LINES.get(r.line.lower())
		if not new_name:
			continue
		if new_name.lower() in names:
			removed.append(r)  # the new line is there already
		else:
			r.line = new_name
	kept = [r for r in existing if r not in removed]
	by_key = {(r.line.lower(), r.position or ""): r for r in kept}
	rows, added, used = [], 0, set()
	for line in STANDARD_LINES:
		row = by_key.get((line[1].lower(), line[7] or ""))
		if row:
			row.category = line[0]
			used.add(row.name)
			rows.append(row)
		else:
			rows.append(frappe._dict(standard_row(*line)))
			added += 1
	for row in kept:
		if row.name in used:
			continue
		if row.category == "Extras":
			row.category = "Other rooms"
		# after the last line of its category
		at = max((i for i, r in enumerate(rows) if r.category == row.category), default=len(rows) - 1) + 1
		rows.insert(at, row)
	doc.set("lines", [])
	for row in rows:
		values = row.as_dict() if isinstance(row, Document) else dict(row)
		values.pop("idx", None)  # numbered again in the new order
		doc.append("lines", values)
	doc.save()
	frappe.db.commit()
	return {"added": added, "removed": [r.line for r in removed], "lines": len(doc.lines)}


def apply_standard_settings(template: str) -> int:
	"""Give an existing template's standard lines (matched by line name) the standard factory, quantity
	and appliance settings; other lines are left as they are. Returns how many lines changed."""
	doc = frappe.get_doc("Spec Template", template)
	changed = 0
	for row in doc.lines:
		settings = standard_settings(row.category, row.line, row.kind)
		if row.line not in {line for _c, line, *_rest in STANDARD_LINES}:
			continue
		if any((row.get(k) or 0) != (v or 0) for k, v in settings.items()):
			row.update(settings)
			changed += 1
	if changed:
		doc.save()
	return changed
