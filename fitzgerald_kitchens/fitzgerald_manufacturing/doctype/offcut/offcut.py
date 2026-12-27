# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Offcut: a piece of board kept after cutting, in the offcut store beside the saw, so the next job can cut from
it instead of a new sheet. A register only: no stock moves (the sheet it came from was already taken from stores
with its kitchen's Work Order). See fitzgerald_kitchens.manufacturing.offcuts."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, today


class Offcut(Document):
	def validate(self):
		if flt(self.length) <= 0 or flt(self.width) <= 0:
			frappe.throw(_("Enter the offcut's length and width in mm."), title=_("Size missing"))
		# the long side first, so sizes compare the same however they were measured
		if flt(self.width) > flt(self.length):
			self.length, self.width = self.width, self.length
		self.area = flt(self.length) * flt(self.width) / 1_000_000
		self.qty = max(cint(self.qty), 1)
		if self.status == "Available":
			self.used_on = None
		elif not self.used_on:
			self.used_on = getdate(today())
