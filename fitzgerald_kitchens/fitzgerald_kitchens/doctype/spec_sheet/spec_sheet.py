# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec Sheet: what's specified for a group of a Pre Production Plan's apartment types (e.g. Houses,
Apartments, Part V). It's a record of the specification, not a price: each line names the Item chosen
from its Item Group, or a value, with a quantity per unit. A new sheet copies its Spec Template's lines;
after that its lines are its own. Raise its revision when a changed spec is sent out again.

Lines with a Door Grid Position are laid out as the door grid (a row per position, a column per line
name), and the lines under "Other items for this site" are the site's extras, offered to other sheets."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan import DEFAULT_PROJECT_TEMPLATE
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_template.spec_template import clean_line, get_template_lines
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import plan_unit_types, refresh_unit_types
from fitzgerald_kitchens.fitzgerald_kitchens.utils.item_groups import item_can_be_picked, pick_filters


# the sheet's own extras (bench seat, coffee machine...); other sheets offer them as "Used on other sites"
OTHER_ITEMS_CATEGORY = "Other items for this site"


class SpecSheet(Document):
	def validate(self):
		if self.is_new() and self.spec_template and not self.lines:
			for line in get_template_lines(self.spec_template):
				self.append("lines", line)
		self.spec_name = (self.spec_name or "").strip()
		if not self.project_template and frappe.db.exists("Project Template", DEFAULT_PROJECT_TEMPLATE):
			self.project_template = DEFAULT_PROJECT_TEMPLATE
		self._validate_lines()
		self._validate_unit_types()
		# one note per category, and none left blank
		notes = {}
		for row in self.category_notes:
			text = (row.notes or "").strip()
			if text:
				notes[(row.category or "").strip()] = text
		self.set("category_notes", [{"category": c, "notes": t} for c, t in notes.items()])
		self.revision = max(cint(self.revision), 1)

	def _validate_lines(self):
		for row in self.lines:
			clean_line(row)
			if not row.appliance_details:
				row.fitting = None
			if row.kind == "Attribute":
				if row.attribute_type == "Yes/No" and row.value:
					value = row.value.strip().lower()
					if value not in ("yes", "no"):
						frappe.throw(_("Row {0} ({1}): answer Yes or No.").format(row.idx, frappe.bold(row.line)))
					row.value = value.title()
				continue
			if row.item and not item_can_be_picked(row.item, row.picks_from_type, row.picks_from):
				frappe.throw(_("Row {0} ({1}): {2} isn't in {3} {4}{5}.").format(
					row.idx, frappe.bold(row.line), frappe.bold(row.item), _(row.picks_from_type), frappe.bold(row.picks_from),
					_(" (tag it on the Item's Spec Groups)") if row.picks_from_type == "Spec Group" else ""))

	def _validate_unit_types(self):
		types = plan_unit_types(self.pre_production_plan)
		taken = _types_on_other_sheets(self.pre_production_plan, self.name)
		seen = set()
		for row in self.unit_types:
			label = frappe.bold(types.get(row.unit_type, {}).get("unit_type_name") or row.unit_type)
			if row.unit_type in seen:
				frappe.throw(_("Unit Type {0} is listed twice.").format(label))
			seen.add(row.unit_type)
			if row.unit_type not in types:
				frappe.throw(_("Unit Type {0} isn't one of Pre Production Plan {1}'s.").format(label, self.pre_production_plan))
			if row.unit_type in taken:
				frappe.throw(_("Unit Type {0} is already on Spec Sheet {1}.").format(label, taken[row.unit_type]))
			row.units = types[row.unit_type]["units"]

	def on_update(self):
		refresh_unit_types(self.pre_production_plan)
		if self.has_value_changed("pre_production_plan") and self.get_doc_before_save():
			refresh_unit_types(self.get_doc_before_save().pre_production_plan)
		# the manifests take their Items and quantities from the sheet: made again from the drawings, in the background
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import queue_manifest_refresh

		queue_manifest_refresh(self.pre_production_plan)
		if self.has_value_changed("pre_production_plan") and self.get_doc_before_save():
			queue_manifest_refresh(self.get_doc_before_save().pre_production_plan)

	def on_trash(self):
		for doctype in ("Unit Type", "Cabinet Vision Job", "Fitted Unit Type"):
			frappe.db.set_value(doctype, {"spec_sheet": self.name}, "spec_sheet", None, update_modified=False)
		frappe.db.sql("""update `tabUnit` set spec_sheet = null where spec_sheet = %s""", self.name)
		# its units' projects no longer have a spec sheet
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import sync_unit_projects

		sync_unit_projects(self.pre_production_plan)


def _types_on_other_sheets(plan: str | None, sheet: str | None) -> dict:
	"""{Unit Type: spec sheet} for the plan's other spec sheets."""
	if not plan:
		return {}
	return dict(frappe.db.sql(
		"""select t.unit_type, s.name from `tabSpec Sheet Unit Type` t join `tabSpec Sheet` s on s.name = t.parent
		where s.pre_production_plan = %s and s.name != %s""",
		(plan, sheet or ""),
	))


