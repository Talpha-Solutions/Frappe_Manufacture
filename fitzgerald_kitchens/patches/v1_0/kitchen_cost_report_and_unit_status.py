# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Production Cost Summary is replaced by Kitchen Cost vs Budget: the old report is removed and sidebar links
moved to the new one. Units are moved on to In Production / Delivered from their fitted units, which nothing
did before."""

import frappe

OLD, NEW = "Production Cost Summary", "Kitchen Cost vs Budget"


def execute():
	frappe.reload_doc("fitzgerald_kitchens", "report", "kitchen_cost_vs_budget")
	if frappe.db.exists("Report", OLD):
		frappe.delete_doc("Report", OLD, force=True, ignore_permissions=True)
	if frappe.db.table_exists("Workspace Sidebar Item"):
		frappe.db.sql("update `tabWorkspace Sidebar Item` set link_to = %s where link_to = %s", (NEW, OLD))
		frappe.db.sql("update `tabWorkspace Sidebar Item` set label = %s where label = %s", (NEW, OLD))
	if frappe.db.table_exists("Workspace Link"):
		frappe.db.sql("update `tabWorkspace Link` set link_to = %s where link_to = %s", (NEW, OLD))

	from fitzgerald_kitchens.manufacturing.kitchen_production import advance_unit_status

	for project in frappe.get_all("Project", filters={"fk_unit": ["is", "set"], "status": ["!=", "Cancelled"]}, pluck="name"):
		advance_unit_status(project)
