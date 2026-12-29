// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const PPM_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_manifest.pre_production_manifest";
const PPM_EXCEL_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.utils.pre_production_manifest_excel.download_tender_excel";

// costing is kept but hidden unless the user turns it on (remembered per user, not saved on the manifest)
const COSTING_SETTING = "fk_show_costing";
const ROW_COSTING_FIELDS = ["cost_from", "rate", "amount"];
const ROW_COSTING_DETAIL_FIELDS = ["section_break_costing", "bom", "price_row", "price_list", "column_break_costing", "currency", "list_rate", "rate_override"];
const OTHER_COST_COSTING_FIELDS = ["rate", "amount"];
const PRICING_SECTION = "section_break_tender_pricing";

frappe.ui.form.on("Pre Production Manifest", {
	setup(frm) {
		frm.set_query("template", () => ({ filters: { disabled: 0 } }));
		// Cabinet Vision jobs for this manifest's plan, or not given a plan yet
		frm.set_query("cabinet_vision_job", () => ({
			filters: frm.doc.pre_production_plan ? [["pre_production_plan", "in", [frm.doc.pre_production_plan, ""]]] : [],
		}));
		// a row's Item comes from its Item Group (or a group under it)
		frm.set_query("item_code", "rows", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			const filters = { disabled: 0, has_variants: 0 };
			if (row.item_group) filters.item_group = ["descendants of (inclusive)", row.item_group];
			return { filters };
		});
		// Cost From: the item's submitted, active BOMs, or its prices in any price list
		frm.set_query("bom", "rows", (doc, cdt, cdn) => ({
			query: `${PPM_METHOD}.bom_query`,
			filters: { item: locals[cdt][cdn].item_code || "" },
		}));
		frm.set_query("price_row", "rows", (doc, cdt, cdn) => ({
			query: `${PPM_METHOD}.item_price_query`,
			filters: { item_code: locals[cdt][cdn].item_code || "" },
		}));
		frm.set_query("item_code", "other_costs", () => ({ filters: { disabled: 0, has_variants: 0 } }));
	},

	onload(frm) {
		// opened from a template (its New Pre Production Manifest button): show its rows straight away
		if (frm.is_new() && frm.doc.template && !(frm.doc.rows || []).length) copy_template_rows(frm);
	},

	refresh(frm) {
		if (frm.is_new() && !frm.doc.naming_series) frm.set_value("naming_series", "KC-.YYYY.-.#####");
		render_intro(frm);
		apply_costing_visibility(frm);
		add_costing_toggle(frm);
		apply_ppm_layout(frm);
		add_ppm_layout_toggle(frm);
		add_rebuild_button(frm);
		show_unmapped(frm);
	},

	after_save: show_unmapped,

	template(frm) {
		if (!frm.doc.template) return;
		if ((frm.doc.rows || []).some((r) => r.item_code)) {
			frappe.confirm(
				__("Replace this manifest's rows with the rows from {0}? The items picked are lost.", [frm.doc.template.bold()]),
				() => copy_template_rows(frm)
			);
		} else {
			copy_template_rows(frm);
		}
	},

	async pre_production_plan(frm) {
		// a new manifest starts from its plan's defaults; anything already filled in is kept
		if (!frm.is_new() || !frm.doc.pre_production_plan) return;
		const { message: plan } = await frappe.db.get_value("Pre Production Plan", frm.doc.pre_production_plan, [
			"tender_name",
			"template",
			"target_margin_pct",
		]);
		if (!plan) return;
		for (const field of ["tender_name", "template", "target_margin_pct"]) {
			if (!frm.doc[field] && plan[field]) await frm.set_value(field, plan[field]);
		}
	},

	kitchens_to_tender: recalculate_totals,
	target_margin_pct: recalculate_totals,
	rows_remove: recalculate_totals,
	other_costs_remove: recalculate_totals,
});

frappe.ui.form.on("Pre Production Manifest Row", {
	item_group(frm, cdt, cdn) {
		if (locals[cdt][cdn].item_code) frappe.model.set_value(cdt, cdn, "item_code", null);
	},
	// a different item starts from its own default cost source and rate
	item_code(frm, cdt, cdn) {
		cost_row(frm, cdt, cdn, true);
	},
	cost_from(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.__fk_costing) return;
		// Last Purchase Rate needs no pick; BOM and Price List wait for one
		if (row.cost_from !== "BOM") row.bom = "";
		if (row.cost_from !== "Price List") row.price_row = row.price_list = "";
		row.rate_override = 0;
		cost_row(frm, cdt, cdn, false);
	},
	bom(frm, cdt, cdn) {
		if (!locals[cdt][cdn].__fk_costing) cost_row(frm, cdt, cdn, false);
	},
	price_row(frm, cdt, cdn) {
		if (!locals[cdt][cdn].__fk_costing) cost_row(frm, cdt, cdn, false);
	},
	qty(frm, cdt, cdn) {
		update_amount(frm, cdt, cdn);
	},
	// a rate typed in is kept for this manifest; setting it back to the source's rate follows the source again
	rate(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.__fk_costing) return;
		row.rate_override = row.item_code && flt(row.rate) !== flt(row.list_rate) ? 1 : 0;
		update_amount(frm, cdt, cdn);
	},
});

