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
		render_unit_manifest_lines(frm);
		render_unit_progress(frm);
		render_unit_production(frm);
	},
});

// ---------------------------------------------------------------- Manifest contents
// What each fitted unit is made from: its own final manifest (from the unit's drawing) once it has one, else
// its type's, by section like the manifest itself: each line's Item and quantity, the unmapped ones flagged.

function render_unit_manifest_lines(frm) {
	const field = frm.fields_dict.manifest_lines_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const esc = frappe.utils.escape_html;
	const requested = frm.doc.name;
	frappe.call({ method: `${UNIT_METHOD}.get_unit_manifest_lines`, args: { unit: frm.doc.name } }).then((r) => {
		if (frm.doc.name !== requested) return;
		const manifests = (r.message || {}).manifests || [];
		if (!manifests.length) {
			$wrapper.html(`<div class="text-muted" style="padding: 8px 0;">${__("No manifests yet: they come from the type's Cabinet Vision drawing.")}</div>`);
			return;
		}
		const title_case = (s) => (s || __("Other")).toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
		const cards = manifests.map((m) => {
			const sections = [...new Set(m.lines.map((l) => l.section || ""))];
			const unmapped = m.lines.filter((l) => !l.item_code).length;
			const body = sections.map((section) => `
				<div class="fk-uml-section">${esc(title_case(section))}</div>
				${m.lines.filter((l) => (l.section || "") === section).map((l) => `
					<div class="fk-uml-row ${l.item_code ? "" : "fk-uml-unmapped"}">
						<div><div class="fk-uml-label">${esc(l.label || "")}</div>${l.subtitle ? `<div class="fk-uml-sub">${esc(l.subtitle)}</div>` : ""}</div>
						<div>${l.item_code ? `<a href="/app/item/${encodeURIComponent(l.item_code)}">${esc(l.item_name || l.item_code)}</a><div class="fk-uml-sub">${esc(l.item_code)}</div>` : `<span class="fk-uml-warn">${__("No Item")}</span>`}</div>
						<div class="fk-uml-qty">${format_number(l.qty || 0, null, 2)} ${esc(l.uom || "")}</div>
					</div>`).join("")}`).join("");
			return `<div class="fk-uml-card">
				<div class="fk-uml-head">
					<span><b>${esc(m.fitted_unit || __("Fitted unit"))}</b> · <a href="/app/pre-production-manifest/${encodeURIComponent(m.manifest)}">${esc(m.title || m.manifest)}</a></span>
					<span class="indicator-pill ${m.final ? "green" : "gray"}">${m.final ? __("Final: the unit's drawing") : __("Type's manifest")}</span>
				</div>
				<div class="fk-uml-cols"><div>${__("Line")}</div><div>${__("Item")}</div><div class="fk-uml-qty">${__("Qty")}</div></div>
				${body}
				${unmapped ? `<div class="fk-uml-foot fk-uml-warn">${__("{0} lines have no Item yet", [unmapped])}</div>` : ""}
			</div>`;
		});
		$wrapper.html(`<style>
			.fk-uml-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); margin-bottom: var(--margin-md); }
			.fk-uml-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 12px; background: var(--subtle-fg); border-bottom: 1px solid var(--border-color); border-radius: var(--border-radius-md) var(--border-radius-md) 0 0; }
			.fk-uml-cols, .fk-uml-row { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1.4fr) 110px; gap: 12px; padding: 5px 12px; }
			.fk-uml-cols { font-size: var(--text-xs); color: var(--text-muted); border-bottom: 1px solid var(--border-color); }
			.fk-uml-section { padding: 6px 12px 2px; font-size: var(--text-xs); font-weight: var(--weight-semibold); color: var(--text-muted); text-transform: uppercase; }
			.fk-uml-row { border-bottom: 1px solid var(--border-color); font-size: var(--text-sm); }
			.fk-uml-label { font-weight: var(--weight-medium); }
			.fk-uml-sub { font-size: var(--text-xs); color: var(--text-muted); }
			.fk-uml-qty { text-align: right; font-variant-numeric: tabular-nums; }
			.fk-uml-unmapped { background: var(--yellow-50, #fffbeb); }
			.fk-uml-warn { color: var(--orange-600, #c2410c); font-size: var(--text-sm); }
			.fk-uml-foot { padding: 6px 12px; }
		</style>${cards.join("")}`);
	});
}

// ---------------------------------------------------------------- Progress
// Each of the unit's projects (Kitchen, Robe 1...): its stages in order, coloured by state, the next task
// and whether it's waiting for the unit's final drawing.

