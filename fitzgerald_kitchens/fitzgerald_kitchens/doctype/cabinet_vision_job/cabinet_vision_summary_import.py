# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Import Cabinet Vision's Material Summary report (saved as .xlsx) into a Cabinet Vision Job.

The Material Summary is a page per room listing each material with its quantity before and after waste,
CV's unit of issue and the unit price. It has no cabinets or parts, so the job gets its rooms and a
Materials row per material in each room. Importing again replaces the rooms and materials with the
file's; a material keeps the ERPNext Item it had in that room.

Layout, as CV writes it (blank cells left out):
	Job Name: <name> (<second name>)
	20 November 2026
	Room: Kitchen
	S.No | MaterialName | QTY | UOI | QTY(INC.W) | UOI | Unit Price | Total Price
	1    | Grass Hinge  | 17  | Pieces | 17      | Pieces | 1        | €17.00
	...
	Material Cost: €269.80
	% | 0.05 | €13.49 | €283.29

Newer exports are plain tables instead: a Materials sheet with the room on every line and no job
name, date or prices, and a Cabinets sheet listing each room's cabinets, panels, worktops and
appliances (the job's Cabinets table). The job is named from the file.
	Materials: Room | S.No | MaterialName | QTY | UOI | QTY(INC.W) | UOI
	Cabinets:  Room | Item | Part No. | Width | Height | Depth | Catalog
"""

import io
import re
from datetime import date, datetime

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime

SOURCE = "Material Summary"
# CV's units of issue in the summary → the job's (as the report database names them)
UNITS = {"pieces": "Each", "piece": "Each", "sheets": "Sheet", "sheet": "Sheet", "m": "M", "sq m": "Sq M", "pairs": "Pair"}
HINGE_PLATE = re.compile(r"\bhinge plate\b", re.I)
HINGE = re.compile(r"\bhinge\b", re.I)
RUNNER = re.compile(r"\b(runner|drawer runner|dtw)\b|^\d+\s*mm\s+(grass|blum|hettich)", re.I)
EDGE_BANDING = re.compile(r"^(pvc|abs)\b|edge ?band", re.I)
DATE_LINE = re.compile(r"^\d{1,2} [A-Za-z]+ \d{4}$")  # 20 November 2026
# the table export's file name: "<job> - Material Summary (1).xlsx"
FILE_SUFFIX = re.compile(r"(\s*-\s*material summary)?(\s*\(\d+\))?\s*$", re.I)


def is_material_summary(file_url: str) -> bool:
	return (file_url or "").lower().endswith(".xlsx")


def import_summary(doc) -> dict:
	summary = read_summary(doc.export_file)
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_import import item_lookup

	item_for = item_lookup(doc.get("materials"))

	doc.source = SOURCE
	doc.job_name = summary["job_name"] or doc.job_name
	# CV prints the job as "<name> (<second name>)"; keep the second only when it says something else
	doc.job_number = summary["second_name"] if summary["second_name"] != summary["job_name"] else None
	doc.cv_version = doc.cv_guid = doc.cvj_file = None
	categories = {r.room_name: r.spec_category for r in doc.rooms if r.spec_category}  # kept on re-import
	doc.set("rooms", [{"room_name": room, "room_number": i, "qty": 1, "spec_category": categories.get(room)}
	                  for i, room in enumerate(summary["rooms"], 1)])
	doc.set("moldings", [])
	for table in ("parts", "doors", "drawers", "accessories"):
		doc.set(table, [])
	doc.set("cabinets", summary["cabinets"])
	doc.set("materials", [{**m, "item": item_for(m["room"], m["material_name"])} for m in summary["materials"]])
	doc.cabinet_count, doc.part_count = len(summary["cabinets"]), 0
	doc.import_status = "Imported"
	doc.imported_on = now_datetime()

	notes = [
		_("{0} room(s), {1} material line(s) from the Material Summary {2}{3}.").format(
			len(summary["rooms"]),
			summary["line_count"],
			doc.export_file.rsplit("/", 1)[-1],
			_(", dated {0}").format(frappe.format(summary["date"], "Date")) if summary["date"] else "",
		),
		_("{0} cabinet(s) and panel(s) from its Cabinets sheet; no parts.").format(len(summary["cabinets"]))
		if summary["cabinets"]
		else _("No cabinets or parts: a Material Summary only lists materials."),
	]
	if summary["material_cost"]:
		notes.append(
			_("Material cost {0}{1}.").format(
				frappe.format(summary["material_cost"], "Currency"),
				_(" (+{0}% = {1})").format(
					flt(summary["markup_pct"] * 100, 2), frappe.format(summary["material_cost_with_markup"], "Currency")
				)
				if summary["markup_pct"]
				else "",
			)
		)
	if summary["second_name"] and summary["second_name"] != summary["job_name"]:
		notes.append(
			_("Cabinet Vision names the job two ways: \"{0}\" and \"{1}\" (kept as Job Number). Check which is right in Cabinet Vision.").format(
				summary["job_name"], summary["second_name"]
			)
		)
	doc.import_summary = "\n".join(notes)
	doc.save()
	return {"cabinets": len(doc.cabinets), "parts": 0, "materials": len(doc.materials), "summary": doc.import_summary}


def read_summary(file_url: str) -> dict:
	from openpyxl import load_workbook

	content = frappe.get_doc("File", {"file_url": file_url}).get_content()
	try:
		workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
	except Exception:
		frappe.throw(_("The file isn't a readable .xlsx. Save Cabinet Vision's Material Summary as Excel and attach it again."))

	out = {
		"job_name": None, "second_name": None, "date": None, "rooms": [], "line_count": 0, "cabinets": [],
		"material_cost": 0.0, "material_cost_with_markup": 0.0, "markup_pct": 0.0,
	}
	materials = {}
	if _table_layout(workbook):
		_read_tables(workbook, out, materials)
		out["job_name"] = FILE_SUFFIX.sub("", file_url.rsplit("/", 1)[-1].rsplit(".", 1)[0]).strip() or None
	else:
		_read_pages(workbook, out, materials)

	if not out["job_name"] or not materials:
		frappe.throw(_("This doesn't look like Cabinet Vision's Material Summary: no job name or materials found."))
	out["materials"] = _material_rows(materials)
	return out


def _header(row) -> list[str]:
	return [str(c).strip().lower() if c is not None else "" for c in row]


def _table_layout(workbook) -> bool:
	"""The newer export: its first sheet starts with a header row naming the room and material columns."""
	for row in workbook.worksheets[0].iter_rows(values_only=True, max_row=5):
		if any(c not in (None, "") for c in row):
			header = _header(row)
			return "room" in header and "materialname" in header
	return False


def _read_tables(workbook, out: dict, materials: dict):
	for sheet in workbook.worksheets:
		rows = sheet.iter_rows(values_only=True)
		header = next((_header(r) for r in rows if any(c not in (None, "") for c in r)), [])
		if "room" not in header:
			continue
		col = {name: header.index(name) for name in reversed(header) if name}  # a repeated name: its first column
		get = lambda r, name: r[col[name]] if name in col and col[name] < len(r) else None
		for r in rows:
			room = str(get(r, "room") or "").strip()
			if not room:
				continue
			if room not in out["rooms"]:
				out["rooms"].append(room)
			if "materialname" in col and get(r, "materialname"):
				# QTY | UOI | QTY(INC.W) | UOI: the unit after QTY is the one used
				_add_line(materials, room, [get(r, "s.no"), get(r, "materialname"), get(r, "qty"), get(r, "uoi"), get(r, "qty(inc.w)"), None, 0, 0])
				out["line_count"] += 1
			elif "part no." in col and get(r, "part no."):
				out["cabinets"].append(_cabinet_row(room, get(r, "item"), str(get(r, "part no.")).strip(),
				                                    get(r, "width"), get(r, "height"), get(r, "depth"), get(r, "catalog")))


def classify(name: str, width=0, height=0, depth=0, room: str | None = None) -> tuple[str, str]:
	"""(category, cabinet type) of a Cabinets sheet row, by its name and its size: the sheet names cabinets by
	their codes (B40, BE90R, WH900...), so a box (every side over 25mm, at least 250mm deep) is a cabinet; an
	18mm piece is a panel; a row with no size, or in an accessories room, is an appliance or accessory. Tall from 1800mm high, Wall up to
	400mm deep, else Base."""
	lowered = (name or "").lower()
	width, height, depth = flt(width), flt(height), flt(depth)
	# an accessories room's rows (appliances, bags of fittings) carry placeholder sizes
	if "accessor" in (room or "").lower():
		return "Other", "Other"
	if re.search(r"worktop|upstand|splashback", lowered):
		category = "Worktop"
	elif re.search(r"plinth|kick", lowered):
		category = "Toe Kick"
	elif "filler" in lowered:
		category = "Filler"
	elif re.search(r"\bdoor\b|gable|panel|strap|cover|\bend\b", lowered):
		category = "Other"  # a panel, door or end
	elif re.search(r"\bunit\b|drawer|robe|sink unit", lowered) or (min(width, height, depth) > 25 and depth >= 250):
		category = "Cabinet"
	else:
		category = "Other"  # appliances, accessories
	if category != "Cabinet":
		return category, "Other"
	if "robe" in lowered or height >= 1800:
		return category, "Tall"
	if "wall" in lowered or (depth and depth <= 400):
		return category, "Wall"
	return category, "Base"


def _cabinet_row(room, number, name, width, height, depth, catalog) -> dict:
	category, cabinet_type = classify(name, width, height, depth, room)
	return {"room": room, "cv_cabinet_id": int(flt(number)) or None, "cabinet_name": name, "category": category,
	        "cabinet_type": cabinet_type, "catalog": catalog, "qty": 1,
	        "width_mm": flt(width), "height_mm": flt(height), "depth_mm": flt(depth)}


def _read_pages(workbook, out: dict, materials: dict):
	"""The page-per-room report: a room heading, then its materials table."""
	room, in_table = None, False
	for sheet in workbook.worksheets:
		for row in sheet.iter_rows(values_only=True):
			cells = [c.strip() if isinstance(c, str) else c for c in row if c not in (None, "")]
			if not cells:
				continue
			first = cells[0]
			text = first if isinstance(first, str) else ""

			if text.startswith("Job Name:"):
				out["job_name"], out["second_name"] = _job_names(text[len("Job Name:"):].strip())
			elif text.startswith("Room:"):
				room = text[len("Room:"):].strip()
				if room not in out["rooms"]:
					out["rooms"].append(room)
				in_table = False
			elif text == "S.No":
				in_table = True
			elif text.startswith("Material Cost:"):
				out["material_cost"] += _money(text[len("Material Cost:"):])
				in_table = False
			elif text == "%" and len(cells) >= 4:
				out["markup_pct"] = flt(cells[1])
				out["material_cost_with_markup"] += _money(cells[-1])
			elif in_table and isinstance(first, (int, float)) and len(cells) >= 8:
				_add_line(materials, room, cells)
				out["line_count"] += 1
			elif not out["date"] and (isinstance(first, (date, datetime)) or DATE_LINE.match(text)):
				out["date"] = _date(first)


def _job_names(value: str) -> tuple[str, str | None]:
	"""'No.204 KT-3 (AT-K) (No.204 KT-3 (AT-K))' → the name and the one in the last, outermost brackets."""
	if value.endswith(")"):
		depth = 0
		for i in range(len(value) - 1, -1, -1):
			depth += {")": 1, "(": -1}.get(value[i], 0)
			if depth == 0:
				return value[:i].strip(), value[i + 1 : -1].strip() or None
	return value, None


def _add_line(materials: dict, room: str | None, cells: list):
	"""Add a summary line to its room's row for the material (CV lists a material once per room)."""
	_sno, name, qty, uoi, qty_with_waste, _uoi, unit_price, _total = cells[:8]
	name = str(name).strip()
	m = materials.setdefault(
		(room or "", name),
		{"unit": UNITS.get(str(uoi).strip().lower(), str(uoi).strip()), "net": 0.0, "with_waste": 0.0, "unit_price": 0.0},
	)
	m["net"] += flt(qty)
	m["with_waste"] += flt(qty_with_waste)
	m["unit_price"] = m["unit_price"] or flt(unit_price)


def _material_rows(materials: dict) -> list[dict]:
	rows = []
	for (room, name), m in materials.items():  # in the summary's order: room by room
		net, with_waste = round(m["net"], 4), round(m["with_waste"], 4)
		rows.append(
			{
				"room": room or None,
				"material_name": name,
				"material_type": _material_type(name, m["unit"]),
				"unit_of_issue": m["unit"],
				"net_qty": net,
				"qty": with_waste,
				# net lengths and areas, as a report-database import keeps them
				"length_m": net if m["unit"] == "M" else 0,
				"area_m2": net if m["unit"] == "Sq M" else 0,
				"waste_pct": round((with_waste / net - 1) * 100, 2) if net and with_waste > net else 0,
				"cv_default_cost": m["unit_price"],
			}
		)
	return rows


def _material_type(name: str, unit: str) -> str:
	if EDGE_BANDING.search(name):
		return "Edge Banding"
	if HINGE_PLATE.search(name):
		return "Hinge Plate"
	if HINGE.search(name):
		return "Hinge"
	if RUNNER.search(name):
		return "Runner"
	if unit == "Sheet":
		return "Sheet"
	if unit == "Sq M":
		return "Door & Solid Stock"
	return "Other"


def _money(value) -> float:
	if isinstance(value, (int, float)):
		return flt(value)
	return flt(re.sub(r"[^\d.\-]", "", str(value)))


def _date(value):
	try:
		return getdate(value) if value else None
	except Exception:
		return None
