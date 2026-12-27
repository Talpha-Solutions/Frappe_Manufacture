# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Machine Job Sheet Usage: one per Cut machine job, recorded at its end (see
fitzgerald_kitchens.manufacturing.offcuts.record_cut_result): per board, the sheets used against the sheets its
kitchens' BOMs needed. Waste = used less planned (negative when offcuts saved sheets)."""

import frappe
from frappe.model.document import Document
from frappe.utils import cint, flt


class MachineJobSheetUsage(Document):
	def validate(self):
		for row in self.items:
			row.waste_qty = flt(row.qty_used) - flt(row.qty_planned)
			row.waste_pct = flt(row.waste_qty) / flt(row.qty_planned) * 100 if flt(row.qty_planned) else 0
		self.total_planned = sum(flt(r.qty_planned) for r in self.items)
		self.total_used = sum(flt(r.qty_used) for r in self.items)
		self.total_waste = self.total_used - self.total_planned
		self.waste_pct = self.total_waste / self.total_planned * 100 if self.total_planned else 0
		self.offcuts_kept = sum(cint(r.offcuts_kept) for r in self.items)
