# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Cabinet Assembly Log: one cabinet of a unit (a Delivery Manifest line, by its label code) being assembled.
Cabinet makers clock on, pause, resume and clock off on the Cabinet Assembly page; each stretch is a session.
Working minutes leave out breaks and time outside the maker's shift (Shift Type: shift.working_minutes). When every cabinet of the
unit is done, its Assembly task completes (manufacturing/cabinet_assembly.py)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

from fitzgerald_kitchens.manufacturing.shift import working_minutes


class CabinetAssemblyLog(Document):
	def validate(self):
		other = frappe.db.get_value("Cabinet Assembly Log", {"task": self.task, "label_code": self.label_code,
		                                                    "name": ["!=", self.name or ""]}, "name")
		if other:
			frappe.throw(_("Cabinet {0} already has its assembly log {1}.").format(frappe.bold(self.label_code), other),
			             title=_("Already logged"))
		total = 0.0
		for s in self.sessions:
			s.working_minutes = working_minutes(s.from_time, s.to_time, s.employee) if s.to_time else 0
			total += s.working_minutes
		self.working_minutes = round(total, 2)
		starts = [get_datetime(s.from_time) for s in self.sessions if s.from_time]
		self.from_time = min(starts) if starts else None
		if self.status != "Done":
			self.to_time = None
		if not self.has_issue:
			self.issue = None
