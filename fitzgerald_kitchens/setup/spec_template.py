# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The starting Spec Template: the client's spec sheet categories and lines (their scheduler's Spec
Template, 2026-11). Made once, when a site has no Spec Template at all, so edits to it are kept; it isn't
a fixture for the same reason."""

import frappe

STANDARD_SPEC_TEMPLATE = "FK Standard"

M, G, A = "Material", "Goods for Resale", "Attribute"

# (category, line, kind, picks from: Item Group, CV role, applies to, attribute type)
STANDARD_LINES = [
	("Kitchen", "Kitchen carcass", M, "Carcass", "Carcass", "All", None),
	("Kitchen", "Door type", M, "Doors", "Door", "All", None),
	("Kitchen", "Door colour", M, "Door colour", "Door", "All", None),
	("Kitchen", "Handle / knob", M, "Handles", "Pull", "All", None),
	("Kitchen", "Wall unit colour", M, "Door colour", "Door", "Wall", None),
	("Kitchen", "Base / tall unit colour", M, "Base / tall colour", "Door", "Base & Tall", None),
	("Accessories", "Sink", G, "Sinks", None, "All", None),
	("Accessories", "Sink width", A, None, None, "All", "Text"),
	("Accessories", "Tap", G, "Taps", None, "All", None),
	("Accessories", "Bin", G, "Bin", None, "All", None),
	("Accessories", "Cutlery insert", G, "Cutlery insert", None, "All", None),
	("Accessories", "Canopy fan", G, "Fans", None, "All", None),
	("Accessories", "Backsplash", M, "Backsplash", "Backsplash", "All", None),
	("Accessories", "Vent", G, "Vent", None, "All", None),
	("Accessories", "Flow restrictor", G, "Flow restrictor", None, "All", None),
	("Worktop", "Worktop type", M, None, "Worktop", "All", None),
	("Worktop", "Worktop colour", M, "Worktop colour", "Worktop", "All", None),
	("Worktop", "Upstand", M, "Upstand", "Upstand", "All", None),
	("Appliances", "Hob", G, "Hob", None, "All", None),
	("Appliances", "Oven", G, "Oven", None, "All", None),
	("Appliances", "Microwave", G, "Microwave", None, "All", None),
	("Appliances", "Fridge / freezer", G, "Fridge / freezer", None, "All", None),
	("Appliances", "Dishwasher", G, "Dishwasher", None, "All", None),
	("Appliances", "Washing machine", G, "Washing machine", None, "All", None),
	("Appliances", "Dryer", G, "Dryer", None, "All", None),
	("Appliances", "Washer / dryer combi", G, "Washer / dryer combi", None, "All", None),
	("Appliances", "Wine cooler", G, None, None, "All", None),
	("Wardrobe", "Wardrobe carcass", M, "Robe carcass", "Carcass", "All", None),
	("Wardrobe", "Wardrobe door type", M, "Doors", "Door", "All", None),
	("Wardrobe", "Wardrobe door colour", M, "Robe door", "Door", "All", None),
	("Wardrobe", "Wardrobe gables", M, None, "Gable", "All", None),
	("Wardrobe", "Wardrobe handles", M, "Handles", "Pull", "All", None),
	("Utility", "Utility worktop", M, "Utility worktop", "Worktop", "All", None),
	("Utility", "Utility upstand", M, "Utility upstand", "Upstand", "All", None),
	("Utility", "Utility unit", M, "Utility unit", "Carcass", "All", None),
	("Extras", "Island unit", M, "Island unit", "Panel", "Island", None),
	("Extras", "Pantry", M, "Pantry", "Carcass", "All", None),
	("Extras", "Bathroom", A, None, None, "All", "Yes/No"),
	("Extras", "Work-from-home desk", A, None, None, "All", "Yes/No"),
]

QTY_LABEL = {"Wardrobe": "per wardrobe", "Utility": "per utility"}


def ensure_standard_spec_template():
	if not frappe.db.table_exists("Spec Template") or frappe.db.count("Spec Template"):
		return
	doc = frappe.new_doc("Spec Template")
	doc.template_name = STANDARD_SPEC_TEMPLATE
	doc.description = "The client's spec sheet categories and lines. Picks From points at the Item Group each line's Item is chosen from."
	for category, line, kind, item_group, cv_role, applies_to, attribute_type in STANDARD_LINES:
		doc.append("lines", {
			"category": category,
			"line": line,
			"kind": kind,
			# a group this site doesn't have is left blank, for the client to pick
			"item_group": item_group if item_group and frappe.db.exists("Item Group", item_group) else None,
			"attribute_type": attribute_type,
			"qty_label": None if kind == A else QTY_LABEL.get(category, "per kitchen"),
			"default_qty": 1 if kind == G else None,
			"applies_to": applies_to,
			"cv_role": cv_role,
			"show_to_factory": 1,
		})
	doc.insert(ignore_permissions=True)