frappe.ui.form.on("Pre Production Manifest Other Cost", {
	async item_code(frm, cdt, cdn) {
		const charge = locals[cdt][cdn];
		if (!charge.item_code) return;
		// fill the description and rate from the item; both stay editable
		const [item, price] = await Promise.all([
			frappe.db.get_value("Item", charge.item_code, "item_name"),
			frappe.db.get_value("Item Price", { item_code: charge.item_code, price_list: "Standard Selling" }, "price_list_rate"),
		]);
		if (!charge.description) await frappe.model.set_value(cdt, cdn, "description", item.message?.item_name || charge.item_code);
		if (price.message?.price_list_rate != null) await frappe.model.set_value(cdt, cdn, "rate", flt(price.message.price_list_rate));
	},
	qty: update_charge_amount,
	rate: update_charge_amount,
});

function copy_template_rows(frm) {
	frappe.call({
		method: `${PPM_METHOD}.get_template_rows`,
		args: { template: frm.doc.template },
		callback: (r) => {
			frm.clear_table("rows");
			(r.message || []).forEach((row) => frm.add_child("rows", row));
			frm.refresh_field("rows");
			recalculate_totals(frm);
			render_ppm_builder(frm);
		},
	});
}

// the server works out a row's cost source, rate and amount (the same rules as on save)
async function cost_row(frm, cdt, cdn, pick_default) {
	const row = locals[cdt][cdn];
	const { message } = await frappe.call({ method: `${PPM_METHOD}.cost_row`, args: { row, pick_default: pick_default ? 1 : 0 } });
	if (!message || !locals[cdt]?.[cdn]) return;
	row.__fk_costing = true;
	try {
		for (const [field, value] of Object.entries(message)) {
			if (field !== "item_code" && row[field] !== value) await frappe.model.set_value(cdt, cdn, field, value);
		}
	} finally {
		row.__fk_costing = false;
	}
	recalculate_totals(frm);
	update_ppm_row(frm, cdn);
}

function update_amount(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	frappe.model.set_value(cdt, cdn, "amount", flt(row.qty) * flt(row.rate));
	recalculate_totals(frm);
	update_ppm_row(frm, cdn);
}

function update_charge_amount(frm, cdt, cdn) {
	const charge = locals[cdt][cdn];
	frappe.model.set_value(cdt, cdn, "amount", flt(charge.qty) * flt(charge.rate));
	recalculate_totals(frm);
}

// JS float maths gives e.g. 14204.699999999999 where the saved value is 14204.7; writing that back
// marks a freshly loaded form as "Not Saved", so round to the field's precision and skip no-ops
function set_if_changed(frm, fieldname, value) {
	const prec = precision(fieldname, frm.doc);
	value = flt(value, prec);
	if (flt(frm.doc[fieldname], prec) !== value) frm.set_value(fieldname, value);
}

function recalculate_totals(frm) {
	const rows_total = (frm.doc.rows || []).reduce((sum, r) => sum + flt(r.amount), 0);
	const other_costs = (frm.doc.other_costs || []).reduce((sum, c) => sum + flt(c.qty) * flt(c.rate), 0);
	const per_unit = rows_total + other_costs;
	const units = flt(frm.doc.kitchens_to_tender);
	const cost_base = per_unit * units;
	const margin = cost_base * (flt(frm.doc.target_margin_pct) / 100);
	set_if_changed(frm, "other_costs_total", other_costs);
	set_if_changed(frm, "total_cost_per_kitchen", per_unit);
	set_if_changed(frm, "grand_total_cost", cost_base);
	set_if_changed(frm, "cost_base", cost_base);
	set_if_changed(frm, "margin_amount", margin);
	set_if_changed(frm, "tender_price_total", cost_base + margin);
	set_if_changed(frm, "tender_price_per_kitchen", units ? (cost_base + margin) / units : 0);
}

// ---------------------------------------------------------------- costing on / off

function show_costing() {
	return !!frappe.model.user_settings["Pre Production Manifest"]?.[COSTING_SETTING];
}

function apply_costing_visibility(frm) {
	const show = show_costing();
	frm.toggle_display(PRICING_SECTION, show);
	// hidden in the grid's columns and in each row's form
	const hide = (grid, columns, form_fields) => {
		grid.set_column_disp_in_list_view(columns, show);
		form_fields.forEach((f) => grid.update_docfield_property(f, "hidden", show ? 0 : 1));
	};
	hide(frm.fields_dict.rows.grid, ROW_COSTING_FIELDS, ROW_COSTING_FIELDS.concat(ROW_COSTING_DETAIL_FIELDS));
	hide(frm.fields_dict.other_costs.grid, OTHER_COST_COSTING_FIELDS, OTHER_COST_COSTING_FIELDS);
	add_download_buttons(frm, show);
}

function add_costing_toggle(frm) {
	const show = show_costing();
	frm.remove_custom_button(__("Show Costing"));
	frm.remove_custom_button(__("Hide Costing"));
	frm.add_custom_button(show ? __("Hide Costing") : __("Show Costing"), async () => {
		await frappe.model.user_settings.save("Pre Production Manifest", COSTING_SETTING, show ? 0 : 1);
		apply_costing_visibility(frm);
		add_costing_toggle(frm);
		render_intro(frm);
		render_ppm_builder(frm);
	});
}

