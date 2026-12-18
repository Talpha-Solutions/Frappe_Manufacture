// Tender Units: a full-width spreadsheet editor for a tender's apartments, without the desk sidebar.
// Save writes them to the tender's Units table (a row per apartment per manifest) with the Site Name,
// Company and Project Template; the unit workbook is downloaded and uploaded here, and the projects
// are created and synced from here. The tender's Units tab only shows the result.

const TU_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units";
const TU_COLOURS = ["#4C6EF5", "#12B886", "#F59F00", "#E64980", "#7950F2", "#15AABF", "#FA5252", "#82C91E", "#FD7E14", "#868E96"];
const TU_SYNC = {
	new: { label: __("New"), colour: "blue" },
	changed: { label: __("To sync"), colour: "orange" },
	synced: { label: __("In sync"), colour: "green" },
	edited: { label: __("Edited"), colour: "purple" },
};

frappe.pages["tender-units"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Tender Units"), single_column: true, hide_sidebar: true });
	wrapper.tender_units = new TenderUnits(page, wrapper);
};

frappe.pages["tender-units"].on_page_show = function (wrapper) {
	const tender = frappe.route_options?.tender || frappe.utils.get_query_params().tender;
	frappe.route_options = null;
	if (tender && wrapper.tender_units) wrapper.tender_units.set_tender(tender);
};

