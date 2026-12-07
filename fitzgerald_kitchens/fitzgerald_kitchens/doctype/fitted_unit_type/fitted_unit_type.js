// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Fitted Unit Type", {
	setup(frm) {
		frm.set_query("unit_type", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.get_docfield("unit_type").get_route_options_for_new_doc = (field) => ({ pre_production_plan: frm.doc.pre_production_plan, unit_type_name: field.get_label_value() });
	},
	refresh(frm) {
		if (frm.doc.manifest) {
			frm.add_custom_button(__("Manifest"), () => frappe.set_route("Form", "Pre Production Manifest", frm.doc.manifest), __("View"));
		}
		if (frm.doc.cabinet_vision_job) {
			frm.add_custom_button(__("Cabinet Vision Job"), () => frappe.set_route("Form", "Cabinet Vision Job", frm.doc.cabinet_vision_job), __("View"));
		}
		if (frm.doc.spec_sheet) {
			frm.add_custom_button(__("Spec Sheet"), () => frappe.set_route("Form", "Spec Sheet", frm.doc.spec_sheet), __("View"));
		}
	},
});
