# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Project Template Settings: which Project Template a unit project gets, by rule, like the room and
material rules in Cabinet Vision Settings. The first rule that matches the unit wins; an empty column
matches anything and * is a wildcard."""

import fnmatch

import frappe
from frappe import _
from frappe.model.document import Document


class ProjectTemplateSettings(Document):
	def validate(self):
		seen = {}
		for row in self.rules:
			key = (row.project_type or "", _norm(row.unit_type_pattern), _norm(row.block_pattern))
			if key in seen:
				frappe.throw(_("Row {0} matches the same units as row {1}, so it would never be used.").format(row.idx, seen[key]))
			seen[key] = row.idx


def _norm(value: str | None) -> str:
	return (value or "").strip().lower()


def _matches(pattern: str | None, text: str | None) -> bool:
	"""An empty pattern matches anything; otherwise a case-blind wildcard match."""
	pattern = _norm(pattern)
	return not pattern or fnmatch.fnmatchcase(_norm(text), pattern)


def rule_project_template(project_type: str | None, unit_type: str | None = None, block: str | None = None, settings=None) -> str | None:
	"""The Project Template the first matching rule gives a unit project, or None."""
	settings = settings or frappe.get_cached_doc("Project Template Settings")
	for rule in settings.rules:
		if rule.project_type and rule.project_type != project_type:
			continue
		if _matches(rule.unit_type_pattern, unit_type) and _matches(rule.block_pattern, block):
			return rule.project_template
	return None
