// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// the tables on a Unit Type (its Units and its Cabinet Vision drawings)
const UT_TABLE_STYLE = `<style>
		.fk-ut-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
		.fk-ut-table th { text-align: left; padding: 8px 10px; color: var(--text-muted); font-weight: var(--weight-medium); border-bottom: 1px solid var(--border-color); background: var(--subtle-fg); }
		.fk-ut-table td { padding: 9px 10px; border-bottom: 1px solid var(--border-color); }
		.fk-ut-table tbody tr:last-child td { border-bottom: none; }
		.fk-ut-table tr[data-route-doctype] { cursor: pointer; }
		.fk-ut-table tr[data-route-doctype]:hover { background: var(--fg-hover-color); }
		.fk-ut-table .num { text-align: right; font-variant-numeric: tabular-nums; }
		.fk-ut-box { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); overflow: hidden; }
		.fk-ut-foot { display: flex; justify-content: flex-end; margin: 10px 0 16px; }
		.fk-ut-sub { font-weight: var(--weight-semibold); margin: 18px 0 8px; }
		.fk-ut-note { color: var(--text-muted); font-size: var(--text-sm); margin-top: 8px; }
	</style>`;

const UT_CV_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job";

frappe.ui.form.on("Unit Type", {
	refresh(frm) {
		if (frm.doc.pre_production_plan) {
			frm.add_custom_button(__("Pre Production Plan"), () => frappe.set_route("Form", "Pre Production Plan", frm.doc.pre_production_plan), __("View"));
		}
		if (frm.doc.spec_sheet) {
			frm.add_custom_button(__("Spec Sheet"), () => frappe.set_route("Form", "Spec Sheet", frm.doc.spec_sheet), __("View"));
		}
		render_unit_type_units(frm);
		render_unit_type_cabinet_vision(frm);
	},
});

// ---------------------------------------------------------------- Units
// The type's houses / apartments; each opens its Unit.

function render_unit_type_units(frm) {
	const field = frm.fields_dict.units_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const requested = frm.doc.name;
	$wrapper.html(`<div class="text-muted text-center" style="padding: 20px;">${__("Loading...")}</div>`);
	frappe.call({
		method: "fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit.unit.get_type_units",
		args: { unit_type: requested },
		callback(r) {
			if (requested !== frm.doc.name) return;
			const data = r.message || {};
			if (data.can_read === false) {
				frm.toggle_display("section_units", false);
				return;
			}
			$wrapper.html(unit_type_units_html(frm, data.units || []));
			$wrapper.find("[data-route-doctype]").on("click", function () {
				frappe.set_route("Form", $(this).attr("data-route-doctype"), $(this).attr("data-route-name"));
			});
			$wrapper.find(".fk-ut-editor").on("click", () =>
				window.open(`/desk/tender-units?tender=${encodeURIComponent(frm.doc.pre_production_plan)}`, "_blank"));
		},
	});
}