// the costed Excel bills go with the costing
function add_download_buttons(frm, show) {
	frm.remove_custom_button(__("Detailed Excel"), __("Download"));
	frm.remove_custom_button(__("Simplified Excel"), __("Download"));
	if (frm.is_new() || !show) return;
	const download = (simplified) => {
		// the file is built from the saved manifest, so unsaved edits would be missing
		if (frm.is_dirty()) return frappe.msgprint(__("Save the manifest first so the Excel matches what you see."));
		window.open(`/api/method/${PPM_EXCEL_METHOD}?name=${encodeURIComponent(frm.doc.name)}&simplified=${simplified ? 1 : 0}`);
	};
	// detailed: our costing bill; simplified: the client's copy, at tender price
	frm.add_custom_button(__("Detailed Excel"), () => download(false), __("Download"));
	frm.add_custom_button(__("Simplified Excel"), () => download(true), __("Download"));
}

function render_intro(frm) {
	const intro = frm.get_field("top_intro");
	if (!intro) return;
	intro.$wrapper.html(
		`<p class="text-muted" style="margin-bottom: 0;">${
			show_costing()
				? __("What one unit needs: an item and quantity per row, each costed from a BOM (manufactured items), a price or the last purchase rate (bought-in items). Costs roll up into Tender Pricing.")
				: __("What one unit needs: an item and quantity per row. Picking a template copies its rows in; add, remove or change them freely.")
		}</p>`
	);
}

// ---------------------------------------------------------------- the Items layout
// The manifest's rows by section, like the spec sheet: each row's Item, quantity and (with costing)
// where its cost comes from, its rate and amount; rows that need an Item or a quantity stand out.
// Every edit goes into the Rows table, which stays the record (Edit as Table shows it).

const PPM_TABLE_SETTING = "fk_ppm_as_table";
const CV_REQ_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements";

function ppm_as_table() {
	return !!frappe.model.user_settings["Pre Production Manifest"]?.[PPM_TABLE_SETTING];
}

function apply_ppm_layout(frm) {
	const table = ppm_as_table();
	frm.toggle_display("rows", table);
	frm.toggle_display("rows_builder", !table);
	if (!table) render_ppm_builder(frm);
}

function add_ppm_layout_toggle(frm) {
	const table = ppm_as_table();
	frm.remove_custom_button(__("Edit as Table"));
	frm.remove_custom_button(__("Edit as Sheet"));
	frm.add_custom_button(table ? __("Edit as Sheet") : __("Edit as Table"), async () => {
		await frappe.model.user_settings.save("Pre Production Manifest", PPM_TABLE_SETTING, table ? 0 : 1);
		apply_ppm_layout(frm);
		add_ppm_layout_toggle(frm);
	});
}

// a manifest built from a Cabinet Vision job is rebuilt from it (with its spec sheet)
function add_rebuild_button(frm) {
	if (frm.is_new() || !frm.doc.cabinet_vision_job) return;
	frm.add_custom_button(__("Rebuild from Cabinet Vision"), () => {
		if (frm.is_dirty()) return frappe.msgprint(__("Save the manifest first."));
		frappe.confirm(
			__("Rebuild this manifest's rows (and the other manifests of job {0}) from the job and its spec sheet? Changes made to the rows here are replaced.", [frm.doc.cabinet_vision_job.bold()]),
			() =>
				frappe.call({
					method: `${CV_REQ_METHOD}.make_manifests`,
					args: { job: frm.doc.cabinet_vision_job },
					freeze: true,
					freeze_message: __("Rebuilding..."),
					callback: (r) => {
						frm.reload_doc();
						frappe.show_alert({ message: __("Rebuilt; {0} lines need attention.", [r.message.flagged]), indicator: r.message.flagged ? "orange" : "green" });
					},
				})
		);
	});
}

// ---------------------------------------------------------------- lines not mapped to an Item
// A material line with no Item (Cabinet Vision drew a material no rule or spec line maps): it can't be costed,
// ordered or made, so the form says so at the top, with each line's reason (its remark) and where to map it.

function unmapped_rows(frm) {
	return (frm.doc.rows || []).filter((r) => r.tag === "MATERIAL" && !r.item_code);
}

function show_unmapped(frm) {
	const rows = frm.is_new() ? [] : unmapped_rows(frm);
	if (!rows.length) {
		frm.dashboard.clear_headline();
		return;
	}
	const esc = frappe.utils.escape_html;
	const shown = rows.slice(0, 8).map((r) => {
		const what = esc(r.label || r.subtitle || __("Row {0}", [r.idx]));
		const why = (r.remark || "").replace(/\s*CV: .*$/, "").trim();
		return `<li><b>${what}</b>${r.subtitle && r.subtitle !== r.label ? ` <span class="text-muted">(${esc(r.subtitle)})</span>` : ""}${why ? `: ${esc(why)}` : ""}</li>`;
	});
	if (rows.length > 8) shown.push(`<li>${__("…and {0} more.", [rows.length - 8])}</li>`);
	const job = frm.doc.cabinet_vision_job;
	const where = job
		? __("Map them on Cabinet Vision Job {0} (its Requirements), then Rebuild here.", [
				`<a href="/desk/cabinet-vision-job/${encodeURIComponent(job)}">${esc(job)}</a>`,
		  ])
		: __("Pick an Item on each of these rows.");
	frm.dashboard.set_headline_alert(
		`<b>${__("{0} material lines aren't mapped to an Item", [rows.length])}</b>, ${__("so they can't be costed, ordered or made.")} ${where}
		<ul style="margin: 6px 0 0; padding-left: 18px;">${shown.join("")}</ul>`,
		"orange",
		true
	);
}

