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
	},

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
}

function update_amount(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	frappe.model.set_value(cdt, cdn, "amount", flt(row.qty) * flt(row.rate));
	recalculate_totals(frm);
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
