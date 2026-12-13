# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""A unit project's Delivery Manifest, from the unit's own Cabinet Vision drawing: every cabinet, panel, filler,
plinth, worktop, appliance and bag of fittings in the rooms mapped to the project's fitted unit, one line (and
one label) each. Rebuilding it after a new drawing keeps the label codes of the items still there, so labels
already printed (and scanned) stay good."""

import frappe
from frappe.utils import cint, flt

# a room with no fitted unit set falls to the project type's spec category
SPEC_CATEGORY = {"Kitchen": "Kitchen", "Robe": "Wardrobe", "Utility": "Utility", "Vanity Unit": "Vanity", "Pantry": "Pantry"}


def delivery_manifest_for(project: str | None) -> str | None:
	return frappe.db.get_value("Delivery Manifest", {"project": project}, "name") if project else None


def _is_accessories(room: str | None) -> bool:
	return "accessor" in (room or "").lower()


def _size(c) -> str:
	dims = [flt(c.width_mm), flt(c.height_mm), flt(c.depth_mm)]
	return " × ".join(f"{d:g}" for d in dims) if any(dims) else ""


def build_delivery_manifest(project: str, cabinet_vision_job: str | None, fitted_unit_type: str | None) -> str | None:
	"""Make or remake a project's Delivery Manifest from a Cabinet Vision job. Returns its name, or None when the
	job has nothing for the project's fitted unit."""
	if not (project and cabinet_vision_job):
		return None
	project_type, unit = frappe.db.get_value("Project", project, ["project_type", "fk_unit"]) or (None, None)
	rooms = frappe.get_all("Cabinet Vision Room", filters={"parent": cabinet_vision_job, "parenttype": "Cabinet Vision Job"},
	                       fields=["room_name", "fitted_unit_type", "spec_category", "room_number", "idx"], order_by="idx")
	# the room's own items first, then its accessories ("Kitchen", then "Kitchen Accessories")
	room_order = {r.room_name: (_is_accessories(r.room_name), cint(r.room_number) or cint(r.idx)) for r in rooms}
	if fitted_unit_type and any(r.fitted_unit_type for r in rooms):
		wanted = {r.room_name for r in rooms if r.fitted_unit_type == fitted_unit_type}
	else:
		wanted = {r.room_name for r in rooms if not r.fitted_unit_type and r.spec_category == SPEC_CATEGORY.get(project_type)}
	cabinets = [c for c in frappe.get_all(
		"Cabinet Vision Job Cabinet", filters={"parent": cabinet_vision_job, "parenttype": "Cabinet Vision Job"},
		fields=["cabinet_name", "description", "room", "category", "cabinet_type", "width_mm", "height_mm", "depth_mm",
		        "qty", "by_others", "item", "cv_cabinet_id", "idx"], order_by="idx")
		if c.room in wanted and not cint(c.by_others)]
	cabinets.sort(key=lambda c: (room_order.get(c.room, (True, 999)), c.idx))
	name = delivery_manifest_for(project)
	if not cabinets and not name:
		return None

	doc = frappe.get_doc("Delivery Manifest", name) if name else frappe.new_doc("Delivery Manifest")
	# a label already given to an item keeps its code: matched by Cabinet Vision's id, room and copy
	kept = {(cint(l.cv_cabinet_id), l.room, cint(l.copy_no), l.description): l.label_code for l in doc.get("lines", [])}
	taken = [cint(code.rsplit("-", 1)[-1]) for code in kept.values() if code and code.rsplit("-", 1)[-1].isdigit()]
	next_no = max(taken, default=0) + 1
	lines = []
	for c in cabinets:
		label = (c.cabinet_name or c.description or "").strip() or f"Cabinet {c.cv_cabinet_id}"
		for copy_no in range(1, max(cint(c.qty), 1) + 1):
			code = kept.get((cint(c.cv_cabinet_id), c.room, copy_no, label))
			if not code:
				code = f"{project}-{next_no:03d}"
				next_no += 1
			lines.append({"label_code": code, "description": label, "room": c.room, "category": c.category,
			              # accessory lines (appliances, bags of fittings) carry placeholder sizes in Cabinet Vision
			              "cabinet_type": c.cabinet_type, "size": "" if _is_accessories(c.room) else _size(c), "item": c.item, "cv_cabinet_id": c.cv_cabinet_id,
			              "copy_no": copy_no})
	doc.update({"project": project, "unit": unit, "cabinet_vision_job": cabinet_vision_job, "fitted_unit_type": fitted_unit_type,
	            "title": frappe.db.get_value("Project", project, "project_name") or project})
	doc.set("lines", lines)
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def build_from_final_manifest(project: str, final_manifest: str | None) -> str | None:
	"""A project's Delivery Manifest from the unit's final manifest's Cabinet Vision job."""
	if not final_manifest:
		return None
	job, fitted = frappe.db.get_value("Pre Production Manifest", final_manifest, ["cabinet_vision_job", "fitted_unit_type"]) or (None, None)
	return build_delivery_manifest(project, job, fitted)


def delivery_label_rows(project: str) -> list[dict] | None:
	"""The project's labels from its Delivery Manifest, or None when it hasn't one (labels then come from its
	material manifest, as before)."""
	name = delivery_manifest_for(project)
	if not name:
		return None
	return [
		{"item_instance_code": l.label_code, "item_code": l.item or None, "item_name": l.description, "room": l.room,
		 "category": l.category, "size": l.size, "sequence": l.idx, "manifest": name}
		for l in frappe.get_all("Delivery Manifest Line", filters={"parent": name, "parenttype": "Delivery Manifest"},
		                        fields=["label_code", "item", "description", "room", "category", "size", "idx"], order_by="idx")
		if l.label_code
	]
