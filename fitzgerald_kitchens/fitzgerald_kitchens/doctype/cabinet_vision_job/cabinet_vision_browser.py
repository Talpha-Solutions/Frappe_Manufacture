# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The Cabinet Vision Browser: the tree view of a job (/app/cabinet-vision-job/view/tree).

Job → Room → Cabinet. A cabinet's panel shows all of it: its size, material take-off (where the
Items are set), doors, drawers, accessories and parts.

Everything comes from the job's own tables. A cabinet is known by its CV cabinet ID within the job,
and its parts / doors / drawers / accessories are the job's rows carrying that ID.

Every node's value is "<kind>::<key>[::<key>]" so values are unique across the tree, and
get_node_detail() returns what the right-hand panel shows for whichever node is clicked.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, sbool

SEP = "::"
NO_ROOM = "(No room)"
NO_MATERIAL = "(No material)"
JOB = "Cabinet Vision Job"
ROW_DOCTYPES = {
	"part": "Cabinet Vision Part",
	"door": "Cabinet Vision Door",
	"drawer": "Cabinet Vision Drawer",
	"accessory": "Cabinet Vision Accessory",
}
CABINET_FIELDS = [
	"cabinet_name", "description", "cabinet_type", "category", "by_others", "room",
	"width_mm", "height_mm", "depth_mm", "part_count", "door_count", "drawer_count", "cv_cabinet_id",
]


def _value(*parts) -> str:
	return SEP.join(str(p) for p in parts)


def _split(value: str) -> list[str]:
	return (value or "").split(SEP)


def _check_job(job: str):
	if not job or not frappe.db.exists("Cabinet Vision Job", job):
		return False
	frappe.has_permission("Cabinet Vision Job", "read", doc=job, throw=True)
	return True


def _cabinets(job: str) -> list:
	return frappe.get_all(
		"Cabinet Vision Job Cabinet", filters={"parent": job, "parenttype": JOB}, fields=CABINET_FIELDS, order_by="idx"
	)


def _cabinet(job: str, cabinet) -> dict:
	row = frappe.get_all(
		"Cabinet Vision Job Cabinet",
		filters={"parent": job, "parenttype": JOB, "cv_cabinet_id": cint(cabinet)},
		fields=["*"],
		limit=1,
	)
	return row[0] if row else frappe._dict()


def _rows(doctype: str, job: str, cabinet, fields=None) -> list:
	"""The job's rows of one of the cabinet tables that belong to the cabinet."""
	return frappe.get_all(
		doctype,
		filters={"parent": job, "parenttype": JOB, "cv_cabinet_id": cint(cabinet)},
		fields=fields or ["*"],
		order_by="idx",
	)


MATERIAL_FIELDS = ["room", "material_name", "material_type", "unit_of_issue", "item", "part_count", "area_m2",
                   "length_m", "net_qty", "qty"]


def _material_rows(job: str, room: str | None = None) -> list:
	"""The job's material rows, or one room's (NO_ROOM: the rows with no room)."""
	filters = {"parent": job, "parenttype": JOB}
	if room == NO_ROOM:
		filters["room"] = ["is", "not set"]
	elif room:
		filters["room"] = room
	return frappe.get_all("Cabinet Vision Job Material", filters=filters, fields=MATERIAL_FIELDS, order_by="idx")


def _job_materials(job: str, room: str | None) -> dict:
	"""The job's material rows by material name (what parts, doors, drawers and moldings refer to), for a
	room: its own row where it has one, else the material's row with no room."""
	out = {}
	for m in _material_rows(job):
		if (m.room or None) == (room or None) or (not m.room and m.material_name not in out):
			out[m.material_name] = m
	return out


def _takeoff_row(m) -> dict:
	# "mappable": the row is a Materials row, so an Item can be set on it (see set_material_item)
	return {**{k: m.get(k) for k in MATERIAL_FIELDS}, "mappable": 1}


def _size(row) -> str:
	dims = [flt(row.get(k)) for k in ("width_mm", "height_mm", "depth_mm") if row.get(k) is not None]
	return " × ".join(f"{d:g}" for d in (round(x) for x in dims))


# ------------------------------------------------------------------------------------------- tree


@frappe.whitelist()
def get_children(doctype=None, parent=None, is_root=False, job=None, **kwargs):
	is_root = sbool(is_root)
	job = job or (parent if is_root else None)
	if not _check_job(job):
		return []

	if is_root or parent == job:
		return _room_nodes(job)

	kind, *keys = _split(parent)
	if kind == "room":
		return _cabinet_nodes(job, keys[0])
	return []


