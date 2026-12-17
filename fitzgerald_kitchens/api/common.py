# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Shared helpers for the dashboard pages (api/*_dashboard.py)."""

import frappe


def get_list(doctype: str, **kwargs) -> list:
	"""frappe.get_list, or nothing for a doctype the user can't read (get_list would throw), so each
	user's dashboard shows only what they may see."""
	if not frappe.has_permission(doctype, "read"):
		return []
	return frappe.get_list(doctype, limit_page_length=0, **kwargs)


def company() -> tuple[str | None, str]:
	"""The user's default company and its currency."""
	name = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
	currency = (name and frappe.get_cached_value("Company", name, "default_currency")) or frappe.db.get_default("currency")
	return name, currency
