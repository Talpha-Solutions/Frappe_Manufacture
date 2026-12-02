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

# as on the client's spec sheet: the factory doesn't see the accessories, the appliances, the utility
# worktop and upstand, or the bathroom / desk questions
NOT_SHOWN_TO_FACTORY = {"Utility worktop", "Utility upstand", "Bathroom", "Work-from-home desk"}
NOT_SHOWN_CATEGORIES = {"Accessories", "Appliances"}
# only the handles are counted on the sheet
QTY_LABELS = {"Handle / knob": "per kitchen", "Wardrobe handles": "per wardrobe"}
# the appliances list their model number and energy rating
APPLIANCE_CATEGORY = "Appliances"


def standard_settings(category: str, line: str, kind: str) -> dict:
	"""How a standard line behaves on the sheet: shown to the factory, counted, an appliance."""
	return {
		"show_to_factory": 0 if category in NOT_SHOWN_CATEGORIES or line in NOT_SHOWN_TO_FACTORY else 1,
		"qty_label": QTY_LABELS.get(line) if kind != A else None,
		"default_qty": None,
		"appliance_details": 1 if category == APPLIANCE_CATEGORY and kind != A else 0,
	}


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
			"applies_to": applies_to,
			"cv_role": cv_role,
			**standard_settings(category, line, kind),
		})
	doc.insert(ignore_permissions=True)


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