class TenderUnits {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = wrapper;
		this.apts = [];
		this.selected = new Set();
		this.next_id = 1;
		this.dirty = false;
		// one line above everything: the tender, then its site name, company and project template
		this.$top = $(`<div class="fk-tu-top"><div class="fk-tu-setting fk-tu-tender"></div><div class="fk-tu-setup"></div></div>`).appendTo(page.main);
		this.make_toolbar();
		this.$body = $(`<div class="fk-tu"></div>`).appendTo(page.main);
		this.add_styles();
		this.render();
		frappe.realtime.on("tender_units_done", (data) => {
			if (!data || !this.data || data.tender !== this.data.tender.name) return;
			frappe.show_alert({
				message: data.ok ? data.summary : __("Creating the unit projects failed; see the summary on the tender's Units tab."),
				indicator: data.ok ? "green" : "red",
			}, 10);
			this.load();
		});
		$(window).on("beforeunload.fk_tender_units", () => (this.dirty ? true : undefined));
	}

	// ------------------------------------------------------------ toolbar and loading

	make_toolbar() {
		this.tender_field = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				fieldname: "tender",
				options: "Pre Production Plan",
				label: __("Pre Production Plan"),
				change: () => {
					const value = this.tender_field.get_value();
					if (value && value !== this.data?.tender.name) this.set_tender(value);
				},
			},
			parent: this.$top.find(".fk-tu-tender"),
			render_input: true,
		});
		this.page.set_primary_action(__("Save"), () => this.save(), "save");
		this.page.add_inner_button(__("Open Pre Production Plan"), () => this.data && frappe.set_route("Form", "Pre Production Plan", this.data.tender.name));
		this.page.add_menu_item(__("Reload"), () => this.confirm_discard(() => this.load()));
		this.page.add_inner_button(__("Download"), () => this.download_workbook(), __("Workbook"));
		this.page.add_inner_button(__("Upload"), () => this.upload_workbook(), __("Workbook"));
	}

	// ------------------------------------------------------------ workbook

	download_workbook() {
		if (!this.data) return;
		if (this.dirty) return frappe.msgprint(__("Save first, so the workbook has your latest changes."));
		window.open(`/api/method/${TU_METHOD}.download_unit_workbook?tender=${encodeURIComponent(this.data.tender.name)}`);
	}

	// the file is attached to the tender, then its Units sheet replaces the units here
	upload_workbook() {
		if (!this.data?.tender.can_write) return;
		this.confirm_discard(() => new frappe.ui.FileUploader({
			doctype: "Pre Production Plan",
			docname: this.data.tender.name,
			restrictions: { allowed_file_types: [".xlsx"] },
			on_success: (file) => frappe.call({
				method: `${TU_METHOD}.upload_unit_workbook`,
				args: { tender: this.data.tender.name, file_url: file.file_url },
				freeze: true,
				freeze_message: __("Reading the workbook..."),
				callback: (r) => {
					const res = r.message || {};
					if ((res.errors || []).length) {
						frappe.msgprint({
							title: __("The workbook wasn't loaded"),
							indicator: "red",
							message: `<p>${__("The units are unchanged. Fix these in the workbook and upload it again:")}</p>
								<ul>${res.errors.slice(0, 30).map((e) => `<li>${e}</li>`).join("")}</ul>`,
						});
						return;
					}
					frappe.show_alert({ message: __("Loaded {0} apartments from the workbook.", [res.loaded]), indicator: "green" });
					this.set_dirty(false);
					this.load();
				},
			}),
		}));
	}

	set_tender(name) {
		if (this.data?.tender.name === name) return;
		this.confirm_discard(() => {
			this.tender_field.set_value(name);
			this.load(name);
		}, () => this.tender_field.set_value(this.data?.tender.name || ""));
	}

	confirm_discard(proceed, cancel) {
		if (!this.dirty) return proceed();
		frappe.confirm(__("You have unsaved changes. Discard them?"), proceed, cancel);
	}

	load(name) {
		name = name || this.data?.tender.name;
		if (!name) return;
		frappe.call({
			method: `${TU_METHOD}.get_unit_editor`,
			args: { tender: name },
			freeze: true,
			callback: (r) => this.set_data(r.message),
			error: () => {
				this.data = null;
				this.render();
			},
		});
	}

	set_data(data) {
		// another tender: its own saved sort (a save reloads the same one, which keeps it)
		if (this.data?.tender?.name !== data.tender?.name) {
			this.grid_sort = undefined;
			this.col_filters = {};
		}
		this.data = data;
		this.apts = (data.apartments || []).map((a) => ({ ...a, _id: this.next_id++ }));
		const t = data.tender;
		this.settings = { site_name: t.unit_site_name || "", company: t.company || "", project_template: t.project_template || "" };
		this.selected.clear();
		this.set_dirty(false);
		this.page.set_title(__("Tender Units") + ` · ${frappe.utils.escape_html(data.tender.tender_name || data.tender.name)}`);
		this.update_actions();
		this.render();
	}

	set_dirty(dirty) {
		if (dirty && this.dirty) return;
		this.dirty = dirty;
		if (dirty) this.page.set_indicator(__("Not Saved"), "orange");
		else if (this.data) this.page.set_indicator(...this.status_indicator());
		else this.page.clear_indicator();
		this.update_actions();
	}

	status_indicator() {
		const t = this.data.tender;
		const pending = (this.data.sync?.new || 0) + (this.data.sync?.changed || 0);
		if (t.status === "Creating") return [__("Creating projects…"), "orange"];
		if (t.status === "Failed" && t.project) return [__("Last sync failed"), "red"];
		if (!t.project) return [__("Projects not created yet"), "gray"];
		return pending ? [__("{0} to sync", [pending]), "orange"] : [__("All in sync"), "green"];
	}

	update_actions() {
		const t = this.data?.tender;
		this.page.btn_primary.toggle(!!t?.can_write);
		this.page.remove_inner_button(__("Create Projects"));
		this.page.remove_inner_button(__("Sync Projects"));
		this.page.remove_inner_button(__("View Site Project"));
		if (!t) return;
		const pending = (this.data.sync?.new || 0) + (this.data.sync?.changed || 0);
		if (t.can_create_projects && t.status !== "Creating" && (!t.project || pending || this.dirty)) {
			const label = t.project ? __("Sync Projects") : __("Create Projects");
			this.page.add_inner_button(label, () => this.create_projects(!!t.project));
		}
		if (t.project) this.page.add_inner_button(__("View Site Project"), () => frappe.set_route("Form", "Project", t.project));
	}

	save(after) {
		if (!this.data) return;
		frappe.call({
			method: `${TU_METHOD}.save_unit_editor`,
			args: { tender: this.data.tender.name, apartments: JSON.stringify(this.payload()), settings: JSON.stringify(this.settings) },
			freeze: true,
			freeze_message: __("Saving..."),
			callback: (r) => {
				const res = r.message;
				if (!res.ok) {
					this.save_errors = res.errors;
					this.render_messages();
					frappe.msgprint({
						title: __("Not saved"),
						indicator: "red",
						message: `<ul>${res.errors.slice(0, 20).map((e) => `<li>${e}</li>`).join("")}</ul>` +
							(res.errors.length > 20 ? `<p>${__("…and {0} more.", [res.errors.length - 20])}</p>` : ""),
					});
					return;
				}
				this.save_errors = null;
				this.set_data(res);
				frappe.show_alert({ message: __("Saved"), indicator: "green" });
				after && after();
			},
		});
	}

	payload() {
		return this.sorted(this.apts).map((a) => ({
			number: a.number, type: a.type, block: a.block, core: a.core, floor: a.floor, name: a.name, delivery_date: a.delivery_date,
			manifests: Object.fromEntries(Object.entries(a.manifests || {}).filter(([, m]) => m && m.manifest)),
		}));
	}

	create_projects(syncing) {
		// the page can be saved with no apartments, but there's nothing to create from it
		if (!this.apts.length) return frappe.msgprint(__("Add the apartments first: there are no units to create projects for."));
		const { issues, counts } = this.checks();
		if (issues.length) {
			return frappe.msgprint({ title: __("Fix these first"), indicator: "red", message: `<ul>${issues.map((i) => `<li>${i}</li>`).join("")}</ul>` });
		}
		const off = counts.filter((c) => !c.ok).map((c) => `<li>${c.text}</li>`).join("");
		const go = () => frappe.confirm(
			(off ? `<p><b>${__("These don't match the tender:")}</b></p><ul>${off}</ul><p>${__("Go ahead anyway?")}</p>` : "") +
			(syncing
				? __("Update the projects to match these apartments, and create projects for new ones? Projects for apartments no longer here are kept.")
				: __("Create the site, apartment types and apartment projects from these apartments?")),
			() => frappe.call({
				method: `${TU_METHOD}.create_unit_projects`,
				args: { tender: this.data.tender.name },
				freeze: true,
				freeze_message: __("Starting..."),
				callback: () => {
					frappe.show_alert({ message: __("Working on the unit projects. This page updates when it's done."), indicator: "blue" });
					this.load();
				},
			})
		);
		if (this.dirty) frappe.confirm(__("Save your changes first?"), () => this.save(go));
		else go();
	}

	// ------------------------------------------------------------ model helpers

	touch(apt) {
		apt.sync = "edited";
		apt.changes = [];
		this.set_dirty(true);
	}

	types() {
		return [...new Set(this.apts.map((a) => a.type).filter(Boolean))].sort();
	}

	colour(type) {
		const i = this.types().indexOf(type);
		return i < 0 ? "var(--gray-400)" : TU_COLOURS[i % TU_COLOURS.length];
	}

	// the manifests that can go in a column: its fitted unit's (or, without fitted units, its project type's)
	manifests_for(slot) {
		return (this.data?.manifests || []).filter((m) => (m.slot || m.project_type) === slot);
	}

	slot_is_kitchen(slot) {
		return (this.data?.slot_types?.[slot] || slot) === "Kitchen";
	}

	// an apartment of a type with fitted units gets their manifests, in the columns it has none in
	fill_from_type(apt) {
		const defaults = this.data?.type_defaults?.[(apt.type || "").toUpperCase()];
		if (!defaults) return;
		apt.manifests = apt.manifests || {};
		for (const [slot, m] of Object.entries(defaults)) {
			if (!apt.manifests[slot]?.manifest) apt.manifests[slot] = { manifest: m.manifest, qty: m.qty || 1 };
		}
	}

	// a manifest typed or pasted by name, label or tender manifest name
	find_manifest(project_type, text) {
		text = (text || "").trim().toLowerCase();
		if (!text) return null;
		const list = this.manifests_for(project_type);
		return (list.find((m) => m.name.toLowerCase() === text) ||
			list.find((m) => m.label.toLowerCase() === text) ||
			list.find((m) => m.label.toLowerCase().includes(text)) || {}).name || null;
	}

	sorted(apts) {
		// by block and core, then top level down, then Apt No
		return [...apts].sort((a, b) => natural(a.block, b.block) || natural(a.core, b.core) || compare_floor(b.floor, a.floor) || natural(a.number, b.number));
	}

	// the grid's order: by the sorted column (blanks last, ties in block / level order), else block / level
	ordered(apts, cols) {
		const base = this.sorted(apts);
		const col = this.grid_sort && cols.find((c) => c.key === this.grid_sort.key);
		if (!col) return base;
		const rank = new Map(base.map((a, i) => [a._id, i]));
		const cmp = col.key === "floor" ? compare_floor : natural;
		const dir = this.grid_sort.desc ? -1 : 1;
		return base.sort((a, b) => {
			const x = String(this.cell_value(a, col)), y = String(this.cell_value(b, col));
			if (!x !== !y) return x ? -1 : 1;
			return dir * cmp(x, y) || rank.get(a._id) - rank.get(b._id);
		});
	}

	sort_storage_key() {
		return `fk-tender-units-sort:${this.data?.tender?.name || ""}`;
	}

	// ------------------------------------------------------------ rendering

	render() {
		if (!this.data) {
			this.$top.find(".fk-tu-setup").empty();
			this.$body.html(`<div class="fk-tu-empty">
				<p>${__("Pick a tender above to set up its apartments.")}</p></div>`);
			return;
		}
		const t = this.data.tender;
		this.$body.html(`
			<div class="fk-tu-dashboard"></div>
			<div class="fk-tu-head">
				<div class="fk-tu-facts">
					<span class="text-muted">${frappe.utils.escape_html(t.party || "")}${t.party_type === "Lead" ? ` (${__("Lead")}, ${__("converted to a Customer when the projects are created")})` : ""}</span>
					<span class="fk-tu-counts"></span>
				</div>
			</div>
			<div class="fk-tu-messages"></div>
			<div class="fk-tu-view"></div>`);
		if (!this.data.manifests.length) {
			this.$body.find(".fk-tu-view").html(`<div class="fk-tu-empty">${__("This tender has no manifests yet.")}</div>`);
			return;
		}
		this.render_setup();
		this.render_messages();
		this.render_counts();
		this.render_grid();
	}

	// Site Name, Company and Project Template: what Create Projects builds with, saved with the units
	render_setup() {
		const t = this.data.tender;
		const $setup = this.$top.find(".fk-tu-setup").empty();
		// Site Name and Company come from the tender and are shown, not changed, here
		const fields = [
			{ fieldname: "site_name", fieldtype: "Data", label: __("Site Name"), read_only: 1 },
			{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), read_only: 1 },
			{ fieldname: "project_template", fieldtype: "Link", options: "Project Template", label: __("Project Template"), read_only: t.can_write ? 0 : 1,
			  description: __("For units no Project Template Settings rule matches") },
		];
		if (!this.settings.site_name) this.settings.site_name = t.site_name || "";
		for (const df of fields) {
			const control = frappe.ui.form.make_control({
				df: { ...df, change: () => {
					const value = control.get_value() || "";
					if (value === this.settings[df.fieldname]) return;
					this.settings[df.fieldname] = value;
					this.set_dirty(true);
				} },
				parent: $(`<div class="fk-tu-setting"></div>`).appendTo($setup),
				render_input: true,
			});
			control.set_value(this.settings[df.fieldname]);
		}
	}

	// what's wrong with the apartments as they are on screen (Save would refuse these), and the counts
	// against the tender: apartments vs Number of Units
	checks() {
		const issues = [], seen = {}, esc = frappe.utils.escape_html;
		this.apts.forEach((a, i) => {
			const label = a.number ? __("Apt {0}", [esc(a.number)]) : __("Row {0}", [i + 1]);
			if (!a.number) issues.push(__("{0} has no Apt No.", [label]));
			else if (seen[a.number.toUpperCase()]) issues.push(__("Apt No {0} is used twice.", [esc(a.number)]));
			if (a.number) seen[a.number.toUpperCase()] = true;
			if (!a.type) issues.push(__("{0} has no Apt Type.", [label]));
			if (!Object.entries(a.manifests || {}).some(([slot, m]) => m?.manifest && this.slot_is_kitchen(slot))) {
				issues.push(__("{0} has no Kitchen manifest.", [label]));
			}
		});
		const target = this.data.tender.number_of_units;
		const counts = [];
		if (target) {
			counts.push({ ok: this.apts.length === target, text: __("{0} apartments; the tender has {1} units.", [this.apts.length, target]) });
		}
		return { issues, counts };
	}

	render_dashboard() {
		const { issues } = this.checks();
		this.$body.find(".fk-tu-dashboard").html(issues.length ? `
			<div class="fk-tu-issues">
				<b>${__("To fix")}:</b> ${issues.slice(0, 6).join(" · ")}${issues.length > 6 ? ` · ${__("and {0} more", [issues.length - 6])}` : ""}
			</div>` : "");
	}

	render_counts() {
		this.render_dashboard();
		const n = this.apts.length;
		const target = this.data.tender.number_of_units;
		const mismatch = target && n !== target;
		this.$body.find(".fk-tu-counts").html(
			`<span class="${mismatch ? "text-warning" : ""}">${__("{0} apartments", [n])}${target ? ` / ${target}` : ""}</span>
			${this.types().map((type) => `<span class="fk-tu-type" ${this.is_new_type(type) ? `title="${__("Not one of the plan's Unit Types yet: saving adds it")}"` : ""}><i style="background:${this.colour(type)}"></i>${frappe.utils.escape_html(type)}
				<span class="text-muted">${this.apts.filter((a) => a.type === type).length}</span>${this.is_new_type(type) ? ` <span class="indicator-pill orange" style="font-size: 10px; padding: 0 6px;">${__("new")}</span>` : ""}</span>`).join("")}`
		);
	}

	render_messages() {
		const d = this.data;
		const errors = this.save_errors || (this.dirty ? [] : d.errors || []);
		// the counts against the tender are on the dashboard, live
		const warnings = this.dirty ? [] : (d.warnings || []).filter((w) => !(d.count_warnings || []).includes(w));
		const list = (items, cls) => items.length ? `<div class="alert ${cls}"><ul>${items.slice(0, 10).map((e) => `<li>${e}</li>`).join("")}
			${items.length > 10 ? `<li>${__("…and {0} more.", [items.length - 10])}</li>` : ""}</ul></div>` : "";
		const t = d.tender;
		const last_run = t.summary && !this.dirty
			? `<div class="alert ${t.status === "Failed" ? "alert-danger" : "alert-info"}"><b>${__("Last run")}:</b> ${frappe.utils.escape_html(t.summary)}</div>` : "";
		const gone = !this.dirty && d.not_in_table?.length
			? `<div class="alert alert-warning">${__("These projects no longer have a unit here: {0}. Sync keeps them.", [d.not_in_table.map(frappe.utils.escape_html).join(", ")])}</div>` : "";
		this.$body.find(".fk-tu-messages").html(last_run + list(errors, "alert-danger") + list(warnings, "alert-warning") + gone);
	}

	sync_badge(apt) {
		const s = TU_SYNC[apt.sync];
		if (!s || (!this.data.tender.project && apt.sync !== "edited")) return "";
		const title = (apt.changes || []).join(", ");
		return `<span class="indicator-pill ${s.colour} fk-tu-sync" title="${frappe.utils.escape_html(title)}">${s.label}</span>`;
	}

	// ------------------------------------------------------------ grid view

	grid_columns() {
		const cols = [
			{ key: "type", label: __("Apt Type") },
			{ key: "block", label: __("Block") },
			{ key: "core", label: __("Core") },
			{ key: "floor", label: __("Level") },
			{ key: "number", label: __("Apt No") },
			{ key: "name", label: __("Address") },
			{ key: "delivery_date", label: __("Delivery Date") },
		];
		for (const pt of this.data.project_types) {
			cols.push({ key: `m:${pt}`, label: __("{0} Manifest", [pt]), pt, kind: "manifest" });
			cols.push({ key: `q:${pt}`, label: __("{0} Qty", [pt]), pt, kind: "qty" });
		}
		return cols;
	}

	cell_value(apt, col) {
		if (col.kind === "manifest") return apt.manifests?.[col.pt]?.manifest || "";
		if (col.kind === "qty") return apt.manifests?.[col.pt]?.manifest ? apt.manifests[col.pt].qty || 1 : "";
		return apt[col.key] || "";
	}

	set_cell(apt, col, value) {
		value = (value ?? "").toString().trim();
		const snapshot = () => JSON.stringify([apt.type, apt.block, apt.core, apt.floor, apt.number, apt.name, apt.delivery_date, apt.manifests]);
		const before = snapshot();
		apt.manifests = apt.manifests || {};
		if (col.kind === "manifest") {
			const name = value ? this.find_manifest(col.pt, value) : null;
			if (value && !name) return false;
			if (!name) delete apt.manifests[col.pt];
			else apt.manifests[col.pt] = { manifest: name, qty: apt.manifests[col.pt]?.qty || 1 };
		} else if (col.kind === "qty") {
			const qty = parseInt(value, 10);
			if (apt.manifests[col.pt] && qty > 0) apt.manifests[col.pt].qty = qty;
		} else {
			apt[col.key] = value;
			if (col.key === "type") this.fill_from_type(apt);
		}
		// moving through a cell with Enter fires change too; only a real change marks the apartment edited
		if (snapshot() !== before) this.touch(apt);
		return true;
	}

	render_grid() {
		const cols = this.grid_columns();
		// the column sorted by, kept per tender in this browser
		if (this.grid_sort === undefined) {
			try {
				this.grid_sort = JSON.parse(localStorage.getItem(this.sort_storage_key()) || "null");
			} catch (e) {
				this.grid_sort = null;
			}
		}
		const keep = this.grid_order?.length === this.apts.length && this.grid_order.every((id) => this.apts.some((a) => a._id === id));
		// apartments came or went: the order again, by the sorted column (or block / level)
		if (!keep) this.grid_order = this.ordered(this.apts, cols).map((a) => a._id);
		const rows = this.grid_order.map((id) => this.apts.find((a) => a._id === id));
		const can_write = this.data.tender.can_write;
		const dis = can_write ? "" : "disabled";
		const cell = (apt, col, r, c) => {
			const value = apt ? this.cell_value(apt, col) : "";
			if (col.kind === "manifest") {
				return `<select class="fk-tu-cell" data-r="${r}" data-c="${c}" ${dis}>
					<option value=""></option>
					${this.manifests_for(col.pt).map((m) => `<option value="${frappe.utils.escape_html(m.name)}" ${m.name === value ? "selected" : ""}>${frappe.utils.escape_html(m.label)}</option>`).join("")}
				</select>`;
			}
			return `<input class="fk-tu-cell ${col.kind === "qty" ? "fk-tu-qty" : ""} ${col.key === "delivery_date" ? "fk-tu-date" : ""}" data-r="${r}" data-c="${c}" value="${frappe.utils.escape_html(value)}" ${col.key === "type" ? `list="fk-tu-types" autocomplete="off"` : ""} ${dis}>`;
		};
		// the Apt Type cells suggest the plan's unit types
		const type_list = `<datalist id="fk-tu-types">${this.type_options().map((t) => `<option value="${frappe.utils.escape_html(t)}">`).join("")}</datalist>`;
		const sort = this.grid_sort || {};
		const arrow = (c) => (sort.key === cols[c].key ? `<span class="fk-tu-arrow on">${sort.desc ? "↓" : "↑"}</span>` : "");
		// the view element is reused, so drop the last render's delegated handlers
		const $view = this.$body.find(".fk-tu-view").off().html(`
			<div class="fk-tu-gridbar">
				<input class="form-control input-sm fk-tu-search" type="search" placeholder="${__("Search Apt No, type, block, level, address...")}" value="${frappe.utils.escape_html(this.search || "")}">
				<span class="fk-tu-filtered text-muted small"></span>
				${can_write ? `<button class="btn btn-xs btn-primary fk-tu-add-units" data-act="add-units">${__("+ Add Units...")}</button>` : ""}
			</div>
			<div class="fk-tu-grid-wrap">
				${type_list}
				<table class="fk-tu-grid">
					<thead><tr>
						<th class="fk-tu-check"><input type="checkbox" data-act="check-all"></th>
						<th class="fk-tu-idx">#</th>
						${cols.map((col, c) => `<th class="fk-tu-sort ${col.kind === "qty" ? "fk-tu-qtycol" : ""}" data-sort="${c}" title="${__("Sort by {0}; click again to reverse, a third time to clear", [frappe.utils.escape_html(col.label)])}"><span class="fk-tu-th">${frappe.utils.escape_html(col.label)} ${arrow(c)}<button class="fk-tu-colmenu" data-key="${frappe.utils.escape_html(col.key)}" tabindex="-1">▾</button></span><span class="fk-tu-resize" data-key="${frappe.utils.escape_html(col.key)}" title="${__("Drag to resize; double-click to reset")}"></span></th>`).join("")}
						<th>${__("Status")}<span class="fk-tu-resize" data-key="${STATUS_COL.key}" title="${__("Drag to resize; double-click to reset")}"></span></th>
					</tr>
					<tr class="fk-tu-filter-row">
						<th class="fk-tu-check"></th>
						<th class="fk-tu-idx"></th>
						${[...cols, STATUS_COL].map((col) => `<th><input class="fk-tu-filter ${this.col_filters?.[col.key] ? "on" : ""}" data-key="${frappe.utils.escape_html(col.key)}" placeholder="${__("Filter")}" title="${__("Contains; or =exact, !not, >5, <=3")}" value="${frappe.utils.escape_html(this.col_filters?.[col.key] || "")}"></th>`).join("")}
					</tr></thead>
					<tbody>${rows.map((apt, r) => `
						<tr data-id="${apt._id}" class="${this.selected.has(apt._id) ? "selected" : ""}">
							<td class="fk-tu-check"><input type="checkbox" data-row-check="${apt._id}" ${this.selected.has(apt._id) ? "checked" : ""}></td>
							<td class="fk-tu-idx"><i style="background:${this.colour(apt.type)}"></i>${apt.unit
								? `<a class="fk-tu-open" href="/app/unit/${encodeURIComponent(apt.unit)}" target="_blank" title="${__("Open Unit {0} (new tab)", [frappe.utils.escape_html(apt.number || "")])}">${r + 1}</a>`
								: r + 1}</td>
							${cols.map((col, c) => `<td>${cell(apt, col, r, c)}</td>`).join("")}
							<td class="fk-tu-status">${this.sync_badge(apt)}</td>
						</tr>`).join("")}
					</tbody>
				</table>
				${rows.length ? "" : `<div class="fk-tu-empty">${__("No apartments yet. Add a row, or paste them from Excel.")}</div>`}
			</div>
			${can_write ? `<div class="fk-tu-footer">
				<button class="btn btn-xs btn-secondary" data-act="add-row">${__("Add Row")}</button>
				<div class="fk-tu-selbar hidden">
					<span class="fk-tu-selcount"></span>
					<button class="btn btn-xs btn-default" data-act="bulk-edit">${__("Bulk Edit")}</button>
					<button class="btn btn-xs btn-default" data-act="duplicate">${__("Duplicate")}</button>
					<button class="btn btn-xs btn-default" data-act="type-manifests" title="${__("Replace their manifests with their Apt Type's fitted units' manifests")}">${__("Use Type's Manifests")}</button>
					<button class="btn btn-xs btn-danger" data-act="delete-rows">${__("Delete")}</button>
					<button class="btn btn-xs btn-link" data-act="clear-selection">${__("Clear")}</button>
				</div>
				<span class="text-muted small fk-tu-tip">${__("Tip: paste rows from Excel; in a cell, Ctrl+↓ copies it down (to the ticked rows below, or the next row); Shift-click ticks a range.")}</span>
			</div>` : ""}`);
		this.bind_grid($view, rows, cols);
		this.bind_grid_tools($view, rows);
		this.bind_datepickers($view);
		this.apply_search($view, rows);
		this.apply_widths($view, cols);
		this.bind_resize($view, cols);
		// the filter row sticks under the headings
		$view.find(".fk-tu-filter-row th").css("top", $view.find("thead tr:first-child th").first().outerHeight() || 30);
	}

	// a real Frappe-style calendar on each Delivery Date cell, instead of a plain text box
	bind_datepickers($view) {
		$view.find(".fk-tu-date").each((i, el) => {
			const $el = $(el);
			$el.datepicker({
				language: "en",
				autoClose: true,
				todayButton: true,
				dateFormat: "yyyy-mm-dd",
				firstDay: frappe.datetime.get_first_day_of_the_week_index(),
				// picking a date writes it into the input and fires change, same as typing it; the
				// grid's existing change handler (bind_grid) takes it from there
				onSelect: () => $el.trigger("change"),
			});
		});
	}

	// focus a grid cell after a re-render
	focus_cell(r, c) {
		this.$body.find(`.fk-tu-cell[data-r=${r}][data-c=${c}]`).trigger("focus").trigger("select");
	}

	bind_grid($view, rows, cols) {
		const status = (apt) => $view.find(`tr[data-id=${apt._id}] .fk-tu-status`).html(this.sync_badge(apt));
		$view.on("change", ".fk-tu-cell", (e) => {
			const el = e.currentTarget;
			const r = Number(el.dataset.r), col = cols[el.dataset.c];
			const apt = rows[r];
			if (!this.set_cell(apt, col, el.value)) {
				frappe.show_alert({ message: __("{0} isn't a {1} manifest on this tender.", [el.value, col.pt]), indicator: "red" });
			}
			// keep the row's dependent cells (qty, colour, counts) in step
			$view.find(`.fk-tu-cell[data-r=${r}]`).each((i, x) => $(x).val(this.cell_value(apt, cols[x.dataset.c])));
			$view.find(`tr[data-id=${apt._id}] .fk-tu-idx i`).css("background", this.colour(apt.type));
			status(apt);
			this.render_counts();
		});
		$view.on("keydown", ".fk-tu-cell", (e) => {
			const r = Number(e.currentTarget.dataset.r), c = Number(e.currentTarget.dataset.c);
			// copy the cell down: Ctrl+Down (Ctrl+D too, as in Excel, though outside a cell Chrome bookmarks the page)
			if ((e.ctrlKey || e.metaKey) && (e.key === "ArrowDown" || e.key.toLowerCase() === "d")) {
				e.preventDefault();
				e.stopPropagation();
				$(e.currentTarget).trigger("change");
				return this.fill_down(rows, cols, r, c);
			}
			const move = { Enter: 1, ArrowDown: 1, ArrowUp: -1 }[e.key];
			if (!move || (e.currentTarget.tagName === "SELECT" && e.key !== "Enter")) return;
			e.preventDefault();
			$(e.currentTarget).trigger("change");
			$view.find(`.fk-tu-cell[data-r=${r + (e.shiftKey && e.key === "Enter" ? -1 : move)}][data-c=${c}]`).trigger("focus").trigger("select");
		});
		// the ticked rows go with the footer's Delete (shown once rows are ticked, like a child table),
		// or the Delete key on a tick box / Ctrl+Delete anywhere in the grid
		const delete_ticked = () => {
			const ids = rows.filter((a) => this.selected.has(a._id)).map((a) => a._id);
			if (!ids.length) return;
			frappe.confirm(__("Delete {0} apartment(s)?", [ids.length]), () => {
				this.apts = this.apts.filter((a) => !ids.includes(a._id));
				ids.forEach((id) => this.selected.delete(id));
				this.set_dirty(true);
				this.render();
			});
		};
		const show_delete = () => {
			const n = rows.filter((a) => this.selected.has(a._id)).length;
			$view.find(".fk-tu-selbar").toggleClass("hidden", !n);
			$view.find(".fk-tu-tip").toggleClass("hidden", !!n);
			$view.find(".fk-tu-selcount").text(__("{0} selected", [n]));
			$view.find("[data-act=delete-rows]").text(n > 1 ? __("Delete {0}", [n]) : __("Delete"));
			const shown = rows.filter((a) => !this.hidden_ids?.has(a._id));
			$view.find("[data-act=check-all]").prop("checked", shown.length > 0 && shown.every((a) => this.selected.has(a._id)));
		};
		show_delete();
		$view.find("[data-act=delete-rows]").on("click", delete_ticked);
		$view.on("keydown", (e) => {
			if (e.key !== "Delete" || !(e.target.type === "checkbox" || e.ctrlKey || e.metaKey)) return;
			e.preventDefault();
			delete_ticked();
		});
		$view.on("paste", ".fk-tu-cell", (e) => {
			const text = (e.originalEvent.clipboardData || window.clipboardData).getData("text");
			if (!/[\t\n]/.test(text.trim())) return;
			e.preventDefault();
			this.paste(text, Number(e.currentTarget.dataset.r), Number(e.currentTarget.dataset.c), rows, cols);
		});
		// a new, empty row at the bottom, like a child table's Add Row
		$view.find("[data-act=add-row]").on("click", () => {
			const apt = { _id: this.next_id++, type: "", block: "", core: "", floor: "", number: "", name: "", delivery_date: "", manifests: {} };
			this.touch(apt);
			this.apts.push(apt);
			this.grid_order.push(apt._id);
			this.render_grid();
			this.render_counts();
			// straight into its first cell
			this.focus_cell(rows.length, 0);
			this.$body.find(".fk-tu-grid-wrap").scrollTop(1e6);
		});
		$view.find("[data-act=check-all]").on("change", (e) => {
			// the rows shown (a search or filter hides the others)
			rows.filter((a) => !this.hidden_ids?.has(a._id)).forEach((a) => (e.currentTarget.checked ? this.selected.add(a._id) : this.selected.delete(a._id)));
			this.render_grid();
		});
		$view.on("click", "[data-row-check]", (e) => {
			const id = Number(e.currentTarget.dataset.rowCheck);
			const on = e.currentTarget.checked;
			let ids = [id];
			// Shift-click: everything between the last tick and this one, too
			if (e.shiftKey && this.last_checked != null) {
				const order = rows.map((a) => a._id);
				const [from, to] = [order.indexOf(this.last_checked), order.indexOf(id)].sort((a, b) => a - b);
				if (from >= 0 && to >= 0) ids = order.slice(from, to + 1);
			}
			this.last_checked = id;
			ids.forEach((x) => {
				on ? this.selected.add(x) : this.selected.delete(x);
				$view.find(`tr[data-id=${x}]`).toggleClass("selected", on).find("[data-row-check]").prop("checked", on);
			});
			show_delete();
		});
		// a heading sorts by its column: ascending, then descending, then back to block / level order
		$view.find("[data-sort]").on("click", (e) => {
			const key = cols[Number(e.currentTarget.dataset.sort)].key;
			const now = this.grid_sort?.key === key ? this.grid_sort : null;
			this.set_sort(!now ? { key, desc: false } : !now.desc ? { key, desc: true } : null);
		});
		// each heading's menu, as in a report: sort either way, remove the sort, clear the filter
		$view.find(".fk-tu-colmenu").on("click", (e) => {
			e.preventDefault();
			e.stopPropagation();
			this.open_col_menu(e.currentTarget, e.currentTarget.dataset.key);
		});
		$view.find(".fk-tu-filter").on("input", (e) => {
			const key = e.currentTarget.dataset.key, value = e.currentTarget.value;
			this.col_filters = { ...(this.col_filters || {}) };
			if (value.trim()) this.col_filters[key] = value;
			else delete this.col_filters[key];
			$(e.currentTarget).toggleClass("on", !!value.trim());
			this.apply_search($view, rows);
			show_delete();
		});
	}

	// ------------------------------------------------------------ grid tools: search, add units, bulk edit, duplicate

	bind_grid_tools($view, rows) {
		const ticked = () => rows.filter((a) => this.selected.has(a._id));
		$view.find(".fk-tu-search").on("input", (e) => {
			this.search = e.currentTarget.value;
			this.apply_search($view, rows);
		});
		$view.find("[data-act=add-units]").on("click", () => this.add_units_dialog());
		$view.find("[data-act=clear-selection]").on("click", () => {
			this.selected.clear();
			this.render_grid();
		});
		$view.find("[data-act=bulk-edit]").on("click", () => this.bulk_edit_dialog(ticked()));
		$view.find("[data-act=duplicate]").on("click", () => {
			const copies = ticked().map((a) => this.duplicate(a));
			this.selected = new Set(copies.map((a) => a._id));
			this.after_rows_changed();
			frappe.show_alert({ message: __("Duplicated {0} apartment(s); the copies are ticked.", [copies.length]), indicator: "green" });
		});
		$view.find("[data-act=type-manifests]").on("click", () => {
			const list = ticked();
			const missing = list.filter((a) => !this.data.type_defaults?.[(a.type || "").toUpperCase()]);
			list.forEach((a) => {
				if (missing.includes(a)) return;
				a.manifests = {};
				this.fill_from_type(a);
				this.touch(a);
			});
			this.after_rows_changed();
			if (missing.length) {
				frappe.msgprint(__("These have no Apt Type with fitted units and were left as they were: {0}", [missing.map((a) => frappe.utils.escape_html(a.number || "-")).join(", ")]));
			}
		});
	}

	// hide the rows the search doesn't match (they stay in the table and are saved)
	apply_search($view, rows) {
		const text = (this.search || "").trim().toLowerCase();
		const cols = [...this.grid_columns(), STATUS_COL];
		const filters = Object.entries(this.col_filters || {}).map(([key, rule]) => [cols.find((c) => c.key === key), rule]).filter(([col]) => col);
		this.hidden_ids = new Set();
		rows.forEach((a) => {
			const hit = (!text || [a.number, a.type, a.block, a.core, a.floor, a.name].some((v) => (v || "").toLowerCase().includes(text)))
				&& filters.every(([col, rule]) => filter_match(this.filter_text(a, col), rule));
			$view.find(`tr[data-id=${a._id}]`).toggleClass("hidden", !hit);
			if (!hit) this.hidden_ids.add(a._id);
		});
		const shown = rows.length - this.hidden_ids.size;
		const filtering = text || filters.length;
		$view.find(".fk-tu-search").attr("title", filtering ? __("{0} of {1} shown", [shown, rows.length]) : "");
		$view.find(".fk-tu-filtered").html(filtering
			? `${__("{0} of {1} shown", [shown, rows.length])}${filters.length ? ` · <a data-act="clear-filters">${__("Clear filters")}</a>` : ""}` : "");
		$view.find("[data-act=clear-filters]").off("click").on("click", () => {
			this.col_filters = {};
			this.render_grid();
		});
	}

	// what a column's filter matches against: the manifest's label, the status's words, else the cell
	filter_text(apt, col) {
		if (col.key === STATUS_COL.key) return $(`<div>${this.sync_badge(apt)}</div>`).text().trim();
		const value = this.cell_value(apt, col);
		if (col.kind === "manifest") return this.data.manifests.find((m) => m.name === value)?.label || String(value);
		return String(value);
	}

	// ------------------------------------------------------------ column widths (dragged on the headings, kept in this browser)

	widths() {
		if (!this.col_widths) {
			try {
				this.col_widths = JSON.parse(localStorage.getItem("fk-tender-units-widths") || "{}") || {};
			} catch (e) {
				this.col_widths = {};
			}
		}
		return this.col_widths;
	}

	apply_widths($view, cols) {
		const widths = this.widths();
		// a column is its heading's place in the row: after the tick box and the #
		const rules = [...cols, STATUS_COL].map((col, c) => {
			const w = widths[col.key];
			if (!w) return "";
			const at = `.fk-tu-grid tr > :nth-child(${c + 3})`;
			return `${at} { width: ${w}px; min-width: ${w}px; max-width: ${w}px; }
				${at} .fk-tu-cell, ${at} .fk-tu-filter { min-width: 0 !important; }
				${at} .fk-tu-th { max-width: 100%; overflow: hidden; }`;
		}).join("\n");
		let $style = $view.find("style.fk-tu-widths");
		if (!$style.length) $style = $(`<style class="fk-tu-widths"></style>`).prependTo($view);
		$style.text(rules);
	}

	bind_resize($view, cols) {
		$view.find(".fk-tu-resize")
			.on("click", (e) => e.stopPropagation())
			.on("dblclick", (e) => {
				e.stopPropagation();
				delete this.widths()[e.currentTarget.dataset.key];
				localStorage.setItem("fk-tender-units-widths", JSON.stringify(this.widths()));
				this.apply_widths($view, cols);
			})
			.on("mousedown", (e) => {
				e.preventDefault();
				e.stopPropagation();
				const key = e.currentTarget.dataset.key;
				const start_x = e.pageX, start_w = $(e.currentTarget).closest("th").outerWidth();
				$("body").addClass("fk-tu-resizing");
				$(document).on("mousemove.fkturesize", (m) => {
					this.widths()[key] = Math.max(40, Math.round(start_w + m.pageX - start_x));
					this.apply_widths($view, cols);
				}).on("mouseup.fkturesize", () => {
					$(document).off(".fkturesize");
					$("body").removeClass("fk-tu-resizing");
					localStorage.setItem("fk-tender-units-widths", JSON.stringify(this.widths()));
				});
			});
	}

	set_sort(sort) {
		this.grid_sort = sort;
		localStorage.setItem(this.sort_storage_key(), JSON.stringify(sort));
		this.grid_order = this.ordered(this.apts, this.grid_columns()).map((a) => a._id);
		this.render_grid();
	}

	open_col_menu(button, key) {
		$(".fk-tu-colmenu-pop").remove();
		const sorted = this.grid_sort?.key === key ? this.grid_sort : null;
		const items = [
			["asc", __("Sort Ascending"), sorted && !sorted.desc],
			["desc", __("Sort Descending"), sorted?.desc],
			sorted && ["reset", __("Remove Sort")],
			this.col_filters?.[key] && ["clear", __("Clear Filter")],
		].filter(Boolean);
		const $menu = $(`<div class="dropdown-menu show fk-tu-colmenu-pop">${items
			.map(([act, label, on]) => `<a class="dropdown-item" data-do="${act}">${on ? "✓ " : ""}${label}</a>`).join("")}</div>`).appendTo(document.body);
		const r = button.getBoundingClientRect();
		$menu.css({ position: "fixed", top: r.bottom + 4, left: Math.max(8, Math.min(r.right - 180, window.innerWidth - 200)), zIndex: 1060, minWidth: 170 });
		$menu.on("click", "[data-do]", (e) => {
			const act = e.currentTarget.dataset.do;
			$menu.remove();
			if (act === "asc" || act === "desc") this.set_sort({ key, desc: act === "desc" });
			else if (act === "reset") this.set_sort(null);
			else if (act === "clear") {
				this.col_filters = { ...this.col_filters };
				delete this.col_filters[key];
				this.render_grid();
			}
		});
		setTimeout(() => $(document).one("click", () => $menu.remove()), 0);
	}

	insert_after(src, apt) {
		this.touch(apt);
		this.apts.splice(this.apts.indexOf(src) + 1, 0, apt);
		const at = this.grid_order.indexOf(src._id);
		this.grid_order.splice(at < 0 ? this.grid_order.length : at + 1, 0, apt._id);
	}

	// a copy below the apartment, with the next free Apt No (101 -> 102, A-09 -> A-10)
	duplicate(src) {
		const { _id, sync, changes, unit, ...fields } = src; // a copy is a new Unit
		const apt = { ...JSON.parse(JSON.stringify(fields)), _id: this.next_id++ };
		apt.number = this.next_number(src.number);
		this.insert_after(src, apt);
		return apt;
	}

	next_number(number) {
		const taken = new Set(this.apts.map((a) => (a.number || "").toUpperCase()));
		const m = /^(.*?)(\d+)(\D*)$/.exec(number || "");
		let candidate = number || "1", n = 0;
		do {
			n += 1;
			candidate = m ? `${m[1]}${String(Number(m[2]) + n).padStart(m[2].length, "0")}${m[3]}` : `${number || ""}-${n + 1}`;
		} while (taken.has(candidate.toUpperCase()) && n < 10000);
		return candidate;
	}

	after_rows_changed() {
		this.set_dirty(true);
		this.render_grid();
		this.render_counts();
	}

	flash(apt) {
		const $tr = this.$body.find(`tr[data-id=${apt._id}]`).addClass("fk-tu-flash");
		setTimeout(() => $tr.removeClass("fk-tu-flash"), 1200);
	}

	// options for an Apt Type field: the plan's unit types, and any typed here that are new
	type_options() {
		const plan = this.data.unit_types || [];
		const upper = new Set(plan.map((t) => t.toUpperCase()));
		return [...plan, ...this.types().filter((t) => !upper.has(t.toUpperCase()))].sort();
	}

	// a type typed here that the plan hasn't got (saving adds it to the plan's Unit Types)
	is_new_type(type) {
		return !!type && !(this.data.unit_types || []).some((t) => t.toUpperCase() === type.toUpperCase());
	}

	// many apartments at once: N of a type, numbered from a first Apt No
	add_units_dialog() {
		const dialog = new frappe.ui.Dialog({
			title: __("Add Units"),
			fields: [
				{ fieldname: "count", fieldtype: "Int", label: __("How many"), reqd: 1, default: 1 },
				{ fieldname: "type", fieldtype: "Autocomplete", label: __("Apt Type"), reqd: 1, options: this.type_options(),
					description: __("A type with fitted units gets their manifests") },
				{ fieldname: "first", fieldtype: "Data", label: __("First Apt No"), reqd: 1, description: __("e.g. 101 or B20-01; the rest count up from it") },
				{ fieldname: "step", fieldtype: "Int", label: __("Count up by"), default: 1 },
				{ fieldtype: "Column Break" },
				{ fieldname: "block", fieldtype: "Data", label: __("Block") },
				{ fieldname: "core", fieldtype: "Data", label: __("Core") },
				{ fieldname: "floor", fieldtype: "Data", label: __("Level") },
				{ fieldname: "delivery_date", fieldtype: "Date", label: __("Delivery Date") },
				{ fieldname: "name", fieldtype: "Data", label: __("Address"), description: __("{n} is replaced by the Apt No, e.g. Apt {n}, Grange Oaks") },
			],
			primary_action_label: __("Add"),
			primary_action: (v) => {
				const count = Math.max(1, Math.min(500, cint(v.count))), step = Math.max(1, cint(v.step) || 1);
				const taken = new Set(this.apts.map((a) => (a.number || "").toUpperCase()));
				const m = /^(.*?)(\d+)(\D*)$/.exec((v.first || "").trim());
				if (!m && count > 1) return frappe.msgprint(__("The first Apt No needs a number in it to count up from."));
				const added = [], clashes = [];
				for (let i = 0; i < count; i++) {
					const number = m ? `${m[1]}${String(Number(m[2]) + i * step).padStart(m[2].length, "0")}${m[3]}` : v.first.trim();
					if (taken.has(number.toUpperCase())) {
						clashes.push(number);
						continue;
					}
					taken.add(number.toUpperCase());
					const apt = { _id: this.next_id++, type: (v.type || "").trim(), block: v.block || "", core: v.core || "", floor: v.floor || "", number,
						name: (v.name || "").replaceAll("{n}", number), delivery_date: v.delivery_date || "", manifests: {} };
					this.fill_from_type(apt);
					this.touch(apt);
					this.apts.push(apt);
					added.push(apt);
				}
				dialog.hide();
				this.selected = new Set(added.map((a) => a._id));
				this.grid_order = null;
				this.after_rows_changed();
				const no_manifests = added.filter((a) => !Object.keys(a.manifests).length).length;
				frappe.show_alert({ message: __("Added {0} apartment(s); they're ticked.", [added.length]), indicator: "green" }, 6);
				if (clashes.length || no_manifests) {
					frappe.msgprint([
						clashes.length ? __("Already used, so skipped: {0}", [clashes.map(frappe.utils.escape_html).join(", ")]) : "",
						no_manifests ? __("{0} have no manifests yet: their Apt Type has no fitted units. Pick them in the grid, or with Bulk Edit.", [no_manifests]) : "",
					].filter(Boolean).join("<br>"));
				}
			},
		});
		dialog.show();
	}

	// set fields (and manifests) on all the ticked apartments; blank fields are left as they are
	bulk_edit_dialog(list) {
		if (!list.length) return;
		const slots = this.data.project_types || [];
		const fields = [
			{ fieldtype: "HTML", options: `<p class="text-muted">${__("Only the fields you fill in are changed, on all {0} ticked apartments.", [list.length])}</p>` },
			{ fieldname: "type", fieldtype: "Autocomplete", label: __("Apt Type"), options: this.type_options() },
			{ fieldname: "type_manifests", fieldtype: "Check", label: __("Also use the Apt Type's manifests"), default: 1, depends_on: "type" },
			{ fieldname: "block", fieldtype: "Data", label: __("Block") },
			{ fieldname: "core", fieldtype: "Data", label: __("Core") },
			{ fieldtype: "Column Break" },
			{ fieldname: "floor", fieldtype: "Data", label: __("Level") },
			{ fieldname: "delivery_date", fieldtype: "Date", label: __("Delivery Date") },
			{ fieldname: "name", fieldtype: "Data", label: __("Address"), description: __("{n} is replaced by each Apt No") },
			{ fieldtype: "Section Break", label: __("Manifests"), collapsible: 1 },
			...slots.flatMap((slot, i) => [
				...(i % 2 === 1 ? [{ fieldtype: "Column Break" }] : i ? [{ fieldtype: "Section Break" }] : []),
				{ fieldname: `m_${i}`, fieldtype: "Select", label: __("{0} Manifest", [slot]),
					options: [{ value: "", label: "" }, ...this.manifests_for(slot).map((m) => ({ value: m.name, label: m.label })), { value: "__clear", label: __("(remove)") }] },
			]),
		];
		const dialog = new frappe.ui.Dialog({
			title: __("Bulk Edit {0} Apartments", [list.length]),
			size: "large",
			fields,
			primary_action_label: __("Apply"),
			primary_action: (v) => {
				for (const apt of list) {
					for (const key of ["block", "core", "floor", "delivery_date"]) if (v[key]) apt[key] = v[key];
					if (v.name) apt.name = v.name.replaceAll("{n}", apt.number || "");
					if (v.type) {
						apt.type = v.type.trim();
						if (v.type_manifests) {
							apt.manifests = {};
							this.fill_from_type(apt);
						}
					}
					slots.forEach((slot, i) => {
						const value = v[`m_${i}`];
						if (!value) return;
						apt.manifests = apt.manifests || {};
						if (value === "__clear") delete apt.manifests[slot];
						else apt.manifests[slot] = { manifest: value, qty: apt.manifests[slot]?.qty || 1 };
					});
					this.touch(apt);
				}
				dialog.hide();
				this.after_rows_changed();
				frappe.show_alert({ message: __("Updated {0} apartment(s).", [list.length]), indicator: "green" });
			},
		});
		dialog.show();
	}

	// Ctrl+Down (or Ctrl+D): copy the cell down to the ticked rows below it, or to the next row (and move there)
	fill_down(rows, cols, r, c) {
		const col = cols[c];
		if (!rows[r]) return;
		if (col.key === "number") return frappe.show_alert({ message: __("Apt No can't be copied down; each apartment needs its own."), indicator: "orange" });
		const value = this.cell_value(rows[r], col);
		const below = rows.slice(r + 1).filter((a) => !this.hidden_ids?.has(a._id));
		const ticked = below.filter((a) => this.selected.has(a._id));
		const targets = ticked.length ? ticked : below.slice(0, 1);
		if (!targets.length) return;
		targets.forEach((a) => this.set_cell(a, col, value));
		this.render_grid();
		this.render_counts();
		this.focus_cell(ticked.length ? r : rows.indexOf(targets[0]), c);
	}

	paste(text, r0, c0, rows, cols) {
		const lines = text.replace(/\r/g, "").replace(/\n$/, "").split("\n").map((l) => l.split("\t"));
		const bad = [];
		lines.forEach((cells, i) => {
			let apt = rows[r0 + i];
			if (!apt) {
				apt = { _id: this.next_id++, number: "", type: "", block: "", core: "", floor: "", name: "", delivery_date: "", manifests: {} };
				this.apts.push(apt);
				this.grid_order.push(apt._id);
				rows.push(apt);
			}
			cells.forEach((value, j) => {
				const col = cols[c0 + j];
				if (col && !this.set_cell(apt, col, value)) bad.push(value);
			});
		});
		this.render_grid();
		this.render_counts();
		if (bad.length) frappe.msgprint(__("These manifests weren't recognised and were left empty: {0}", [[...new Set(bad)].map(frappe.utils.escape_html).join(", ")]));
	}

	add_styles() {
		if (document.getElementById("fk-tu-styles")) return;
		$(`<style id="fk-tu-styles">
			.fk-tu { padding: var(--padding-md) 0; }
			.fk-tu-empty { padding: 40px; text-align: center; color: var(--text-muted); }
			.fk-tu-top { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; padding-top: var(--padding-md); }
			.fk-tu-setup { display: contents; }
			.fk-tu-top .control-value { color: var(--text-color); }
			.fk-tu-setting { width: 280px; }
			.fk-tu-setting .form-group { margin-bottom: 8px; }
			.fk-tu-dashboard { margin-bottom: 12px; }
			.fk-tu-issues { background: var(--red-50); color: var(--red-700); border-radius: var(--border-radius-md); padding: 6px 12px; margin-bottom: 8px; font-size: var(--text-sm); }
			.fk-tu-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
			.fk-tu-facts { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
			.fk-tu-counts { display: inline-flex; gap: 12px; flex-wrap: wrap; }
			.fk-tu-type i, .fk-tu-idx i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: middle; }
			.fk-tu-messages .alert { padding: 8px 12px; margin-bottom: 8px; }
			.fk-tu-messages ul { margin: 0; padding-left: 18px; }
			.fk-tu-grid th.fk-tu-sort { cursor: pointer; user-select: none; }
			.fk-tu-grid th.fk-tu-sort:hover { color: var(--text-color); background: var(--fg-hover-color); }
			.fk-tu-arrow { opacity: 0; font-size: 11px; color: var(--text-muted); }
			.fk-tu-th { display: inline-flex; align-items: center; gap: 2px; }
			.fk-tu-resize { position: absolute; top: 0; right: 0; width: 6px; height: 100%; cursor: col-resize; z-index: 2; }
			.fk-tu-resize:hover, .fk-tu-resizing .fk-tu-resize:hover { background: var(--primary); opacity: 0.4; }
			.fk-tu-resizing, .fk-tu-resizing * { cursor: col-resize !important; user-select: none !important; }
			.fk-tu-colmenu { border: none; background: transparent; color: var(--text-muted); padding: 0 4px; margin-left: 2px; border-radius: 4px; opacity: 0; font-size: 11px; line-height: 18px; }
			.fk-tu-grid th:hover .fk-tu-colmenu { opacity: 1; }
			.fk-tu-colmenu:hover { background: var(--gray-300); color: var(--text-color); }
			.fk-tu-grid .fk-tu-filter-row th { padding: 3px 4px; background: var(--card-bg); border-bottom: 1px solid var(--border-color); }
			.fk-tu-filter { width: 100%; min-width: 50px; height: 24px; border: 1px solid var(--border-color); border-radius: 4px; padding: 0 6px; font-size: 11px; font-weight: 400; background: var(--control-bg); color: var(--text-color); }
			.fk-tu-filter:focus { outline: none; border-color: var(--primary); background: var(--card-bg); }
			.fk-tu-filter.on { border-color: var(--primary); background: var(--blue-50, #eff6ff); }
			.fk-tu-filtered { margin-left: 8px; white-space: nowrap; }
			.fk-tu-filtered a { cursor: pointer; }
			.fk-tu-colmenu-pop .dropdown-item { cursor: pointer; font-size: var(--text-sm); }
			.fk-tu-arrow.on { opacity: 1 !important; color: var(--primary); font-weight: 700; }
			.fk-tu-footer { margin-top: 8px; display: flex; gap: 10px; align-items: center; }
			.fk-tu-gridbar { display: flex; gap: 10px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
			.fk-tu-search { max-width: 320px; }
			.fk-tu-selbar { display: flex; gap: 6px; align-items: center; padding: 3px 8px; border-radius: var(--border-radius-md); background: var(--subtle-accent); }
			.fk-tu-selcount { font-size: var(--text-sm); font-weight: var(--weight-medium); margin-right: 4px; }
			.fk-tu-add-units { margin-left: auto; }
			.fk-tu-grid tr.fk-tu-flash td { background: var(--green-50, #ecfdf5); transition: background 1s; }
			.fk-tu-grid-wrap { overflow: auto; max-height: calc(100vh - 260px); border: 1px solid var(--border-color); border-radius: var(--border-radius-md); }
			.fk-tu-grid { border-collapse: collapse; width: 100%; font-size: var(--text-sm); }
			.fk-tu-grid th { position: sticky; top: 0; z-index: 1; background: var(--subtle-fg); padding: 6px 8px; text-align: left; white-space: nowrap;
				border-bottom: 1px solid var(--border-color); font-weight: 600; }
			.fk-tu-grid td { border-bottom: 1px solid var(--border-color); border-right: 1px solid var(--border-color); padding: 0; }
			.fk-tu-grid tr.selected td { background: var(--subtle-accent); }
			.fk-tu-grid .fk-tu-check, .fk-tu-grid .fk-tu-idx { padding: 0 6px; width: 1%; white-space: nowrap; color: var(--text-muted); }
			.fk-tu-open { color: var(--text-muted); text-decoration: underline dotted; text-underline-offset: 3px; }
			.fk-tu-open:hover { color: var(--primary); text-decoration: underline; }
			.fk-tu-cell { display: block; width: 100%; height: 32px; box-sizing: border-box; min-width: 80px; border: 0; border-radius: 0;
				background: transparent; padding: 5px 8px; outline: none; }
			select.fk-tu-cell { min-width: 240px; }
			.fk-tu-grid th.fk-tu-qtycol { width: 90px; }
			.fk-tu-cell.fk-tu-qty { min-width: 70px; text-align: right; }
			.fk-tu-cell:focus { box-shadow: inset 0 0 0 2px var(--primary); background: var(--card-bg); }
			.fk-tu-status { padding: 0 6px !important; white-space: nowrap; }
			.page-container[data-page-route="tender-units"] .container { max-width: none; padding-left: 24px; padding-right: 24px; }
		</style>`).appendTo("head");
	}
}

