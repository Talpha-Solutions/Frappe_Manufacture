// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.query_reports["Cutting Waste"] = {
	filters: [
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "workstation",
			label: __("Machine"),
			fieldtype: "Link",
			options: "Workstation",
		},
		{
			fieldname: "item_code",
			label: __("Board"),
			fieldtype: "Link",
			options: "Item",
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && ["waste_qty", "waste_pct"].includes(column.fieldname) && !data.is_total_row) {
			const waste = data[column.fieldname] || 0;
			if (waste > 0) value = `<span style="color: var(--red-600)">${value}</span>`;
			else if (waste < 0) value = `<span style="color: var(--green-600)">${value}</span>`;
		}
		return value;
	},
};