function ppm_editable(frm) {
	return !!frm.perm[0]?.write && !frm.doc.docstatus;
}

function needs_attention(row) {
	return !row.item_code || !flt(row.qty);
}

function title_case_section(section) {
	return (section || __("Other")).toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
}

async function render_ppm_builder(frm) {
	const field = frm.get_field("rows_builder");
	if (!field || ppm_as_table()) return;
	const render_id = (frm.__fk_ppm_render || 0) + 1;
	frm.__fk_ppm_render = render_id;
	const editable = ppm_editable(frm);
	const costing = show_costing();
	const esc = frappe.utils.escape_html;
	const rows = frm.doc.rows || [];
	const section_order = (frappe.meta.get_docfield("Pre Production Manifest Row", "section").options || "").split("\n").filter(Boolean);
	const sections = [...new Set(rows.map((r) => r.section || ""))].sort(
		(a, b) => (section_order.indexOf(a) + 1 || 99) - (section_order.indexOf(b) + 1 || 99)
	);
	// the picked Items' names, so a row reads "Brushed Nickel Knob H50", with its code beside it
	const codes = [...new Set(rows.map((r) => r.item_code).filter(Boolean))];
	if (codes.length) {
		const items = await frappe.db.get_list("Item", { filters: { name: ["in", codes] }, fields: ["name", "item_name"], limit: codes.length });
		items.forEach((i) => frappe.utils.add_link_title("Item", i.name, i.item_name));
	}
	let job = null;
	if (frm.doc.cabinet_vision_job) {
		job = (await frappe.db.get_value("Cabinet Vision Job", frm.doc.cabinet_vision_job, ["job_name", "spec_sheet", "unit_type"])).message;
	}
	if (frm.__fk_ppm_render !== render_id) return;

	const source = job
		? `<span class="fk-ppm-source">${__("Built from {0}{1}", [
				`<a href="/app/cabinet-vision-job/${encodeURIComponent(frm.doc.cabinet_vision_job)}">${esc(job.job_name || frm.doc.cabinet_vision_job)}</a>`,
				job.spec_sheet ? ` + <a href="/app/spec-sheet/${encodeURIComponent(job.spec_sheet)}">${esc(job.spec_sheet)}</a>` : "",
		  ])}</span>`
		: "";
	let html = `${PPM_BUILDER_STYLE}<div class="fk-ppm${costing ? " fk-ppm-costing" : ""}">
		<div class="fk-ppm-top">
			<div class="fk-ppm-summary"></div>
			<div class="fk-ppm-top-right">${source}${editable ? `<button type="button" class="btn btn-xs btn-default fk-ppm-add-section">${__("+ Add section")}</button>` : ""}</div>
		</div>`;
	if (!rows.length) {
		html += `<div class="fk-ppm-empty">${__("No rows yet. Pick a template, build it from a Cabinet Vision job, or add a section.")}</div>`;
	}
	html += `<div class="fk-ppm-cards">`;
	for (const section of sections) {
		const in_section = rows.filter((r) => (r.section || "") === section);
		html += `
			<div class="fk-ppm-card" data-section="${esc(section)}">
				<div class="fk-ppm-head">
					<span>${editable ? `<span class="fk-ppm-drag fk-ppm-card-drag" title="${__("Drag to move this section")}">⋮⋮</span>` : ""}${esc(title_case_section(section))}
						<span class="fk-ppm-count"></span></span>
					<span class="fk-ppm-subtotal"></span>
				</div>
				<div class="fk-ppm-cols">
					<div></div><div>${__("Line")}</div><div>${__("Item")}</div><div class="num">${__("Qty")}</div>
					<div class="fk-ppm-cost-col">${__("Cost From")}</div><div class="fk-ppm-cost-col num">${__("Rate")}</div><div class="fk-ppm-cost-col num">${__("Amount")}</div><div></div>
				</div>
				<div class="fk-ppm-lines">${in_section.map((r) => ppm_row_html(r, editable)).join("")}</div>
				${editable ? `<div class="fk-ppm-foot"><button type="button" class="btn btn-xs btn-default fk-ppm-add-row" data-section="${esc(section)}">${__("+ Add row")}</button></div>` : ""}
			</div>`;
	}
	html += `</div></div>`;

	const $builder = $("<div>").html(html);
	$builder.find(".fk-ppm-row").each((i, el) => bind_ppm_row(frm, $(el), editable));
	$builder.find(".fk-ppm-add-row").on("click", (e) => add_ppm_row_dialog(frm, $(e.currentTarget).attr("data-section")));
	$builder.find(".fk-ppm-add-section").on("click", () => add_ppm_row_dialog(frm, null));
	if (editable) make_ppm_sortable(frm, $builder);
	field.$wrapper.empty().append($builder);
	update_ppm_totals(frm);
}

