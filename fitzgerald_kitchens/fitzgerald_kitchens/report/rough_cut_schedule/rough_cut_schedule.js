// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const RCS_STATUS_COLOURS = {
	Overdue: "red",
	"Order Now": "orange",
	"Order Soon": "yellow",
	Later: "blue",
	"No Date": "gray",
	"On Site": "green",
	"In Production": "green",
	Delivered: "green",
};
const RCS_STATUS_HELP = {
	Overdue: __("Its materials should already have been ordered to arrive in time"),
	"Order Now": __("Its materials need ordering this week"),
	"Order Soon": __("Its materials need ordering within the window"),
	Later: __("Not due for ordering yet"),
	"No Date": __("No Delivery Date: set it on the unit (or in bulk in the Units Editor)"),
	"On Site": __("Its delivery date has passed"),
};
// the timeline's marks: Order by, being Made, on Site
const RCS_MARKS = {
	O: { colour: "var(--orange-600)", bg: "var(--orange-50, #fff7ed)", help: __("Order by this week") },
	M: { colour: "var(--blue-600)", bg: "var(--blue-50, #eff6ff)", help: __("Being made") },
	S: { colour: "var(--green-700)", bg: "var(--green-50, #ecfdf5)", help: __("On site") },
};

frappe.query_reports["Rough Cut Schedule"] = {
	filters: [
		{
			fieldname: "pre_production_plan",
			label: __("Pre Production Plans"),
			fieldtype: "MultiSelectList",
			get_data: (txt) => frappe.db.get_link_options("Pre Production Plan", txt),
			description: __("Leave blank for every plan"),
		},
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			options: ["Unit", "Block", "Unit Type", "Plan"],
			default: "Unit",
		},
		{
			fieldname: "unit_type",
			label: __("Unit Type"),
			fieldtype: "Link",
			options: "Unit Type",
		},
		{ fieldname: "block", label: __("Block"), fieldtype: "Data" },
		{
			fieldname: "unit_status",
			label: __("Unit Status"),
			fieldtype: "Select",
			options: ["", "Planned", "Surveyed", "In Production", "Delivered"],
		},
		{ fieldname: "from_date", label: __("On Site From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("On Site To"), fieldtype: "Date" },
		{
			fieldname: "timeline_from",
			label: __("Timeline From"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			description: __("The timeline starts in this week"),
		},
		{ fieldname: "weeks", label: __("Weeks Shown"), fieldtype: "Int", default: 16 },
		{ fieldname: "as_on", label: __("As On"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "window_weeks", label: __("Order Soon Window (weeks)"), fieldtype: "Int", default: 4 },
		{
			fieldname: "manufacturing_days",
			label: __("Manufactured: Days Before Delivery"),
			fieldtype: "Int",
			default: 14,
			description: __("A unit is made in the days before it goes on site; its materials are needed by then"),
		},
		{ fieldname: "bought_in_days", label: __("Bought-in: Days Before Delivery"), fieldtype: "Int", default: 14 },
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
	],

	formatter(value, row, column, data, default_formatter) {
		const raw = data?.[column.fieldname];
		// the unit by its number (Apt / House No), opening the Unit
		if (column.fieldname === "unit" && data?.unit) {
			return `<a href="/app/unit/${encodeURIComponent(data.unit)}">${frappe.utils.escape_html(data.number || data.unit)}</a>`;
		}
		if (column.fieldname === "status" && data?.status) {
			const colour = RCS_STATUS_COLOURS[data.status] || "gray";
			return `<span class="indicator-pill ${colour}" title="${frappe.utils.escape_html(RCS_STATUS_HELP[data.status] || "")}">${frappe.utils.escape_html(__(data.status))}</span>`;
		}
		// a week: its marks as coloured tags (grouped: with counts, e.g. S3)
		if (column.fieldname?.startsWith("w_")) {
			if (!raw) return "";
			return raw
				.split(" ")
				.map((mark) => {
					const m = RCS_MARKS[mark[0]];
					if (!m) return frappe.utils.escape_html(mark);
					return `<span title="${m.help}" style="display:inline-block; min-width: 18px; text-align: center; padding: 0 4px; margin-right: 2px; border-radius: 4px; font-weight: 600; font-size: 11px; color: ${m.colour}; background: ${m.bg};">${frappe.utils.escape_html(mark)}</span>`;
				})
				.join("");
		}
		return default_formatter(value, row, column, data);
	},

	onload(report) {
		report.page.add_inner_button(__("Units Editor"), () => {
			const plans = report.get_filter_value("pre_production_plan") || [];
			if (plans.length !== 1) return frappe.msgprint(__("Choose one Pre Production Plan to open its Units Editor (to set delivery dates in bulk)."));
			window.open(`/desk/tender-units?tender=${encodeURIComponent(plans[0])}`, "_blank");
		});
		$(report.page.wrapper)
			.find(".page-form")
			.after(
				`<div class="text-muted small" style="padding: 4px 15px 8px;">${__(
					"Each unit's job starts on its Delivery Date. Timeline: {0} order by · {1} being made · {2} on site.",
					["<b style='color: var(--orange-600)'>O</b>", "<b style='color: var(--blue-600)'>M</b>", "<b style='color: var(--green-700)'>S</b>"]
				)}</div>`
			);
	},
};
