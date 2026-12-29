# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Units tab of a Tender: the units table, its workbook, a preview and project creation.

The plan's units come from the developer's schedule of accommodation, reformatted into the unit
workbook: one row per house or apartment (Apt Type, Block, Core, Level, Apt No, Address, Spec Sheet).
Uploading it creates the Units and their house or apartment types, and puts each type on its spec
sheet. No manifests are needed then: each type's manifests come later, from its Cabinet Vision drawing.

Behind the page, the Units table has a row per unit of a manifest (an apartment with two robes has two
Robe rows, No. 1 and 2, and gets two Robe projects); an apartment whose type has no manifests yet is a
single row with none. Creating projects first gives such apartments their type's manifests, then builds
what the rest of the project module expects: a Site project, a Project Unit Configuration per type with
production Manifests, and per apartment a project per fitted unit: its main one (the kitchen, or its first
room when it has no kitchen, e.g. wardrobes only) with the others (Robe, Utility...) under it.
"""

import json
from io import BytesIO

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, formatdate, getdate, nowdate
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit.unit import plan_units
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import resolve_unit_type, type_names
from fitzgerald_kitchens.fitzgerald_kitchens.utils.delivery_manifest import build_from_final_manifest
from fitzgerald_kitchens.fitzgerald_kitchens.utils.pre_production_manifest_excel import (
	FONT,
	HEADER_FILL,
	THIN,
	_box_row,
)
from fitzgerald_kitchens.setup.project_templates import HOUSE_TASK_TYPES
from fitzgerald_kitchens.setup.task_assignment import update_todo_dates
from fitzgerald_kitchens.setup.manifest_line_labels import resolve_label_category, resolve_manifest_linked_bom
from fitzgerald_kitchens.setup.project_unit_fields import KITCHEN_PROJECT_TYPE, SITE_PROJECT_TYPE
from fitzgerald_kitchens.workbook_import.naming import (
	build_configuration_code,
	build_configuration_display_name,
	build_unit_project_name,
	normalize_site_scope,
)

TENDER_SHEET = "Tender"
UNITS_SHEET = "Units"
LISTS_SHEET = "Lists"
# the Units sheet: the schedule of accommodation, one row per house or apartment
BASE_HEADERS = ["Apt Type", "Block", "Core", "Level", "Apt No", "Address", "Spec Sheet"]
# workbooks downloaded before Floor and Unit Name were renamed Level and Address still upload
OLD_HEADERS = {"Floor": "Level", "Unit Name": "Address"}
OPTIONAL_HEADERS = {"Block", "Core", "Spec Sheet"}
# older workbooks also had a Delivery Date and a "<Project Type> Manifest" + "<Project Type> Qty" pair per
# project type; they still upload (the rollout schedule sets delivery dates now)
OLD_DELIVERY_HEADER = "Delivery Date"
UNIT_FIELDS = ["unit_type", "block", "core", "floor", "number", "unit_name", "delivery_date", "manifest", "unit_no", "project"]
# an apartment's details, the same on each of its rows: (Units table field, apartment key, label)
APARTMENT_FIELDS = [("unit_type", "type", "Apt Type"), ("block", "block", "Block"), ("core", "core", "Core"),
                    ("floor", "floor", "Level"), ("unit_name", "name", "Address"), ("delivery_date", "delivery_date", "Delivery Date")]
SITE_NAME_CELL = "B6"
EDIT_FILL = PatternFill("solid", fgColor="FFF8E1")

# project type -> Manifest.manifest_category / Project Unit Configuration slot
MANIFEST_CATEGORY = {"Kitchen": "Kitchen", "Robe": "Robe", "Utility": "Utility", "Vanity Unit": "Vanity", "Pantry": "Pantry"}
CONFIGURATION_SLOT = {
	"Kitchen": "kitchen_utility_manifest",
	"Robe": "wardrobe_manifest",
	"Vanity Unit": "vanity_unit_manifest",
	"Pantry": "pantry_manifest",
}


# ---------------------------------------------------------------- workbook: download


@frappe.whitelist()
def download_unit_workbook(tender: str):
	"""The unit workbook: the plan's details, and the Units sheet to fill in from the developer's schedule
	of accommodation (the plan's units already in it). Needs no manifests: they come later, per type."""
	doc = _get_tender(tender, "read")
	wb = Workbook()
	_write_tender_sheet(wb.active, doc)
	lists = wb.create_sheet(LISTS_SHEET)
	_write_units_sheet(wb.create_sheet(UNITS_SHEET), doc, lists)
	lists.sheet_state = "hidden"
	wb.active = wb.sheetnames.index(UNITS_SHEET)

	out = BytesIO()
	wb.save(out)
	frappe.response["filename"] = f"{doc.name} - {doc.tender_name} - Units.xlsx".replace("/", "-")
	frappe.response["filecontent"] = out.getvalue()
	frappe.response["type"] = "binary"


def _write_tender_sheet(ws, doc):
	ws.title = TENDER_SHEET
	ws.column_dimensions["A"].width = 22
	ws.column_dimensions["B"].width = 26
	ws["A1"] = _("Unit Workbook")
	ws["A1"].font = Font(name=FONT, size=16, bold=True)
	rows = [
		(_("Pre Production Plan"), doc.name),
		(_("Plan Name"), doc.tender_name),
		(_("Party"), f"{doc.party_type}: {doc.party_title or doc.party_name}" if doc.party_name else ""),
		(_("Site Name"), _site_name(doc)),
		(_("Number of Units"), cint(doc.number_of_units) or ""),
		(_("Generated"), formatdate(nowdate())),
	]
	for i, (label, value) in enumerate(rows, start=3):
		ws.cell(row=i, column=1, value=label).font = Font(name=FONT, size=10, bold=True)
		ws.cell(row=i, column=2, value=value).font = Font(name=FONT, size=10)
	ws[SITE_NAME_CELL].fill = EDIT_FILL
	_write_how_to(ws, 10)


def _write_how_to(ws, start: int):
	"""How to fill in the Units sheet, with a worked example (here, so it's never read as data)."""
	bold, plain = Font(name=FONT, size=10, bold=True), Font(name=FONT, size=10)
	ws.cell(row=start, column=1, value=_("How to fill in the Units sheet")).font = Font(name=FONT, size=12, bold=True)
	steps = [
		_("1. Copy the developer's schedule of accommodation into the Units sheet: one row per house or apartment."),
		_("2. Apt Type: the house or apartment type as the drawings name it (e.g. 1B2P, House Type A); a new one becomes one of the plan's types. Apt No: unique on the site."),
		_("3. Block, Core, Level and Address as the developer gives them; Block and Core can be blank."),
		_("4. Spec Sheet: pick the type's spec sheet (made in ERPNext first) from the list. Every row of a type names the same one, or is left blank."),
		_("5. No manifests here: each type's come later, from its Cabinet Vision drawing. Leave the header row as it is."),
		_("6. Save, then upload the file on the plan's Units tab: it replaces the plan's units, after the same checks as the page."),
	]
	row = start + 1
	for step in steps:
		ws.cell(row=row, column=1, value=step).font = plain
		ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
		ws.cell(row=row, column=1).alignment = Alignment(wrap_text=True, vertical="top")
		ws.row_dimensions[row].height = 28
		row += 1

	row += 1
	ws.cell(row=row, column=1, value=_("Example: apartments 101 and 102 of type 1B2P, 201 of type 2B4P")).font = bold
	row += 1
	for col, label in enumerate(BASE_HEADERS, start=1):
		cell = ws.cell(row=row, column=col, value=label)
		cell.font = bold
		cell.fill = HEADER_FILL
	_box_row(ws, row, 1, len(BASE_HEADERS), top=THIN, bottom=THIN)
	samples = [("1B2P", "A", "1", "1", "101", "101 Main Street", "SPEC-2026-0001 · Standard spec"),
	           ("1B2P", "A", "1", "1", "102", "102 Main Street", "SPEC-2026-0001 · Standard spec"),
	           ("2B4P", "A", "2", "2", "201", "", "SPEC-2026-0002 · Premium spec")]
	for values in samples:
		row += 1
		for col, value in enumerate(values, start=1):
			ws.cell(row=row, column=col, value=value or None).font = plain
		_box_row(ws, row, 1, len(BASE_HEADERS))
	for col in range(2, len(BASE_HEADERS) + 1):
		ws.column_dimensions[get_column_letter(col)].width = max(ws.column_dimensions[get_column_letter(col)].width or 0, 14)


def _write_units_sheet(ws, doc, lists):
	widths = [14, 8, 8, 8, 10, 28, 36]
	for col, (label, width) in enumerate(zip(BASE_HEADERS, widths), start=1):
		cell = ws.cell(row=1, column=col, value=label)
		cell.font = Font(name=FONT, size=10, bold=True)
		cell.fill = HEADER_FILL
		cell.alignment = Alignment(vertical="center", wrap_text=True)
		ws.column_dimensions[get_column_letter(col)].width = width
	_box_row(ws, 1, 1, len(BASE_HEADERS), top=THIN, bottom=THIN)
	ws.freeze_panes = "A2"

	# the plan's units already in, one row each, with their type's spec sheet
	sheets = _plan_spec_sheets(doc.name)
	type_sheet = dict(frappe.get_all("Unit Type", filters={"pre_production_plan": doc.name, "spec_sheet": ["is", "set"]},
	                                 fields=["unit_type_name", "spec_sheet"], as_list=True))
	row = 2
	for apt in _table_apartments(doc):
		sheet = type_sheet.get(apt["type"])
		values = [apt["type"], apt["block"], apt["core"], apt["floor"], apt["number"], apt["name"], sheets.get(sheet) if sheet else None]
		for col, value in enumerate(values, start=1):
			ws.cell(row=row, column=col, value=value or None).font = Font(name=FONT, size=10)
		_box_row(ws, row, 1, len(BASE_HEADERS))
		row += 1
	last = max(row, 2) + 500
	for r in range(2, last):
		for col in range(1, len(BASE_HEADERS) + 1):
			ws.cell(row=r, column=col).fill = EDIT_FILL

	# lists: the plan's types (a new one can still be typed) and its spec sheets (pick one)
	for col, (title, options, column, strict) in enumerate([
		(_("House or Apartment Units"), sorted(type_names(doc.name).values()), "A", False),
		(_("Spec Sheets"), list(sheets.values()), get_column_letter(BASE_HEADERS.index("Spec Sheet") + 1), True),
	], start=1):
		if not options:
			continue
		list_col = get_column_letter(col)
		lists.cell(row=1, column=col, value=title)
		for n, option in enumerate(options, start=2):
			lists.cell(row=n, column=col, value=option)
		dv = DataValidation(type="list", formula1=f"={LISTS_SHEET}!${list_col}$2:${list_col}${len(options) + 1}", allow_blank=True,
		                    showErrorMessage=strict)
		ws.add_data_validation(dv)
		dv.add(f"{column}2:{column}{last}")


def _plan_spec_sheets(plan: str) -> dict:
	"""{Spec Sheet: "SPEC-... · its name"}: the plan's spec sheets as the workbook lists them."""
	return {s.name: f"{s.name} · {s.spec_name}" if s.spec_name else s.name
	        for s in frappe.get_all("Spec Sheet", filters={"pre_production_plan": plan}, fields=["name", "spec_name"], order_by="name")}


def _resolve_spec_sheet(plan: str, value: str, sheets: dict) -> str | None:
	"""The plan's spec sheet a cell names: its ID (the list's "SPEC-... · name" or the ID alone) or its name."""
	text = cstr(value).split(" · ")[0].strip()
	if not text:
		return None
	if text in sheets:
		return text
	by_name = {cstr(label.split(" · ", 1)[-1]).strip().upper(): name for name, label in sheets.items()}
	return by_name.get(cstr(value).strip().upper()) or by_name.get(text.upper())


# ---------------------------------------------------------------- workbook: upload


@frappe.whitelist()
def upload_unit_workbook(tender: str, file_url: str | None = None) -> dict:
	"""Read the workbook's Units sheet into the Units table (replacing it), if it passes the checks.
	The Tender Units page uploads the file to the tender first and passes its file_url."""
	doc = _get_tender(tender, "write")
	if file_url:
		if not frappe.db.exists("File", {"file_url": file_url, "attached_to_doctype": "Pre Production Plan", "attached_to_name": doc.name}):
			frappe.throw(_("That file isn't attached to this tender."))
		doc.unit_workbook = file_url
	if not doc.unit_workbook:
		frappe.throw(_("Attach the unit workbook first."))
	try:
		content = frappe.get_doc("File", {"file_url": doc.unit_workbook}).get_content()
		wb = load_workbook(BytesIO(content), data_only=True)
	except Exception:
		return {"errors": [_("The file couldn't be read as an Excel workbook (.xlsx).")], "warnings": []}
	if UNITS_SHEET not in wb.sheetnames:
		return {"errors": [_("Sheet {0} is missing; download the workbook from the Tender Units page and fill that in.").format(frappe.bold(UNITS_SHEET))], "warnings": []}

	ws = wb[UNITS_SHEET]
	headers = [OLD_HEADERS.get(h, h) for h in (cstr(c.value).strip() for c in next(ws.iter_rows(min_row=1, max_row=1)))]
	missing = [h for h in BASE_HEADERS if h not in headers and h not in OPTIONAL_HEADERS]
	if missing:
		return {"errors": [_("The Units sheet's header row has been changed; download a fresh workbook.")], "warnings": []}
	# an older workbook's manifest columns, if filled, still pick an apartment's manifests
	old_types = [h[: -len(" Manifest")] for h in headers if h.endswith(" Manifest")]
	has_delivery = OLD_DELIVERY_HEADER in headers

	manifests = {m.name: m for m in _tender_manifests(doc.name)}
	defaults = _type_defaults(doc.name)
	sheets = _plan_spec_sheets(doc.name)
	# a unit keeps the delivery date it has (the workbook doesn't carry one any more)
	kept_dates = {cstr(u.number).upper(): cstr(u.delivery_date or "") for u in plan_units(doc.name)}
	errors, rows, seen, type_sheets = [], [], set(), {}
	wanted = BASE_HEADERS + ([OLD_DELIVERY_HEADER] if has_delivery else []) + [h for pt in old_types for h in _type_headers(pt)]
	for n, values in _rows(ws, wanted):
		number = _text(values["Apt No"])
		at = _("Units row {0}").format(n)
		if number and number.upper() in seen:
			errors.append(_("{0}: Apt No {1} is on more than one row; one row per house or apartment.").format(at, frappe.bold(number)))
			continue
		seen.add(number.upper())
		delivery_date = kept_dates.get(number.upper(), "")
		if has_delivery and _text(values.get(OLD_DELIVERY_HEADER)):
			delivery_date, delivery_ok = _date(values.get(OLD_DELIVERY_HEADER))
			if not delivery_ok:
				errors.append(_("{0}: Delivery Date {1} isn't a valid date.").format(at, frappe.bold(delivery_date)))
				delivery_date = ""
		apt_type = " ".join(cstr(values["Apt Type"]).split())
		base = {"unit_type": apt_type, "block": _text(values["Block"]), "core": _text(values["Core"]),
		        "floor": _text(values["Level"]), "number": number, "unit_name": cstr(values["Address"]).strip(), "delivery_date": delivery_date}

		# the type's spec sheet: one per type, one of the plan's
		sheet_value = _text(values.get("Spec Sheet"))
		if sheet_value:
			sheet = _resolve_spec_sheet(doc.name, sheet_value, sheets)
			if not sheet:
				errors.append(_("{0}: Spec Sheet {1} isn't one of this plan's.").format(at, frappe.bold(sheet_value)))
			elif apt_type:
				first = type_sheets.setdefault(apt_type.upper(), (apt_type, sheet, at))
				if first[1] != sheet:
					errors.append(_("{0}: type {1} is on Spec Sheet {2} here but {3} on {4}; a type has one spec sheet.").format(
						at, frappe.bold(apt_type), frappe.bold(sheet), frappe.bold(first[1]), first[2]))

		picked = 0
		for pt in old_types:
			manifest = cstr(values[f"{pt} Manifest"]).split(" · ")[0].strip()
			if not manifest:
				continue
			picked += 1
			m = manifests.get(manifest)
			if m and m.slot != pt:
				errors.append(_("{0}: {1} is a {2} manifest, not {3}.").format(at, frappe.bold(manifest), _(m.slot), _(pt)))
				continue
			qty = _whole_number(values.get(f"{pt} Qty"), 1)
			rows.append({**base, "manifest": manifest, "qty": qty if qty is not None else -1, "_where": _("{0} ({1})").format(at, _(pt))})
		if not picked:
			# the type's fitted units, once its drawing has made them; else none yet
			for slot, m in defaults.get(apt_type.upper(), {}).items():
				picked += 1
				rows.append({**base, "manifest": m["manifest"], "qty": m["qty"], "_where": _("{0} ({1})").format(at, _(slot))})
		if not picked:
			rows.append({**base, "manifest": None, "qty": 1, "_where": at})
	site_name = cstr(wb[TENDER_SHEET][SITE_NAME_CELL].value).strip() if TENDER_SHEET in wb.sheetnames else ""
	if not rows and not errors:
		errors.append(_("The Units sheet has no houses or apartments. Fill it in, or clear the units on the plan's Units page instead."))

	plan = _plan(doc, rows, site_name or _site_name(doc), where=lambda r: r["_where"])
	plan["errors"] = errors + plan["errors"]
	if plan["errors"]:
		plan["status"] = "Failed"
		return plan

	_save_units(doc, _child_rows(doc, plan["apartments"], _row_links(doc)))
	plan["warnings"] += _put_types_on_spec_sheets(doc.name, {t: s for t, s, _at in type_sheets.values()})
	if site_name:
		doc.unit_site_name = site_name
	if doc.unit_import_status != "Completed":
		doc.unit_import_status = "Ready"
	doc.save()
	plan["status"] = "Ready"
	plan["loaded"] = len(seen)
	return plan


def _put_types_on_spec_sheets(plan: str, type_sheets: dict) -> list[str]:
	"""Put each type on the spec sheet the workbook names ({type name: Spec Sheet}), taking it off another
	of the plan's sheets if it was there. Returns warnings for the moves."""
	warnings = []
	by_sheet: dict[str, set] = {}
	for type_name, sheet in type_sheets.items():
		unit_type = resolve_unit_type(plan, type_name)
		if unit_type:
			by_sheet.setdefault(sheet, set()).add(unit_type)
	moving = {t: sheet for sheet, types in by_sheet.items() for t in types}
	# first off their old sheets (a type is on one sheet only), then onto their new ones
	for row in frappe.get_all("Spec Sheet Unit Type", filters={"parenttype": "Spec Sheet", "unit_type": ["in", list(moving) or [""]]},
	                          fields=["parent", "unit_type"]):
		if row.parent != moving[row.unit_type]:
			old = frappe.get_doc("Spec Sheet", row.parent)
			old.set("unit_types", [r for r in old.unit_types if r.unit_type != row.unit_type])
			old.save()
			warnings.append(_("{0} moved from Spec Sheet {1} to {2}.").format(
				frappe.bold(frappe.db.get_value("Unit Type", row.unit_type, "unit_type_name")), row.parent, moving[row.unit_type]))
	for sheet, types in by_sheet.items():
		doc = frappe.get_doc("Spec Sheet", sheet)
		have = {r.unit_type for r in doc.unit_types}
		if types - have:
			for unit_type in sorted(types - have):
				doc.append("unit_types", {"unit_type": unit_type})
			doc.save()
	return warnings


def _slots(manifests) -> list[str]:
	"""The columns an apartment's manifests go in: the manifests' slots, Kitchen first."""
	slots = {m.slot: m.project_type for m in manifests}
	return sorted(slots, key=lambda slot: _slot_order(slot, slots[slot]))


def _type_headers(project_type: str) -> list[str]:
	return [f"{project_type} Manifest", f"{project_type} Qty"]


# ---------------------------------------------------------------- units editor page


@frappe.whitelist()
def get_unit_editor(tender: str) -> dict:
	"""Everything the Tender Units page needs: the tender, its manifests, the apartments and their state."""
	doc = _get_tender(tender, "read")
	manifests = _tender_manifests(doc.name)
	plan = _plan(doc, _table_rows(doc), _site_name(doc), where=_where_apartment)
	sync = {a["number"].upper(): {"sync": a.get("sync"), "changes": a.get("changes")} for a in plan["apartments"]}
	apartments = [{**a, **sync.get(a["number"].upper(), {})} for a in _table_apartments(doc)]
	return {
		"tender": {
			"name": doc.name, "tender_name": doc.tender_name, "party": doc.party_title or doc.party_name,
			"party_type": doc.party_type, "project": doc.project, "status": doc.unit_import_status,
			"site_name": _site_name(doc), "number_of_units": cint(doc.number_of_units),
			"unit_site_name": doc.unit_site_name, "company": doc.company,
			"summary": doc.unit_import_summary,
			"can_write": doc.has_permission("write"), "can_create_projects": frappe.has_permission("Project", "create"),
		},
		"manifests": [{"name": m.name, "label": _manifest_label(m), "project_type": m.project_type, "slot": m.slot,
		               "tendered": cint(m.kitchens_to_tender)} for m in manifests],
		"type_defaults": _type_defaults(doc.name),
		"unit_types": sorted(type_names(doc.name).values()),
		"allocation": plan["allocation"],
		"count_warnings": plan["count_warnings"],
		"project_types": _slots(manifests),
		"slot_types": {m.slot: m.project_type for m in manifests},
		"apartments": apartments,
		"errors": plan["errors"],
		"warnings": plan["warnings"],
		"sync": plan["sync"],
		"not_in_table": plan["not_in_table"],
	}


@frappe.whitelist()
def save_unit_editor(tender: str, apartments: str | list, settings: str | dict | None = None) -> dict:
	"""Save the page's apartments into the Units table (a row per apartment per manifest), and its
	Site Name and Company, if they pass the checks. (Each spec sheet sets its units' project template.)"""
	doc = _get_tender(tender, "write")
	if isinstance(apartments, str):
		apartments = json.loads(apartments)
	if isinstance(settings, str):
		settings = json.loads(settings)
	for key, field in (("site_name", "unit_site_name"), ("company", "company")):
		if settings and key in settings:
			doc.set(field, cstr(settings[key]).strip() or None)
	rows, errors, seen = [], [], set()
	defaults = _type_defaults(doc.name)
	for i, apt in enumerate(apartments, start=1):
		number = cstr(apt.get("number")).strip()
		# a missing or repeated Apt No is reported once here, and the apartment left out of the row checks
		if not number:
			errors.append(_("Apartment #{0} has no Apt No.").format(i))
			continue
		if number.upper() in seen:
			errors.append(_("Apt No {0} is used twice.").format(frappe.bold(number)))
			continue
		seen.add(number.upper())
		manifests = {pt: m for pt, m in (apt.get("manifests") or {}).items() if (m or {}).get("manifest")}
		# none picked: the apartment type's fitted units
		manifests = manifests or defaults.get(cstr(apt.get("type")).strip().upper(), {})
		delivery_date, delivery_ok = _date(apt.get("delivery_date"))
		if not delivery_ok:
			errors.append(_("Apt {0}: Delivery Date {1} isn't a valid date.").format(frappe.bold(number), frappe.bold(delivery_date)))
			delivery_date = ""
		base = {"unit_type": cstr(apt.get("type")).strip(), "block": cstr(apt.get("block")).strip(), "core": cstr(apt.get("core")).strip(),
		        "floor": cstr(apt.get("floor")).strip(), "number": number, "unit_name": cstr(apt.get("name")).strip(),
		        "delivery_date": delivery_date, "unit": apt.get("unit"), "_where": _("Apt {0}").format(frappe.bold(number))}
		for m in manifests.values():
			qty = _whole_number(m.get("qty"), 1)
			rows.append({**base, "manifest": m["manifest"], "qty": qty if qty is not None else -1})
		if not manifests:
			rows.append({**base, "manifest": None, "qty": 1})  # its type has none yet
	plan = _plan(doc, rows, _site_name(doc), where=lambda r: r["_where"])
	errors += plan["errors"]
	if errors:
		return {"ok": False, "errors": errors}
	_save_units(doc, _child_rows(doc, plan["apartments"], _row_links(doc)))
	if doc.unit_import_status not in ("Completed", "Creating"):
		doc.unit_import_status = "Ready" if _stored_rows(doc) else "Not Started"
	doc.save()
	return {"ok": True, **get_unit_editor(doc.name)}


# ---------------------------------------------------------------- preview


@frappe.whitelist()
def preview_units(tender: str) -> dict:
	"""What the Units table makes into projects (each unit once it has a Delivery Date), with errors and warnings."""
	doc = _get_tender(tender, "read")
	plan = _plan(doc, _table_rows(doc), _site_name(doc), where=_where_apartment)
	status = "Failed" if plan["errors"] else "Ready" if _stored_rows(doc) else "Not Started"
	if doc.unit_import_status not in ("Creating", "Completed") or plan["errors"]:
		frappe.db.set_value("Pre Production Plan", doc.name, "unit_import_status", status, update_modified=False)
	plan["status"] = status
	return plan


def _table_rows(doc) -> list[dict]:
	"""The Units table's rows for _plan: each one unit (Qty 1), with the project it's linked to."""
	names = type_names(doc.name)
	return [{**{k: r.get(k) for k in UNIT_FIELDS}, "unit_type": names.get(r.unit_type, r.unit_type or ""), "unit": r.unit, "qty": 1,
	         "final_manifest": r.final_manifest, "_child": r.name, "_row": r.idx}
	        for r in _stored_rows(doc)]


def _table_apartments(doc) -> list[dict]:
	"""The Units table as the page and the workbook show it: an apartment per Apt No, with a manifest
	and Qty (its number of units) per slot (fitted unit, or project type)."""
	slots = {m.name: m.slot for m in _tender_manifests(doc.name)}
	names = type_names(doc.name)
	apartments: dict[str, dict] = {}
	for r in _stored_rows(doc):
		apt = apartments.setdefault((r.number or "").upper(), {"number": r.number, "unit": r.unit, "type": names.get(r.unit_type, r.unit_type or ""), "block": r.block or "",
		                                                       "core": r.core or "", "floor": r.floor or "", "name": r.unit_name or "",
		                                                       "delivery_date": cstr(r.delivery_date or ""), "manifests": {}})
		if not r.manifest:
			continue  # a Unit with no manifests yet
		m = apt["manifests"].setdefault(slots.get(r.manifest) or r.project_type or KITCHEN_PROJECT_TYPE, {"manifest": r.manifest, "qty": 0})
		m["qty"] += 1
	return list(apartments.values())


def _stored_rows(doc) -> list:
	"""The plan's Units as rows, one per unit of a manifest (the shape the old Units table had): its Unit's
	details, the manifest, unit No and project, and the Unit Manifest row (name). A Unit with no manifests
	is a row with none. Kept on the doc until the Units are saved again."""
	if getattr(doc, "_fk_unit_rows", None) is None:
		rows, n = [], 0
		for u in plan_units(doc.name):
			base = {"unit": u.name, "unit_type": u.unit_type, "block": u.block, "core": u.core, "floor": u.floor, "number": u.number,
			        "unit_name": u.unit_name, "delivery_date": u.delivery_date}
			for r in u.rows or [frappe._dict()]:
				n += 1
				rows.append(frappe._dict({**base, "manifest": r.manifest, "final_manifest": r.final_manifest, "unit_no": r.unit_no,
				                          "project": r.project, "project_type": r.project_type, "name": r.name, "idx": n}))
		doc._fk_unit_rows = rows
	return doc._fk_unit_rows


def _save_units(doc, rows: list[dict]):
	"""Write _child_rows' rows to the plan's Units: one per apartment, in the rows' order. An apartment is
	matched to its Unit by the Unit it came from, else by its number; Units that didn't change aren't
	saved, and Units no longer there are deleted (unless they have their own Cabinet Vision drawing)."""
	existing = {u.name: u for u in plan_units(doc.name)}
	by_number = {(u.number or "").upper(): u.name for u in existing.values()}
	groups: dict[str, list] = {}
	for r in rows:
		groups.setdefault(cstr(r["number"]).upper(), []).append(r)
	kept = set()
	for order, (key, unit_rows) in enumerate(groups.items(), start=1):
		first = unit_rows[0]
		name = first.get("unit") if first.get("unit") in existing and first.get("unit") not in kept else None
		name = name or (by_number.get(key) if by_number.get(key) not in kept else None)
		values = {f: first.get(f) or None for f in ("unit_type", "block", "core", "floor", "number", "unit_name", "delivery_date")}
		values["sort_order"] = order
		manifests = [{"manifest": r["manifest"], "unit_no": cint(r["unit_no"]), "project": r.get("project") or None} for r in unit_rows if r.get("manifest")]
		if name:
			# a row keeps its final manifest (from the unit's own drawing) while it's the same manifest and No.
			finals = {(m.manifest, cint(m.unit_no)): m.final_manifest for m in existing[name].rows if m.final_manifest}
			for m in manifests:
				m["final_manifest"] = finals.get((m["manifest"], m["unit_no"]))
			kept.add(name)
			old = existing[name]
			if all(cstr(old.get(f)) == cstr(v) for f, v in values.items()) and \
					[(m.manifest, cint(m.unit_no), m.project or None) for m in old.rows] == [(m["manifest"], m["unit_no"], m["project"]) for m in manifests]:
				continue
			unit = frappe.get_doc("Unit", name)
		else:
			unit = frappe.new_doc("Unit")
			unit.pre_production_plan = doc.name
		unit.update(values)
		unit.set("manifests", manifests)
		unit.flags.from_unit_editor = True
		unit.save()
		kept.add(unit.name)
	for name, old in existing.items():
		if name in kept:
			continue
		jobs = frappe.get_all("Cabinet Vision Job", filters={"unit": name}, pluck="name")
		if jobs:
			frappe.throw(_("Apt {0} has its own Cabinet Vision drawing ({1}); delete that first, or keep the apartment.").format(
				frappe.bold(old.number), ", ".join(jobs)))
		frappe.delete_doc("Unit", name)
	doc._fk_unit_rows = None


def _row_links(doc) -> dict:
	"""The projects the Units table's rows link to, by apartment, project type and unit No."""
	return {((r.number or "").upper(), r.project_type or KITCHEN_PROJECT_TYPE, cint(r.unit_no) or 1): r.project
	        for r in _stored_rows(doc) if r.project}


def _child_rows(doc, apartments: list[dict], links: dict) -> list[dict]:
	"""Units table rows for _plan's apartments: one per unit (an apartment's Robe Qty 2 is two rows, No. 1
	and 2), each keeping the project its unit was linked to. A type the plan hasn't got becomes one of its
	Unit Types."""
	rows, unit_types = [], {}
	for apt in apartments:
		if apt["type"] not in unit_types:
			unit_types[apt["type"]] = resolve_unit_type(doc.name, apt["type"], create=True)
		if not apt["rows"]:
			rows.append({"unit_type": unit_types[apt["type"]], "block": apt["block"], "core": apt["core"], "floor": apt["floor"],
			             "number": apt["number"], "unit_name": apt["name"], "delivery_date": apt["delivery_date"], "unit": apt.get("unit"),
			             "manifest": None, "unit_no": 0, "project": None})
		for row in apt["rows"]:
			for unit in row["units"]:
				rows.append({"unit_type": unit_types[apt["type"]], "block": apt["block"], "core": apt["core"], "floor": apt["floor"],
				             "number": apt["number"], "unit_name": apt["name"], "delivery_date": apt["delivery_date"], "unit": apt.get("unit"),
				             "manifest": row["manifest"], "unit_no": unit["unit_no"],
				             "project": links.get((apt["number"].upper(), row["project_type"], unit["unit_no"]))})
	return rows


def link_unit_projects(doc) -> int:
	"""Link the Units table's rows to the projects already on the tender's site (rows that link to none
	take the oldest unlinked project of their apartment and project type). Returns how many it linked."""
	if not doc.project:
		return 0
	apartments: dict[str, dict] = {}
	for r in _stored_rows(doc):
		apt = apartments.setdefault((r.number or "").upper(), {"number": r.number or "", "rows": {}})
		row = apt["rows"].setdefault(r.project_type or KITCHEN_PROJECT_TYPE, {"units": []})
		row["units"].append({"project": r.project, "child": r.name})
	_match_projects(apartments.values(), _unit_projects(doc.project))
	linked = 0
	for apt in apartments.values():
		for row in apt["rows"].values():
			for unit in row["units"]:
				if unit["match"] and unit["match"] != unit["project"]:
					frappe.db.set_value("Unit Manifest", unit["child"], "project", unit["match"], update_modified=False)
					linked += 1
	return linked


def _unit_label(project_type: str, unit_no: int, qty: int) -> str:
	"""A unit's place in its project name: Robe when the apartment has one, Robe 1 / Robe 2 when it has two."""
	return project_type if qty == 1 else f"{project_type} {unit_no}"


def _where_apartment(r: dict) -> str:
	"""Where a Units table row's error is: its apartment, as the table itself is hidden."""
	return _("Apt {0}").format(frappe.bold(r.get("number"))) if r.get("number") else _("Units row {0}").format(r["_row"])


def _plan(doc, rows: list[dict], site_name: str, where) -> dict:
	"""Group the unit rows into apartments and check them; the same checks for the table and the file."""
	errors, warnings = [], []
	manifests = {m.name: m for m in _tender_manifests(doc.name)}
	# no rows is fine here (the page can be saved empty)
	known = {n.upper(): n for n in type_names(doc.name).values()}
	for r in rows:
		typed = " ".join(cstr(r.get("unit_type")).split())
		r["unit_type"] = known.get(typed.upper(), typed)

	apartments: dict[str, dict] = {}
	for r in rows:
		at = where(r)
		number = cstr(r.get("number")).strip()
		if not number:
			errors.append(_("{0}: Apt No is required.").format(at))
			continue
		if not cstr(r.get("unit_type")).strip():
			errors.append(_("{0}: Apt Type is required.").format(at))
		if not r.get("manifest"):
			# no manifests yet: the apartment and its details, its type's manifests come later
			apt = apartments.setdefault(number.upper(), {
				"number": number, **{key: cstr(r.get(field)).strip() for field, key, _label in APARTMENT_FIELDS}, "unit": r.get("unit"), "rows": {},
			})
			for field, key, label in APARTMENT_FIELDS:
				if cstr(r.get(field)).strip() != apt[key]:
					errors.append(_("{0}: Apt {1} has a different {2} on another row.").format(at, frappe.bold(number), _(label)))
			continue
		m = manifests.get(r.get("manifest"))
		if not m:
			errors.append(_("{0}: {1} isn't one of this tender's manifests.").format(at, frappe.bold(r.get("manifest") or "-")))
			continue
		qty = cint(r.get("qty"))
		if qty <= 0:
			errors.append(_("{0}: Qty must be a whole number, at least 1.").format(at))
		project_type, slot = m.project_type, m.slot
		apt = apartments.setdefault(number.upper(), {
			"number": number, **{key: cstr(r.get(field)).strip() for field, key, _label in APARTMENT_FIELDS}, "unit": r.get("unit"), "rows": {},
		})
		for field, key, label in APARTMENT_FIELDS:
			if cstr(r.get(field)).strip() != apt[key]:
				errors.append(_("{0}: Apt {1} has a different {2} on another row.").format(at, frappe.bold(number), _(label)))
		same_slot = apt["rows"].get(slot)
		if same_slot and same_slot["manifest"] != m.name:
			errors.append(_("{0}: Apt {1} has two different {2} manifests; an apartment uses one per fitted unit, with a Qty.").format(
				at, frappe.bold(number), slot))
			continue
		row = apt["rows"].setdefault(slot, {"manifest": m.name, "project_type": project_type, "slot": slot, "qty": 0, "units": []})
		# a table row is one unit (with its project); a row from the page or the workbook is Qty units
		if r.get("_child"):
			row["units"].append({"unit_no": cint(r.get("unit_no")), "project": r.get("project"), "child": r["_child"],
			                     "final": r.get("final_manifest")})
		else:
			row["units"] += [{"unit_no": 0, "project": None, "child": None, "final": None} for _i in range(max(qty, 1))]
		row["qty"] = len(row["units"])

	# number each apartment's units of a project type 1, 2... across its fitted units, in their order
	# (Bedroom 1 Robe is Robe 1, Bedroom 2 Robe is Robe 2); pt_total names them (Robe vs Robe 1)
	for apt in apartments.values():
		apt["rows"] = dict(sorted(apt["rows"].items(), key=lambda kv: _slot_order(kv[0], kv[1]["project_type"])))
		counters: dict[str, int] = {}
		for row in apt["rows"].values():
			row["units"].sort(key=lambda u: u["unit_no"] or float("inf"))
			for unit in row["units"]:
				counters[row["project_type"]] = counters.get(row["project_type"], 0) + 1
				unit["unit_no"] = counters[row["project_type"]]
		for row in apt["rows"].values():
			row["pt_total"] = counters[row["project_type"]]

	# counts against the tender: also warnings, and listed apart so the Tender Units page can show them its own way
	count_warnings = []
	if cint(doc.number_of_units) and len(apartments) != cint(doc.number_of_units):
		count_warnings.append(_("There are {0} apartments; the tender's Number of Units is {1}.").format(len(apartments), cint(doc.number_of_units)))
	allocation = _allocation(manifests.values(), apartments)
	warnings += count_warnings
	waiting = sorted({apt["type"] for apt in apartments.values() if not apt["rows"] and apt["type"]})
	if waiting:
		warnings.append(_("No manifests yet for {0}: import each type's Cabinet Vision drawing and make its manifests: its units get their projects after that.").format(
			", ".join(frappe.bold(t) for t in waiting)))
	new_types = sorted({apt["type"] for apt in apartments.values() if apt["type"] and apt["type"].upper() not in known})
	if new_types:
		warnings.append(_("Not among the plan's House or Apartment Units yet, so saving adds them: {0}").format(", ".join(frappe.bold(t) for t in new_types)))
	# the plan's own site project once it has one (whatever the Site Name says now: it's renamed to match),
	# else one already called by the Site Name
	site = _plan_site(doc) or frappe.db.get_value("Project", {"project_type": SITE_PROJECT_TYPE, "project_name": site_name},
	                                              ["name", "fk_pre_production_plan"], as_dict=True)
	if site and site.fk_pre_production_plan and site.fk_pre_production_plan != doc.name:
		errors.append(_("Site project {0} already belongs to Pre Production Plan {1}. Change the Site Name.").format(frappe.bold(site_name), site.fk_pre_production_plan))
	sync = _sync_state(site.name if site else None, site_name, apartments)

	order = lambda pt: (pt != KITCHEN_PROJECT_TYPE, pt)
	counts: dict[str, int] = {}
	types: dict[str, dict] = {}
	for apt in apartments.values():
		t = types.setdefault(apt["type"], {"code": apt["type"], "apartments": 0, "manifests": {}})
		t["apartments"] += 1
		for row in apt["rows"].values():
			project_type = row["project_type"]
			counts[project_type] = counts.get(project_type, 0) + row["qty"]
			used = t["manifests"].setdefault(row["manifest"], {"project_type": project_type, "slot": row["slot"], "manifest": row["manifest"],
			                                                   "manifest_name": manifests[row["manifest"]].tender_name, "apartments": 0})
			used["apartments"] += 1
	return {
		"errors": errors,
		"warnings": warnings,
		"site_name": site_name,
		"site_exists": bool(site),
		"party_is_lead": doc.party_type == "Lead",
		"party": doc.party_title or doc.party_name,
		"types": [
			{**t, "manifests": sorted(t["manifests"].values(), key=lambda m: (_slot_order(m["slot"], m["project_type"]), m["manifest"]))}
			for t in types.values()
		],
		"apartments": [
			{**a, "rows": list(a["rows"].values())}
			for a in apartments.values()
		],
		"site": site.name if site else None,
		"project_types": sorted(counts, key=order),
		"slots": sorted({row["slot"]: row["project_type"] for a in apartments.values() for row in a["rows"].values()}.items(),
		                key=lambda kv: _slot_order(kv[0], kv[1])),
		"project_counts": {pt: counts[pt] for pt in sorted(counts, key=order)},
		"project_total": sum(counts.values()),
		"sync": sync["counts"],
		"not_in_table": sync["not_in_table"],
		"allocation": allocation,
		"count_warnings": count_warnings,
	}


def _allocation(manifests, apartments: dict) -> list[dict]:
	"""Per tender manifest: how many it was tendered for (its Units) against how many the apartments use
	(their Qty added up), and on how many apartments."""
	used = {m.name: {"allocated": 0, "apartments": 0} for m in manifests}
	for apt in apartments.values():
		for row in apt["rows"].values():
			if row["manifest"] in used:
				used[row["manifest"]]["allocated"] += cint(row["qty"]) or 1
				used[row["manifest"]]["apartments"] += 1
	return [
		{"manifest": m.name, "label": _manifest_label(m), "project_type": m.project_type or KITCHEN_PROJECT_TYPE,
		 "tendered": cint(m.kitchens_to_tender), **used[m.name]}
		for m in manifests
	]


def _sync_state(site: str | None, site_name: str, apartments: dict) -> dict:
	"""Compare each apartment's units with their projects on the site: new, changed (and what) or in
	sync; and list the site's unit projects no unit has any more."""
	counts = {"new": 0, "changed": 0, "synced": 0, "undated": 0}
	projects = _unit_projects(site) if site else []
	left = _match_projects(apartments.values(), projects)
	by_name = {p.name: p for p in projects}
	labels = {"project_name": _("Name"), "fk_unit_name": _("Address"), "fk_block": _("Block"), "fk_core": _("Core"), "fk_floor": _("Level"), "fk_unit_qty": _("Qty"),
	          "fk_pre_production_manifest": _("Manifest"), "fk_unit_configuration": _("Apt Type"), "fk_unit": _("Unit"), "fk_spec_sheet": _("Spec Sheet")}
	spec_sheets = _unit_spec_sheets([apt.get("unit") for apt in apartments.values()])
	for apt in apartments.values():
		changes, missing = [], []
		configuration = build_configuration_code(apt["type"], site_name) if apt["type"] else None
		for row in apt["rows"].values():
			project_type = row["project_type"]
			for unit in row["units"]:
				label = _unit_label(project_type, unit["unit_no"], row["pt_total"])
				p = by_name.get(unit.get("match"))
				if not p:
					missing.append(label)
					continue
				want = {"project_name": build_unit_project_name(site_name, apt["number"], label), "fk_unit_name": apt["name"] or None,
				        "fk_block": apt["block"] or None, "fk_core": apt["core"] or None, "fk_floor": apt["floor"] or None, "fk_unit_qty": 1,
				        # the unit's final manifest (from its own drawing) once it has one
				        "fk_pre_production_manifest": unit.get("final") or row["manifest"],
				        "fk_unit_configuration": configuration, "fk_unit": apt.get("unit"), "fk_spec_sheet": spec_sheets.get(apt.get("unit"))}
				for field, value in want.items():
					if cstr(p.get(field) or "") != cstr(value or ""):
						changes.append(f"{_(label)} {labels[field]}")
		# the apartment's main fitted unit (rows are kitchen first) decides whether it's new
		main = next(iter(apt["rows"].values()), None)
		if main and not by_name.get(main["units"][0].get("match")):
			# its projects are made once it has a Delivery Date
			apt["sync"], apt["changes"] = ("new" if apt.get("delivery_date") else "undated"), []
		elif missing or changes:
			apt["sync"], apt["changes"] = "changed", changes + [_("{0} to create").format(_(label)) for label in missing]
		else:
			apt["sync"], apt["changes"] = "synced", []
		counts[apt["sync"]] += 1
	not_in_table = [p.project_name or p.name for p in left]
	return {"counts": counts, "not_in_table": not_in_table}


def _unit_projects(site: str) -> list:
	"""The unit projects on a site, oldest first."""
	return frappe.get_all("Project", filters={"fk_parent_project": site},
	                      fields=["name", "project_name", "project_type", "fk_house_number", "fk_unit_name", "fk_block", "fk_core", "fk_floor",
	                              "fk_unit_qty", "fk_pre_production_manifest", "fk_unit_configuration", "fk_unit", "fk_spec_sheet"],
	                      order_by="creation asc")


def _match_projects(apartments, projects: list) -> list:
	"""Give each unit (unit["match"]) its project: the one its row links to; failing that (projects from
	before the rows had links), the oldest one left of its apartment and project type. Returns the
	projects no unit took."""
	free = {p.name: p for p in projects}
	units = [(apt, row.get("project_type") or key, unit) for apt in apartments for key, row in apt["rows"].items() for unit in row["units"]]
	for _apt, _pt, unit in units:
		unit["match"] = unit["project"] if unit.get("project") in free else None
		if unit["match"]:
			free.pop(unit["match"])
	for apt, project_type, unit in units:
		if unit["match"]:
			continue
		p = next((p for p in free.values() if cstr(p.fk_house_number).upper() == apt["number"].upper() and p.project_type == project_type), None)
		if p:
			unit["match"] = free.pop(p.name).name
	return list(free.values())


# ---------------------------------------------------------------- create


BUILD_UNIT_PROJECTS = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units.build_unit_projects"


def queue_unit_projects(plan: str) -> bool:
	"""Make the projects of the plan's units that have a Delivery Date (and bring those already made up to date),
	in the background: one job per plan at a time, however many Units a save touches. False when the plan has
	no Company yet, so nothing can be made."""
	if not frappe.db.get_value("Pre Production Plan", plan, "company"):
		return False
	queued = frappe.flags.fk_unit_projects_queued = frappe.flags.fk_unit_projects_queued or set()
	if plan in queued:
		return True
	queued.add(plan)
	frappe.enqueue(BUILD_UNIT_PROJECTS, queue="long", timeout=3600, job_id=f"fk_unit_projects::{plan}", deduplicate=True,
	               enqueue_after_commit=True, tender=plan, now=frappe.flags.in_test)
	return True


def fill_type_manifests(doc) -> list[str]:
	"""Give each unit with no manifests its type's (the fitted units its Cabinet Vision drawing made).
	Returns the types still without any, whose units can't have projects yet."""
	defaults = _type_defaults(doc.name)
	rows, changed = [], False
	for r in _table_rows(doc):
		if r.get("manifest"):
			rows.append(r)
			continue
		mine = defaults.get(cstr(r.get("unit_type")).strip().upper(), {})
		for m in mine.values():
			rows.append({**{k: v for k, v in r.items() if k not in ("_child", "_row")}, "manifest": m["manifest"], "qty": m["qty"], "unit_no": 0})
			changed = True
		if not mine:
			rows.append(r)
	if changed:
		plan = _plan(doc, rows, _site_name(doc), where=_where_apartment)
		if not plan["errors"]:
			_save_units(doc, _child_rows(doc, plan["apartments"], _row_links(doc)))
	waiting = {cstr(r.get("unit_type")) for r in _table_rows(doc) if not r.get("manifest")}
	return sorted(t for t in waiting if t)


def sync_unit_projects(plan: str | None):
	"""Once a plan has unit projects, something they're built from changed outside a Unit (a type's spec
	sheet, a type's name, the site name): bring them up to date in the background, as a Unit save does."""
	if plan and frappe.db.get_value("Pre Production Plan", plan, "project"):
		queue_unit_projects(plan)


def build_unit_projects(tender: str):
	"""Background job: make the projects of the plan's units that have a Delivery Date, and update those
	already made whose unit has changed. A unit dated while this runs is picked up by another round."""
	for _round in range(3):
		if not _build_dated_unit_projects(tender):
			break


def _build_dated_unit_projects(tender: str) -> int:
	"""One round of build_unit_projects. Returns how many apartments it worked on."""
	doc = frappe.get_doc("Pre Production Plan", tender)
	if not doc.company:
		return 0
	site_name = _site_name(doc)
	# _plan also matches each unit to its project on the site (unit["match"]) and says what's to sync
	plan = _plan(doc, _table_rows(doc), site_name, where=_where_apartment)
	# dated units without their projects, and units whose projects no longer match them
	todo = [a for a in plan["apartments"] if a["rows"] and a.get("sync") in ("new", "changed")]
	if not todo:
		return 0
	stats = {"configurations": 0, "manifests": 0, "created": 0, "updated": 0, "on_final": 0, "kept_amended": []}
	frappe.db.set_value("Pre Production Plan", doc.name, {"unit_import_status": "Creating", "unit_import_summary": ""}, update_modified=False)
	frappe.db.commit()
	try:
		if plan["errors"]:
			raise frappe.ValidationError("\n".join(plan["errors"]))
		customer = _party_customer(doc)
		site = _ensure_site(doc, site_name, customer)
		spec_sheets = _unit_spec_sheets([a.get("unit") for a in todo])
		total, done = len(todo), 0

		for apt_type in plan["types"]:
			apartments = [a for a in todo if a["type"] == apt_type["code"]]
			if not apartments:
				continue
			code = build_configuration_code(apt_type["code"], site_name)
			_ensure_configuration(code, apt_type["code"], site_name)
			production = {
				m["manifest"]: _upsert_production_manifest(apt_type["code"], site_name, code, m["manifest"], m["project_type"], stats)
				for m in apt_type["manifests"]
			}
			# the type's configuration points at the manifests of its first apartment
			first = {r["project_type"]: r["manifest"] for r in apartments[0]["rows"]}
			slots = {CONFIGURATION_SLOT[pt]: production[m] for pt, m in first.items() if pt in CONFIGURATION_SLOT}
			main_manifest = first.get(KITCHEN_PROJECT_TYPE) or next(iter(first.values()), None)
			frappe.db.set_value("Project Unit Configuration", code, {"pre_production_manifest": main_manifest, **slots})
			stats["configurations"] += 1

			for apt in apartments:
				# a project per unit; the main one is the apartment's first fitted unit (its kitchen, or e.g. its
				# first wardrobe when it has no kitchen) and the other project types go under it
				main, main_type = None, apt["rows"][0]["project_type"] if apt["rows"] else None
				for row in apt["rows"]:
					for unit in row["units"]:
						parent = None if row["project_type"] == main_type else main
						# the first is the house's main fitted unit: it alone has the Survey, Drawing and Programming
						project = _upsert_unit(doc, site, site_name, customer, code, apt, row, unit, parent, production, stats,
						                       spec_sheets.get(apt.get("unit")), is_main=not main)
						if row["project_type"] == main_type and not main:
							main = project
						if unit["child"]:
							frappe.db.set_value("Unit Manifest", unit["child"], "project", project, update_modified=False)
				done += 1
				if done % 10 == 0 or done == total:
					frappe.publish_progress(done * 100 / total, title=_("Making unit projects"), doctype="Pre Production Plan", docname=doc.name,
					                        description=_("{0} of {1} apartments").format(done, total))
			frappe.db.commit()

		summary = _("Site {0}: {1} unit projects created, {2} updated. {3} on their final manifest.").format(
			site, stats["created"], stats["updated"], stats["on_final"])
		if stats["kept_amended"]:
			summary += " " + _("Kept the hand-amended manifest of {0}; see the comment on each.").format(", ".join(stats["kept_amended"]))
		frappe.db.set_value("Pre Production Plan", doc.name, {"unit_import_status": "Completed", "unit_import_summary": summary, "project": site}, update_modified=False)
		frappe.db.commit()
		frappe.publish_realtime("tender_units_done", {"tender": doc.name, "ok": True, "site": site, "summary": summary}, user=frappe.session.user)
		return total
	except Exception:
		frappe.db.rollback()
		frappe.db.set_value("Pre Production Plan", tender, {"unit_import_status": "Failed", "unit_import_summary": frappe.get_traceback()[-4000:]}, update_modified=False)
		frappe.db.commit()
		frappe.publish_realtime("tender_units_done", {"tender": tender, "ok": False}, user=frappe.session.user)
		raise


def _party_customer(doc) -> str:
	"""The tender's Customer, converting its Lead (ERPNext's own Lead -> Customer) if need be."""
	if doc.party_type == "Customer":
		return doc.party_name
	lead = doc.party_name
	customer = frappe.db.get_value("Customer", {"lead_name": lead}, "name")
	if not customer:
		from erpnext.crm.doctype.lead.lead import make_customer

		new = make_customer(lead)
		new.insert()
		customer = new.name
	title = frappe.db.get_value("Customer", customer, "customer_name") or customer
	frappe.db.set_value("Pre Production Plan", doc.name, {"party_type": "Customer", "party_name": customer, "party_title": title}, update_modified=False)
	doc.party_type, doc.party_name = "Customer", customer
	return customer


def _plan_site(doc):
	"""The site project the plan's projects were made under, if it's still there."""
	if doc.project:
		return frappe.db.get_value("Project", doc.project, ["name", "fk_pre_production_plan"], as_dict=True)


def _ensure_site(doc, site_name: str, customer: str) -> str:
	site = (_plan_site(doc) or {}).get("name") or \
		frappe.db.get_value("Project", {"project_type": SITE_PROJECT_TYPE, "project_name": site_name}, "name")
	values = {"customer": customer, "fk_developer": customer, "fk_pre_production_plan": doc.name, "project_name": site_name}
	if site:
		frappe.db.set_value("Project", site, values)
		return site
	project = frappe.get_doc({"doctype": "Project", "project_name": site_name, "project_type": SITE_PROJECT_TYPE,
	                         "company": doc.company, "status": "Open", **values})
	project.insert()
	return project.name


def _ensure_configuration(code: str, apt_type: str, site_name: str):
	if not frappe.db.exists("Project Unit Configuration", code):
		frappe.get_doc({"doctype": "Project Unit Configuration", "configuration_code": code,
		                "configuration_name": build_configuration_display_name(apt_type, site_name),
		                "scope": "Project Template"}).insert(ignore_permissions=True)


def _upsert_production_manifest(prefix, site_name, configuration, tender_manifest, project_type, stats) -> str:
	"""A Project Template manifest built from a Pre Production Manifest's item rows: an apartment type's
	(prefix: the type), or one unit's from its final manifest (prefix: the unit's number)."""
	code = f"{prefix.strip()}-{tender_manifest}-{normalize_site_scope(site_name)}"
	category = MANIFEST_CATEGORY.get(project_type, "Unit")
	items = []
	for line in _manifest_rows(frappe.get_doc("Pre Production Manifest", tender_manifest)):
		# the BOM the tender costed the row from, else the item's own
		bom = line["bom"] or resolve_manifest_linked_bom(line["item_code"])
		items.append({
			"item_code": line["item_code"],
			"description": line["item_name"],
			"qty": line["qty"],
			"uom": line["uom_code"],
			"room": "Appliances" if "APPLIANCE" in (line["section"] or "").upper() else category,
			"linked_bom": bom,
			"label_category": resolve_label_category(line["item_code"], bom),
		})
	if frappe.db.exists("Manifest", code):
		manifest = frappe.get_doc("Manifest", code)
		manifest.set("items", items)
		manifest.update({"manifest_category": category, "configuration": configuration})
	else:
		manifest = frappe.get_doc({"doctype": "Manifest", "manifest_code": code, "scope": "Project Template",
		                           "manifest_category": category, "configuration": configuration, "items": items})
	manifest.flags.ignore_permissions = True
	manifest.save()
	stats["manifests"] += 1
	return manifest.name


def _expected_start_date(template: str | None, delivery_date: str | None) -> str | None:
	"""The project's start date, worked backwards from the apartment's Delivery Date: finds the
	template's Delivery task and its day offset, then shifts the whole schedule so that task's
	calculated date lands exactly on Delivery Date. Every other task (before or after Delivery)
	falls out of the existing forward calculation in copy_from_template() once this is set."""
	if not template or not delivery_date:
		return None
	for task in frappe.get_all("Project Template Task", filters={"parent": template}, pluck="task"):
		task_type, start = frappe.db.get_value("Task", task, ["type", "start"])
		if task_type == "Delivery":
			return add_days(getdate(delivery_date), -cint(start))
	return None


def _upsert_unit(doc, site, site_name, customer, configuration, apt, row, unit, parent_unit, production, stats, spec_sheet=None,
                 is_main=True) -> str:
	"""One unit's project: Unit 101 | Robe | Site, or Robe 1 / Robe 2 when the apartment has two. It's on its
	final manifest (from the unit's own Cabinet Vision drawing) once it has one, else on its type's."""
	project_type = row["project_type"]
	values = {
		"project_name": build_unit_project_name(site_name, apt["number"], _unit_label(project_type, unit["unit_no"], row.get("pt_total") or row["qty"])),
		"project_type": project_type,
		"fk_parent_project": site,
		"fk_house_number": apt["number"],
		"fk_unit_name": apt["name"] or None,
		"fk_block": apt["block"] or None,
		"fk_core": apt["core"] or None,
		"fk_floor": apt["floor"] or None,
		"fk_unit_qty": 1,
		"fk_parent_unit_project": parent_unit,
		"fk_unit_configuration": configuration,
		"fk_pre_production_manifest": unit.get("final") or row["manifest"],
		"fk_unit": apt.get("unit"),
		"fk_spec_sheet": spec_sheet,
		"company": doc.company,
		"customer": customer,
		"fk_developer": customer,
	}
	template = _project_template(doc, spec_sheet)
	# its own Delivery Date, else its planned one from the plan's rough-cut schedule
	delivery_date = apt.get("delivery_date") or (apt.get("unit") and frappe.db.get_value(
		"Pre Production Plan Schedule", {"parenttype": "Pre Production Plan", "parent": doc.name, "unit": apt.get("unit")}, "scheduled_date"))
	start_date = _expected_start_date(template, delivery_date)
	if start_date:
		values["expected_start_date"] = start_date
	if unit.get("final"):
		effective = _upsert_production_manifest(apt["number"], site_name, configuration, unit["final"], project_type, stats)
		stats["on_final"] += 1
	else:
		effective = production[row["manifest"]]
	existing = unit.get("match")
	if existing:
		if _keep_amended(existing, effective, unit.get("final")):
			stats["kept_amended"].append(values["project_name"])
		else:
			values["fk_effective_manifest"] = effective
		frappe.db.set_value("Project", existing, values)
		_apply_template_if_no_tasks(existing, template)
		if not is_main:
			_drop_house_tasks(existing)
		schedule_unit_tasks(existing, delivery_date)
		build_from_final_manifest(existing, unit.get("final"))
		stats["updated"] += 1
		return existing
	project = frappe.get_doc({"doctype": "Project", "status": "Open", "fk_effective_manifest": effective, **values,
	                         **({"project_template": template} if template else {})})
	project.insert()
	if not is_main:
		_drop_house_tasks(project.name)
	schedule_unit_tasks(project.name, delivery_date)
	build_from_final_manifest(project.name, unit.get("final"))
	stats["created"] += 1
	return project.name


def _project_template(doc, spec_sheet: str | None) -> str | None:
	"""The tasks a unit's projects get: its spec sheet's Project Template (e.g. one with Painted Doors), else
	the plan's old plan-wide one, else the Standard Template."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan import DEFAULT_PROJECT_TEMPLATE

	template = spec_sheet and frappe.get_cached_value("Spec Sheet", spec_sheet, "project_template")
	template = template or doc.project_template
	if not template and frappe.db.exists("Project Template", DEFAULT_PROJECT_TEMPLATE):
		template = DEFAULT_PROJECT_TEMPLATE
	return template


def _apply_template_if_no_tasks(project: str, template: str | None):
	if not template or frappe.db.exists("Task", {"project": project}):
		return
	if frappe.db.get_value("Project", project, "project_template") not in (None, "", template):
		return
	# project_template is set-only-once on the form; set it, then save to copy the tasks
	frappe.db.set_value("Project", project, "project_template", template, update_modified=False)
	frappe.get_doc("Project", project).save()


def _drop_house_tasks(project: str):
	"""A fitted unit that isn't its house's main one has no Survey, Drawing or Programming of its own: they're
	done once for the house, on the main one's project. Only tasks nobody has started or booked time to go."""
	for task in frappe.get_all("Task", filters={"project": project, "type": ["in", HOUSE_TASK_TYPES], "status": "Open"}, pluck="name"):
		if not frappe.db.exists("Timesheet Detail", {"task": task}):
			# its ToDos go with it (it was assigned to its role's people when it was made)
			frappe.db.delete("ToDo", {"reference_type": "Task", "reference_name": task})
			frappe.delete_doc("Task", task, ignore_permissions=True)


def _holidays(company: str | None) -> set:
	"""The company's holidays (weekends are skipped anyway): from its Holiday List Assignments (HRMS), each
	list counting from its From Date until the next assignment takes over, and from its Default Holiday List
	with the other holiday lists for the periods that one doesn't cover (lists are often kept a year each,
	Ireland Holiday 2026, ... 2027, and a project planned now runs into next year)."""
	if not company:
		return set()
	days = set()
	if frappe.db.table_exists("Holiday List Assignment"):
		assignments = frappe.get_all("Holiday List Assignment", filters={"docstatus": 1, "applicable_for": "Company", "assigned_to": company},
		                             fields=["holiday_list", "from_date"], order_by="from_date asc")
		for i, a in enumerate(assignments):
			until = getdate(assignments[i + 1].from_date) if i + 1 < len(assignments) else None
			for d in frappe.get_all("Holiday", filters={"parent": a.holiday_list}, pluck="holiday_date"):
				if getdate(d) >= getdate(a.from_date) and (not until or getdate(d) < until):
					days.add(getdate(d))
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list")
	if holiday_list:
		start, end = frappe.db.get_value("Holiday List", holiday_list, ["from_date", "to_date"])
		lists = [holiday_list] + frappe.get_all("Holiday List", filters=[["name", "!=", holiday_list]],
		                                        or_filters=[["to_date", "<", start], ["from_date", ">", end]], pluck="name")
		days |= {getdate(d) for d in frappe.get_all("Holiday", filters={"parent": ["in", lists]}, pluck="holiday_date")}
	return days


def _is_working_day(day, holidays: set) -> bool:
	return day.weekday() < 5 and day not in holidays


def _add_working_days(day, days: int, holidays: set):
	"""`days` working days after `day` (before it, when negative); 0 is `day` itself."""
	step = 1 if days >= 0 else -1
	for _i in range(abs(days)):
		day = add_days(day, step)
		while not _is_working_day(day, holidays):
			day = add_days(day, step)
	return day


def schedule_unit_tasks(project: str, delivery_date=None) -> int:
	"""Put a unit project's template tasks on working days: the template's start and duration count working
	days (Monday to Friday, less the company's holidays), a 1-day task starts and ends the same day, and the
	Delivery task lands on the unit's Delivery Date (the working day before, if that isn't one). Without a
	Delivery Date, the schedule starts at the project's Expected Start Date. Only tasks still Open move: one
	that's started or done keeps its dates. Returns how many tasks moved."""
	tasks = frappe.db.sql(
		"""select t.name, t.status, t.exp_start_date, t.exp_end_date, tt.start, tt.duration, tt.type
		from `tabTask` t join `tabTask` tt on tt.name = t.template_task
		where t.project = %s""", (project,), as_dict=True)
	if not tasks:
		return 0
	company, expected_start = frappe.db.get_value("Project", project, ["company", "expected_start_date"])
	holidays = _holidays(company)
	delivery = next((t for t in tasks if t.type == "Delivery"), None)
	if delivery_date and delivery:
		day = getdate(delivery_date)
		while not _is_working_day(day, holidays):
			day = add_days(day, -1)
		anchor = _add_working_days(day, -cint(delivery.start), holidays)
	elif expected_start:
		anchor = getdate(expected_start)
		while not _is_working_day(anchor, holidays):
			anchor = add_days(anchor, 1)
	else:
		return 0
	moved, starts, ends = 0, [], []
	for t in tasks:
		start = _add_working_days(anchor, cint(t.start), holidays)
		end = _add_working_days(start, max(cint(t.duration), 1) - 1, holidays)
		if t.status != "Open":
			starts.append(getdate(t.exp_start_date) if t.exp_start_date else start)
			ends.append(getdate(t.exp_end_date) if t.exp_end_date else end)
			continue
		starts.append(start)
		ends.append(end)
		if (t.exp_start_date and getdate(t.exp_start_date)) == start and (t.exp_end_date and getdate(t.exp_end_date)) == end:
			continue
		frappe.db.set_value("Task", t.name, {"exp_start_date": start, "exp_end_date": end}, update_modified=False)
		# its people's ToDos are due on its new end date
		update_todo_dates(t.name, end)
		moved += 1
	# from its first task: a fitted unit without the house's tasks starts at Cut
	frappe.db.set_value("Project", project, {"expected_start_date": min(starts), "expected_end_date": max(ends)}, update_modified=False)
	return moved


def _unit_spec_sheets(units: list) -> dict:
	"""{Unit: its Unit Type's spec sheet}."""
	units = [u for u in units if u]
	if not units:
		return {}
	return dict(frappe.db.sql(
		"""select u.name, t.spec_sheet from `tabUnit` u join `tabUnit Type` t on t.name = u.unit_type where u.name in %s""", (units,)))


def _root_manifest(manifest: str | None) -> str | None:
	"""The manifest a hand-amended one (Unit Snapshot) was amended from, through any amendments of it."""
	seen = set()
	while manifest and manifest not in seen:
		seen.add(manifest)
		scope, based_on = frappe.db.get_value("Manifest", manifest, ["scope", "based_on_manifest"]) or (None, None)
		if scope != "Unit Snapshot" or not based_on:
			return manifest
		manifest = based_on
	return manifest


def _keep_amended(project: str, effective: str, final: str | None) -> bool:
	"""Whether a project keeps the manifest someone amended for its unit by hand (Unit Snapshot) rather than
	take `effective`. It always does; when the amendment was made from something else (say the type's
	manifest, and now the unit's final manifest is in) the project says so in a comment, once."""
	current = frappe.db.get_value("Project", project, "fk_effective_manifest")
	if not (current and frappe.db.get_value("Manifest", current, "scope") == "Unit Snapshot"):
		return False
	if _root_manifest(current) != effective:
		text = _("A newer manifest ({0}{1}) is in for this unit, but its manifest was amended by hand ({2}), so the amended one is kept. "
		         "Amend it again from the new one if it should change.").format(effective, f", from {final}" if final else "", current)
		if not frappe.db.exists("Comment", {"reference_doctype": "Project", "reference_name": project, "content": text}):
			frappe.get_doc("Project", project).add_comment("Comment", text)
	return True


def apply_final_manifests(unit: str) -> list[str]:
	"""Put a Unit's existing projects on its final manifests (called when its own drawing makes them), without
	a Sync: each project with a final manifest on its row gets that manifest, unless it was amended by hand.
	Returns the projects changed."""
	doc = frappe.get_doc("Unit", unit)
	changed = []
	stats = {"manifests": 0}
	for row in doc.manifests:
		if not (row.project and row.final_manifest):
			continue
		project = frappe.db.get_value("Project", row.project, ["name", "project_type", "fk_house_number", "fk_parent_project",
		                                                      "fk_unit_configuration", "fk_pre_production_manifest"], as_dict=True)
		if not project:
			continue
		site_name = frappe.db.get_value("Project", project.fk_parent_project, "project_name") if project.fk_parent_project else None
		if not site_name:
			continue
		effective = _upsert_production_manifest(project.fk_house_number or doc.number, site_name, project.fk_unit_configuration,
		                                        row.final_manifest, project.project_type, stats)
		values = {"fk_pre_production_manifest": row.final_manifest, "fk_unit": doc.name}
		if not _keep_amended(project.name, effective, row.final_manifest):
			values["fk_effective_manifest"] = effective
		frappe.db.set_value("Project", project.name, values)
		# what's labelled and scanned: the drawing's cabinets, panels, worktops, appliances...
		build_from_final_manifest(project.name, row.final_manifest)
		changed.append(project.name)
	return changed


# ---------------------------------------------------------------- shared


def _get_tender(tender: str, ptype: str):
	doc = frappe.get_doc("Pre Production Plan", tender)
	doc.check_permission(ptype)
	return doc


def _site_name(doc) -> str:
	return (doc.unit_site_name or doc.tender_name or "").strip()


def _tender_manifests(tender: str) -> list:
	"""The tender's manifests, kitchens first, each with its slot: the column it fills for an apartment,
	its fitted unit (Kitchen, Bedroom 1 Robe, Bedroom 2 Robe...) or, without one, its project type."""
	# the plan's (unit types') manifests; a unit's final manifests are on its own rows
	manifests = frappe.get_all("Pre Production Manifest", filters={"pre_production_plan": tender, "unit": ["is", "not set"]},
	                           fields=["name", "tender_name", "project_type", "kitchens_to_tender", "fitted_unit_type"], order_by="name")
	units = dict(frappe.get_all("Fitted Unit Type", filters={"name": ["in", [m.fitted_unit_type for m in manifests if m.fitted_unit_type] or [""]]},
	                            fields=["name", "fitted_unit_name"], as_list=True))
	for m in manifests:
		m.project_type = m.project_type or KITCHEN_PROJECT_TYPE
		m.slot = units.get(m.fitted_unit_type) or m.project_type
	return sorted(manifests, key=lambda m: (_slot_order(m.slot, m.project_type), m.name))


def _slot_order(slot: str, project_type: str) -> tuple:
	"""Kitchen first, then by project type, then by name (Bedroom 1 Robe before Bedroom 2 Robe)."""
	return (project_type != KITCHEN_PROJECT_TYPE, project_type, slot != project_type, slot)


def _type_defaults(tender: str) -> dict:
	"""{APT TYPE: {slot: {"manifest", "qty"}}}: the manifests an apartment of each type gets, from the
	plan's fitted unit types that have one."""
	defaults: dict[str, dict] = {}
	names = type_names(tender)
	for u in frappe.get_all("Fitted Unit Type", filters={"pre_production_plan": tender, "manifest": ["is", "set"]},
	                        fields=["unit_type", "fitted_unit_name", "manifest", "qty"]):
		defaults.setdefault(names.get(u.unit_type, u.unit_type or "").strip().upper(), {})[u.fitted_unit_name] = {"manifest": u.manifest, "qty": u.qty or 1}
	return defaults


def _manifest_label(m) -> str:
	return f"{m.name} · {m.tender_name}" if m.tender_name else m.name


def _manifest_rows(manifest) -> list[dict]:
	"""A Pre Production Manifest's item rows with a quantity, in order."""
	rows = [r.as_dict() for r in manifest.rows if r.item_code and flt(r.qty) > 0]
	items = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", [r["item_code"] for r in rows] or [""]]},
	                                          fields=["name", "item_name", "stock_uom"])}
	out = []
	for r in rows:
		item = items.get(r["item_code"])
		if not item:
			continue
		uom = r.get("uom") or item.stock_uom
		out.append({
			"section": (r.get("section") or "").title(),
			"label": r.get("label"),
			"item_code": r["item_code"],
			"item_name": item.item_name,
			"qty": flt(r.get("qty")),
			"uom": uom,
			"uom_code": uom if frappe.db.exists("UOM", uom) else item.stock_uom,
			"bom": r.get("bom") or "",
		})
	return out