function unit_type_units_html(frm, units) {
	const esc = frappe.utils.escape_html;
	const dash = `<span class="text-muted">-</span>`;
	const editor = `<button class="btn btn-xs btn-default fk-ut-editor">${__("Open Units Editor")}</button>`;
	if (!units.length) {
		return `${UT_TABLE_STYLE}<div style="text-align: center; padding: 30px 20px; color: var(--text-muted); border: 1px dashed var(--border-color); border-radius: var(--border-radius-md);">
			<p style="margin-bottom: 12px;">${__("No {0} units on the plan yet. Add them in the Units Editor.", [`<b>${esc(frm.doc.unit_type_name)}</b>`])}</p>${editor}</div>`;
	}
	const colour = { Planned: "gray", Surveyed: "blue", "In Production": "orange", Delivered: "green" };
	const rows = units.map((u) => `
		<tr data-route-doctype="Unit" data-route-name="${esc(u.name)}">
			<td><b>${esc(u.number)}</b></td>
			<td>${esc(u.block || "") || dash}</td>
			<td>${esc(u.floor || "") || dash}</td>
			<td class="text-muted">${esc(u.unit_name || "")}</td>
			<td>${u.delivery_date ? frappe.datetime.str_to_user(u.delivery_date) : dash}</td>
			<td class="num">${cint(u.manifests)}</td>
			<td class="num">${u.projects ? `${cint(u.projects)} / ${cint(u.manifests)}` : dash}</td>
			<td>${u.drawings.length ? esc(u.drawings.join(", ")) : `<span class="text-muted">${__("Type's")}</span>`}</td>
			<td><span class="indicator-pill ${colour[u.status] || "gray"}">${esc(__(u.status || "Planned"))}</span></td>
		</tr>`).join("");
	return `${UT_TABLE_STYLE}
		<div class="fk-ut-box" style="max-height: 420px; overflow: auto;">
			<table class="fk-ut-table">
				<thead><tr><th>${__("Apt / House No")}</th><th>${__("Block")}</th><th>${__("Level")}</th><th>${__("Address")}</th><th>${__("Delivery")}</th>
					<th class="num">${__("Fitted Units")}</th><th class="num">${__("Projects")}</th><th>${__("Drawing")}</th><th>${__("Status")}</th></tr></thead>
				<tbody>${rows}</tbody>
			</table>
		</div>
		<div class="fk-ut-foot"><span class="text-muted small" style="margin-right: auto;">${__("{0} units", [units.length])}</span>${editor}</div>`;
}

// ---------------------------------------------------------------- Cabinet Vision
// The type's drawings (uploaded here), and the fitted units they made with their manifests.

function render_unit_type_cabinet_vision(frm) {
	const field = frm.fields_dict.cabinet_vision_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const requested = frm.doc.name;
	$wrapper.html(`<div class="text-muted text-center" style="padding: 20px;">${__("Loading...")}</div>`);
	frappe.call({
		method: `${UT_CV_METHOD}.get_unit_type_jobs`,
		args: { unit_type: requested },
		callback(r) {
			if (requested !== frm.doc.name) return;
			const data = r.message || {};
			if (data.can_read === false) {
				frm.toggle_display("section_cabinet_vision", false);
				return;
			}
			$wrapper.html(unit_type_cv_html(frm, data));
			$wrapper.find(".fk-ut-upload").on("click", () => upload_unit_type_cv(frm));
			$wrapper.find("[data-route-doctype]").on("click", function () {
				frappe.set_route("Form", $(this).attr("data-route-doctype"), $(this).attr("data-route-name"));
			});
		},
	});
}

