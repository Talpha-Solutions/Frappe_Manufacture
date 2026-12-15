# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

from __future__ import annotations

import base64
import zipfile
from io import BytesIO

import frappe
from frappe import _
from frappe.utils import cint, flt

from fitzgerald_kitchens.fitzgerald_kitchens.utils.delivery_manifest import delivery_label_rows
from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import check_final_manifest, final_manifest_pending
from fitzgerald_kitchens.fitzgerald_kitchens.utils.qr_codes import generate_qr_png_bytes


def slug_item_code(item_code: str) -> str:
	slug = frappe.scrub(item_code or "").replace("_", "-").upper()
	return slug or "ITEM"


def _item_name_map(item_codes: set[str]) -> dict[str, str]:
	if not item_codes:
		return {}

	return {
		row.name: row.item_name
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", list(item_codes)]},
			fields=["name", "item_name"],
		)
	}


def expand_manifest_item_instances(project: str, manifest_name: str | None = None) -> list[dict]:
	"""The project's labels: one per item on its Delivery Manifest (cabinets, panels, worktops, appliances...)
	when it has one; else its material manifest's qty, one label per unit of qty, as before."""
	if not manifest_name:
		rows = delivery_label_rows(project)
		if rows is not None:
			return rows
		manifest_name = frappe.db.get_value("Project", project, "fk_effective_manifest")

	if not manifest_name:
		return []

	if not frappe.db.exists("Manifest", manifest_name):
		return []

	manifest = frappe.get_doc("Manifest", manifest_name)
	counters: dict[str, int] = {}
	rows: list[dict] = []

	for line in manifest.items:
		if not line.item_code:
			continue
		if not cint(line.include_in_qr_labels if line.include_in_qr_labels is not None else 1):
			continue

		qty = max(cint(flt(line.qty or 1)), 1)
		for _ in range(qty):
			counters[line.item_code] = counters.get(line.item_code, 0) + 1
			sequence = counters[line.item_code]
			item_instance_code = f"{project}-{slug_item_code(line.item_code)}-{sequence:04d}"
			rows.append(
				{
					"item_instance_code": item_instance_code,
					"item_code": line.item_code,
					"room": line.room,
					"sequence": sequence,
					"manifest": manifest_name,
				}
			)

	item_names = _item_name_map({row["item_code"] for row in rows})
	for row in rows:
		row["item_name"] = item_names.get(row["item_code"]) or row["item_code"]

	return rows


@frappe.whitelist()
def get_project_qr_label_data(project: str) -> dict:
	"""Return manifest item instances and QR previews for the Download QR tab."""
	frappe.has_permission("Project", "read", project, throw=True)

	manifest_name = frappe.db.get_value("Project", project, "fk_effective_manifest")
	# no labels from the estimate: the tab says it's waiting for the final drawing
	if final_manifest_pending(project):
		return {"project": project, "manifest": manifest_name, "count": 0, "rows": [], "pending_final": True}
	rows = expand_manifest_item_instances(project)
	if rows:
		manifest_name = rows[0].get("manifest") or manifest_name

	for row in rows:
		png = generate_qr_png_bytes(row["item_instance_code"])
		row["qr_base64"] = base64.b64encode(png).decode("ascii")

	return {
		"project": project,
		"manifest": manifest_name,
		"count": len(rows),
		"rows": rows,
	}


@frappe.whitelist()
def download_project_qr_zip(project: str):
	"""Download a ZIP of QR PNG files for all manifest item instances on this project."""
	frappe.has_permission("Project", "read", project, throw=True)
	check_final_manifest(project, _("download its labels"))

	rows = expand_manifest_item_instances(project)
	if not rows:
		frappe.throw(
			_("No QR labels to download. Set Effective Manifest on the Unit tab and ensure manifest items are included in QR labels.")
		)

	buffer = BytesIO()
	with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
		for row in rows:
			code = row["item_instance_code"]
			png = generate_qr_png_bytes(code)
			archive.writestr(f"{code}.png", png)

	frappe.local.response.filename = f"{project}-qr-labels.zip"
	frappe.local.response.filecontent = buffer.getvalue()
	frappe.local.response.type = "download"


def _valid_manifest_codes(project: str) -> set[str]:
	return {row["item_instance_code"] for row in expand_manifest_item_instances(project)}


@frappe.whitelist()
def get_qr_label_png_base64(project: str, item_instance_code: str) -> dict:
	"""Return base64 PNG for one manifest label on a project."""
	frappe.has_permission("Project", "read", project, throw=True)
	check_final_manifest(project, _("print its labels"))

	code = (item_instance_code or "").strip()
	if not code or code not in _valid_manifest_codes(project):
		frappe.throw(_("QR label not found for this project"))

	png = generate_qr_png_bytes(code)
	return {
		"item_instance_code": code,
		"qr_base64": base64.b64encode(png).decode("ascii"),
	}


@frappe.whitelist()
def download_selected_qr_zip(project: str, item_instance_codes):
	"""Download a ZIP of QR PNG files for selected manifest item instances."""
	frappe.has_permission("Project", "read", project, throw=True)
	check_final_manifest(project, _("download its labels"))

	codes = frappe.parse_json(item_instance_codes)
	if isinstance(codes, str):
		codes = [codes]
	if not isinstance(codes, list) or not codes:
		frappe.throw(_("Select at least one label to download"))

	valid_codes = _valid_manifest_codes(project)
	selected = [code for code in codes if code in valid_codes]
	if not selected:
		frappe.throw(_("None of the selected labels belong to this project"))

	buffer = BytesIO()
	with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
		for code in selected:
			png = generate_qr_png_bytes(code)
			archive.writestr(f"{code}.png", png)

	frappe.local.response.filename = f"{project}-qr-selected.zip"
	frappe.local.response.filecontent = buffer.getvalue()
	frappe.local.response.type = "download"
