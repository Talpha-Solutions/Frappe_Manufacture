// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.listview_settings["Offcut"] = {
	add_fields: ["status", "length", "width", "qty"],
	filters: [["status", "=", "Available"]],
	get_indicator(doc) {
		const colour = { Available: "green", Used: "blue", Scrapped: "gray" }[doc.status] || "gray";
		return [__(doc.status), colour, "status,=," + doc.status];
	},
};
