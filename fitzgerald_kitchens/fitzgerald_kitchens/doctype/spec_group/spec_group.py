# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec Group: a tree of groups for the spec, like Item Group (one root, e.g. All Spec Groups; groups hold
other groups)."""

import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet, get_root_of

# the tree's root, the one standard Spec Group (like All Item Groups); the groups under it are each site's own
ROOT = "All Spec Groups"


class SpecGroup(NestedSet):
	nsm_parent_field = "parent_spec_group"

	def validate(self):
		self.spec_group_name = (self.spec_group_name or "").strip()
		# like Item Group: a group made with no parent goes under the root (the site's first group is the root).
		# Not on import: the standard groups (fixtures) bring their own parents, the root none.
		root = get_root_of("Spec Group")
		if not self.parent_spec_group and root and root != self.name and not frappe.flags.in_import:
			self.parent_spec_group = root
		if self.parent_spec_group and not frappe.db.get_value("Spec Group", self.parent_spec_group, "is_group"):
			frappe.throw(_("{0} isn't a group, so nothing can go under it: tick its Is Group first.").format(frappe.bold(self.parent_spec_group)))

	def on_update(self):
		NestedSet.on_update(self)
		self.validate_one_root()

	def on_trash(self):
		NestedSet.validate_if_child_exists(self)
		frappe.utils.nestedset.update_nsm(self)


def ensure_root():
	"""Make the root on install and migrate when the site has no Spec Groups yet; never changes it after."""
	if get_root_of("Spec Group") or frappe.db.exists("Spec Group", ROOT):
		return
	frappe.get_doc({"doctype": "Spec Group", "spec_group_name": ROOT, "is_group": 1}).insert(ignore_permissions=True)
