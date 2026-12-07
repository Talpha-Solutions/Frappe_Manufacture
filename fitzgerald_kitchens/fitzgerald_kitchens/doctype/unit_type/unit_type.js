// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Unit Type", {
	refresh(frm) {
		if (frm.doc.pre_production_plan) {
			frm.add_custom_button(__("Pre Production Plan"), () => frappe.set_route("Form", "Pre Production Plan", frm.doc.pre_production_plan), __("View"));
		}
		if (frm.doc.spec_sheet) {
			frm.add_custom_button(__("Spec Sheet"), () => frappe.set_route("Form", "Spec Sheet", frm.doc.spec_sheet), __("View"));
		}
	},
});
