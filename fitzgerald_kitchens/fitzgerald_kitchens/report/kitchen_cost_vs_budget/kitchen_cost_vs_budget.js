// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.query_reports["Kitchen Cost vs Budget"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "pre_production_plan", label: __("Pre Production Plan"), fieldtype: "Link", options: "Pre Production Plan" },
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			options: ["All", "In Production", "Made"],
			default: "All",
		},
		{ fieldname: "from_date", label: __("Made From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Made To"), fieldtype: "Date" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && (column.fieldname === "variance" || column.fieldname === "variance_pct") && data.variance) {
			const colour = data.variance > 0 ? "var(--red-600)" : "var(--green-600)";
			value = `<span style="color:${colour}">${value}</span>`;
		}
		return value;
	},
};
