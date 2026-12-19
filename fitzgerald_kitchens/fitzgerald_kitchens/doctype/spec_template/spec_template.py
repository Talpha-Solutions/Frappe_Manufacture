# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec Template: the categories and lines a new Spec Sheet starts with, like a Project Template's
tasks. A sheet copies them when it's made and is changed freely after; changing the template doesn't
change sheets already made."""

import frappe
from frappe import _
from frappe.model.document import Document

# what a spec line carries from the template to a sheet
LINE_FIELDS = (
	"category", "line", "kind", "picks_from_type", "picks_from", "attribute_type", "qty_label", "applies_to", "cv_role", "show_to_factory",
	"appliance_details", "position",
)


class SpecTemplate(Document):
	def validate(self):
		seen = set()
		for row in self.lines:
			clean_line(row)
			# a door grid has one line of each name per position
			key = (row.category.lower(), row.line.lower(), row.position or "")
			if key in seen:
				where = f"{row.category} ({row.position})" if row.position else row.category
				frappe.throw(_("Row {0}: {1} is in {2} twice.").format(row.idx, frappe.bold(row.line), frappe.bold(where)))
			seen.add(key)


def clean_line(row):
	"""Trim a template or sheet line and clear what doesn't apply to its kind."""
	row.category = (row.category or "").strip()
	row.line = (row.line or "").strip()
	row.position = row.position or None
	if row.kind == "Attribute":
		for field in ("picks_from_type", "picks_from", "qty_label", "default_qty", "item", "item_name", "qty", "cv_role", "appliance_details", "model_number", "energy_rating", "fitting"):
			if row.meta.has_field(field):
				row.set(field, None)
		row.applies_to = "All"
	else:
		row.attribute_type = None
		if not row.picks_from_type:
			row.picks_from = None
		if row.kind != "Material":
			row.applies_to = "All"
			row.cv_role = None
	row.applies_to = row.applies_to or "All"


@frappe.whitelist()
def get_template_lines(template: str) -> list[dict]:
	"""A template's lines as Spec Sheet lines, in order, with their default quantity."""
	doc = frappe.get_doc("Spec Template", template)
	doc.check_permission("read")
	return [
		{**{field: row.get(field) for field in LINE_FIELDS}, "qty": row.default_qty or None}
		for row in doc.lines
	]
