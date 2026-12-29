// Project Template: each task's settings. Who it goes to (its Roles: everyone with one is assigned it) and how
// it's completed (Complete button or time tracking only; a file, the unit's drawing, a photo or time first).
// The tasks made from the template take them. They're on each task row (open a row to see them all; Roles
// can also be typed there, one per line), and Task Settings sets them for every task in one place: a row
// can't hold a multi-select of its own (Frappe has no tables inside a table's rows).

const COMPLETION_OPTIONS = ["Complete button", "Time tracking only", "Cabinet scans"];
const FILE_OPTIONS = ["", "Any file", "Cabinet Vision drawing"];

frappe.ui.form.on("Project Template", {
	refresh(frm) {
		frm.add_custom_button(__("Task Settings"), () => task_settings(frm));
	},
});

function task_settings(frm) {
	const rows = frm.doc.tasks || [];
	if (!rows.length) return frappe.msgprint(__("Add the template's tasks first."));
	const split = (text) => (text || "").split(/[\n,]/).map((r) => r.trim()).filter(Boolean);
	const fields = [
		{
			fieldtype: "HTML",
			options: `<p class="text-muted small">${__("Everyone with one of a task's roles is assigned it, and sees it in My Tasks. A task can't be completed until it has what's ticked. Tasks already made keep their settings (change them on the task).")}</p>`,
		},
	];
	for (const row of rows) {
		const i = row.idx;
		fields.push(
			{ fieldtype: "Section Break", label: `${i}. ${row.subject || row.task}` },
			{
				fieldname: `roles_${i}`, fieldtype: "MultiSelectPills", label: __("Roles"), default: split(row.fk_roles),
				get_data: (txt) => frappe.db.get_link_options("Role", txt, { disabled: 0, desk_access: 1 }),
			},
			{ fieldname: `completion_${i}`, fieldtype: "Select", label: __("Completion"), options: COMPLETION_OPTIONS, default: row.fk_completion || "Complete button" },
			{ fieldtype: "Column Break" },
			{ fieldname: `file_${i}`, fieldtype: "Select", label: __("File Required"), options: FILE_OPTIONS, default: row.fk_required_file || "" },
			{ fieldname: `photo_${i}`, fieldtype: "Check", label: __("Photo Required"), default: row.fk_requires_photo || 0 },
			{ fieldname: `time_${i}`, fieldtype: "Check", label: __("Time Logged Required"), default: row.fk_requires_time || 0 }
		);
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Task Settings"),
		size: "extra-large",
		fields,
		primary_action_label: __("Set"),
		primary_action(values) {
			for (const row of rows) {
				const i = row.idx;
				const next = {
					fk_roles: (values[`roles_${i}`] || []).join("\n"),
					fk_completion: values[`completion_${i}`] || "Complete button",
					fk_required_file: values[`file_${i}`] || "",
					fk_requires_photo: values[`photo_${i}`] ? 1 : 0,
					fk_requires_time: values[`time_${i}`] ? 1 : 0,
				};
				for (const [field, value] of Object.entries(next)) {
					if ((row[field] ?? "") !== value && !(row[field] == null && !value)) frappe.model.set_value(row.doctype, row.name, field, value);
				}
			}
			frm.refresh_field("tasks");
			dialog.hide();
			frappe.show_alert({ message: __("Task settings set: save the template to keep them."), indicator: "blue" });
		},
	});
	dialog.show();
}
