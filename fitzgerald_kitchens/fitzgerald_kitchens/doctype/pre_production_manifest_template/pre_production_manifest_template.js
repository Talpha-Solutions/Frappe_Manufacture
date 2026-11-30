// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Pre Production Manifest Template", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("New Pre Production Manifest"), () => {
				frappe.new_doc("Pre Production Manifest", { template: frm.doc.name });
			});
		}
		if (frm.perm[0]?.write) {
			frm.add_custom_button(__("Get Rows from Template"), () => get_from_template_dialog(frm), __("Actions"));
		}
	},
});

const ROW_FIELDS = ["section", "tag", "label", "subtitle", "item_group", "qty_label", "default_qty"];

// add (or replace with) another template's rows; the user reviews them, then saves
async function get_from_template_dialog(frm) {
	const templates = await frappe.db.get_list("Pre Production Manifest Template", {
		filters: { name: ["!=", frm.doc.name || ""], disabled: 0 },
		fields: ["name"],
		order_by: "name asc",
		limit: 200,
	});
	if (!templates.length) {
		frappe.msgprint(__("There are no other templates yet."));
		return;
	}
	// a new template starts with one blank row; that doesn't count
	const is_blank = (row) => !row.label && !row.item_group;
	const has_rows = (frm.doc.rows || []).some((row) => !is_blank(row));
	const dialog = new frappe.ui.Dialog({
		title: __("Get Rows from Template"),
		fields: [
			{
				fieldname: "template",
				fieldtype: "Select",
				label: __("Template"),
				reqd: 1,
				options: templates.map((t) => t.name).join("\n"),
				default: templates[0].name,
				onchange: () => show_preview(),
			},
			{ fieldname: "preview", fieldtype: "HTML" },
			{
				fieldname: "replace",
				fieldtype: "Check",
				label: __("Replace the rows already here"),
				default: has_rows ? 0 : 1,
				hidden: !has_rows,
				description: __("Unticked, the template's rows are added after the existing ones"),
			},
		],
		primary_action_label: __("Get Rows"),
		async primary_action({ template, replace }) {
			const source = await frappe.db.get_doc("Pre Production Manifest Template", template);
			if (replace) frm.clear_table("rows");
			else {
				frm.doc.rows = (frm.doc.rows || []).filter((row) => !is_blank(row));
				frm.doc.rows.forEach((row, i) => (row.idx = i + 1));
			}
			for (const row of source.rows || []) {
				const child = frm.add_child("rows");
				for (const field of ROW_FIELDS) child[field] = row[field];
			}
			frm.refresh_field("rows");
			dialog.hide();
			frappe.show_alert({
				message: __("Added {0} rows from {1}. Review them, then save.", [(source.rows || []).length, template]),
				indicator: "green",
			});
		},
	});

	// what the chosen template holds, by section
	async function show_preview() {
		const template = dialog.get_value("template");
		const wrapper = dialog.fields_dict.preview.$wrapper;
		if (!template) return wrapper.empty();
		const source = await frappe.db.get_doc("Pre Production Manifest Template", template);
		if (dialog.get_value("template") !== template) return;
		const sections = {};
		for (const row of source.rows || []) (sections[row.section || __("Other")] ||= []).push(row.label);
		const esc = frappe.utils.escape_html;
		wrapper.html(`
			<div class="text-muted small" style="margin-bottom: var(--margin-sm);">${__("{0} rows", [(source.rows || []).length])}</div>
			${Object.entries(sections)
				.map(([section, labels]) => `<div class="small" style="margin-bottom: 4px;"><b>${esc(section)}</b>: ${labels.map(esc).join(", ")}</div>`)
				.join("")}
		`);
	}
	dialog.show();
	show_preview();
}
