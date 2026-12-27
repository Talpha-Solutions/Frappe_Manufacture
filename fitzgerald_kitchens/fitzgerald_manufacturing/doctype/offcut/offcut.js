// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Offcut", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== "Available") return;
		frm.add_custom_button(__("Use"), () => {
			frappe.prompt(
				[
					{ fieldname: "project", fieldtype: "Link", options: "Project", label: __("Used on Project") },
				],
				(v) =>
					frappe
						.call("fitzgerald_kitchens.manufacturing.offcuts.use_offcut", { offcut: frm.doc.name, project: v.project })
						.then(() => frm.reload_doc()),
				__("Use one piece")
			);
		});
		frm.add_custom_button(__("Scrap"), () =>
			frappe.confirm(__("Scrap one piece of this offcut?"), () =>
				frappe
					.call("fitzgerald_kitchens.manufacturing.offcuts.scrap_offcut", { offcut: frm.doc.name })
					.then(() => frm.reload_doc())
			)
		);
	},
});