def _room_nodes(job: str) -> list[dict]:
	counts = defaultdict(int)
	for c in _cabinets(job):
		counts[c.room or NO_ROOM] += 1
	rooms = [r.room_name for r in frappe.get_all(
		"Cabinet Vision Room", filters={"parent": job, "parenttype": JOB},
		fields=["room_name"], order_by="idx")]
	for room in counts:
		if room not in rooms:
			rooms.append(room)
	return [
		{"value": _value("room", room), "title": room, "badge": _("{0} cabinets").format(counts.get(room, 0)),
		 "kind": "room", "expandable": 1 if counts.get(room) else 0}
		for room in rooms
	]


def _cabinet_nodes(job: str, room: str) -> list[dict]:
	out = []
	for c in _cabinets(job):
		if (c.room or NO_ROOM) != room:
			continue
		out.append(
			{
				"value": _value("cab", c.cv_cabinet_id),
				"title": c.cabinet_name or str(c.cv_cabinet_id),
				"badge": _size(c),
				"by_others": c.by_others,
				"kind": "cabinet",
				"cabinet": c.cv_cabinet_id,
				"expandable": 0,
			}
		)
	return out


def _cabinet_parts(job: str, cabinet) -> list:
	return _rows(
		ROW_DOCTYPES["part"],
		job,
		cabinet,
		["name", "description", "material", "width_mm", "length_mm", "area_m2", "edge_band",
		 "banding", "is_hardware", "width_in", "length_in", "barcode", "door_id", "drawer_id", "rollout_id"],
	)


# ------------------------------------------------------------------------------------------- panel


@frappe.whitelist()
def get_node_detail(job: str, value: str) -> dict:
	"""What the right-hand panel shows for a node."""
	if not _check_job(job):
		return {}
	kind, *keys = _split(value)
	if kind == "room":
		return _room_detail(job, keys[0])
	if kind == "cab":
		return _cabinet_detail(job, keys[0])
	return _job_detail(job)


def _job_detail(job: str) -> dict:
	doc = frappe.get_doc(JOB, job)
	cabinets = _cabinets(job)
	return {
		"kind": "job",
		"name": doc.name,
		"title": doc.job_name,
		"subtitle": " · ".join(x for x in (doc.job_number, doc.designer, doc.customer) if x),
		"cards": [
			{"label": _("Rooms"), "value": len(doc.rooms)},
			{"label": _("Cabinets"), "value": len(cabinets)},
			{"label": _("Parts"), "value": doc.part_count},
			{"label": _("Materials"), "value": len(doc.materials)},
		],
		"takeoff": [_takeoff_row(m) for m in doc.materials],
		"moldings": [{"style": m.style, "length_m": m.lineal_m, "miters": m.miters} for m in doc.moldings],
	}


def _room_detail(job: str, room: str) -> dict:
	row = frappe.get_all(
		"Cabinet Vision Room", filters={"parent": job, "room_name": room}, fields=["*"], limit=1
	)
	row = row[0] if row else {}
	specs = [
		(_("Construction"), row.get("construction")),
		(_("Carcass"), row.get("base_cabinet_material")),
		(_("Base doors"), " / ".join(x for x in (row.get("base_door_name"), row.get("base_door_material")) if x)),
		(_("Wall doors"), " / ".join(x for x in (row.get("wall_door_name"), row.get("wall_door_material")) if x)),
		(_("Drawer fronts"), " / ".join(x for x in (row.get("drawer_front_name"), row.get("drawer_front_material")) if x)),
		(_("Drawer boxes"), row.get("drawer_box_material")),
		(_("Hinges"), row.get("hinge_material")),
		(_("Runners"), row.get("guide_material")),
		(_("Pulls"), row.get("pull_material")),
		(_("Worktop"), row.get("countertop_material")),
	]
	cabinets = [c for c in _cabinets(job) if (c.room or NO_ROOM) == room]
	return {
		"kind": "room",
		"title": room,
		"subtitle": _("{0} cabinets").format(len(cabinets)),
		"specs": [{"label": k, "value": v} for k, v in specs if v and v != "None"],
		"cabinets": [_cabinet_row(c) for c in cabinets],
		"takeoff": [_takeoff_row(m) for m in _material_rows(job, room)],
	}


def _cabinet_row(c) -> dict:
	return {
		"cabinet_name": c.cabinet_name or str(c.cv_cabinet_id),
		"size": _size(c),
		"part_count": c.part_count,
		"by_others": c.by_others,
	}


