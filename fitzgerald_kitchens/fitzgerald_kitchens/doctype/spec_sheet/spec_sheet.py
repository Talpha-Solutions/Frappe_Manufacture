# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec Sheet: what's specified for a group of a Pre Production Plan's apartment types (e.g. Houses,
Apartments, Part V). It's a record of the specification, not a price: each line names the Item chosen
from its Item Group, or a value, with a quantity per unit. A new sheet copies its Spec Template's lines;
after that its lines are its own. Each entry under Changes adds one to the revision."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_template.spec_template import clean_line, get_template_lines


class SpecSheet(Document):
	def validate(self):
		if self.is_new() and self.spec_template and not self.lines:
			for line in get_template_lines(self.spec_template):
				self.append("lines", line)
		self.spec_name = (self.spec_name or "").strip()
		self._validate_lines()
		self._validate_unit_types()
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
			if row.item and row.item_group and not _in_group(row.item, row.item_group):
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


def _in_group(item: str, item_group: str) -> bool:
	"""Whether the Item is in the Item Group or one under it."""
	group = frappe.db.get_value("Item", item, "item_group")
	if not group:
		return False
	if group == item_group:
		return True
	bounds = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
	lft = frappe.db.get_value("Item Group", group, "lft")
	return bool(bounds and lft and bounds.lft < cint(lft) < bounds.rgt)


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
