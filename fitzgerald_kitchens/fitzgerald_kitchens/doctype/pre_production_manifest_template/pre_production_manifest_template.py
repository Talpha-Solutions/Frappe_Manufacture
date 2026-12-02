# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Pre Production Manifest Template: the rows a new Pre Production Manifest starts with, like a Spec
Template's lines. A manifest copies them when its template is picked and is changed freely after;
changing the template doesn't change manifests already made."""

import frappe
from frappe import _
from frappe.model.document import Document

# who a plan can be for: a Lead until we've won work from them, then a Customer
PARTY_TYPES = ("Lead", "Customer")


class PreProductionManifestTemplate(Document):
	def validate(self):
		seen = set()
		for row in self.rows:
			row.label = (row.label or "").strip()
			key = (row.section, row.label.lower())
			if key in seen:
				frappe.throw(_("Row {0}: {1} is in {2} twice.").format(row.idx, frappe.bold(row.label), frappe.bold(row.section)))
			seen.add(key)


def validate_party_type(party_type: str | None):
	if party_type and party_type not in PARTY_TYPES:
		frappe.throw(_("Party Type must be one of {0}").format(", ".join(PARTY_TYPES)))


def party_title(party_type: str | None, party_name: str | None) -> str | None:
	"""A party's readable name: the Customer's name, or the Lead's company (else the person)."""
	if not party_type or not party_name:
		return None
	if party_type == "Customer":
		return frappe.db.get_value("Customer", party_name, "customer_name") or party_name
	lead = frappe.db.get_value("Lead", party_name, ["company_name", "lead_name"], as_dict=True) or {}
	return lead.get("company_name") or lead.get("lead_name") or party_name
