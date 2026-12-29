// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const MBW_STATUS_COLOURS = {
	Overdue: "red",
	"Order Now": "orange",
	"Order Soon": "yellow",
	Later: "blue",
	Covered: "green",
	"Choose Item": "purple",
	"No BOM": "gray",
	"No Date": "gray",
	"Not Stocked": "gray",
};

frappe.query_reports["Material by Week"] = {
	filters: [
		{
			fieldname: "pre_production_plan",
			label: __("Pre Production Plans"),
			fieldtype: "MultiSelectList",
			get_data: (txt) => frappe.db.get_link_options("Pre Production Plan", txt),
			description: __("Leave blank for every plan"),
		},
		{
			fieldname: "show",
			label: __("Show"),
			fieldtype: "Select",
			options: ["Needed", "Balance"],
			default: "Needed",
			description: __("Needed: how much each week. Balance: the stock left after each week (red when it has run out)"),
		},
		{ fieldname: "weeks", label: __("Weeks Shown"), fieldtype: "Int", default: 12 },
		{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "MultiSelectList",
			get_data: (txt) =>
				Object.keys(MBW_STATUS_COLOURS)
					.filter((s) => !txt || __(s).toLowerCase().includes(txt.toLowerCase()))
					.map((s) => ({ value: s, description: "" })),
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "warehouse",
			label: __("Warehouse"),
			fieldtype: "Link",
			options: "Warehouse",
			description: __("Stock counted from this warehouse (and those under it); all of the company's if blank"),
		},
		{ fieldname: "as_on", label: __("As On"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "window_weeks", label: __("Order Soon Window (weeks)"), fieldtype: "Int", default: 4 },
		{ fieldname: "manufacturing_days", label: __("Manufactured: Days Before Delivery"), fieldtype: "Int", default: 14 },
		{ fieldname: "bought_in_days", label: __("Bought-in: Days Before Delivery"), fieldtype: "Int", default: 14 },
		{
			fieldname: "plan_from", label: __("Plan From"), fieldtype: "Select", options: ["Type manifests", "Actual where surveyed"].join("\n"),
			default: "Type manifests", description: __("Actual: a unit surveyed and redrawn counts its own final manifest instead of its type's"),
		},
		{
			fieldname: "default_delivery_date",
			label: __("Delivery Date (if not set)"),
			fieldtype: "Date",
			description: __("For units with no delivery date"),
		},
	],

	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "status" && data?.status) {
			const colour = MBW_STATUS_COLOURS[data.status] || "gray";
			return `<span class="indicator-pill ${colour}">${frappe.utils.escape_html(__(data.status))}</span>`;
		}
		const week = column.fieldname?.startsWith("w_") || ["before", "later"].includes(column.fieldname);
		if (week && data) {
			const v = flt(data[column.fieldname]);
			const balance = frappe.query_report.get_filter_value("show") === "Balance";
			if (!balance && !v) return "";
			const text = default_formatter(value, row, column, data);
			if (balance && v < -1e-9) return `<span style="color: var(--red-600); font-weight: 600;">${text}</span>`;
			if (balance && v < 1e-9) return `<span class="text-muted">${text}</span>`;
			return !balance ? `<b>${text}</b>` : text;
		}
		if (column.fieldname === "runs_out_on" && data?.runs_out_on) {
			return `<span style="color: var(--red-600); font-weight: 600;">${default_formatter(value, row, column, data)}</span>`;
		}
		return default_formatter(value, row, column, data);
	},
};
