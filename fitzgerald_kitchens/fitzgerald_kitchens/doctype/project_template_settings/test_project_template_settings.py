# Copyright (c) 2026, talpha solutions and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.project_template_settings.project_template_settings import (
	rule_project_template,
)


def _settings(*rules):
	doc = frappe.new_doc("Project Template Settings")
	for project_type, unit_type, block, template in rules:
		doc.append("rules", {"project_type": project_type, "unit_type_pattern": unit_type, "block_pattern": block, "project_template": template})
	return doc


class UnitTestProjectTemplateSettings(UnitTestCase):
	def test_first_match_wins(self):
		s = _settings(("Robe", "", "", "Robe Template"), ("Kitchen", "2B*", "", "2 Bed Kitchen"), ("", "", "Block A", "Block A Template"), ("", "", "", "Catch All"))
		self.assertEqual(rule_project_template("Robe", "2B1", "Block A", s), "Robe Template")
		self.assertEqual(rule_project_template("Kitchen", "2b-a", "Block A", s), "2 Bed Kitchen")
		self.assertEqual(rule_project_template("Kitchen", "1B", "block a", s), "Block A Template")
		self.assertEqual(rule_project_template("Utility", "1B", "Block C", s), "Catch All")

	def test_no_match(self):
		s = _settings(("Robe", "", "", "Robe Template"))
		self.assertIsNone(rule_project_template("Kitchen", "1B", "", s))