const UNIT_STAGE_STATES = {
	done: { label: __("Done"), color: "var(--green-500, #22c55e)", text: "#fff" },
	working: { label: __("In progress"), color: "var(--blue-500, #3b82f6)", text: "#fff" },
	due_today: { label: __("Due today"), color: "var(--orange-400, #fb923c)", text: "#fff" },
	overdue: { label: __("Overdue"), color: "var(--red-500, #ef4444)", text: "#fff" },
	waiting: { label: __("Not started"), color: "var(--subtle-fg)", text: "var(--text-muted)" },
};

// as the production tracker's stage bar has them
const UNIT_STAGE_SHORT = {
	Survey: "S", Drawing: "DR", Drawings: "DR", Materials: "M", Programming: "P", Cut: "C", Edge: "E", Assembly: "A",
	Despatch: "D", Dispatch: "D", Delivery: "DV", Fitting: "F", Installation: "I", "Sign-off": "SO", Manufacturing: "MF",
	Export: "EX", Handover: "H",
};

function stage_initials(name) {
	if (UNIT_STAGE_SHORT[name]) return UNIT_STAGE_SHORT[name];
	const words = (name || "").replace(/-/g, " ").split(/\s+/).filter(Boolean);
	return (words.length > 1 ? words[0][0] + words[1][0] : (words[0] || "?").slice(0, 2)).toUpperCase();
}

