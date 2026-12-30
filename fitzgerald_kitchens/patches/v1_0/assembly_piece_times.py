# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Assembly scans get their time on each piece (from the maker's previous scan, counting only while the timer
ran); the scans made before this are filled in."""

import frappe


def execute():
	frappe.reload_doc("fitzgerald_kitchens", "doctype", "task_label_scan_log")
	from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.task_scan import set_piece_time

	assembly = frappe.get_all("Task", filters={"type": "Assembly"}, pluck="name")
	if not assembly:
		return
	for log in frappe.get_all("Task Label Scan Log", filters={"task": ["in", assembly], "status": "Scanned", "piece_minutes": ["in", [0, None]]},
	                          pluck="name", order_by="scan_datetime"):
		set_piece_time(log)