def _takeoff(job: str, room: str | None, parts) -> list[dict]:
	"""A cabinet's take-off from its parts, with each material's type and Item for the cabinet's room."""
	mats = _job_materials(job, room)
	totals = defaultdict(lambda: {"part_count": 0, "area_m2": 0.0, "length_m": 0.0, "qty": 0})
	for p in parts:
		t = totals[p.material or ""]
		t["part_count"] += 1
		m = mats.get(p.material)
		if p.is_hardware:
			t["qty"] += 1
		elif m and m.material_type == "Edge Banding":
			t["length_m"] += flt(p.length_mm) / 1000
		else:
			t["area_m2"] += flt(p.area_m2)
	out = []
	for material, t in totals.items():
		m = mats.get(material)
		out.append(
			{
				"material_name": material or _(NO_MATERIAL),
				"material_type": m.material_type if m else "",
				"item": m.item if m else None,
				# the Materials row the Item comes from: the cabinet room's, else the material's row with no room
				"room": m.room if m else None,
				"mappable": 1 if m else 0,
				"part_count": t["part_count"],
				"area_m2": round(t["area_m2"], 3),
				"length_m": round(t["length_m"], 2),
				"qty": t["qty"],
			}
		)
	out.sort(key=lambda r: (-r["area_m2"], -r["length_m"], -r["qty"]))
	return out


def _cabinet_detail(job: str, cabinet) -> dict:
	cab = _cabinet(job, cabinet)
	if not cab:
		return {}
	parts = _cabinet_parts(job, cabinet)
	doors = _rows(ROW_DOCTYPES["door"], job, cabinet, ["door_name", "width_mm", "height_mm", "hinge_side"])
	drawers = _rows(ROW_DOCTYPES["drawer"], job, cabinet, ["kind", "drawer_name", "width_mm", "height_mm", "depth_mm"])
	accessories = _rows(ROW_DOCTYPES["accessory"], job, cabinet, ["accessory", "qty"])
	return {
		"kind": "cabinet",
		"title": cab.cabinet_name,
		"subtitle": " · ".join(x for x in (cab.cabinet_type, cab.category, cab.room, cab.description) if x),
		"by_others": cab.by_others,
		"width_mm": cab.width_mm,
		"height_mm": cab.height_mm,
		"depth_mm": cab.depth_mm,
		"specs": [
			{"label": _("Size (W × H × D)"), "value": f"{_size(cab)} mm"},
			{"label": _("Left end"), "value": cab.left_end},
			{"label": _("Right end"), "value": cab.right_end},
			{"label": _("Back"), "value": cab.back},
			{"label": _("Height off floor"), "value": f"{round(flt(cab.elevation_in) * 25.4):g} mm" if cab.elevation_in else None},
			{"label": _("Item"), "value": cab.item},
			{"label": _("BOM"), "value": cab.bom},
		],
		"cards": [
			{"label": _("Parts"), "value": len(parts)},
			{"label": _("Doors & fronts"), "value": len(doors)},
			{"label": _("Drawers & roll-outs"), "value": len(drawers)},
			{"label": _("Accessories"), "value": len(accessories)},
		],
		"doors": [{"name": d.door_name, "size": _size(d), "hinge_side": d.hinge_side if d.hinge_side in ("L", "R") else ""} for d in doors],
		"drawers": [{"kind": d.kind, "name": d.drawer_name, "size": _size(d)} for d in drawers],
		"accessories": [{"name": a.accessory, "qty": a.qty} for a in accessories],
		"takeoff": _takeoff(job, cab.room, parts),
		"parts": [
			{"description": p.description, "material": p.material, "w": flt(p.width_mm), "l": flt(p.length_mm),
			 "area_m2": flt(p.area_m2), "edge_band": p.edge_band, "is_hardware": p.is_hardware}
			for p in sorted(parts, key=lambda p: (p.material or "", p.description or ""))
		],
	}


# ------------------------------------------------------------------------------------------- mapping


@frappe.whitelist()
def set_material_item(job: str, material_name: str, room: str | None = None, item: str | None = None, all_rooms=0) -> int:
	"""Set (or clear) the ERPNext Item a placeholder material stands for: on its row for the room, or on
	its rows in every room. Saved through the job, as editing its Materials table would. Returns the rows set."""
	doc = frappe.get_doc(JOB, job)
	doc.check_permission("write")
	all_rooms = sbool(all_rooms)
	rows = [
		m for m in doc.materials
		if m.material_name == material_name and (all_rooms or (m.room or "") == (room or ""))
	]
	if not rows:
		frappe.throw(_("{0} isn't one of this job's materials{1}.").format(
			frappe.bold(material_name), "" if all_rooms or not room else _(" in {0}").format(frappe.bold(room))
		))
	for m in rows:
		m.item = item or None
	doc.save()
	return len(rows)