function ppm_row_html(row, editable) {
	const esc = frappe.utils.escape_html;
	const sub = row.subtitle && row.subtitle !== row.label ? `<div class="fk-ppm-sub">${esc(row.subtitle)}</div>` : "";
	return `
		<div class="fk-ppm-row${needs_attention(row) ? " fk-ppm-attention" : ""}" data-cdn="${esc(row.name)}">
			<div>${editable ? `<span class="fk-ppm-drag" title="${__("Drag to move")}">⋮⋮</span>` : ""}</div>
			<div class="fk-ppm-line"><div class="fk-ppm-label"></div>${sub}
				<div class="fk-ppm-remark" title="${editable ? __("Click to edit") : ""}">${esc(row.remark || "")}</div>
				<input class="form-control fk-ppm-remark-input" type="text" placeholder="${__("A remark on this row")}"></div>
			<div class="fk-ppm-item"><div class="fk-ppm-pick"></div><div class="fk-ppm-code"></div></div>
			<div class="fk-ppm-qty-cell"><div class="fk-ppm-qty"></div><span class="fk-ppm-uom"></span></div>
			<div class="fk-ppm-cost-col"><a class="fk-ppm-cost-from"></a></div>
			<div class="fk-ppm-cost-col"><div class="fk-ppm-rate"></div><div class="fk-ppm-rate-note"></div></div>
			<div class="fk-ppm-cost-col num fk-ppm-amount"></div>
			<div class="fk-ppm-actions">${editable ? `
				<a class="fk-ppm-add-remark" title="${__("Add a remark")}">${frappe.utils.icon("small-message", "sm")}</a>
				<button type="button" class="fk-ppm-btn fk-ppm-remove" title="${__("Remove row")}">${frappe.utils.icon("close", "sm")}</button>` : ""}</div>
		</div>`;
}

function bind_ppm_row(frm, $row, editable) {
	const cdn = $row.attr("data-cdn");
	const row = (frm.doc.rows || []).find((r) => r.name === cdn);
	if (!row) return;
	const cdt = row.doctype;
	const control = ($parent, df) => {
		const c = frappe.ui.form.make_control({
			df: { ...df, read_only: editable ? 0 : 1 },
			parent: $parent.get(0),
			render_input: true,
			only_input: true,
			with_link_btn: df.fieldtype === "Link",
		});
		c.refresh();
		return c;
	};
	const show = (c, value) => {
		c.__fk_silent = true;
		return Promise.resolve(c.set_value(value ?? "")).finally(() => (c.__fk_silent = false));
	};
	const set = (fieldname, value) => {
		if ((row[fieldname] ?? "") === (value ?? "")) return;
		return frappe.model.set_value(cdt, cdn, fieldname, value);
	};

	const label = control($row.find(".fk-ppm-label"), {
		fieldtype: "Data", fieldname: "label", placeholder: __("Line"),
		change: () => !label.__fk_silent && label.get_value() && set("label", label.get_value().trim()),
	});
	show(label, row.label);

	const item = control($row.find(".fk-ppm-pick"), {
		fieldtype: "Link",
		fieldname: "item_code",
		options: "Item",
		placeholder: row.item_group ? __("Select {0}", [row.item_group]) : __("Select item"),
		get_query: () => ({
			filters: { disabled: 0, has_variants: 0, ...(row.item_group ? { item_group: ["descendants of (inclusive)", row.item_group] } : {}) },
		}),
		// the form's item_code handler costs the row; the layout redraws the row when it's done
		change: async () => {
			if (item.__fk_silent) return;
			const code = item.get_value() || null;
			await set("item_code", code);
			// show the new pick by its name, as the others are: picking from the dropdown caches the
			// code itself as the Item's title (Items have no title field), so its name is put back
			if (code) {
				const name = (await frappe.db.get_value("Item", code, "item_name")).message?.item_name;
				if (name) {
					frappe.utils.add_link_title("Item", code, name);
					item.set_formatted_input(code);
				}
			}
			update_ppm_row(frm, cdn);
		},
	});
	item.is_title_link = () => true;
	$row.data("item_control", item);
	show(item, row.item_code).then(() => update_ppm_row(frm, cdn));

	// typed as text so a whole number shows as "22", not "22.000"
	const qty = control($row.find(".fk-ppm-qty"), {
		fieldtype: "Data",
		fieldname: "qty",
		change: () => {
			if (qty.__fk_silent) return;
			const number = Number((qty.get_value() || "0").trim());
			if (isNaN(number) || number < 0) {
				frappe.show_alert({ message: __("Qty must be a number, 0 or more."), indicator: "orange" });
				return show(qty, String(flt(row.qty)));
			}
			set("qty", number);
		},
	});
	qty.$input.attr("inputmode", "decimal");
	show(qty, String(flt(row.qty)));

	const rate = control($row.find(".fk-ppm-rate"), {
		fieldtype: "Currency",
		fieldname: "rate",
		change: () => !rate.__fk_silent && set("rate", flt(rate.get_value())),
	});
	$row.data("rate_control", rate).data("show", show);
	show(rate, flt(row.rate));
	$row.find(".fk-ppm-cost-from").on("click", () => editable && cost_source_dialog(frm, row));

	// a remark: shown under the line, edited in place
	const $remark = $row.find(".fk-ppm-remark");
	const $input = $row.find(".fk-ppm-remark-input");
	const edit = () => {
		if (!editable) return;
		$row.addClass("fk-ppm-remark-editing");
		$input.val(row.remark || "").trigger("focus");
	};
	$remark.on("click", edit);
	$row.find(".fk-ppm-add-remark").on("click", edit);
	$input.on("keydown", (e) => e.key === "Enter" && $input.trigger("blur"));
	$input.on("blur", () => {
		set("remark", ($input.val() || "").trim());
		$remark.text(row.remark || "");
		$row.removeClass("fk-ppm-remark-editing");
	});

	$row.find(".fk-ppm-remove").on("click", () => {
		frm.doc.rows = frm.doc.rows.filter((r) => r.name !== cdn);
		frm.doc.rows.forEach((r, i) => (r.idx = i + 1));
		frappe.model.clear_doc(cdt, cdn);
		frm.refresh_field("rows");
		frm.dirty();
		recalculate_totals(frm);
		render_ppm_builder(frm);
	});
}

