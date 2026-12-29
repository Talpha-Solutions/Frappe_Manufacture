# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from fitzgerald_kitchens.setup.project_unit_fields import KITCHEN_PROJECT_TYPE
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.rough_cut import update_rough_cut
from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_manifest_template.pre_production_manifest_template import (
	party_title,
	validate_party_type,
)

# tasks for the unit projects a tender creates, unless another template is picked
DEFAULT_PROJECT_TEMPLATE = "Standard Template"

class PreProductionPlan(Document):
	def validate(self):
		validate_party_type(self.party_type)
		self.party_title = party_title(self.party_type, self.party_name)
		self._set_unit_defaults()
		update_rough_cut(self, regenerate=bool(self.flags.regenerate_schedule))

	def on_update(self):
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import refresh_unit_types

		refresh_unit_types(self.name)
		# the unit projects' names carry the site name
		if self.has_value_changed("unit_site_name") and not self.is_new():
			from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import sync_unit_projects

			sync_unit_projects(self.name)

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


@frappe.whitelist()
def generate_schedule(plan: str):
	"""The Generate Schedule button: the saved plan's rough-cut schedule worked out again from scratch (rows
	changed by hand are replaced)."""
	doc = frappe.get_doc("Pre Production Plan", plan)
	doc.check_permission("write")
	doc.flags.regenerate_schedule = True
	doc.save()


@frappe.whitelist()
def get_tender_manifests(tender: str) -> dict:
	"""Rows for the manifest summary table on the plan's form (its type manifests; a unit's final
	manifests are its own)."""
	doc = frappe.get_doc("Pre Production Plan", tender)
	doc.check_permission("read")
	if not frappe.has_permission("Pre Production Manifest", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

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
	# material lines without an Item (not mapped from the Cabinet Vision drawing)
	unmapped = dict(frappe.db.sql(
		"""select parent, count(*) from `tabPre Production Manifest Row`
		where parenttype = 'Pre Production Manifest' and parent in %s and tag = 'MATERIAL' and ifnull(item_code, '') = ''
		group by parent""", [tuple(m.name for m in manifests) or ("",)])) if manifests else {}
	for m in manifests:
		m.unmapped = unmapped.get(m.name, 0)
	return {"manifests": manifests}
