import frappe


def execute():
	"""The Spec Sheet's Changes table is gone (its revision is set by hand now), so its child doctype
	Spec Sheet Change, and any rows it had, are deleted."""
	if frappe.db.exists("DocType", "Spec Sheet Change"):
		frappe.delete_doc("DocType", "Spec Sheet Change", force=True, ignore_missing=True)
