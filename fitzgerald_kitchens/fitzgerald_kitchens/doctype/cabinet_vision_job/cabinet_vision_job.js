// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const CV_JOB_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job";

frappe.ui.form.on("Cabinet Vision Job", {
	setup(frm) {
		// the plan's own unit types
		frm.set_query("unit_type", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.set_query("unit", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.get_docfield("unit_type").get_route_options_for_new_doc = (field) => ({ pre_production_plan: frm.doc.pre_production_plan, unit_type_name: field.get_label_value() });
	},
	pre_production_plan(frm) {
		frm.set_value("unit_type", "");
	},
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
				__("Attach one of these to Export File, save, then click Import: the JSON file the export script makes from the restored report database (Cabinet Vision → Download Export Script), for cabinets, parts and materials; or Cabinet Vision's Material Summary saved as .xlsx, for rooms, cabinets and materials (no parts)."),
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
				const res = r.message;
				if (!res) return;
				let message = res.summary;
				if (res.manifests_error) message += " " + __("The manifests couldn't be made ({0}): click Requirements.", [res.manifests_error]);
				else if (res.manifests_made) message += " " + __("{0} manifests made.", [res.manifests_made]);
				frappe.show_alert({ message, indicator: res.manifests_error ? "orange" : "green" }, 10);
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
								(res.message.flagged ? `<p>${__("{0} lines still need an Item or a quantity: they're in the manifests as they are, with a remark.", [res.message.flagged])}</p>` : "") +
								(res.message.units_filled ? `<p>${__("{0} units now have their type's manifests.", [res.message.units_filled])}</p>` : "") +
								(res.message.unit
									? `<p>${__("Unit {0} now uses these final manifests (its unit type's manifests and other units are unchanged).", [`<a href="/app/unit/${encodeURIComponent(res.message.unit)}">${frappe.utils.escape_html(res.message.unit)}</a>`])}</p>`
									: "") +
								((res.message.projects || []).length
									? `<p>${__("Its projects are on them now: {0}.", [res.message.projects.map((p) => `<a href="/app/project/${encodeURIComponent(p)}">${frappe.utils.escape_html(p)}</a>`).join(", ")])}</p>`
									: "") +
								((res.message.boms || []).length
									? `<p>${__("Draft BOMs made from them (submitted when each is released to production): {0}.", [res.message.boms.map((b) => `<a href="/app/bom/${encodeURIComponent(b)}">${frappe.utils.escape_html(b)}</a>`).join(", ")])}</p>`
									: "") +
								((res.message.unplaced || []).length
									? `<p class="text-warning">${__("Not on any of the unit's manifest rows (its type has no manifest for them yet): {0}. Add the row on the Unit, or make the type's manifests first.", [res.message.unplaced.map(frappe.utils.escape_html).join(", ")])}</p>`
									: ""),
						});
					},
				});
			if (data.groups.some((g) => g.manifest)) frappe.confirm(data.unit ? __("Replace the rows of this unit's final manifests with these?") : __("Replace the rows of this job's manifests with these?"), go);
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
				dialog.set_title(__("Requirements: {0}", [data.unit_type_name || data.job_name]));
				// a unit's own drawing makes the unit's final manifests; its type's are left as they are
				const made = data.groups.some((g) => g.manifest);
				dialog.get_primary_btn().text(data.unit
					? (made ? __("Update Unit Manifests") : __("Create Unit Manifests"))
					: (made ? __("Update Manifests") : __("Create Manifests")));
				const $body = dialog.fields_dict.body.$wrapper.html(rooms_html(data) + requirements_html(data));
				bind_requirement_items(frm, data, $body, () => {
					frm.reload_doc();
					load();
				});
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
						__("New fitted unit for {0}", [data.unit_type_name]),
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
	const unit_note = data.unit
		? `<div class="alert alert-info" style="padding: 8px 12px;">${__("This is Unit {0}'s own drawing (after its site survey). {1} makes its final manifests: the unit uses them from then on, and its unit type's manifests and other units stay as they are.", [`<b>${esc(data.unit)}</b>`, `<b>${__("Create Unit Manifests")}</b>`])}</div>`
		: "";
	const summary = `<p class="text-muted">${__("Spec Sheet {0} · {1} lines need attention (an Item or a quantity)", [
		data.spec_sheet ? `<a href="/app/spec-sheet/${encodeURIComponent(data.spec_sheet)}">${esc(data.spec_sheet)}</a>` : "-",
		`<b>${data.flagged}</b>`,
	])}</p>`;
	const groups = data.groups
		.map((g, gi) => {
			const rows = g.rows
				.map(
					(r, ri) => `<tr class="${r.flagged ? "fk-req-flag" : ""}">
						<td>${esc(r.label)}${r.cv_material && r.cv_material !== r.label ? `<div class="text-muted small">${esc(r.cv_material)}</div>` : ""}</td>
						<td style="min-width: 240px;"><div class="fk-req-item" data-g="${gi}" data-i="${ri}"></div>
							${r.item_name && r.item_name !== r.item ? `<div class="text-muted small">${esc(r.item)}</div>` : ""}
							<div class="text-muted small">${r.sources.length ? __("this job") : r.spec_line ? __("on the spec sheet") : ""}</div></td>
						<td class="text-right">${fmt(r.qty)} <span class="text-muted small">${esc(r.cv_unit || "")}</span></td>
						<td class="text-muted small">${esc(r.source)}${r.rooms.length ? `<br>${esc(r.rooms.join(", "))}` : ""}
							${r.sources.length ? `<br><a class="fk-req-map" data-g="${gi}" data-i="${ri}">${__("Mapping...")}</a>` : ""}</td>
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
	return `<style>.fk-req td { vertical-align: top; } .fk-req-flag td { background: var(--yellow-50, #fffbeb); }
		.fk-req-item .frappe-control.form-group { margin-bottom: 0; } .fk-req-item .awesomplete > ul { min-width: 340px !important; }
		.fk-req-map { cursor: pointer; }</style>${unit_note}${issues}${summary}${groups}`;
}

// each line's Item: a Cabinet Vision line's goes on the job's material lines (this job), a spec line's
// on the spec sheet; "Mapping..." sets the rule every job uses for the material
function bind_requirement_items(frm, data, $body, reload) {
	const row_of = (el) => data.groups[el.dataset.g].rows[el.dataset.i];
	$body.find(".fk-req-item").each((i, el) => {
		const row = row_of(el);
		const control = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				fieldname: "item",
				options: "Item",
				placeholder: __("Pick an Item"),
				// the spec line's Item Group or Spec Group
				get_query: () => {
					const filters = [["Item", "disabled", "=", 0]];
					if (row.picks_from && row.picks_from_type === "Spec Group") {
						filters.push(["Item Spec Group", "spec_group", "descendants of (inclusive)", row.picks_from]);
					} else if (row.picks_from) {
						filters.push(["Item", "item_group", "descendants of (inclusive)", row.picks_from]);
					}
					return { filters };
				},
				change: () => {
					if (control.__fk_silent) return;
					const item = control.get_value() || null;
					if ((item || null) === (row.item || null)) return;
					const args = row.sources.length
						? { method: `${CV_REQ_METHOD}.set_material_item`, args: { job: frm.doc.name, sources: row.sources, item } }
						: { method: `${CV_REQ_METHOD}.set_spec_line_item`, args: { job: frm.doc.name, spec_line: row.spec_line, category: row.category, item } };
					if (!row.sources.length && !row.spec_line) return;
					frappe.call({ ...args, freeze: true, callback: () => reload() });
				},
			},
			parent: el,
			render_input: true,
			only_input: true,
			with_link_btn: true,
		});
		control.refresh();
		control.is_title_link = () => true;
		if (row.item && row.item_name) frappe.utils.add_link_title("Item", row.item, row.item_name);
		control.__fk_silent = true;
		Promise.resolve(control.set_value(row.item || "")).finally(() => (control.__fk_silent = false));
	});
	$body.find(".fk-req-map").on("click", (e) => mapping_dialog(frm, data, row_of(e.currentTarget), reload));
}

// the rule for a Cabinet Vision material: what it maps to, for every job
function mapping_dialog(frm, data, row, reload) {
	const lines = (data.spec_lines || []).filter((l) => l.category === row.category);
	const dialog = new frappe.ui.Dialog({
		title: __("Mapping: {0}", [row.cv_material]),
		fields: [
			{ fieldname: "material_pattern", fieldtype: "Data", label: __("Material"), reqd: 1, default: row.cv_material,
				description: __("Cabinet Vision's material name; * matches anything, e.g. *Hinge* for every hinge") },
			{ fieldname: "category", fieldtype: "Data", label: __("Only in Category"), default: row.category,
				description: __("Leave empty for every category") },
			{ fieldname: "action", fieldtype: "Select", label: __("Maps To"), reqd: 1, options: ["Spec Line", "Standard Item", "Edging", "Ignore"],
				default: row.spec_line ? "Spec Line" : "Standard Item",
				description: __("Spec Line: the Item the spec sheet picks for that line. Standard Item: always this Item. Edging: follows the board it edges. Ignore: left out.") },
			{ fieldname: "spec_line", fieldtype: "Select", label: __("Spec Line"), options: ["", ...lines.map((l) => l.line)], default: row.spec_line,
				depends_on: "eval:doc.action=='Spec Line'", mandatory_depends_on: "eval:doc.action=='Spec Line'" },
			{ fieldname: "item", fieldtype: "Link", label: __("Item"), options: "Item", default: row.source === __("Standard Item") ? row.item : null,
				depends_on: "eval:doc.action=='Standard Item'", mandatory_depends_on: "eval:doc.action=='Standard Item'" },
			{ fieldtype: "HTML", options: `<p class="text-muted small">${__("Saved in Cabinet Vision Settings, ahead of the other rules, so every job maps this material this way. An Item picked for it on this job is cleared, so the rule applies here too.")}</p>` },
		],
		primary_action_label: __("Save Mapping"),
		primary_action(v) {
			frappe.call({
				method: `${CV_REQ_METHOD}.save_material_rule`,
				args: v,
				freeze: true,
				callback: () =>
					frappe.call({
						method: `${CV_REQ_METHOD}.set_material_item`,
						args: { job: frm.doc.name, sources: row.sources, item: null },
						callback: () => {
							dialog.hide();
							frappe.show_alert({ message: __("Mapping saved."), indicator: "green" });
							reload();
						},
					}),
			});
		},
	});
	dialog.show();
}