@frappe.whitelist()
def get_unit_types(plan: str, sheet: str | None = None) -> list[dict]:
	"""The plan's unit types and their unit counts, each with the other spec sheet it's on, if any."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	taken = _types_on_other_sheets(plan, sheet)
	return [{**t, "spec_sheet": taken.get(name)} for name, t in plan_unit_types(plan).items()]


@frappe.whitelist()
def get_plan_spec_sheets(plan: str) -> dict:
	"""Rows for the Spec Sheets table on the Pre Production Plan form, and the plan's apartment types
	that no spec sheet covers yet."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	if not frappe.has_permission("Spec Sheet", "read"):
		return {"spec_sheets": [], "not_covered": [], "can_read": False}
	sheets = frappe.get_all("Spec Sheet", filters={"pre_production_plan": plan},
	                        fields=["name", "spec_name", "spec_template", "revision", "modified"], order_by="creation asc")
	names = [s.name for s in sheets] or [""]
	types: dict[str, list] = {}
	for t in frappe.get_all("Spec Sheet Unit Type", filters={"parent": ["in", names], "parenttype": "Spec Sheet"},
	                        fields=["parent", "unit_type", "units"], order_by="idx"):
		types.setdefault(t.parent, []).append(t)
	lines = {name: (total, filled) for name, total, filled in frappe.db.sql(
		"""select parent, count(*), sum(ifnull(item, '') != '' or ifnull(value, '') != '')
		from `tabSpec Sheet Line` where parent in %s and parenttype = 'Spec Sheet' group by parent""", (names,))}
	units = plan_unit_types(plan)
	for s in sheets:
		s.unit_types = [units.get(t.unit_type, {}).get("unit_type_name") or t.unit_type for t in types.get(s.name, [])]
		# the plan's current count, else what the sheet last saw
		s.units = sum(units.get(t.unit_type, {}).get("units", t.units or 0) for t in types.get(s.name, []))
		s.lines, s.filled = (int(v or 0) for v in lines.get(s.name, (0, 0)))
	covered = {t.unit_type for ts in types.values() for t in ts}
	not_covered = [t["unit_type_name"] for name, t in units.items() if name not in covered]
	return {"spec_sheets": sheets, "not_covered": not_covered, "can_read": True}


def _stock(items: list[str]) -> dict[str, float]:
	"""{Item: quantity in stock across every warehouse}."""
	if not items:
		return {}
	return {item: flt(qty) for item, qty in frappe.db.sql(
		"select item_code, sum(actual_qty) from `tabBin` where item_code in %s group by item_code", (items,))}


@frappe.whitelist()
def get_item_stock(items: str | list) -> dict:
	"""The picked Items' names and stock, for the sheet's "Code MT514 · 0 in stock"."""
	items = frappe.parse_json(items) if isinstance(items, str) else items
	items = [i for i in set(items or []) if i]
	if not items:
		return {}
	found = frappe.get_list("Item", filters={"name": ["in", items]}, fields=["name", "item_name"], limit_page_length=0)
	stock = _stock([i.name for i in found])
	return {i.name: {"item_name": i.item_name, "stock": stock.get(i.name, 0)} for i in found}


@frappe.whitelist()
def get_pick_options(picks_from_type: str | None = None, picks_from: str | None = None, txt: str | None = None) -> list[dict]:
	"""The Items a line can pick (its Item Group's or its Spec Group's; see pick_filters), with their stock."""
	if not picks_from or picks_from_type not in ("Item Group", "Spec Group"):
		return []
	or_filters = None
	if txt and txt.strip():
		like = f"%{txt.strip()}%"
		or_filters = [["Item", "name", "like", like], ["Item", "item_name", "like", like]]
	items = frappe.get_list("Item", filters=pick_filters(picks_from_type, picks_from), or_filters=or_filters, distinct=True,
	                        fields=["name", "item_name", "item_group"], order_by="item_name asc", limit_page_length=200)
	stock = _stock([i.name for i in items])
	for i in items:
		i.stock = stock.get(i.name, 0)
	return items


@frappe.whitelist()
def get_other_site_items(sheet: str | None = None) -> list[dict]:
	"""The extras other spec sheets list under Other items for this site, most used first, each with
	how its last use was set up (kind, what it picks from, quantity label)."""
	if not frappe.has_permission("Spec Sheet", "read"):
		return []
	rows = frappe.db.sql(
		"""select l.line, l.kind, l.picks_from_type, l.picks_from, l.attribute_type, l.qty_label, l.show_to_factory
		from `tabSpec Sheet Line` l
		where l.parenttype = 'Spec Sheet' and l.category = %s and l.parent != %s and ifnull(l.line, '') != ''
		order by l.modified desc""",
		(OTHER_ITEMS_CATEGORY, sheet or ""), as_dict=True)
	by_name: dict[str, dict] = {}
	for row in rows:
		key = row.line.strip().lower()
		if key not in by_name:
			by_name[key] = {**row, "uses": 0}
		by_name[key]["uses"] += 1
	return sorted(by_name.values(), key=lambda r: -cint(r["uses"]))
