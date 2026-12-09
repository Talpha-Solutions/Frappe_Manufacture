// Tender Units: the unit editor for a Pre Production Plan's houses and apartments, full width.
// The page keeps desk's header (title, Save, the indicator, Workbook and the project actions) and the
// plan picker; the editor itself is the fitzgerald_kitchens.unit_editor island (islands/src/unit_editor),
// a Frappe UI table. Save writes the units to Unit records; the workbook is downloaded and uploaded here,
// and the unit projects are created and synced from here.

const TU_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units";
const TU_ISLAND = "fitzgerald_kitchens.unit_editor";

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
		this.dirty = false;
		this.version = 0;
		// one line above everything: the plan, then its site name, company and project template
		this.$top = $(`<div class="fk-tu-top"><div class="fk-tu-setting fk-tu-tender"></div><div class="fk-tu-setup"></div></div>`).appendTo(page.main);
		this.make_toolbar();
		this.$body = $(`<div class="fk-tu"></div>`).appendTo(page.main);
		this.add_styles();
		this.mount_editor();
		frappe.realtime.on("tender_units_done", (data) => {
			if (!data || !this.data || data.tender !== this.data.tender.name) return;
			frappe.show_alert({
				message: data.ok ? data.summary : __("Creating the unit projects failed; see the summary on the plan."),
				indicator: data.ok ? "green" : "red",
			}, 10);
			this.load();
		});
		$(window).on("beforeunload.fk_tender_units", () => (this.dirty ? true : undefined));
	}

	// ------------------------------------------------------------ the editor island

	mount_editor() {
		this.island = frappe.ui.mount_island(TU_ISLAND, this.$body.get(0), this.island_props());
		this.island.ready.catch((error) => {
			console.error(error);
			this.$body.html(`<div class="fk-tu-empty">${__("The unit editor couldn't load. Run bench build for fitzgerald_kitchens, then reload.")}</div>`);
		});
	}

	island_props() {
		return {
			data: this.data || null,
			version: this.version,
			saveErrors: this.save_errors || null,
			// what the editor hands back: its units and checks, read at Save and Create Projects
			onReady: (editor) => (this.editor = editor),
			onDirty: () => this.set_dirty(true),
		};
	}

	refresh_editor() {
		this.island?.update(this.island_props());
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
		this.page.btn_primary.toggle(false);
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

	// the file is attached to the plan, then its Units sheet replaces the units here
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
					frappe.show_alert({ message: __("Loaded {0} units from the workbook.", [res.loaded]), indicator: "green" });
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
				this.render_setup();
				this.refresh_editor();
			},
		});
	}

	set_data(data) {
		this.data = data;
		this.version += 1;
		this.save_errors = null;
		const t = data.tender;
		this.settings = { site_name: t.unit_site_name || "", company: t.company || "", project_template: t.project_template || "" };
		this.set_dirty(false);
		this.page.set_title(__("Tender Units") + ` · ${frappe.utils.escape_html(t.tender_name || t.name)}`);
		this.render_setup();
		this.refresh_editor();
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

	// ------------------------------------------------------------ save and projects

	save(after) {
		if (!this.data || !this.editor) return;
		frappe.call({
			method: `${TU_METHOD}.save_unit_editor`,
			args: { tender: this.data.tender.name, apartments: JSON.stringify(this.editor.payload()), settings: JSON.stringify(this.settings) },
			freeze: true,
			freeze_message: __("Saving..."),
			callback: (r) => {
				const res = r.message;
				if (!res.ok) {
					this.save_errors = res.errors;
					this.refresh_editor();
					frappe.msgprint({
						title: __("Not saved"),
						indicator: "red",
						message: `<ul>${res.errors.slice(0, 20).map((e) => `<li>${e}</li>`).join("")}</ul>` +
							(res.errors.length > 20 ? `<p>${__("…and {0} more.", [res.errors.length - 20])}</p>` : ""),
					});
					return;
				}
				this.set_data(res);
				frappe.show_alert({ message: __("Saved"), indicator: "green" });
				after && after();
			},
		});
	}

	create_projects(syncing) {
		if (!this.editor) return;
		// the page can be saved with no units, but there's nothing to create from it
		if (!this.editor.count()) return frappe.msgprint(__("Add the units first: there are none to create projects for."));
		const { issues, counts } = this.editor.checks();
		if (issues.length) {
			return frappe.msgprint({ title: __("Fix these first"), indicator: "red", message: `<ul>${issues.map((i) => `<li>${frappe.utils.escape_html(i)}</li>`).join("")}</ul>` });
		}
		const off = counts.filter((c) => !c.ok).map((c) => `<li>${c.text}</li>`).join("");
		const go = () => frappe.confirm(
			(off ? `<p><b>${__("These don't match the plan:")}</b></p><ul>${off}</ul><p>${__("Go ahead anyway?")}</p>` : "") +
			(syncing
				? __("Update the projects to match these units, and create projects for new ones? Projects for units no longer here are kept.")
				: __("Create the site, unit types and unit projects from these units?")),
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

	// ------------------------------------------------------------ the plan's settings for Create Projects

	// Site Name and Company come from the plan and are shown, not changed, here; the Project
	// Template is saved with the units
	render_setup() {
		const $setup = this.$top.find(".fk-tu-setup").empty();
		if (!this.data) return;
		const t = this.data.tender;
		const fields = [
			{ fieldname: "site_name", fieldtype: "Data", label: __("Site Name"), read_only: 1 },
			{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), read_only: 1 },
			{ fieldname: "project_template", fieldtype: "Link", options: "Project Template", label: __("Project Template"), read_only: t.can_write ? 0 : 1 },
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

	add_styles() {
		if (document.getElementById("fk-tu-styles")) return;
		$(`<style id="fk-tu-styles">
			.fk-tu-empty { padding: 40px; text-align: center; color: var(--text-muted); }
			.fk-tu-top { display: flex; gap: 16px; flex-wrap: wrap; align-items: flex-start; padding-top: var(--padding-md); }
			.fk-tu-setup { display: contents; }
			.fk-tu-top .control-value { color: var(--text-color); }
			.fk-tu-setting { width: 280px; }
			.fk-tu-setting .form-group { margin-bottom: 8px; }
			.page-container[data-page-route="tender-units"] .container { max-width: none; padding-left: 24px; padding-right: 24px; }
		</style>`).appendTo("head");
	}
}
