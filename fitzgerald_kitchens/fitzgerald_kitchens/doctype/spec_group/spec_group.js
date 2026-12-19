// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Spec Group", {
	refresh(frm) {
		frm.set_query("parent_spec_group", () => ({ filters: { is_group: 1, name: ["!=", frm.doc.name] } }));
		frm.add_custom_button(__("Spec Group Tree"), () => frappe.set_route("Tree", "Spec Group"));
	},
});
