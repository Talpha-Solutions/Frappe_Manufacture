# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The cabinet and piece Items (Cabinet Part: CAB-/PNL-) become stock items: a unit, once made, is repacked into
its pieces, which Finished Goods then holds for despatch (see kitchen_production.split_into_pieces)."""

import frappe


def execute():
	for item in frappe.get_all("Item", filters={"item_group": "Cabinet Part", "is_stock_item": 0}, pluck="name"):
		frappe.db.set_value("Item", item, "is_stock_item", 1, update_modified=False)
