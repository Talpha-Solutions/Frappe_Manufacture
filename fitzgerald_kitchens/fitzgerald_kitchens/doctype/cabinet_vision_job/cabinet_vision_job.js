// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const CV_JOB_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job";

frappe.ui.form.on("Cabinet Vision Job", {
	refresh(frm) {
		frm.add_custom_button(__("Download Export Script"), () => {
			window.open(`/api/method/${CV_JOB_METHOD}.download_export_script`);
		}, __("Cabinet Vision"));

		if (frm.doc.import_status === "Imported") {
			frm.add_custom_button(__("Browser"), () => {
				frappe.route_options = { job: frm.doc.name };
				frappe.set_route("Tree", "Cabinet Vision Job");
			}, __("View"));
			if (frm.doc.pre_production_plan && (frm.doc.materials || []).length) {
				frm.add_custom_button(__("Requirements"), () => show_requirements(frm));
			}
		}

		if (!frm.is_new() && frm.doc.export_file) {
			const label = frm.doc.import_status === "Imported" ? __("Import Again") : __("Import");
			frm.add_custom_button(label, () => import_export(frm)).addClass("btn-primary");
		}

		if ((frm.is_new() || !frm.doc.export_file) && frm.doc.import_status !== "Imported") {
			frm.set_intro(
				__("Attach one of these to Export File, save, then click Import: the JSON file the export script makes from the restored report database (Cabinet Vision → Download Export Script), for cabinets, parts and materials; or Cabinet Vision's Material Summary saved as .xlsx, for rooms and materials only."),
				"blue"
			);
		} else if (frm.doc.import_status === "Failed") {
			frm.set_intro(__("The last import failed. Check the export file and try again."), "red");
		}
	},

	export_file(frm) {
		if (frm.doc.export_file && !frm.is_new()) {
			frm.save().then(() => import_export(frm));
		}
	},
});

function import_export(frm) {
	const run = () =>
		frappe
			.call({
				method: `${CV_JOB_METHOD}.import_export_file`,
				args: { job: frm.doc.name },
				freeze: true,
				freeze_message: __("Importing from Cabinet Vision..."),
			})
			.then((r) => {
				frm.reload_doc();
				if (r.message) frappe.show_alert({ message: r.message.summary, indicator: "green" }, 8);
			});

	if (frm.doc.import_status === "Imported") {
		frappe.confirm(
			__("Replace this job's rooms, cabinets, parts and materials with the ones in the attached file? Cabinets with a BOM and the Items set on materials are kept."),
			run
		);
	} else {
		run();
	}
}

// ---------------------------------------------------------------- requirements
// What one unit of the job's apartment type needs: its materials with the spec sheet's Items, and the
// spec's goods for resale; written into the plan's Pre Production Manifests.

const CV_REQ_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements";

