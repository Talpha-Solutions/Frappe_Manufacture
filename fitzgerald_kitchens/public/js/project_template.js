// Project Template: who each task goes to. A task row's Roles can be typed (one per line, or comma-separated);
// it can't hold a multi-select of its own (Frappe has no tables inside a table's rows), so Set Task Roles
// picks them: one multi-select per task. The tasks made from the template take their row's Roles, and
// everyone with one of them is assigned the task.

frappe.ui.form.on("Project Template", {
	refresh(frm) {
		frm.add_custom_button(__("Set Task Roles"), () => set_task_roles(frm));
	},
});

function set_task_roles(frm) {
	const rows = frm.doc.tasks || [];
	if (!rows.length) return frappe.msgprint(__("Add the template's tasks first."));
	const split = (text) => (text || "").split(/[\n,]/).map((r) => r.trim()).filter(Boolean);
	const dialog = new frappe.ui.Dialog({
		title: __("Who each task goes to"),
		size: "large",
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${__("Everyone with one of a task's roles is assigned it, and sees it in My Tasks. Tasks already made keep theirs (change them on the task).")}</p>`,
			},
			...rows.map((row) => ({
				fieldname: `roles_${row.idx}`,
				fieldtype: "MultiSelectPills",
				label: `${row.idx}. ${row.subject || row.task}`,
				default: split(row.fk_roles),
				get_data: (txt) => frappe.db.get_link_options("Role", txt, { disabled: 0, desk_access: 1 }),
			})),
		],
		primary_action_label: __("Set"),
		primary_action(values) {
			for (const row of rows) {
				const roles = values[`roles_${row.idx}`] || [];
				const text = roles.join("\n");
				if ((row.fk_roles || "") !== text) frappe.model.set_value(row.doctype, row.name, "fk_roles", text);
			}
			frm.refresh_field("tasks");
			dialog.hide();
			frappe.show_alert({ message: __("Roles set: save the template to keep them."), indicator: "blue" });
		},
	});
	dialog.show();
}