// ------------------------------------------------------------ plain helpers

// the Status column, for its filter (it isn't sorted)
const STATUS_COL = { key: "status", label: "Status" };

// a report-style column filter: contains, or =exact, = (blank), !not containing, ! (not blank), >5, <=3
function filter_match(text, rule) {
	rule = (rule || "").trim();
	if (!rule) return true;
	const t = (text || "").toLowerCase();
	let m = rule.match(/^(>=|<=|>|<)\s*(-?\d+(?:\.\d+)?)$/);
	if (m) {
		// the first number in the cell (Floor 3 -> 3, A-102 -> 102); Ground / G is 0
		const found = String(text || "").match(/^\s*-\d+(?:\.\d+)?|\d+(?:\.\d+)?/);
		const n = found ? parseFloat(found[0]) : /^\s*(g|gf|ground)\b/i.test(text || "") ? 0 : NaN, v = parseFloat(m[2]);
		if (isNaN(n)) return false;
		return { ">": n > v, "<": n < v, ">=": n >= v, "<=": n <= v }[m[1]];
	}
	if ((m = rule.match(/^!=?\s*(.*)$/))) return m[1] ? !t.includes(m[1].toLowerCase()) : t !== "";
	if ((m = rule.match(/^=\s*(.*)$/))) return t === m[1].toLowerCase();
	return t.includes(rule.toLowerCase());
}

function natural(a, b) {
	return (a || "").localeCompare(b || "", undefined, { numeric: true, sensitivity: "base" });
}

// levels compare as numbers when they are numbers ("10" after "9"), otherwise as text; no level sorts lowest
function compare_floor(a, b) {
	if (!a !== !b) return a ? 1 : -1;
	const na = Number(a), nb = Number(b);
	if (!isNaN(na) && !isNaN(nb)) return na - nb;
	return natural(a, b);
}
