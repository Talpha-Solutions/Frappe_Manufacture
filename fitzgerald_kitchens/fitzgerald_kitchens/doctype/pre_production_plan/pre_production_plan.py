# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from fitzgerald_kitchens.setup.project_unit_fields import KITCHEN_PROJECT_TYPE
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_manifest_template.pre_production_manifest_template import (
	party_title,
	validate_party_type,
)

# tasks for the unit projects a tender creates, unless another template is picked
DEFAULT_PROJECT_TEMPLATE = "Main Development Template"

# manifest field -> tender total it adds up into
TOTAL_FIELDS = {
	"kitchens_to_tender": "total_units",
	"cost_base": "total_cost_base",
	"margin_amount": "total_margin",
	"tender_price_total": "total_tender_price",
}


class PreProductionPlan(Document):
	def validate(self):
		validate_party_type(self.party_type)
		self.party_title = party_title(self.party_type, self.party_name)
		self._set_unit_defaults()
		# the totals belong to the manifests; recompute rather than trust what the form sent
		self.update(_calculate_totals(self.name) if not self.is_new() else _empty_totals())

	def on_update(self):
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

		refresh_unit_types(self.name)

	def on_trash(self):
		"""Its Units and Unit Types go with it (anything else still linking to it, a spec sheet or a Cabinet
		Vision job, stops the delete as before, and the whole delete is rolled back)."""
		for name in frappe.get_all("Unit", filters={"pre_production_plan": self.name}, pluck="name"):
			frappe.delete_doc("Unit", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Unit Type", filters={"pre_production_plan": self.name}, pluck="name"):
			frappe.delete_doc("Unit Type", name, force=True, ignore_permissions=True)

	def _set_unit_defaults(self):
		"""The Units tab starts with the site name, company and task template filled in."""
		self.unit_site_name = self.unit_site_name or self.tender_name
		self.company = self.company or frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company")
		if not self.project_template and frappe.db.exists("Project Template", DEFAULT_PROJECT_TEMPLATE):
			self.project_template = DEFAULT_PROJECT_TEMPLATE


def update_tender_totals(tender: str | None):
	"""Re-add the linked manifests into a tender's totals (called when a manifest changes)."""
	if not tender or not frappe.db.exists("Pre Production Plan", tender):
		return
	frappe.db.set_value("Pre Production Plan", tender, _calculate_totals(tender), update_modified=False)


def _calculate_totals(tender: str) -> dict:
	# a unit's final manifests are its own, not the plan's tendered ones
	manifests = frappe.get_all("Pre Production Manifest", filters={"pre_production_plan": tender, "unit": ["is", "not set"]}, fields=list(TOTAL_FIELDS))
	totals = {total: sum(flt(m.get(field)) for m in manifests) for field, total in TOTAL_FIELDS.items()}
	totals["manifest_count"] = len(manifests)
	return totals


def _empty_totals() -> dict:
	return {"manifest_count": 0, **{total: 0 for total in TOTAL_FIELDS.values()}}


@frappe.whitelist()
def get_tender_manifests(tender: str) -> dict:
	"""Rows for the manifest summary table on the Tender form, and the tender's totals.

	The totals are recalculated here too and corrected if the stored ones are out of date (e.g. a
	manifest changed without a save), so the form always shows the same figures as the table.
	"""
	doc = frappe.get_doc("Pre Production Plan", tender)
	doc.check_permission("read")
	if not frappe.has_permission("Pre Production Manifest", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	totals = _calculate_totals(tender)
	if any(flt(doc.get(field), 2) != flt(value, 2) for field, value in totals.items()):
		frappe.db.set_value("Pre Production Plan", tender, totals, update_modified=False)

	manifests = frappe.get_all(
		"Pre Production Manifest",
		filters={"pre_production_plan": tender, "unit": ["is", "not set"]},
		fields=[
			"name",
			"tender_name",
			"project_type",
			"template",
			"kitchens_to_tender",
			"total_cost_per_kitchen",
			"tender_price_total",
		],
		order_by="creation asc",
	)
	return {"manifests": manifests, "totals": totals}