function render_unit_progress(frm) {
	const field = frm.fields_dict.progress_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const requested = frm.doc.name;
	const esc = frappe.utils.escape_html;
	if (!(frm.doc.manifests || []).some((r) => r.project)) {
		$wrapper.html(`<div class="text-muted" style="padding: 8px 0;">${__("No projects yet: they're made once the unit has a Delivery Date and its manifests.")}</div>`);
		return;
	}
	$wrapper.html(`<div class="text-muted" style="padding: 8px 0;">${__("Loading...")}</div>`);
	frappe.call({
		method: `${UNIT_METHOD}.get_unit_progress`,
		args: { unit: requested },
		callback(r) {
			if (requested !== frm.doc.name) return;
			const data = r.message || {};
			if (data.can_read === false) return $wrapper.html(`<div class="text-muted">${__("You can't see projects.")}</div>`);
			const projects = data.projects || [];
			const fmt = (d) => (d ? frappe.datetime.str_to_user(String(d).slice(0, 10)) : "");
			const rows = projects.map((p) => {
				const chips = p.tasks.map((t) => {
					const st = UNIT_STAGE_STATES[t.state] || UNIT_STAGE_STATES.waiting;
					const when = t.state === "done" ? __("done {0}", [fmt(t.completed_on) || fmt(t.end)]) : [fmt(t.start), fmt(t.end)].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(" – ");
					return `<a class="fk-unit-stage" href="/app/task/${encodeURIComponent(t.name)}" title="${esc(`${t.type}: ${st.label}${when ? ` · ${when}` : ""}`)}"
						style="background: ${st.color}; color: ${st.text};">${esc(stage_initials(t.type))}</a>`;
				}).join("");
				const next = p.next
					? `${esc(p.next.type)} · ${esc(fmt(p.next.start))}${p.next.state === "overdue" ? ` <span class="indicator-pill red">${__("Overdue")}</span>` : ""}`
					: `<span class="text-success">${__("All done")}</span>`;
				return `<tr>
					<td><a href="/app/project/${encodeURIComponent(p.project)}">${esc(p.label)}</a>
						${p.pending_final ? `<div><span class="indicator-pill orange" title="${esc(__("Programming onwards waits for the unit's own Cabinet Vision drawing"))}">${__("Waiting for final drawing")}</span></div>` : ""}</td>
					<td><div class="fk-unit-stages">${chips || `<span class="text-muted">${__("No tasks")}</span>`}</div></td>
					<td>${next}</td>
					<td class="text-right">${p.done} / ${p.tasks.length}<div class="text-muted small">${p.percent}%</div></td>
				</tr>`;
			}).join("");
			const legend = Object.values(UNIT_STAGE_STATES).map((st) =>
				`<span class="fk-unit-legend"><span class="fk-unit-dot" style="background: ${st.color};"></span>${st.label}</span>`).join("");
			$wrapper.html(`
				<style>
					.fk-unit-progress { width: 100%; }
					.fk-unit-progress th { font-size: var(--text-sm); color: var(--text-muted); font-weight: var(--weight-regular); padding: 6px 8px; border-bottom: 1px solid var(--border-color); }
					.fk-unit-progress td { padding: 8px; border-bottom: 1px solid var(--border-color); vertical-align: middle; }
					.fk-unit-stages { display: flex; flex-wrap: wrap; gap: 4px; }
					.fk-unit-stage { width: 30px; height: 30px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 10px; font-weight: var(--weight-semibold); text-decoration: none !important; border: 1px solid var(--border-color); }
					.fk-unit-stage:hover { filter: brightness(0.92); }
					.fk-unit-foot { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
					.fk-unit-legend { font-size: var(--text-sm); color: var(--text-muted); margin-right: 12px; white-space: nowrap; }
					.fk-unit-dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; border: 1px solid var(--border-color); vertical-align: -1px; }
				</style>
				<table class="fk-unit-progress">
					<thead><tr><th>${__("Project")}</th><th>${__("Stages")}</th><th>${__("Next")}</th><th class="text-right">${__("Tasks")}</th></tr></thead>
					<tbody>${rows || `<tr><td colspan="4" class="text-muted">${__("No projects found.")}</td></tr>`}</tbody>
				</table>
				<div class="fk-unit-foot"><div>${legend}</div></div>`);
		},
	});
}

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

function cv_upload_alert(res) {
	// the drawing's import, and the manifests made from it straight away
	let message = __("{0}: {1} material lines imported", [res.job, res.materials || 0]);
	if (res.manifests_error) message += ". " + __("The manifests couldn't be made ({0}): open the drawing and click Requirements.", [res.manifests_error]);
	else if (res.manifests_made) message += ", " + __("{0} manifests made", [res.manifests_made]) +
		(res.flagged ? ". " + __("{0} lines need an Item: map them in the drawing's Requirements.", [res.flagged]) : ".");
	frappe.show_alert({ message, indicator: res.manifests_error || res.flagged ? "orange" : "green" }, 12);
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
					cv_upload_alert(res);
					frm.reload_doc();
				},
				error: () => render_unit_cabinet_vision(frm),
			}),
	});
}


// ---------------------------------------------------------------- Production
// Each fitted unit's factory story: where it is, each stage (who, when, hours, machine, material, Job Card), its
// cost against budget, and its pieces.

function render_unit_production(frm) {
	const field = frm.fields_dict.production_html;
	if (!field || frm.is_new()) return;
	const $wrapper = field.$wrapper;
	const requested = frm.doc.name;
	const esc = frappe.utils.escape_html;
	if (!(frm.doc.manifests || []).some((r) => r.project)) {
		$wrapper.html(`<div class="text-muted" style="padding: 8px 0;">${__("Nothing in production yet: projects are made once the unit has a Delivery Date.")}</div>`);
		return;
	}
	$wrapper.html(`<div class="text-muted" style="padding: 8px 0;">${__("Loading...")}</div>`);
	frappe.call({
		method: `${UNIT_METHOD}.get_unit_production`,
		args: { unit: requested },
		callback(r) {
			if (requested !== frm.doc.name) return;
			const units = (r.message || {}).fitted_units || [];
			const money = (v) => format_currency(v || 0);
			const date = (d) => (d ? frappe.datetime.str_to_user(String(d).slice(0, 10)) : "");
			const link = (doctype, name, text) =>
				name ? `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${esc(text || name)}</a>` : "";
			const entries = (list) =>
				list.length === 1
					? link("Stock Entry", list[0], __("1 entry"))
					: list.length
					? `<a href="/app/stock-entry?name=${encodeURIComponent(JSON.stringify(["in", list]))}">${__("{0} entries", [list.length])}</a>`
					: "";
			const pill = (status) => {
				const colour = { Completed: "green", Working: "orange", Open: "gray", Overdue: "red" }[status] || "gray";
				return `<span class="indicator-pill ${colour}">${esc(__(status || ""))}</span>`;
			};

			const cards = units.map((u) => {
				const stage_rows = u.stages
					.map(
						(s) => `<tr>
							<td><b>${esc(__(s.stage))}</b></td>
							<td>${pill(s.status)}${s.completed_on ? `<div class="text-muted small">${date(s.completed_on)}</div>` : ""}</td>
							<td>${esc(s.who || "—")}</td>
							<td class="text-right">${s.hours ? s.hours.toFixed(2) + " h" : "—"}</td>
							<td>${esc(s.machine || "—")}</td>
							<td class="text-right">${s.material ? money(s.material) : "—"}${s.entries.length ? `<div class="small">${entries(s.entries)}</div>` : ""}</td>
							<td>${link("Job Card", s.job_card) || "—"}</td>
						</tr>`
					)
					.join("");
				const c = u.cost;
				const cost = c
					? `<div class="fk-prod-cost">
						<div><div class="fk-prod-k">${__("Budget")}</div><div class="fk-prod-v">${money(c.budget)}</div></div>
						<div><div class="fk-prod-k">${__("Actual so far")}</div><div class="fk-prod-v">${money(c.actual)}</div></div>
						<div><div class="fk-prod-k">${__("Variance")}</div><div class="fk-prod-v" style="color:${c.variance > 0 ? "var(--red-600)" : "var(--green-600)"}">${money(c.variance)}${c.variance_pct != null ? ` (${c.variance_pct.toFixed(1)}%)` : ""}</div></div>
						<div><div class="fk-prod-k">${__("Material")}</div><div class="fk-prod-v">${money(c.material)}</div></div>
						<div><div class="fk-prod-k">${__("Labour")}</div><div class="fk-prod-v">${c.labour_hours.toFixed(2)} h · ${money(c.labour_cost)}</div></div>
					</div>
					${!c.labour_cost && c.labour_hours ? `<div class="text-muted small">${__("Labour shows €0 until costing rates are set for the activities or employees.")}</div>` : ""}`
					: `<div class="text-muted">${__("No Work Order yet: it's made when Programming is completed.")}</div>`;
				const qty = (v) => String(flt(v, 3));
				const usage_rows = (u.usage || [])
					.map((m) => {
						const colour = m.difference > 0 ? "var(--red-600)" : m.difference < 0 ? "var(--green-600)" : "var(--text-muted)";
						const sign = m.difference > 0 ? "+" : "";
						return `<tr>
							<td>${esc(__(m.stage || ""))}</td>
							<td>${link("Item", m.item_code, m.item_name || m.item_code)}<div class="text-muted small">${esc(m.item_code)}</div></td>
							<td class="text-right">${qty(m.planned)} ${esc(m.uom || "")}</td>
							<td class="text-right">${qty(m.used)}</td>
							<td class="text-right" style="color:${colour}">${m.difference ? sign + qty(m.difference) : "—"}${m.pct != null && m.difference ? `<div class="small">${sign}${m.pct}%</div>` : !m.planned && m.used ? `<div class="small">${__("not planned")}</div>` : ""}</td>
							<td class="text-right" style="color:${colour}">${m.difference_value ? sign + money(m.difference_value) : "—"}</td>
						</tr>`;
					})
					.join("");
				const usage_total = (u.usage || []).reduce((t, m) => t + (m.difference_value || 0), 0);
				const usage = usage_rows
					? `<div class="fk-prod-sub">${__("Material: planned vs used")}</div>
						<table class="fk-prod-table"><thead><tr><th>${__("Stage")}</th><th>${__("Item")}</th><th class="text-right">${__("Planned")}</th><th class="text-right">${__("Used")}</th><th class="text-right">${__("Difference")}</th><th class="text-right">${__("Value")}</th></tr></thead>
						<tbody>${usage_rows}</tbody>
						<tfoot><tr><td colspan="5" class="text-right"><b>${__("Net difference")}</b></td><td class="text-right" style="color:${usage_total > 0 ? "var(--red-600)" : "var(--green-600)"}"><b>${usage_total > 0 ? "+" : ""}${money(usage_total)}</b></td></tr></tfoot></table>
						<div class="text-muted small" style="margin:-6px 0 12px">${__("A stage not done yet shows 0 used. Red: more than planned; green: less.")}</div>`
					: "";
				const times = u.piece_times || [];
				const mins = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${Math.round(m % 60)} min` : `${flt(m, 1)} min`);
				const avg = (list) => (list.length ? list.reduce((t, x) => t + x.minutes, 0) / list.length : 0);
				const cabs = times.filter((t) => t.cabinet), others = times.filter((t) => !t.cabinet);
				const piece_times = times.length
					? `<div class="fk-prod-sub">${__("Assembly time per piece")}</div>
						<div class="fk-prod-cost" style="margin-bottom:8px">
							<div><div class="fk-prod-k">${__("Cabinets")}</div><div class="fk-prod-v">${cabs.length ? mins(avg(cabs)) + " " + __("avg") : "—"}</div><div class="small text-muted">${__("{0} cabinets · {1}", [cabs.length, mins(cabs.reduce((t, x) => t + x.minutes, 0))])}</div></div>
							<div><div class="fk-prod-k">${__("Other pieces")}</div><div class="fk-prod-v">${others.length ? mins(avg(others)) + " " + __("avg") : "—"}</div><div class="small text-muted">${__("{0} pieces · {1}", [others.length, mins(others.reduce((t, x) => t + x.minutes, 0))])}</div></div>
						</div>
						<details style="margin-bottom:12px"><summary class="small">${__("Show every piece")}</summary>
							<table class="fk-prod-table"><thead><tr><th>${__("Piece")}</th><th></th><th>${__("Who")}</th><th>${__("Scanned")}</th><th class="text-right">${__("Time")}</th></tr></thead><tbody>
							${times.map((t) => `<tr><td><b>${esc(t.code.split("-").pop())}</b> ${esc(t.name || "")}</td><td class="small text-muted">${t.cabinet ? __("Cabinet") : __("Panel / other")}</td><td>${esc(t.who)}</td><td class="small">${frappe.datetime.str_to_user(String(t.at)).slice(0, 16)}</td><td class="text-right">${t.minutes ? mins(t.minutes) : "—"}</td></tr>`).join("")}
							</tbody></table>
							<div class="text-muted small">${__("A piece's time runs from the maker's previous scan (or starting the timer) to this scan, counting only while the timer ran.")}</div>
						</details>`
					: "";
				const pieces = u.pieces.length
					? u.pieces
							.map((p) => `<div class="fk-prod-piece">${link("Task", p.task, __(p.stage))}<div class="fk-prod-bar"><span style="width:${p.total ? Math.round((p.scanned / p.total) * 100) : 0}%"></span></div><div class="small">${__("{0} of {1} scanned", [p.scanned, p.total])}</div></div>`)
							.join("")
					: "";
				const stock = u.in_stock.length
					? `<div class="small text-muted" style="margin-top:6px">${__("In stock now")}: ${u.in_stock.map((s) => `${esc(s.warehouse)} × ${s.qty}`).join(", ")}</div>`
					: "";
				return `<div class="fk-prod-card">
					<div class="fk-prod-head">
						<div><span class="fk-prod-title">${link("Project", u.project, u.label)}</span>
							${u.pending_final ? `<span class="indicator-pill orange">${__("Waiting for final drawing")}</span>` : ""}</div>
						<div><span class="indicator-pill blue">${esc(u.status)}</span>
							${u.work_order ? `<span class="small" style="margin-left:6px">${link("Work Order", u.work_order)} · ${esc(__(u.work_order_status))}</span>` : ""}</div>
					</div>
					${stage_rows ? `<table class="fk-prod-table"><thead><tr><th>${__("Stage")}</th><th>${__("Status")}</th><th>${__("Who")}</th><th class="text-right">${__("Time")}</th><th>${__("Machine")}</th><th class="text-right">${__("Material")}</th><th>${__("Job Card")}</th></tr></thead><tbody>${stage_rows}</tbody></table>` : ""}
					${usage}
					${piece_times}
					<div class="fk-prod-grid">
						<div><div class="fk-prod-sub">${__("Cost")}</div>${cost}</div>
						<div><div class="fk-prod-sub">${__("Pieces")}</div>${pieces || `<div class="text-muted">${__("No pieces yet.")}</div>`}${stock}</div>
					</div>
				</div>`;
			});
			$wrapper.html(`
				<style>
					.fk-prod-card { border: 1px solid var(--border-color); border-radius: 12px; padding: 14px 16px; margin-bottom: 14px; }
					.fk-prod-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
					.fk-prod-title { font-size: var(--text-lg); font-weight: var(--weight-semibold); margin-right: 8px; }
					.fk-prod-table { width: 100%; margin-bottom: 12px; }
					.fk-prod-table th { font-size: var(--text-sm); color: var(--text-muted); font-weight: var(--weight-regular); padding: 6px 8px; border-bottom: 1px solid var(--border-color); }
					.fk-prod-table td { padding: 8px; border-bottom: 1px solid var(--border-color); vertical-align: top; }
					.fk-prod-grid { display: grid; grid-template-columns: 3fr 2fr; gap: 16px; margin-bottom: 12px; }
					@media (max-width: 768px) { .fk-prod-grid { grid-template-columns: 1fr; } }
					.fk-prod-sub { font-size: var(--text-sm); color: var(--text-muted); text-transform: uppercase; letter-spacing: .04em; margin: 4px 0 8px; }
					.fk-prod-cost { display: flex; flex-wrap: wrap; gap: 18px; }
					.fk-prod-k { font-size: var(--text-sm); color: var(--text-muted); }
					.fk-prod-v { font-size: var(--text-lg); font-weight: var(--weight-semibold); }
					.fk-prod-piece { margin-bottom: 8px; }
					.fk-prod-bar { height: 6px; background: var(--gray-200); border-radius: 3px; margin: 4px 0 2px; overflow: hidden; }
					.fk-prod-bar span { display: block; height: 100%; background: var(--green-500); }
				</style>
				${cards.join("") || `<div class="text-muted">${__("No projects found.")}</div>`}`);
		},
	});
}
