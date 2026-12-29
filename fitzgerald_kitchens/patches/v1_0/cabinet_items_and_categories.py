# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Drawings imported from a Material Summary called most cabinets "Other" (the sheet names them by code: B40,
WH900...), so Cabinet Assembly missed them; and no cabinet had an Item. Their cabinet rows are categorised again
by name and size, each cabinet and piece gets its Item (utils/cabinet_items.py), and the Delivery Manifests made
from them are remade (their labels keep their codes)."""

import frappe

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_summary_import import classify
from fitzgerald_kitchens.fitzgerald_kitchens.utils.cabinet_items import ensure_cabinet_items
from fitzgerald_kitchens.fitzgerald_kitchens.utils.delivery_manifest import build_delivery_manifest


def execute():
	for job, export_file in frappe.get_all("Cabinet Vision Job", fields=["name", "export_file"], as_list=True):
		if (export_file or "").lower().endswith(".xlsx"):
			for c in frappe.get_all("Cabinet Vision Job Cabinet", filters={"parent": job, "parenttype": "Cabinet Vision Job"},
			                        fields=["name", "cabinet_name", "room", "width_mm", "height_mm", "depth_mm", "category", "cabinet_type"]):
				category, cabinet_type = classify(c.cabinet_name, c.width_mm, c.height_mm, c.depth_mm, c.room)
				if (category, cabinet_type) != (c.category, c.cabinet_type):
					frappe.db.set_value("Cabinet Vision Job Cabinet", c.name, {"category": category, "cabinet_type": cabinet_type}, update_modified=False)
		ensure_cabinet_items(job)
	for dm in frappe.get_all("Delivery Manifest", fields=["project", "cabinet_vision_job", "fitted_unit_type"]):
		if dm.project and dm.cabinet_vision_job and frappe.db.exists("Cabinet Vision Job", dm.cabinet_vision_job):
			build_delivery_manifest(dm.project, dm.cabinet_vision_job, dm.fitted_unit_type)
