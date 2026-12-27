// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// Planning a machine's day: pick the machine and date, then the kitchens (only released ones whose Job Card
// for the operation is still open). Operators run the job from the Machine Jobs page.

const MJ_API = "fitzgerald_kitchens.manufacturing.machine_jobs";
const MJ_MACHINE_TYPES = { Saw: "Cut", "Edge Bander": "Edge", Drill: "Drill" };

frappe.ui.form.on("Machine Job", {
	setup(frm) {
		frm.set_query("workstation", () => ({
			filters: { workstation_type: ["in", Object.keys(MJ_MACHINE_TYPES)], disabled: 0 },
		}));
		frm.set_query("task", "units", () => ({
			query: `${MJ_API}.unit_task_query`,
			filters: { operation: frm.doc.operation },
		}));
		frm.set_query("project", "units", () => ({
			query: `${MJ_API}.unit_project_query`,
			filters: { operation: frm.doc.operation },
		}));
	},

	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Open on Machine Jobs"), () => {
				frappe.route_options = { machine: frm.doc.workstation };
				frappe.set_route("machine-job");
			});
		}
		if (!frm.is_new() && frm.doc.status !== "Done") {
			frm.add_custom_button(__("Finish"), () => {
				frappe.confirm(__("Finish this job? Its kitchens' tasks for {0} are completed with their share of its time.", [frm.doc.operation]), () => {
					frappe.call({ method: `${MJ_API}.finish`, args: { machine_job: frm.doc.name }, freeze: true }).then(() => frm.reload_doc());
				});
			});
		}
	},

	async workstation(frm) {
		if (!frm.doc.workstation) return;
		const { message } = await frappe.db.get_value("Workstation", frm.doc.workstation, "workstation_type");
		const operation = MJ_MACHINE_TYPES[message?.workstation_type];
		if (operation && operation !== frm.doc.operation) {
			frm.set_value("operation", operation);
			if ((frm.doc.units || []).length) {
				frm.clear_table("units");
				frm.refresh_field("units");
				frappe.show_alert({ message: __("Kitchens cleared: the machine does a different operation."), indicator: "orange" });
			}
		}
	},

	job_kind(frm) {
		if (frm.doc.job_kind !== "Kitchen" && (frm.doc.units || []).length) {
			frm.clear_table("units");
			frm.refresh_field("units");
		}
	},
});

frappe.ui.form.on("Machine Job Unit", {
	task(frm, cdt, cdn) {
		fill_unit(frm, cdt, cdn, { task: locals[cdt][cdn].task });
	},
	project(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.project) fill_unit(frm, cdt, cdn, { project: row.project });
	},
});

function fill_unit(frm, cdt, cdn, args) {
	if (!args.task && !args.project) return;
	frappe.call({ method: `${MJ_API}.get_unit`, args: { operation: frm.doc.operation, ...args } }).then(({ message }) => {
		if (!message) return;
		const row = locals[cdt][cdn];
		// set the plain fields directly so changing task and project doesn't fire each other
		Object.assign(row, { task: message.task, project: message.project, job_card: message.job_card, unit_label: message.unit_label });
		frm.refresh_field("units");
	});
}
