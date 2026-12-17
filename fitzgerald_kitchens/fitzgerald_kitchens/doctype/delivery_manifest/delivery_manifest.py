# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Delivery Manifest: what's physically made and delivered for one unit project (a Kitchen, Robe 1...): one line
per cabinet, panel, filler, plinth, worktop, appliance or bag of fittings, from the unit's own Cabinet Vision
drawing (its Cabinets table, the rooms mapped to the project's fitted unit). Each line has its own label code,
which is what's labelled and scanned at Assembly, Despatch and Delivery. The materials (boards, hinges, edging)
stay on the project's material manifest."""

import frappe
from frappe.model.document import Document


class DeliveryManifest(Document):
	def validate(self):
		self.item_count = len(self.lines)
		if self.project and not self.title:
			self.title = frappe.db.get_value("Project", self.project, "project_name") or self.project
