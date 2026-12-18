# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Shared helpers for the dashboard pages (api/*_dashboard.py)."""

import frappe


def get_list(doctype: str, **kwargs) -> list:
	"""frappe.get_list, or nothing for a doctype the user can't read (get_list would throw), so each
	user's dashboard shows only what they may see."""
	if not frappe.has_permission(doctype, "read"):
		return []
	kwargs.setdefault("limit_page_length", 0)  # all rows, unless the caller asks for the first few
	return frappe.get_list(doctype, **kwargs)


def company() -> tuple[str | None, str]:
	"""The user's default company and its currency."""
	name = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
	currency = (name and frappe.get_cached_value("Company", name, "default_currency")) or frappe.db.get_default("currency")
	return name, currency


def warehouse_roles(company_name: str | None) -> dict[str, set[str]]:
	"""The company's warehouses by what they're for (the Warehouse Role field): Stores, Goods In, Work In
	Progress, Finished Goods, Scrap, Transit. A role no warehouse carries yet falls back to the Company's
	default warehouse for it, and Transit also takes every warehouse of the Transit type."""
	filters = {"is_group": 0, **({"company": company_name} if company_name else {})}
	has_role = frappe.get_meta("Warehouse").has_field("fk_warehouse_role")
	rows = get_list("Warehouse", filters=filters, fields=["name", "warehouse_type"] + (["fk_warehouse_role"] if has_role else []))
	roles: dict[str, set[str]] = {}
	for w in rows:
		if w.get("fk_warehouse_role"):
			roles.setdefault(w.fk_warehouse_role, set()).add(w.name)
	roles.setdefault("Transit", set()).update(w.name for w in rows if w.warehouse_type == "Transit")
	defaults = frappe.get_cached_value("Company", company_name, ["default_fg_warehouse", "default_wip_warehouse",
	                                                              "default_in_transit_warehouse"], as_dict=True) if company_name else {}
	for role, key in (("Finished Goods", "default_fg_warehouse"), ("Work In Progress", "default_wip_warehouse"),
	                  ("Transit", "default_in_transit_warehouse")):
		if not roles.get(role) and (defaults or {}).get(key):
			roles.setdefault(role, set()).add(defaults[key])
	return roles