function unit_type_cv_html(frm, { jobs = [], fitted_units = [], can_create }) {
	const esc = frappe.utils.escape_html;
	const dash = `<span class="text-muted">-</span>`;
	const upload = can_create
		? `<button class="btn btn-${jobs.length ? "xs" : "sm"} btn-default fk-ut-upload">${__("+ Upload Cabinet Vision File")}</button>`
		: "";
	const style = UT_TABLE_STYLE;
	if (!jobs.length) {
		return `${style}
			<div style="text-align: center; padding: 36px 20px; color: var(--text-muted); border: 1px dashed var(--border-color); border-radius: var(--border-radius-md);">
				<p style="margin-bottom: 12px;">${__("No Cabinet Vision drawing for {0} yet. Upload its Material Summary (.xlsx) or the report database export (.json).", [`<b>${esc(frm.doc.unit_type_name)}</b>`])}</p>
				${upload}
			</div>
			${frm.doc.spec_sheet ? "" : `<div class="fk-ut-note">${__("No spec sheet covers this type yet: the drawing can be uploaded now, and links to the spec sheet once one does.")}</div>`}`;
	}
	const status = (j) => {
		const colour = { Imported: "green", Failed: "red" }[j.import_status] || "gray";
		return `<span class="indicator-pill ${colour}">${esc(__(j.import_status || "Not Imported"))}</span>`;
	};
	const job_rows = jobs
		.map(
			(j) => `
			<tr data-route-doctype="Cabinet Vision Job" data-route-name="${esc(j.name)}">
				<td>${esc(j.name)}</td>
				<td>${esc(j.job_name || "")}</td>
				<td>${j.spec_sheet ? esc(j.spec_sheet) : dash}</td>
				<td class="num">${cint(j.rooms)}</td>
				<td class="num">${cint(j.materials)}</td>
				<td class="num">${cint(j.cabinet_count)}</td>
				<td>${status(j)}</td>
				<td class="text-muted">${j.imported_on ? comment_when(j.imported_on) : ""}</td>
			</tr>`
		)
		.join("");
	const unit_rows = fitted_units
		.map(
			(u) => `
			<tr data-route-doctype="Fitted Unit Type" data-route-name="${esc(u.name)}">
				<td>${esc(u.fitted_unit_name)}</td>
				<td class="text-muted">${esc(__(u.project_type || ""))}</td>
				<td class="num">${cint(u.qty) || 1}</td>
				<td>${u.manifest ? esc(u.manifest) : `<span class="text-muted">${__("Not made yet")}</span>`}</td>
			</tr>`
		)
		.join("");
	return `${style}
		<div class="fk-ut-box">
			<table class="fk-ut-table">
				<thead><tr>
					<th>${__("Job")}</th><th>${__("Name")}</th><th>${__("Spec Sheet")}</th><th class="num">${__("Rooms")}</th>
					<th class="num">${__("Materials")}</th><th class="num">${__("Cabinets")}</th><th>${__("Status")}</th><th>${__("Imported")}</th>
				</tr></thead>
				<tbody>${job_rows}</tbody>
			</table>
		</div>
		<div class="fk-ut-foot">${upload}</div>
		${fitted_units.length ? `
			<div class="fk-ut-sub">${__("Fitted Units")}</div>
			<div class="fk-ut-box">
				<table class="fk-ut-table">
					<thead><tr><th>${__("Fitted Unit")}</th><th>${__("Project Type")}</th><th class="num">${__("Qty")}</th><th>${__("Manifest")}</th></tr></thead>
					<tbody>${unit_rows}</tbody>
				</table>
			</div>
			${fitted_units.some((u) => !u.manifest) ? `<div class="fk-ut-note">${__("Open the drawing and click Requirements, then Create Manifests.")}</div>` : ""}` : ""}`;
}

function cv_upload_alert(res) {
	// the drawing's import, and the manifests made from it straight away
	let message = __("{0}: {1} material lines imported", [res.job, res.materials || 0]);
	if (res.manifests_error) message += ". " + __("The manifests couldn't be made ({0}): open the drawing and click Requirements.", [res.manifests_error]);
	else if (res.manifests_made) message += ", " + __("{0} manifests made", [res.manifests_made]) +
		(res.flagged ? ". " + __("{0} lines need an Item: map them in the drawing's Requirements.", [res.flagged]) : ".");
	frappe.show_alert({ message, indicator: res.manifests_error || res.flagged ? "orange" : "green" }, 12);
}

// the file goes on the unit type, then becomes a Cabinet Vision job for it, imported straight away
function upload_unit_type_cv(frm) {
	new frappe.ui.FileUploader({
		doctype: frm.doctype,
		docname: frm.doc.name,
		restrictions: { allowed_file_types: [".xlsx", ".json", ".txt"] },
		on_success: (file) =>
			frappe.call({
				method: `${UT_CV_METHOD}.create_job_from_file`,
				args: { unit_type: frm.doc.name, file_url: file.file_url },
				freeze: true,
				freeze_message: __("Importing from Cabinet Vision..."),
				callback: (r) => {
					const res = r.message || {};
					cv_upload_alert(res);
					frm.reload_doc();
				},
				error: () => render_unit_type_cabinet_vision(frm),
			}),
	});
}
