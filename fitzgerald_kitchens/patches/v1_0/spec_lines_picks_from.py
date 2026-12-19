# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Spec template and sheet lines: Picks From is now a type (Item Group or Spec Group) and a Dynamic Link.
The old item_group (and spec_group) columns are copied in; a line with a Spec Group takes it (it's the
narrower list), else its Item Group."""

import frappe


def execute():
	for doctype in ("Spec Template Line", "Spec Sheet Line"):
		table = f"tab{doctype}"
		columns = frappe.db.get_table_columns(doctype)
		if "item_group" not in columns:
			continue
		if "spec_group" in columns:
			frappe.db.sql(f"""update `{table}` set picks_from_type = 'Spec Group', picks_from = spec_group
				where ifnull(spec_group, '') != '' and ifnull(picks_from, '') = ''""")
		frappe.db.sql(f"""update `{table}` set picks_from_type = 'Item Group', picks_from = item_group
			where ifnull(item_group, '') != '' and ifnull(picks_from, '') = ''""")
