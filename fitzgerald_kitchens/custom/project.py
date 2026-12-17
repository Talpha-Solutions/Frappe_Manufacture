# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import getdate, today

from fitzgerald_kitchens.workbook_import.naming import (
	format_task_subject_with_unit_context,
	unit_context_label_for_project,
)

try:
	from hrms.overrides.employee_project import EmployeeProject as ProjectBase
except ImportError:
	from erpnext.projects.doctype.project.project import Project as ProjectBase


# Registered through extend_doctype_class, not override_doctype_class: HRMS overrides Project too and
# the last-installed app's override wins, so ours vanished on a site that installed HRMS after us.
# A mixin goes on top of whichever class won.
class FKProject(ProjectBase):
	def create_task_from_template(self, task_details):
		unit_label = unit_context_label_for_project(self)
		if unit_label:
			task_details.subject = format_task_subject_with_unit_context(task_details.subject, unit_label)
		return super().create_task_from_template(task_details)

	def get_installation_manifest_context(self) -> dict:
		"""For the Installation Manifest print format (the project's Download Manifest)."""
		from fitzgerald_kitchens.setup.project_manifest_print import build_installation_manifest_context

		return build_installation_manifest_context(self)

	def copy_from_template(self):
		if self.project_template and not frappe.db.get_all("Task", {"project": self.name}, limit=1):
			if not self.expected_start_date:
				self.expected_start_date = today()

			self._ensure_expected_end_date_for_template()
			self._persist_expected_dates()

		super().copy_from_template()

	def _ensure_expected_end_date_for_template(self):
		template = frappe.get_doc("Project Template", self.project_template)
		latest_task_end = getdate(self.expected_start_date)

		for row in template.tasks:
			task_details = frappe.get_doc("Task", row.task)
			# the same dates ERPNext gives the task (moved past holidays), or the task's end
			# date can fall after the project's and the task is rejected
			self.calculate_start_date(task_details)
			task_end = getdate(self.calculate_end_date(task_details))
			if task_end > latest_task_end:
				latest_task_end = task_end

		if not self.expected_end_date or getdate(self.expected_end_date) < latest_task_end:
			self.expected_end_date = latest_task_end

	def _persist_expected_dates(self):
		updates = {}
		if self.expected_start_date:
			updates["expected_start_date"] = self.expected_start_date
		if self.expected_end_date:
			updates["expected_end_date"] = self.expected_end_date

		if updates:
			self.db_set(updates, update_modified=False)
