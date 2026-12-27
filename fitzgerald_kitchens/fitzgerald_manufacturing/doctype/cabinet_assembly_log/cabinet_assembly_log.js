// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cabinet Assembly Log", {
	refresh(frm) {
		frm.add_custom_button(__("Cabinet Assembly"), () => {
			frappe.route_options = { project: frm.doc.project };
			frappe.set_route("cabinet-assembly");
		});
	},
});
