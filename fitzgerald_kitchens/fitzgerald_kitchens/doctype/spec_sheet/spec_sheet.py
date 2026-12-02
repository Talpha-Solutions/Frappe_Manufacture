# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec Sheet: what's specified for a group of a Pre Production Plan's apartment types (e.g. Houses,
Apartments, Part V). It's a record of the specification, not a price: each line names the Item chosen
from its Item Group, or a value, with a quantity per unit. A new sheet copies its Spec Template's lines;
after that its lines are its own. Each entry under Changes adds one to the revision."""

import frappe
from frappe import _
from frappe.model.document import Document
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_template.spec_template import clean_line, get_template_lines
from fitzgerald_kitchens.fitzgerald_kitchens.utils.item_groups import item_in_group


class SpecSheet(Document):
	def validate(self):
		if self.is_new() and self.spec_template and not self.lines:
			for line in get_template_lines(self.spec_template):
				self.append("lines", line)
		self.spec_name = (self.spec_name or "").strip()
		self._validate_lines()
		self._validate_unit_types()
		# one note per category, and none left blank
		notes = {}
		for row in self.category_notes:
			text = (row.notes or "").strip()
			if text:
				notes[(row.category or "").strip()] = text
		self.set("category_notes", [{"category": c, "notes": t} for c, t in notes.items()])
		for change in self.changes:
			change.changed_by = change.changed_by or frappe.session.user
		self.revision = 1 + len(self.changes)

	def _validate_lines(self):
		for row in self.lines:
			clean_line(row)
			if row.kind == "Attribute":
				if row.attribute_type == "Yes/No" and row.value:
					value = row.value.strip().lower()
					if value not in ("yes", "no"):
						frappe.throw(_("Row {0} ({1}): answer Yes or No.").format(row.idx, frappe.bold(row.line)))
					row.value = value.title()
				continue
			if row.item and row.item_group and not item_in_group(row.item, row.item_group):
				frappe.throw(_("Row {0} ({1}): {2} isn't in Item Group {3}.").format(
					row.idx, frappe.bold(row.line), frappe.bold(row.item), frappe.bold(row.item_group)))

	def _validate_unit_types(self):
		types = plan_unit_types(self.pre_production_plan)
		taken = _types_on_other_sheets(self.pre_production_plan, self.name)
		seen = set()
		for row in self.unit_types:
			row.unit_type = (row.unit_type or "").strip()
			key = row.unit_type.upper()
			if key in seen:
				frappe.throw(_("Apt Type {0} is listed twice.").format(frappe.bold(row.unit_type)))
			seen.add(key)
			# the plan's Units may not be entered yet; once they are, the types must be among them
			if types and key not in types:
				frappe.throw(_("Apt Type {0} isn't on Pre Production Plan {1}'s Units.").format(
					frappe.bold(row.unit_type), self.pre_production_plan))
			if key in taken:
				frappe.throw(_("Apt Type {0} is already on Spec Sheet {1}.").format(frappe.bold(row.unit_type), taken[key]))
			row.units = types.get(key, {}).get("units", 0)


def plan_unit_types(plan: str | None) -> dict:
	"""The plan's apartment types from its Units table: {TYPE: {"unit_type", "units"}}, units counted
	per apartment (rows sharing an Apt No are one apartment)."""
	if not plan:
		return {}
	types: dict[str, dict] = {}
	for unit_type, number in frappe.get_all("Tender Unit Type", filters={"parent": plan, "parenttype": "Pre Production Plan"},
	                                        fields=["unit_type", "number"], as_list=True):
		unit_type = (unit_type or "").strip()
		if not unit_type:
			continue
		t = types.setdefault(unit_type.upper(), {"unit_type": unit_type, "numbers": set()})
		t["numbers"].add((number or "").upper())
	return {key: {"unit_type": t["unit_type"], "units": len(t["numbers"])} for key, t in types.items()}


def _types_on_other_sheets(plan: str | None, sheet: str | None) -> dict:
	"""{TYPE: spec sheet} for the plan's other spec sheets."""
	if not plan:
		return {}
	rows = frappe.db.sql(
		"""select t.unit_type, s.name from `tabSpec Sheet Unit Type` t join `tabSpec Sheet` s on s.name = t.parent
		where s.pre_production_plan = %s and s.name != %s""",
		(plan, sheet or ""),
	)
	return {(unit_type or "").strip().upper(): name for unit_type, name in rows}


@frappe.whitelist()
def get_unit_types(plan: str, sheet: str | None = None) -> list[dict]:
	"""The plan's apartment types and their unit counts, each with the other spec sheet it's on, if any."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	taken = _types_on_other_sheets(plan, sheet)
	return [{**t, "spec_sheet": taken.get(key)} for key, t in sorted(plan_unit_types(plan).items())]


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
		s.unit_types = [t.unit_type for t in types.get(s.name, [])]
		# the plan's current count, else what the sheet last saw
		s.units = sum(units.get(t.unit_type.upper(), {}).get("units", t.units or 0) for t in types.get(s.name, []))
		s.lines, s.filled = (int(v or 0) for v in lines.get(s.name, (0, 0)))
	covered = {t.upper() for s in sheets for t in s.unit_types}
	not_covered = [t["unit_type"] for key, t in sorted(units.items()) if key not in covered]
	return {"spec_sheets": sheets, "not_covered": not_covered, "can_read": True}
