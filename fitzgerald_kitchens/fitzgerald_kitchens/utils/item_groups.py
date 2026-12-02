# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint


def item_in_group(item: str, item_group: str) -> bool:
	"""Whether the Item is in the Item Group or one under it."""
	group = frappe.db.get_value("Item", item, "item_group")
	if not group:
		return False
	if group == item_group:
		return True
	bounds = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	lft = frappe.db.get_value("Item Group", group, "lft")
	return bool(bounds and lft and bounds.lft < cint(lft) < bounds.rgt)
