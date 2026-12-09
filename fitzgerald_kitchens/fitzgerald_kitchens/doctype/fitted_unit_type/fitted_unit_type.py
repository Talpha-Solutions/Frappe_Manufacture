# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Fitted Unit Type: one fitted unit an apartment type has, on a Pre Production Plan (Type 10 · Kitchen,
Type 10 · Bedroom 1 Robe, Type 10 · Utility...). It's made from a Cabinet Vision job's rooms, holds the
manifest of what one of it needs, and becomes a project (of its project type) for every apartment of
the type."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class FittedUnitType(Document):
	def validate(self):
		self.fitted_unit_name = (self.fitted_unit_name or "").strip()
		if frappe.db.get_value("Unit Type", self.unit_type, "pre_production_plan") != self.pre_production_plan:
			frappe.throw(_("Unit Type {0} isn't one of Pre Production Plan {1}'s.").format(frappe.bold(self.unit_type), self.pre_production_plan))
		unit_type_name = frappe.db.get_value("Unit Type", self.unit_type, "unit_type_name")
		self.title = f"{unit_type_name} · {self.fitted_unit_name}"
		self.qty = max(1, cint(self.qty))
		taken = frappe.db.get_value("Fitted Unit Type", {
			"pre_production_plan": self.pre_production_plan, "unit_type": self.unit_type,
			"fitted_unit_name": self.fitted_unit_name, "name": ["!=", self.name or ""]}, "name")
		if taken:
			frappe.throw(_("{0} already has a fitted unit {1} ({2}).").format(unit_type_name, frappe.bold(self.fitted_unit_name), taken))
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import spec_sheet_for

		self.spec_sheet = spec_sheet_for(self.pre_production_plan, self.unit_type) if self.pre_production_plan else None

	def on_trash(self):
		"""Its manifest and the Cabinet Vision rooms point back at it: unlinked, so it can be deleted (the
		manifest stays; the rooms get a fitted unit again when their job is next saved)."""
		frappe.db.set_value("Pre Production Manifest", {"fitted_unit_type": self.name}, "fitted_unit_type", None, update_modified=False)
		frappe.db.set_value("Cabinet Vision Room", {"fitted_unit_type": self.name}, "fitted_unit_type", None, update_modified=False)
