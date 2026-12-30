# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Cabinet Assembly is removed: Assembly is scanned on the task's own Scan page (each cabinet's material entered as
it's scanned). Its page, its log doctypes (and any logs) and the Job Card time-log piece field go. Cabinet Assembly
Material stays: the scan logs keep each cabinet's material in it."""

import frappe


def execute():
	for doctype in ("Cabinet Assembly Log", "Cabinet Assembly Session"):
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, force=True, ignore_permissions=True, ignore_missing=True)
	if frappe.db.exists("Page", "cabinet-assembly"):
		frappe.delete_doc("Page", "cabinet-assembly", force=True, ignore_permissions=True, ignore_missing=True)
	if frappe.db.exists("Custom Field", "Job Card Time Log-fk_piece"):
		frappe.delete_doc("Custom Field", "Job Card Time Log-fk_piece", force=True, ignore_permissions=True)
	if frappe.db.table_exists("Workspace Sidebar Item"):
		frappe.db.sql("delete from `tabWorkspace Sidebar Item` where link_to in ('cabinet-assembly', 'Cabinet Assembly Log')")
	if frappe.db.table_exists("Workspace Link"):
		frappe.db.sql("delete from `tabWorkspace Link` where link_to in ('cabinet-assembly', 'Cabinet Assembly Log')")
