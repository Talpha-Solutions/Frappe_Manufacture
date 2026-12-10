# The Tendering sidebar is the module's "Pre Production" Sidebar now (fitzgerald_kitchens/sidebar).
# Frappe's move to per-module sidebars copied the old workspace_sidebar fixture into each site as a
# "Tendering" Sidebar of its own; with the module's sidebar in place, that copy is a duplicate.

import frappe


def execute():
	if not frappe.db.exists("Sidebar", "Pre Production"):
		return
	if frappe.db.exists("Sidebar", "Tendering") and not frappe.db.get_value("Sidebar", "Tendering", "standard"):
		frappe.delete_doc("Sidebar", "Tendering", force=True, ignore_permissions=True)
