// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Project Template Settings", {
	refresh(frm) {
		frm.set_intro(__("Rules are checked top to bottom: drag the most specific ones first."));
	},
});
