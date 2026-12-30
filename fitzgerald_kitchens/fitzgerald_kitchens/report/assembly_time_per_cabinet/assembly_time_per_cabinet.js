// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.query_reports["Assembly Time per Cabinet"] = {
	filters: [
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			options: ["Cabinet Type", "Maker", "Kitchen", "Every Piece"],
			default: "Cabinet Type",
		},
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -3) },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "pre_production_plan", label: __("Pre Production Plan"), fieldtype: "Link", options: "Pre Production Plan" },
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
		{ fieldname: "maker", label: __("Maker"), fieldtype: "Link", options: "User" },
		{ fieldname: "include_panels", label: __("Include panels and other pieces"), fieldtype: "Check", default: 0 },
	],
};
