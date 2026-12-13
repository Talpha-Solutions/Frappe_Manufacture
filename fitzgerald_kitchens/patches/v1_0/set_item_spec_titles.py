# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Fill the new Item Spec title (spec list · reference) on existing specs.

	Item Spec was retired later (retire_specs deletes it), so on a site that never had it there's nothing to do;
	the title is worked out here rather than imported from the deleted doctype."""
	if not frappe.db.table_exists("Item Spec") or not frappe.db.has_column("Item Spec", "spec_title"):
		return
	for spec in frappe.get_all("Item Spec", fields=["name", "spec_list", "spec_reference"]):
		frappe.db.set_value(
			"Item Spec",
			spec.name,
			"spec_title",
			" · ".join(filter(None, [spec.spec_list, spec.spec_reference])),
			update_modified=False,
		)
