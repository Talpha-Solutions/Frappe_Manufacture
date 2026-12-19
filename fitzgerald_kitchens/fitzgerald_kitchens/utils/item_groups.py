# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint


def pick_filters(picks_from_type: str | None = None, picks_from: str | None = None) -> list:
	"""The Items a spec line can pick, as get_list filters: those in its Item Group, or tagged with its Spec Group
	(the group or one under it)."""
	filters = [["Item", "disabled", "=", 0]]
	if picks_from and picks_from_type == "Item Group":
		filters.append(["Item", "item_group", "descendants of (inclusive)", picks_from])
	elif picks_from and picks_from_type == "Spec Group":
		filters.append(["Item Spec Group", "spec_group", "descendants of (inclusive)", picks_from])
	return filters


def item_can_be_picked(item: str, picks_from_type: str | None, picks_from: str | None) -> bool:
	"""Whether a spec line that picks from this group can have the Item."""
	if not picks_from:
		return True
	if picks_from_type == "Spec Group":
		return item_in_spec_group(item, picks_from)
	return item_in_group(item, picks_from)


def item_in_spec_group(item: str, spec_group: str) -> bool:
	"""Whether the Item is tagged with the Spec Group or one under it."""
	bounds = frappe.db.get_value("Spec Group", spec_group, ["lft", "rgt"], as_dict=True)
	if not bounds:
		return False
	return bool(frappe.db.sql(
		"""select 1 from `tabItem Spec Group` r join `tabSpec Group` g on g.name = r.spec_group
		where r.parenttype = 'Item' and r.parent = %s and g.lft >= %s and g.rgt <= %s limit 1""",
		(item, bounds.lft, bounds.rgt)))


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