// a row's Item code, UOM, cost source, rate, amount and attention, after the row changed
function update_ppm_row(frm, cdn) {
	const $row = frm.get_field("rows_builder")?.$wrapper.find(`.fk-ppm-row[data-cdn="${cdn}"]`);
	const row = (frm.doc.rows || []).find((r) => r.name === cdn);
	if (!$row?.length || !row) return;
	const name = row.item_code && frappe.utils.get_link_title("Item", row.item_code);
	$row.find(".fk-ppm-code").text(row.item_code && name && name !== row.item_code ? row.item_code : "");
	$row.find(".fk-ppm-uom").text(row.uom || "");
	const source = { BOM: row.bom ? `BOM · ${row.bom}` : __("BOM"), "Price List": row.price_list || __("Price"), "Last Purchase Rate": __("Last purchase") }[row.cost_from];
	$row.find(".fk-ppm-cost-from").text(row.item_code ? source || __("Not costed") : "").toggleClass("text-muted", !row.cost_from);
	$row.find(".fk-ppm-rate-note").text(row.rate_override ? __("was {0}", [format_currency(row.list_rate, row.currency)]) : "");
	$row.find(".fk-ppm-amount").text(format_currency(flt(row.amount), row.currency));
	const rate = $row.data("rate_control");
	if (rate && flt(rate.get_value()) !== flt(row.rate)) $row.data("show")(rate, flt(row.rate));

	$row.toggleClass("fk-ppm-attention", needs_attention(row));
	update_ppm_totals(frm);
}

// counts, attention and (with costing) subtotals
function update_ppm_totals(frm) {
	const $w = frm.get_field("rows_builder")?.$wrapper;
	if (!$w) return;
	const rows = frm.doc.rows || [];
	const costing = show_costing();
	$w.find(".fk-ppm-card").each((i, el) => {
		const section = $(el).attr("data-section");
		const in_section = rows.filter((r) => (r.section || "") === section);
		const attention = in_section.filter(needs_attention).length;
		$(el).find(".fk-ppm-count").html(`${in_section.length}${attention ? ` · <span class="fk-ppm-warn">${__("{0} need attention", [attention])}</span>` : ""}`);
		$(el).find(".fk-ppm-subtotal").text(costing ? format_currency(in_section.reduce((s, r) => s + flt(r.amount), 0)) : "");
	});
	const attention = rows.filter(needs_attention).length;
	const units = cint(frm.doc.kitchens_to_tender) || 0;
	$w.find(".fk-ppm-summary").html(
		[
			__("{0} rows", [rows.length]),
			attention ? `<span class="fk-ppm-warn">${__("{0} need an Item or a quantity", [attention])}</span>` : `<span class="fk-ppm-ok">${__("all rows complete")}</span>`,
			__("for {0} unit(s)", [units]),
			costing ? `<b>${format_currency(frm.doc.total_cost_per_kitchen)}</b> ${__("per unit")}` : "",
		].filter(Boolean).join(" · ")
	);
}

// where the row's cost comes from: a BOM, a price or the last purchase rate
function cost_source_dialog(frm, row) {
	if (!row.item_code) return frappe.msgprint(__("Pick the Item first."));
	const dialog = new frappe.ui.Dialog({
		title: __("Cost From: {0}", [row.label]),
		fields: [
			{ fieldname: "cost_from", fieldtype: "Select", label: __("Cost From"), options: ["BOM", "Price List", "Last Purchase Rate"], default: row.cost_from || "Price List" },
			{ fieldname: "bom", fieldtype: "Link", label: __("BOM"), options: "BOM", default: row.bom, depends_on: "eval:doc.cost_from=='BOM'",
				get_query: () => ({ query: `${PPM_METHOD}.bom_query`, filters: { item: row.item_code } }) },
			{ fieldname: "price_row", fieldtype: "Link", label: __("Item Price"), options: "Item Price", default: row.price_row, depends_on: "eval:doc.cost_from=='Price List'",
				get_query: () => ({ query: `${PPM_METHOD}.item_price_query`, filters: { item_code: row.item_code } }) },
		],
		primary_action_label: __("Use"),
		async primary_action(v) {
			dialog.hide();
			row.__fk_costing = true;
			try {
				await frappe.model.set_value(row.doctype, row.name, { cost_from: v.cost_from, bom: v.cost_from === "BOM" ? v.bom : "",
					price_row: v.cost_from === "Price List" ? v.price_row : "", rate_override: 0 });
			} finally {
				row.__fk_costing = false;
			}
			cost_row(frm, row.doctype, row.name, false);
		},
	});
	dialog.show();
}