def _rows(ws, wanted: list[str], header_row: int = 1, columns: int | None = None):
	"""(row number, {header: value}) for the non-blank data rows under header_row, by header name;
	only the first `columns` columns are read (the rest of the sheet can hold other things). Old header
	names (Floor, Unit Name) are read as their new ones."""
	headers = [OLD_HEADERS.get(h, h) for h in (cstr(c.value).strip() for c in next(ws.iter_rows(min_row=header_row, max_row=header_row, max_col=columns)))]
	index = {h: i for i, h in enumerate(headers)}
	for n, values in enumerate(ws.iter_rows(min_row=header_row + 1, max_col=columns, values_only=True), start=header_row + 1):
		if not any(v not in (None, "") for v in values):
			continue
		yield n, {h: (values[index[h]] if h in index and index[h] < len(values) else None) for h in wanted}


def _text(value) -> str:
	"""A cell as text; whole-number floats (101.0) as 101."""
	if isinstance(value, float) and value == int(value):
		return str(int(value))
	return cstr(value).strip()


def _date(value) -> tuple[str, bool]:
	"""A cell or typed value as an ISO date string; blank is valid (""). The second value is False
	when the input wasn't blank but isn't a date, so the caller can report it."""
	text = _text(value)
	if not text:
		return "", True
	try:
		return str(getdate(value if not isinstance(value, str) else text)), True
	except Exception:
		return text, False


def _whole_number(value, default):
	"""int for whole numbers (blank -> default), None when it isn't one."""
	if value in (None, ""):
		return default
	try:
		number = float(value)
	except (TypeError, ValueError):
		return None
	if number < 0 or number != int(number):
		return None
	return int(number)