function show_requirements(frm) {
	if (frm.is_dirty()) return frappe.msgprint(__("Save the job first."));
	let data = null;
	const dialog = new frappe.ui.Dialog({
		title: __("Requirements"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
		primary_action_label: __("Create Manifests"),
		primary_action() {
			const go = () =>
				frappe.call({
					method: `${CV_REQ_METHOD}.make_manifests`,
					args: { job: frm.doc.name },
					freeze: true,
					freeze_message: __("Writing the manifests..."),
					callback: (res) => {
						dialog.hide();
						const made = res.message.manifests;
						frappe.msgprint({
							title: __("Manifests ready"),
							indicator: res.message.flagged ? "orange" : "green",
							message: `<ul>${made.map((m) => `<li>${frappe.utils.escape_html(m.title || __(m.project_type))}: <a href="/app/pre-production-manifest/${encodeURIComponent(m.manifest)}">${frappe.utils.escape_html(m.manifest)}</a> (${m.new ? __("new") : __("updated")}, ${__("{0} rows", [m.rows])})</li>`).join("")}</ul>` +
								(res.message.flagged ? `<p>${__("{0} lines still need an Item or a quantity: they're in the manifests as they are, with a remark.", [res.message.flagged])}</p>` : ""),
						});
					},
				});
			if (data.groups.some((g) => g.manifest)) frappe.confirm(__("Replace the rows of this job's manifests with these?"), go);
			else go();
		},
		secondary_action_label: __("Save as Room Rules"),
		secondary_action() {
			const rooms = Object.fromEntries(data.rooms.map((r) => [r.room, r.category]));
			frappe.call({
				method: `${CV_REQ_METHOD}.set_room_categories`,
				args: { job: frm.doc.name, rooms, remember: 1 },
				callback: (r) => {
					const added = r.message.added_rules || [];
					frappe.show_alert({
						message: added.length ? __("Room Rules added for: {0}", [added.join(", ")]) : __("The Room Rules already map these rooms this way."),
						indicator: "green",
					}, 8);
				},
			});
		},
	});
	// (re)load the preview; a room's category changed in the panel is saved on the job first
	const load = () =>
		frappe.call({
			method: `${CV_REQ_METHOD}.get_requirements`,
			args: { job: frm.doc.name },
			freeze: true,
			callback: (r) => {
				data = r.message;
				dialog.set_title(__("Requirements: {0}", [data.unit_type || data.job_name]));
				dialog.get_primary_btn().text(data.groups.some((g) => g.manifest) ? __("Update Manifests") : __("Create Manifests"));
				const $body = dialog.fields_dict.body.$wrapper.html(rooms_html(data) + requirements_html(data));
				$body.find(".fk-req-unit").on("change", (e) => {
					const room = $(e.currentTarget).attr("data-room");
					const save = (unit) =>
						frappe.call({
							method: `${CV_REQ_METHOD}.set_room_fitted_unit`,
							args: { job: frm.doc.name, room, fitted_unit_type: unit },
							callback: () => {
								frm.reload_doc();
								load();
							},
						});
					if (e.currentTarget.value !== "__new") return save(e.currentTarget.value || null);
					frappe.prompt(
						[
							{ fieldname: "fitted_unit_name", fieldtype: "Data", label: __("Fitted Unit"), reqd: 1, default: `${room} Robe`,
								description: __("e.g. Bedroom 3 Robe, Island, Pantry") },
							{ fieldname: "project_type", fieldtype: "Link", options: "Project Type", label: __("Project Type"), reqd: 1, default: "Robe" },
						],
						(v) =>
							frappe.call({
								method: `${CV_REQ_METHOD}.new_fitted_unit`,
								args: { job: frm.doc.name, ...v },
								callback: (r) => save(r.message),
							}),
						__("New fitted unit for {0}", [data.unit_type]),
						__("Create")
					);
					// back to what it was until the new one exists
					load();
				});
				$body.find(".fk-req-room").on("change", (e) => {
					const room = $(e.currentTarget).attr("data-room");
					frappe.call({
						method: `${CV_REQ_METHOD}.set_room_categories`,
						args: { job: frm.doc.name, rooms: { [room]: e.currentTarget.value } },
						callback: () => {
							frm.reload_doc();
							load();
						},
					});
				});
			},
		});
	dialog.show();
	load();
}

// the job's rooms and the spec category each one's materials go to
function rooms_html(data) {
	const esc = frappe.utils.escape_html;
	const rows = (data.rooms || [])
		.map((r) => {
			const options = [...new Set([...(data.categories || []), r.category].filter(Boolean))].sort();
			const select = `<select class="form-control input-xs fk-req-room" data-room="${esc(r.room)}">
				${r.category ? "" : `<option value="">${__("Choose...")}</option>`}
				${options.map((c) => `<option value="${esc(c)}" ${c === r.category ? "selected" : ""}>${esc(c)}</option>`).join("")}
			</select>`;
			const note = !r.category
				? `<span class="text-danger small">${__("not in the Room Rules")}</span>`
				: r.category !== r.rule_category
				? `<span class="text-muted small">${__("set for this job (rules say {0})", [esc(r.rule_category || "-")])}</span>`
				: `<span class="text-muted small">${__("from the Room Rules")}</span>`;
			const units = data.fitted_units || [];
			const unit_select = units.length || data.unit_type
				? `<select class="form-control input-xs fk-req-unit" data-room="${esc(r.room)}">
					${r.fitted_unit_type ? "" : `<option value="">${__("Choose...")}</option>`}
					${units.map((u) => `<option value="${esc(u.name)}" ${u.name === r.fitted_unit_type ? "selected" : ""}>${esc(u.title)} (${esc(__(u.project_type))})</option>`).join("")}
					<option value="__new">${__("+ New fitted unit...")}</option>
				</select>`
				: `<span class="text-muted small">${__("set the job's Apt Type")}</span>`;
			return `<tr class="${r.category ? "" : "fk-req-flag"}"><td>${esc(r.room)}</td><td style="width: 200px;">${select}</td><td style="width: 260px;">${unit_select}</td><td>${note}</td></tr>`;
		})
		.join("");
	return `<details class="fk-req-rooms" ${(data.rooms || []).some((r) => !r.category) ? "open" : ""}>
		<summary><b>${__("Rooms")}</b> <span class="text-muted small">${__("each Cabinet Vision room's spec category, and the fitted unit (manifest) its materials go to")}</span></summary>
		<table class="table table-bordered table-sm fk-req" style="margin-top: 8px;">
			<thead><tr><th>${__("Room in Cabinet Vision")}</th><th>${__("Spec Category")}</th><th>${__("Fitted Unit")}</th><th></th></tr></thead>
			<tbody>${rows}</tbody>
		</table>
	</details>`;
}

function requirements_html(data) {
	const esc = frappe.utils.escape_html;
	const fmt = (q) => String(flt(q, 3));
	const issues = (data.issues || []).map((i) => `<div class="alert alert-warning" style="padding: 8px 12px;">${esc(i)}</div>`).join("");
	const summary = `<p class="text-muted">${__("Spec Sheet {0} · {1} lines need attention (an Item or a quantity)", [
		data.spec_sheet ? `<a href="/app/spec-sheet/${encodeURIComponent(data.spec_sheet)}">${esc(data.spec_sheet)}</a>` : "-",
		`<b>${data.flagged}</b>`,
	])}</p>`;
	const groups = data.groups
		.map((g) => {
			const rows = g.rows
				.map(
					(r) => `<tr class="${r.flagged ? "fk-req-flag" : ""}">
						<td>${esc(r.label)}${r.cv_material && r.cv_material !== r.label ? `<div class="text-muted small">${esc(r.cv_material)}</div>` : ""}</td>
						<td>${r.item ? `${esc(r.item_name || r.item)}${r.item_name && r.item_name !== r.item ? `<div class="text-muted small">${esc(r.item)}</div>` : ""}` : `<span class="text-danger">${__("No Item")}</span>`}</td>
						<td class="text-right">${fmt(r.qty)} <span class="text-muted small">${esc(r.cv_unit || "")}</span></td>
						<td class="text-muted small">${esc(r.source)}${r.rooms.length ? `<br>${esc(r.rooms.join(", "))}` : ""}</td>
						<td class="small">${esc(r.note || "")}</td>
					</tr>`
				)
				.join("");
			const manifest = g.manifest ? ` · <a href="/app/pre-production-manifest/${encodeURIComponent(g.manifest)}">${esc(g.manifest)}</a>` : ` · <span class="text-muted">${__("new manifest")}</span>`;
			return `<h5 style="margin-top: 16px;">${esc(g.title || __(g.project_type))} <span class="text-muted small">${esc(__(g.project_type))}</span>${manifest}</h5>
				<table class="table table-bordered table-sm fk-req">
					<thead><tr><th>${__("Line")}</th><th>${__("Item")}</th><th class="text-right">${__("Qty")}</th><th>${__("From")}</th><th>${__("Note")}</th></tr></thead>
					<tbody>${rows}</tbody>
				</table>`;
		})
		.join("");
	return `<style>.fk-req td { vertical-align: top; } .fk-req-flag td { background: var(--yellow-50, #fffbeb); }</style>${issues}${summary}${groups}`;
}