// a new row in a section (or a new section, when none is given)
function add_ppm_row_dialog(frm, section) {
	const options = (frappe.meta.get_docfield("Pre Production Manifest Row", "section").options || "").split("\n").filter(Boolean);
	const used = new Set((frm.doc.rows || []).map((r) => r.section));
	const dialog = new frappe.ui.Dialog({
		title: section ? __("Add a row to {0}", [title_case_section(section)]) : __("Add a section"),
		fields: [
			...(section ? [] : [{ fieldname: "section", fieldtype: "Select", label: __("Section"), reqd: 1,
				options: options.filter((o) => !used.has(o)).map((o) => ({ value: o, label: title_case_section(o) })) }]),
			{ fieldname: "label", fieldtype: "Data", label: __("Line"), reqd: 1 },
			{ fieldname: "item_group", fieldtype: "Link", label: __("Picks From"), options: "Item Group", description: __("Optional: limits the Item to this group") },
			{ fieldname: "tag", fieldtype: "Select", label: __("Tag"), options: ["MATERIAL", "LABOUR", "INDIRECT", "FIXED"], default: "MATERIAL" },
		],
		primary_action_label: __("Add"),
		primary_action(v) {
			const row = frappe.model.add_child(frm.doc, "Pre Production Manifest Row", "rows");
			Object.assign(row, { section: section || v.section, label: v.label, item_group: v.item_group, tag: v.tag, qty: 1, qty_label: "QTY" });
			// after the last row of its section
			const rows = frm.doc.rows;
			rows.splice(rows.indexOf(row), 1);
			let at = rows.length;
			for (let i = rows.length - 1; i >= 0; i--) {
				if (rows[i].section === row.section) {
					at = i + 1;
					break;
				}
			}
			rows.splice(at, 0, row);
			rows.forEach((r, i) => (r.idx = i + 1));
			frm.refresh_field("rows");
			frm.dirty();
			dialog.hide();
			render_ppm_builder(frm);
		},
	});
	dialog.show();
}

// drag rows (within a section or into another) and whole sections; the Rows table takes the order
function make_ppm_sortable(frm, $builder) {
	if (typeof Sortable === "undefined") return;
	const reorder = () => {
		const by_name = Object.fromEntries((frm.doc.rows || []).map((r) => [r.name, r]));
		const ordered = [];
		$builder.find(".fk-ppm-card").each((i, card) => {
			const section = $(card).attr("data-section");
			$(card).find(".fk-ppm-row").each((j, el) => {
				const row = by_name[$(el).attr("data-cdn")];
				if (!row) return;
				row.section = section;
				ordered.push(row);
			});
		});
		ordered.forEach((r, i) => (r.idx = i + 1));
		frm.doc.rows = ordered;
		frm.refresh_field("rows");
		frm.dirty();
		update_ppm_totals(frm);
	};
	$builder.find(".fk-ppm-lines").each((i, el) => new Sortable(el, { group: "fk-ppm-rows", handle: ".fk-ppm-drag", animation: 150, onEnd: reorder }));
	new Sortable($builder.find(".fk-ppm-cards").get(0), { handle: ".fk-ppm-card-drag", draggable: ".fk-ppm-card", animation: 150, onEnd: reorder });
}

