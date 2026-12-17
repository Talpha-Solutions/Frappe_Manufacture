// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Delivery Manifest", {
	refresh(frm) {
		if (frm.doc.project) {
			frm.add_custom_button(__("Project"), () => frappe.set_route("Form", "Project", frm.doc.project), __("View"));
		}
		if (frm.doc.unit) {
			frm.add_custom_button(__("Unit"), () => frappe.set_route("Form", "Unit", frm.doc.unit), __("View"));
		}
	},
});
