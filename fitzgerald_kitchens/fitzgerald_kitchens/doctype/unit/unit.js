// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const UNIT_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit.unit";
const UNIT_CV_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job";

frappe.ui.form.on("Unit", {
	setup(frm) {
		// the plan's own unit types and manifests
		frm.set_query("unit_type", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.set_query("manifest", "manifests", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
	},
	refresh(frm) {
		if (frm.doc.pre_production_plan) {
			frm.add_custom_button(__("Pre Production Plan"), () => frappe.set_route("Form", "Pre Production Plan", frm.doc.pre_production_plan), __("View"));
			frm.add_custom_button(__("Tender Units"), () => window.open(`/desk/tender-units?tender=${encodeURIComponent(frm.doc.pre_production_plan)}`, "_blank"), __("View"));
		}
		if (frm.doc.unit_type) {
			frm.add_custom_button(__("Unit Type"), () => frappe.set_route("Form", "Unit Type", frm.doc.unit_type), __("View"));
		}
		render_unit_cabinet_vision(frm);
	},
});

// ---------------------------------------------------------------- Cabinet Vision
// The unit's own drawings (after its site survey), uploaded here; until it has one it uses its type's.

function render_unit_cabinet_vision(frm) {
	const field = frm.fields_dict.cabinet_vision_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const requested = frm.doc.name;
	$wrapper.html(`<div class="text-muted text-center" style="padding: 20px;">${__("Loading...")}</div>`);
	frappe.call({
		method: `${UNIT_METHOD}.get_unit_jobs`,
		args: { unit: requested },
		callback(r) {
			if (requested !== frm.doc.name) return;
			const data = r.message || {};
			if (data.can_read === false) {
				frm.toggle_display("section_cabinet_vision", false);
				return;
			}
			$wrapper.html(unit_cv_html(frm, data));
			$wrapper.find(".fk-unit-upload").on("click", () => upload_unit_cv(frm));
			$wrapper.find("[data-route-doctype]").on("click", function () {
				frappe.set_route("Form", $(this).attr("data-route-doctype"), $(this).attr("data-route-name"));
			});
		},
	});
}

function unit_cv_html(frm, { jobs = [], type_jobs = [], can_create }) {
	const esc = frappe.utils.escape_html;
	const style = `<style>
		.fk-unit-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
		.fk-unit-table th { text-align: left; padding: 8px 10px; color: var(--text-muted); font-weight: var(--weight-medium); border-bottom: 1px solid var(--border-color); background: var(--subtle-fg); }
		.fk-unit-table td { padding: 9px 10px; border-bottom: 1px solid var(--border-color); }
		.fk-unit-table tbody tr:last-child td { border-bottom: none; }
		.fk-unit-table tr[data-route-doctype] { cursor: pointer; }
		.fk-unit-table tr[data-route-doctype]:hover { background: var(--fg-hover-color); }
		.fk-unit-table .num { text-align: right; font-variant-numeric: tabular-nums; }
		.fk-unit-box { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); overflow: hidden; }
		.fk-unit-foot { display: flex; justify-content: flex-end; margin: 10px 0 16px; }
		.fk-unit-note { color: var(--text-muted); font-size: var(--text-sm); margin-top: 8px; }
	</style>`;
	const status = (j) => {
		const colour = { Imported: "green", Failed: "red" }[j.import_status] || "gray";
		return `<span class="indicator-pill ${colour}">${esc(__(j.import_status || "Not Imported"))}</span>`;
	};
	const table = (list) => `
		<div class="fk-unit-box"><table class="fk-unit-table">
			<thead><tr><th>${__("Job")}</th><th>${__("Name")}</th><th class="num">${__("Rooms")}</th><th class="num">${__("Materials")}</th>
				<th class="num">${__("Cabinets")}</th><th>${__("Status")}</th><th>${__("Imported")}</th></tr></thead>
			<tbody>${list.map((j) => `
				<tr data-route-doctype="Cabinet Vision Job" data-route-name="${esc(j.name)}">
					<td>${esc(j.name)}</td><td>${esc(j.job_name || "")}</td><td class="num">${cint(j.rooms)}</td><td class="num">${cint(j.materials)}</td>
					<td class="num">${cint(j.cabinet_count)}</td><td>${status(j)}</td><td class="text-muted">${j.imported_on ? comment_when(j.imported_on) : ""}</td>
				</tr>`).join("")}</tbody>
		</table></div>`;
	const upload = can_create
		? `<button class="btn btn-${jobs.length ? "xs" : "sm"} btn-default fk-unit-upload">${__("+ Upload Cabinet Vision File")}</button>`
		: "";
	const own = jobs.length
		? `${table(jobs)}<div class="fk-unit-foot">${upload}</div>`
		: `<div style="text-align: center; padding: 30px 20px; color: var(--text-muted); border: 1px dashed var(--border-color); border-radius: var(--border-radius-md); margin-bottom: 14px;">
				<p style="margin-bottom: 12px;">${__("No drawing of its own yet. After the site survey, upload this unit's Cabinet Vision Material Summary here.")}</p>
				${upload}
			</div>`;
	const type = type_jobs.length
		? `<div class="fk-unit-note" style="margin-bottom: 6px;">${__("Its unit type's drawing (used for its manifests until it has its own):")}</div>${table(type_jobs)}`
		: `<div class="fk-unit-note">${__("Its unit type has no drawing yet.")}</div>`;
	return `${style}${own}${type}`;
}

// the file goes on the unit, then becomes its own Cabinet Vision job, imported straight away
function upload_unit_cv(frm) {
	new frappe.ui.FileUploader({
		doctype: frm.doctype,
		docname: frm.doc.name,
		restrictions: { allowed_file_types: [".xlsx", ".json", ".txt"] },
		on_success: (file) =>
			frappe.call({
				method: `${UNIT_CV_METHOD}.create_unit_job_from_file`,
				args: { unit: frm.doc.name, file_url: file.file_url },
				freeze: true,
				freeze_message: __("Importing from Cabinet Vision..."),
				callback: (r) => {
					const res = r.message || {};
					frappe.show_alert({ message: __("{0}: {1} material lines imported.", [res.job, res.materials || 0]), indicator: "green" }, 8);
					frm.reload_doc();
				},
				error: () => render_unit_cabinet_vision(frm),
			}),
	});
}