const PPM_BUILDER_STYLE = `
	<style>
		.fk-ppm { container-type: inline-size; }
		.fk-ppm-top { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: var(--margin-sm); }
		.fk-ppm-summary { color: var(--text-muted); font-size: var(--text-sm); }
		.fk-ppm-top-right { display: flex; align-items: center; gap: 12px; font-size: var(--text-sm); color: var(--text-muted); }
		.fk-ppm-warn { color: var(--orange-600, #c2410c); }
		.fk-ppm-ok { color: var(--green-600, #16a34a); }
		.fk-ppm-empty { padding: 40px 20px; text-align: center; color: var(--text-muted); border: 1px dashed var(--border-color); border-radius: var(--border-radius-md); }
		.fk-ppm-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); background: var(--fg-color); margin-bottom: var(--margin-lg); }
		/* not overflow: hidden (it cut the Item dropdown off at the card's edge): the corners are rounded on
		   the card's first and last parts instead, and a card being edited sits above the next one */
		.fk-ppm-card > :first-child { border-top-left-radius: inherit; border-top-right-radius: inherit; }
		.fk-ppm-card > :last-child, .fk-ppm-card > .fk-ppm-lines:last-child > .fk-ppm-row:last-child { border-bottom-left-radius: inherit; border-bottom-right-radius: inherit; }
		.fk-ppm-card:focus-within { position: relative; z-index: 3; }
		.fk-ppm-row:focus-within { position: relative; z-index: 2; }
		.fk-ppm-head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 14px; background: var(--subtle-fg); border-bottom: 1px solid var(--border-color); font-weight: var(--weight-semibold); color: var(--heading-color); }
		.fk-ppm-count { font-size: var(--text-sm); font-weight: var(--weight-regular); color: var(--text-muted); margin-left: 6px; }
		.fk-ppm-subtotal { font-variant-numeric: tabular-nums; }
		.fk-ppm-cols, .fk-ppm-row { display: grid; grid-template-columns: 18px minmax(0, 1.3fr) minmax(0, 1.6fr) 110px 56px; column-gap: 12px; align-items: start; padding: 6px 14px; }
		.fk-ppm-costing .fk-ppm-cols, .fk-ppm-costing .fk-ppm-row { grid-template-columns: 18px minmax(0, 1.2fr) minmax(0, 1.5fr) 100px 120px 100px 90px 56px; }
		.fk-ppm-cols { font-size: var(--text-xs); color: var(--text-muted); border-bottom: 1px solid var(--border-color); padding-top: 4px; padding-bottom: 4px; }
		.fk-ppm-row { border-bottom: 1px solid var(--border-color); }
		.fk-ppm-row:last-child { border-bottom: none; }
		.fk-ppm .num { text-align: right; }
		.fk-ppm-cost-col { display: none; }
		.fk-ppm-costing .fk-ppm-cost-col { display: block; }
		.fk-ppm-row .frappe-control.form-group { margin-bottom: 0; }
		.fk-ppm-label input { font-weight: var(--weight-medium); background: transparent; padding-left: 4px; }
		.fk-ppm-label input:hover, .fk-ppm-label input:focus { background: var(--control-bg); }
		.fk-ppm-sub, .fk-ppm-code, .fk-ppm-rate-note { font-size: var(--text-xs); color: var(--text-muted); padding-left: 4px; margin-top: 2px; }
		.fk-ppm-remark { font-size: var(--text-xs); color: var(--text-muted); padding-left: 4px; margin-top: 2px; cursor: text; white-space: pre-wrap; }
		.fk-ppm-attention .fk-ppm-remark { color: var(--orange-700, #b45309); }
		.fk-ppm-remark:empty { display: none; }
		.fk-ppm-remark-input { display: none; font-size: var(--text-xs) !important; margin-top: 2px; }
		.fk-ppm-remark-editing .fk-ppm-remark { display: none; }
		.fk-ppm-remark-editing .fk-ppm-remark-input { display: block; }
		.fk-ppm-item .awesomplete > ul { min-width: 360px !important; }
		.fk-ppm-attention { background: var(--yellow-50, #fffbeb); }
		.fk-ppm-qty-cell { display: flex; align-items: center; gap: 6px; }
		.fk-ppm-qty { width: 64px; }
		.fk-ppm-qty input { text-align: right; }
		.fk-ppm-uom { font-size: var(--text-xs); color: var(--text-muted); white-space: nowrap; }
		.fk-ppm-cost-from { font-size: var(--text-sm); cursor: pointer; line-height: 32px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: block; }
		.fk-ppm-amount { line-height: 32px; font-variant-numeric: tabular-nums; font-weight: var(--weight-medium); }
		.fk-ppm-rate input { text-align: right; }
		.fk-ppm-actions { display: flex; gap: 4px; align-items: center; justify-content: flex-end; height: 32px; }
		.fk-ppm-add-remark, .fk-ppm-btn, .fk-ppm-drag { opacity: 0; transition: opacity 0.15s; }
		.fk-ppm-row:hover .fk-ppm-add-remark, .fk-ppm-row:hover .fk-ppm-btn, .fk-ppm-row:hover .fk-ppm-drag, .fk-ppm-head:hover .fk-ppm-drag { opacity: 1; }
		.fk-ppm-add-remark { color: var(--text-muted); cursor: pointer; }
		.fk-ppm-btn { width: 26px; height: 26px; padding: 0; border: none; background: transparent; color: var(--text-muted); border-radius: var(--border-radius); display: flex; align-items: center; justify-content: center; }
		.fk-ppm-btn:hover { background: var(--fg-hover-color); color: var(--text-color); }
		.fk-ppm-drag { cursor: grab; color: var(--gray-400); letter-spacing: -2px; user-select: none; line-height: 32px; margin-right: 6px; }
		.fk-ppm-lines { min-height: 8px; }
		.fk-ppm-foot { padding: 8px 14px; background: var(--subtle-fg); border-top: 1px solid var(--border-color); }
		.sortable-ghost { opacity: 0.4; background: var(--subtle-accent); }
		@media (hover: none) { .fk-ppm-add-remark, .fk-ppm-btn, .fk-ppm-drag { opacity: 1; } }
		@container (max-width: 760px) {
			.fk-ppm-cols { display: none; }
			.fk-ppm-row, .fk-ppm-costing .fk-ppm-row { grid-template-columns: 18px minmax(0, 1fr) 100px; row-gap: 4px; }
			.fk-ppm-row > .fk-ppm-line { grid-column: 2 / -1; }
			.fk-ppm-row > .fk-ppm-item { grid-column: 2 / 3; }
			.fk-ppm-costing .fk-ppm-row > .fk-ppm-cost-col { grid-column: 2 / -1; }
			.fk-ppm-actions { grid-column: 3; grid-row: 1; }
		}
	</style>
`;
