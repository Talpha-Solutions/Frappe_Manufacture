// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Spec Template", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("New Spec Sheet"), () => {
				frappe.new_doc("Spec Sheet", { spec_template: frm.doc.name });
			});
		}
	},
});
