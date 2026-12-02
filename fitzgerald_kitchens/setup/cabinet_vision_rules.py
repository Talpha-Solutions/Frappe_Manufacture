# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Starting rules for turning a Cabinet Vision job into a unit's requirement (Cabinet Vision Settings),
from the Material Summaries the client shared (Greenpark, Kilternan Mews, Marmalade Lane, Doyles
Corner). Set once, while the settings have no rules, so edits to them are kept."""

import frappe

# room name in Cabinet Vision -> spec sheet category; the first match wins, so the bedroom / robe
# accessories come before the kitchen's
ROOM_RULES = [
	("*Robe*", "Wardrobe"),
	("*Bedroom*", "Wardrobe"),
	("*Wardrobe*", "Wardrobe"),
	("*Utility*", "Utility"),
	("*WFH*", "Extras"),
	("*Office*", "Extras"),
	("*Pantry*", "Extras"),
	("Kit*", "Kitchen"),  # also "Kithen Accessories"
	("*Island*", "Kitchen"),
	("*Accessories*", "Kitchen"),
]

# (material pattern, only in category, only of type, action, spec line)
MATERIAL_RULES = [
	("*Hinge Plate*", None, None, "Standard Item", None),
	("*Hinge*", None, None, "Standard Item", None),
	("*Runner*", None, None, "Standard Item", None),
	("*DTW*", None, None, "Standard Item", None),
	("*Grass(*", None, None, "Standard Item", None),
	("*Bottom Mount*", None, None, "Standard Item", None),
	("*Legs*", None, None, "Standard Item", None),
	("*Knob*", "Wardrobe", None, "Spec Line", "Wardrobe handles"),
	("*Handle*", "Wardrobe", None, "Spec Line", "Wardrobe handles"),
	("*Knob*", None, None, "Spec Line", "Handle / knob"),
	("*Handle*", None, None, "Spec Line", "Handle / knob"),
	("PVC*", None, None, "Edging", None),
	("*Edg*", None, None, "Edging", None),
	("9mm*", None, None, "Standard Item", None),  # backs and drawer bottoms
	("*HIDROFUGO*", None, None, "Standard Item", None),  # moisture-resistant board
	("MFC*", None, None, "Standard Item", None),
	("*Foil*", "Kitchen", None, "Spec Line", "Door colour"),
	("*Paint Grade*", "Kitchen", None, "Spec Line", "Door colour"),
	("*Foil*", "Utility", None, "Spec Line", "Utility unit"),
	("*", "Kitchen", "Sheet", "Spec Line", "Kitchen carcass"),
	("*", "Wardrobe", "Sheet", "Spec Line", "Wardrobe carcass"),
	("*", "Utility", "Sheet", "Spec Line", "Utility unit"),
	("*", "Extras", "Sheet", "Spec Line", "Kitchen carcass"),
]


def ensure_cabinet_vision_rules():
	if not frappe.db.table_exists("Cabinet Vision Room Rule"):
		return
	settings = frappe.get_single("Cabinet Vision Settings")
	if settings.room_rules or settings.material_rules:
		return
	for pattern, category in ROOM_RULES:
		settings.append("room_rules", {"room_pattern": pattern, "category": category})
	for pattern, category, material_type, action, spec_line in MATERIAL_RULES:
		settings.append("material_rules", {"material_pattern": pattern, "category": category, "material_type": material_type,
		                                   "action": action, "spec_line": spec_line})
	settings.flags.ignore_permissions = True
	settings.save()
