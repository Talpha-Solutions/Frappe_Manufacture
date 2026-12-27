# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Machine Job: a job on one machine for the day. Its rules and the operators' actions live in
fitzgerald_kitchens.manufacturing.machine_jobs, so the page and the form behave the same."""

from frappe.model.document import Document


class MachineJob(Document):
	def validate(self):
		from fitzgerald_kitchens.manufacturing.machine_jobs import validate_machine_job

		validate_machine_job(self)
