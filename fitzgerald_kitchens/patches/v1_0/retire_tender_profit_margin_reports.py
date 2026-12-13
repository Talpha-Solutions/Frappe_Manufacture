import frappe

REPORTS = ("Project Tender Profit Margin", "All Sites Tender Profit Margin")


def execute():
	"""The tender profit margin reports are retired: they read the old tender price fields, which the Pre
	Production Plan flow's projects never have. Their code is gone; this removes their Report records."""
	for report in REPORTS:
		frappe.delete_doc("Report", report, force=True, ignore_missing=True, ignore_permissions=True)
