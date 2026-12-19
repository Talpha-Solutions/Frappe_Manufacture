// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const SPEC_SHEET_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_sheet.spec_sheet";
const SPEC_TEMPLATE_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_template.spec_template";

frappe.ui.form.on("Spec Sheet", {
	setup(frm) {
		frm.set_query("spec_template", () => ({ filters: { disabled: 0 } }));
		// a line's Item comes from its Item Group or its Spec Group
		frm.set_query("item", "lines", (doc, cdt, cdn) => pick_query(locals[cdt][cdn]));
		// the plan's own unit types
		frm.set_query("unit_type", "unit_types", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.get_docfield("unit_types", "unit_type").get_route_options_for_new_doc = (field) => ({ pre_production_plan: frm.doc.pre_production_plan, unit_type_name: field.get_label_value() });
	},

	refresh(frm) {
		frm.__fk_other_sites = null; // fetched again, so a sheet saved elsewhere since is offered
		apply_layout(frm);
		add_layout_toggle(frm);
		if (frm.doc.pre_production_plan) {
			frm.add_custom_button(__("Pre Production Plan"), () => frappe.set_route("Form", "Pre Production Plan", frm.doc.pre_production_plan), __("View"));
		}
		// the grid keeps one button per label, so adding it on every refresh is fine
		frm.fields_dict.unit_types.grid.add_custom_button(__("Add the Plan's Unit Types"), () => {
			if (!frm.doc.pre_production_plan) return frappe.msgprint(__("Pick the Pre Production Plan first."));
			add_plan_unit_types(frm);
		});
	},

	onload(frm) {
		// opened from a template (its New Spec Sheet button): show its lines straight away
		if (frm.is_new() && frm.doc.spec_template && !(frm.doc.lines || []).length) copy_template_lines(frm);
	},

	spec_template(frm) {
		if (!frm.doc.spec_template) return;
		if ((frm.doc.lines || []).some((l) => l.item || l.value || l.qty)) {
			frappe.confirm(
				__("Replace this sheet's lines with the lines from {0}? What's been filled in is lost.", [frm.doc.spec_template.bold()]),
				() => copy_template_lines(frm)
			);
		} else {
			copy_template_lines(frm);
		}
	},
});

function copy_template_lines(frm) {
	frappe.call({
		method: `${SPEC_TEMPLATE_METHOD}.get_template_lines`,
		args: { template: frm.doc.spec_template },
		callback: (r) => {
			frm.clear_table("lines");
			(r.message || []).forEach((line) => frm.add_child("lines", line));
			frm.refresh_field("lines");
			render_spec_builder(frm);
		},
	});
}

frappe.ui.form.on("Spec Sheet Line", {
	// a different group: the Item picked from the old one goes
	picks_from_type(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "picks_from", null);
	},
	picks_from(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.item) frappe.model.set_value(cdt, cdn, "item", null);
	},
	// picked in the layout or the table
	item(frm, cdt, cdn) {
		copy_item_image(frm, cdt, cdn);
	},
});

// A line with no photo takes its Item's image (copied, so the sheet keeps what was agreed). A photo
// copied from the previous Item follows the new one; one uploaded for the line is never replaced.
// An upload is a file on the spec sheet, a copied one is an Item's image, which tells them apart.
async function copy_item_image(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row) return;
	const picked = row.item;
	const image = picked ? (await frappe.db.get_value("Item", picked, "image")).message?.image || null : null;
	if (row.item !== picked) return; // changed again meanwhile
	if (row.image) {
		const from_item = (await frappe.db.get_value("Item", { image: row.image }, "name")).message?.name;
		if (!from_item) return;
	}
	if ((row.image || null) === image) return;
	await frappe.model.set_value(cdt, cdn, "image", image);
	const $photo = frm.get_field("specification_builder")?.$wrapper.find(`.fk-spec-row[data-cdn="${cdn}"] .fk-spec-photo`);
	if ($photo?.length) draw_photo($photo, image);
}

function draw_photo($photo, url) {
	$photo
		.toggleClass("has-image", !!url)
		.attr("title", url ? __("Click to view") : __("Click to add a photo"))
		.html(url ? `<img src="${frappe.utils.escape_html(url)}" alt="">` : `<span class="fk-spec-photo-add">${__("+ Add photo")}</span>`);
}

// add the plan's unit types that no other spec sheet has
function add_plan_unit_types(frm) {
	frappe.call({
		method: `${SPEC_SHEET_METHOD}.get_unit_types`,
		args: { plan: frm.doc.pre_production_plan, sheet: frm.is_new() ? null : frm.doc.name },
		callback: (r) => {
			const have = new Set((frm.doc.unit_types || []).map((t) => t.unit_type));
			const free = (r.message || []).filter((t) => !t.spec_sheet && !have.has(t.unit_type));
			if (!free.length) {
				return frappe.show_alert({
					message: (r.message || []).length
						? __("All the plan's unit types are on a spec sheet already.")
						: __("The plan has no unit types yet: add them in its Unit Types section first."),
					indicator: "orange",
				});
			}
			free.forEach((t) => {
				// the title the link shows, so it reads Type 10 rather than its UT- name
				frappe.utils.add_link_title("Unit Type", t.unit_type, t.unit_type_name);
				frm.add_child("unit_types", { unit_type: t.unit_type, units: t.units });
			});
			frm.refresh_field("unit_types");
			frappe.show_alert({ message: __("Added {0} unit types.", [free.length]), indicator: "green" });
		},
	});
}

// ---------------------------------------------------------------- the Specification layout
// Laid out like the client's own spec sheet: a card per category, each line with its pick (an Item
// from the line's group, or what the spec says) with its code and stock, a quantity where there is one,
// a photo and whether the factory sees it, and the category's notes at the bottom. Lines with a Door
// Grid Position make the door grid (a row per position, a column per line name), and the site's own
// extras go under Other items for this site. Every edit goes into the Lines and Category Notes tables,
// which stay the record (Edit as Table shows them).

const SPEC_TABLE_SETTING = "fk_spec_as_table";
const OTHER_ITEMS = "Other items for this site";
const GRID_POSITIONS = ["Wall units", "Base units", "Tall units", "Drawer fronts", "Island", "Peninsula"];
// typed answers that mean nothing is to be picked, so aren't "not in the catalogue"
const NOTHING_NEEDED = /^(not (required|needed)|n\/?a|none)$/i;

function edit_as_table() {
	return !!frappe.model.user_settings["Spec Sheet"]?.[SPEC_TABLE_SETTING];
}

function apply_layout(frm) {
	const table = edit_as_table();
	frm.toggle_display(["lines", "category_notes"], table);
	frm.toggle_display("specification_builder", !table);
	if (!table) render_spec_builder(frm);
}

function add_layout_toggle(frm) {
	const table = edit_as_table();
	frm.remove_custom_button(__("Edit as Table"));
	frm.remove_custom_button(__("Edit as Sheet"));
	frm.add_custom_button(table ? __("Edit as Sheet") : __("Edit as Table"), async () => {
		await frappe.model.user_settings.save("Spec Sheet", SPEC_TABLE_SETTING, table ? 0 : 1);
		apply_layout(frm);
		add_layout_toggle(frm);
	});
}

function can_edit(frm) {
	return !!frm.perm[0]?.write && !frm.doc.docstatus;
}

// a line is counted when it has a quantity label (e.g. handles, "per kitchen"), or already has a quantity
function has_qty(line) {
	return line.kind !== "Attribute" && (!!line.qty_label || !!flt(line.qty));
}

function is_filled(line) {
	return !!(line.item || line.value);
}

function format_number(value) {
	return String(+flt(value).toFixed(3));
}

// the picked Items' names and stock: {code: {item_name, stock}}
function item_info(frm) {
	return (frm.__fk_items = frm.__fk_items || {});
}

async function load_item_info(frm, codes) {
	codes = [...new Set(codes.filter(Boolean))];
	if (!codes.length) return;
	const info = await frappe.xcall(`${SPEC_SHEET_METHOD}.get_item_stock`, { items: codes }).catch(() => ({}));
	Object.assign(item_info(frm), info || {});
	// so a pick reads "MT507 Brush Nickel", with its code beside it
	Object.entries(info || {}).forEach(([code, i]) => i.item_name && frappe.utils.add_link_title("Item", code, i.item_name));
}

async function render_spec_builder(frm) {
	const field = frm.get_field("specification_builder");
	if (!field) return;
	const render_id = (frm.__fk_spec_render || 0) + 1;
	frm.__fk_spec_render = render_id;
	const editable = can_edit(frm);
	const esc = frappe.utils.escape_html;
	const lines = frm.doc.lines || [];
	const categories = [];
	const by_category = {};
	for (const line of lines) {
		const category = line.category || __("Other");
		if (category === OTHER_ITEMS) continue;
		if (!by_category[category]) {
			by_category[category] = [];
			categories.push(category);
		}
		by_category[category].push(line);
	}
	const other_lines = lines.filter((l) => l.category === OTHER_ITEMS);
	// the picked Items' names and stock, and the extras other sites have
	const [, other_sites] = await Promise.all([
		load_item_info(frm, lines.map((l) => l.item)),
		frm.__fk_other_sites
			? Promise.resolve(frm.__fk_other_sites)
			: frappe.xcall(`${SPEC_SHEET_METHOD}.get_other_site_items`, { sheet: frm.is_new() ? null : frm.doc.name }).catch(() => []),
	]);
	if (frm.__fk_spec_render !== render_id) return;
	frm.__fk_other_sites = other_sites || [];

	const add_category = editable ? `<button type="button" class="btn btn-xs btn-default fk-spec-add-category-btn">${__("+ Add category")}</button>` : "";
	let html = `${SPEC_BUILDER_STYLE}<div class="fk-spec">
		<div class="fk-spec-top"><span class="fk-spec-progress"></span>${add_category}</div>
		<div class="fk-spec-cards">`;
	if (!lines.length) {
		html += `<div class="fk-spec-empty">${
			frm.doc.spec_template
				? __("No lines yet.")
				: __("Pick a Spec Template on the Details tab to start from its lines, or add a category below.")
		}</div>`;
	}
	for (const category of categories) {
		html += `
			<div class="fk-spec-card" data-category="${esc(category)}">
				<div class="fk-spec-head">
					<span>${editable ? `<span class="fk-spec-drag fk-spec-card-drag" title="${__("Drag to move this category")}">⋮⋮</span>` : ""}${esc(category)} <span class="fk-spec-count"></span></span>
					<span class="fk-spec-head-cols">
						<span class="fk-spec-head-factory">${__("Shown to factory")}</span>
					</span>
				</div>
				${category_body_html(by_category[category], editable)}
				<div class="fk-spec-notes-row">
					<div class="fk-spec-label">${__("Notes")}</div>
					<textarea class="form-control fk-spec-category-notes" rows="3" ${editable ? "" : "disabled"}
						placeholder="${__("Anything about {0} the lines don't say", [esc(category)])}"></textarea>
				</div>
				${editable ? `<div class="fk-spec-card-foot"><button type="button" class="btn btn-xs btn-default fk-spec-add-line" data-category="${esc(category)}">${__("+ Add line")}</button></div>` : ""}
			</div>`;
	}
	html += `</div>`;
	if (editable) html += `<div class="fk-spec-add-category">${add_category}</div>`;

	// the site's own extras, and the ones other sites have that this one doesn't yet
	const have = new Set(other_lines.map((l) => (l.line || "").trim().toLowerCase()));
	const offered = frm.__fk_other_sites.filter((o) => !have.has((o.line || "").trim().toLowerCase()));
	html += `
		<div class="fk-spec-card fk-spec-other" data-category="${esc(OTHER_ITEMS)}">
			<div class="fk-spec-head"><span>${__("Other items for this site")} <span class="fk-spec-count"></span></span>
				<span class="fk-spec-head-cols"><span class="fk-spec-head-factory">${__("Shown to factory")}</span></span></div>
			<div class="fk-spec-lines">${other_lines.map((l) => spec_row_html(l, editable)).join("")}</div>
			${editable ? `<div class="fk-spec-card-foot fk-spec-other-foot">
				<button type="button" class="btn btn-xs btn-default fk-spec-add-other">${__("+ Add an item")}</button>
				${offered.length ? `<span class="fk-spec-other-label">${__("Used on other sites:")}</span>
					${offered.map((o, i) => `<button type="button" class="btn btn-xs btn-default fk-spec-chip" data-index="${i}">${esc(o.line)}</button>`).join("")}` : ""}
			</div>` : other_lines.length ? "" : `<div class="fk-spec-card-foot text-muted">${__("None.")}</div>`}
		</div>`;
	html += `
		<div class="fk-spec-card fk-spec-photos-card">
			<div class="fk-spec-head"><span>${__("Photos")}</span>
				<span class="fk-spec-head-factory">${__("Sample kitchens, wardrobes, site photos...")}</span></div>
			<div class="fk-spec-gallery"></div>
		</div>`;
	html += `</div>`;

	// built off-screen and swapped in once every control is bound, so it appears whole
	const $builder = $("<div>").html(html);
	$builder.find(".fk-spec-row").each((i, el) => bind_spec_row(frm, $(el), editable));
	$builder.find(".fk-spec-cell").each((i, el) => bind_cell(frm, $(el), editable));
	$builder.find(".fk-spec-card").each((i, el) => bind_category_notes(frm, $(el)));
	$builder.find(".fk-spec-add-line").on("click", (e) => add_line_dialog(frm, $(e.currentTarget).attr("data-category")));
	$builder.find(".fk-spec-add-category-btn").on("click", () => add_line_dialog(frm, null));
	$builder.find(".fk-spec-add-other").on("click", () => add_line_dialog(frm, OTHER_ITEMS));
	$builder.find(".fk-spec-chip").on("click", (e) => {
		const o = offered[+$(e.currentTarget).attr("data-index")];
		add_line(frm, OTHER_ITEMS, {
			line: o.line, kind: o.kind || "Material", picks_from_type: o.picks_from_type, picks_from: o.picks_from, attribute_type: o.attribute_type,
			qty_label: o.qty_label, show_to_factory: o.show_to_factory,
		});
	});
	if (editable) make_sortable(frm, $builder);
	render_gallery(frm, $builder.find(".fk-spec-gallery"), editable);
	field.$wrapper.empty().append($builder);
	update_spec_counts(frm);
}

// a category's lines, with the door grid where its first grid line is
function category_body_html(lines, editable) {
	let body = "";
	let run = [];
	const flush = () => {
		if (run.length) body += `<div class="fk-spec-lines">${run.map((l) => spec_row_html(l, editable)).join("")}</div>`;
		run = [];
	};
	let grid_done = false;
	for (const line of lines) {
		if (!line.position) {
			run.push(line);
			continue;
		}
		if (grid_done) continue;
		flush();
		body += grid_html(lines.filter((l) => l.position));
		grid_done = true;
	}
	flush();
	// an empty list still takes lines dragged in
	return body || `<div class="fk-spec-lines"></div>`;
}

// the door grid: a row per position (Wall units, Base units...), a column per line name (Door type,
// Colour, Handle), each cell its own line
function grid_html(grid_lines) {
	const esc = frappe.utils.escape_html;
	const columns = [...new Set(grid_lines.map((l) => l.line))];
	const positions = GRID_POSITIONS.filter((p) => grid_lines.some((l) => l.position === p));
	let html = `<div class="fk-spec-grid" style="--fk-grid-cols: ${columns.length}">
		<div class="fk-spec-grid-row fk-spec-grid-head"><span>${__("Doors")}</span>${columns.map((c) => `<span>${esc(c)}</span>`).join("")}</div>`;
	for (const position of positions) {
		html += `<div class="fk-spec-grid-row"><div class="fk-spec-label">${esc(__(position))}</div>`;
		for (const column of columns) {
			const line = grid_lines.find((l) => l.position === position && l.line === column);
			html += line
				? `<div class="fk-spec-cell" data-cdn="${esc(line.name)}"><span class="fk-spec-cell-label">${esc(column)}</span>
					<div class="fk-spec-pick"></div><div class="fk-spec-code"></div></div>`
				: `<div class="fk-spec-cell-none"></div>`;
		}
		html += `</div>`;
	}
	return html + `</div>`;
}

function spec_row_html(line, editable) {
	const esc = frappe.utils.escape_html;
	const image = line.image
		? `<img src="${esc(line.image)}" alt="">`
		: editable ? `<span class="fk-spec-photo-add">${__("+ Add photo")}</span>` : "";
	return `
		<div class="fk-spec-row${line.notes ? " fk-has-note" : ""}" data-cdn="${esc(line.name)}">
			<div class="fk-spec-label" title="${esc(picks_from(line) ? __("Picks from {0}", [picks_from(line)]) : "")}">${editable ? `<span class="fk-spec-drag" title="${__("Drag to move")}">⋮⋮</span>` : ""}${esc(line.line || "")}</div>
			<div class="fk-spec-main">
				<div class="fk-spec-pick"></div>
				<div class="fk-spec-qty-wrap"></div>
				<div class="fk-spec-code"></div>
				${editable ? `<a class="fk-spec-add-note">${__("+ Note")}</a>
					<button type="button" class="fk-spec-btn fk-spec-remove-btn" title="${__("Remove line")}">${frappe.utils.icon("close", "sm")}</button>` : ""}
				${line.appliance_details ? `<div class="fk-spec-appl-fields">
					<div class="fk-spec-appl-field fk-spec-fitting"><span class="fk-spec-appl-label">${__("Built-in or freestanding")}</span></div>
					<div class="fk-spec-appl-field fk-spec-model"><span class="fk-spec-appl-label">${__("Model number")}</span></div>
					<div class="fk-spec-appl-field fk-spec-rating"><span class="fk-spec-appl-label">${__("Energy rating")}</span></div>
				</div>` : ""}
				<div class="fk-spec-line-note">
					<div class="fk-spec-note-text" title="${editable ? __("Click to edit") : ""}">${esc(line.notes || "")}</div>
					<input class="form-control fk-spec-note-input" type="text" placeholder="${__("A note on this line")}">
				</div>
			</div>
			<div class="fk-spec-photo${line.image ? " has-image" : ""}" title="${line.image ? __("Click to view") : editable ? __("Click to add a photo") : ""}">${image}</div>
			<div class="fk-spec-factory${line.show_to_factory ? " on" : ""}" title="${editable ? __("Click to change") : ""}">${line.show_to_factory ? "✓" : ""}</div>
		</div>`;
}

// a desk control on the layout, read-only when the sheet can't be edited
function spec_control(editable, $parent, df) {
	const c = frappe.ui.form.make_control({
		df: { ...df, read_only: editable ? 0 : 1 },
		parent: $parent.get(0),
		render_input: true,
		only_input: true,
		with_link_btn: df.fieldtype === "Link",
	});
	c.refresh();
	return c;
}

// a value from the sheet, set without running the control's change handler
function show_silent(c, value) {
	c.__fk_silent = true;
	return Promise.resolve(c.set_value(value ?? "")).finally(() => (c.__fk_silent = false));
}

// a line's pick (in a row or a grid cell): the Item from its group, Yes / No, or what the spec says;
// beside it the Item's code and stock, or "not in the catalogue" when the line's answer was typed in
function bind_pick(frm, $scope, line, editable, on_set) {
	const cdt = line.doctype;
	const set = (fieldname, value) => {
		if ((line[fieldname] ?? "") === (value ?? "")) return;
		frappe.model.set_value(cdt, line.name, fieldname, value);
		update_spec_counts(frm);
		show_pick_state();
		on_set?.();
	};
	const $code = $scope.find(".fk-spec-code").first();
	const show_code = () => {
		const esc = frappe.utils.escape_html;
		if (line.item) {
			const info = item_info(frm)[line.item];
			const name = info?.item_name || frappe.utils.get_link_title("Item", line.item);
			const code = name && name !== line.item ? __("Code {0}", [esc(line.item)]) : "";
			const stock = info ? __("{0} in stock", [format_number(info.stock)]) : "";
			$code.html([code, stock].filter(Boolean).join(" · "));
		} else if (picks_from(line) && line.value && !NOTHING_NEEDED.test(line.value.trim())) {
			$code.html(`<span class="fk-spec-warn" title="${esc(__("Not picked from {0}", [picks_from(line)]))}">${__("not in the catalogue")}</span>`);
		} else {
			$code.empty();
		}
	};
	// an empty pick is highlighted until it's chosen
	const $holder = $scope.hasClass("fk-spec-cell") ? $scope : $scope.closest(".fk-spec-row");
	const show_pick_state = () => $holder.toggleClass("fk-spec-empty-pick", !is_filled(line) && line.kind !== "Attribute");

	const $pick = $scope.find(".fk-spec-pick").first();
	if (line.kind === "Attribute" && line.attribute_type === "Yes/No") {
		const yes_no = spec_control(editable, $pick, { fieldtype: "Select", fieldname: "value", options: ["", "Yes", "No"],
			change: () => !yes_no.__fk_silent && set("value", yes_no.get_value()) });
		show_silent(yes_no, line.value);
	} else if (picks_from(line)) {
		// the Item, from the line's Item Group and/or Spec Group
		const item = spec_control(editable, $pick, {
			fieldtype: "Link",
			fieldname: "item",
			options: "Item",
			placeholder: line.value ? line.value : __("Pick one..."),
			get_query: () => pick_query(line),
			change: async () => {
				if (item.__fk_silent) return;
				const code = item.get_value() || null;
				set("item", code);
				// picking from the dropdown caches the code itself as the Item's title (Items have no
				// title field), so the name is put back and the pick shown by it, as the others are
				if (code) {
					await load_item_info(frm, [code]);
					if (frappe.utils.get_link_title("Item", code)) item.set_formatted_input(code);
				}
				show_code();
			},
		});
		item.is_title_link = () => true;
		show_silent(item, line.item).then(show_code);
		// search the group's Items, with their code and stock, in a dialog
		if (editable) {
			$pick.wrap(`<div class="fk-spec-pick-line"></div>`);
			$(`<button type="button" class="btn btn-default btn-sm fk-spec-search-btn" title="${__("Search {0}", [frappe.utils.escape_html(picks_from(line))])}">${frappe.utils.icon("search", "sm")}</button>`)
				.insertAfter($pick)
				.on("click", () =>
					pick_dialog(frm, line, async (choice) => {
						if (choice.item) {
							item_info(frm)[choice.item] = { item_name: choice.item_name, stock: choice.stock };
							frappe.utils.add_link_title("Item", choice.item, choice.item_name);
							set("item", choice.item);
							await show_silent(item, choice.item);
						} else {
							set("item", null);
							set("value", choice.value || null);
							item.$input.attr("placeholder", line.value || __("Pick one..."));
							await show_silent(item, "");
						}
						show_code();
					})
				);
		}
	} else {
		const text = spec_control(editable, $pick, { fieldtype: "Data", fieldname: "value", placeholder: __("Pick one..."),
			change: () => !text.__fk_silent && set("value", text.get_value()) });
		show_silent(text, line.value);
	}
	show_code();
	show_pick_state();
}

// what a line picks from: an Item Group, or a Spec Group (the Items tagged with it)
function picks_from(line) {
	return line.picks_from_type && line.picks_from ? line.picks_from : "";
}

function pick_query(line) {
	const filters = [["Item", "disabled", "=", 0]];
	if (picks_from(line)) {
		filters.push(
			line.picks_from_type === "Spec Group"
				? ["Item Spec Group", "spec_group", "descendants of (inclusive)", line.picks_from]
				: ["Item", "item_group", "descendants of (inclusive)", line.picks_from]
		);
	}
	return { filters };
}

// Pick: the line's group's Items with their code and stock, searchable
function pick_dialog(frm, line, on_pick) {
	const esc = frappe.utils.escape_html;
	const dialog = new frappe.ui.Dialog({
		title: __("Pick {0}", [line.line || __("an item")]),
		fields: [
			{ fieldname: "search", fieldtype: "Data", placeholder: __("Search {0}", [picks_from(line)]) },
			{ fieldname: "list", fieldtype: "HTML" },
		],
	});
	const $list = dialog.get_field("list").$wrapper;
	const choose = (choice) => {
		dialog.hide();
		on_pick(choice);
	};
	let items = [];
	let request = 0;
	const load = async () => {
		const id = ++request;
		$list.html(`<div class="text-muted" style="padding: 12px 0;">${__("Loading...")}</div>`);
		const found = await frappe.xcall(`${SPEC_SHEET_METHOD}.get_pick_options`, {
			picks_from_type: line.picks_from_type || null,
			picks_from: line.picks_from || null,
			txt: dialog.get_value("search") || null,
		});
		if (id !== request) return;
		items = found || [];
		$list.html(`
			<style>
				.fk-pick-list { max-height: 55vh; overflow-y: auto; border: 1px solid var(--border-color); border-radius: var(--border-radius); }
				.fk-pick-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 8px 12px; border-bottom: 1px solid var(--border-color); cursor: pointer; }
				.fk-pick-row:last-child { border-bottom: none; }
				.fk-pick-row:hover { background: var(--fg-hover-color); }
				.fk-pick-row.current { background: var(--subtle-accent); }
				.fk-pick-sub, .fk-pick-stock { font-size: var(--text-sm); color: var(--text-muted); white-space: nowrap; }
				.fk-pick-actions { display: flex; gap: 8px; margin-top: 12px; }
			</style>
			<div class="fk-pick-list">${
				items.length
					? items.map((i, n) => `<div class="fk-pick-row${i.name === line.item ? " current" : ""}" data-index="${n}">
						<div><div>${esc(i.item_name || i.name)}</div>
							<div class="fk-pick-sub">${i.item_name && i.item_name !== i.name ? `${__("Code {0}", [esc(i.name)])} · ` : ""}${esc(i.item_group)}</div></div>
						<div class="fk-pick-stock">${__("{0} in stock", [format_number(i.stock)])}</div></div>`).join("")
					: `<div class="text-muted" style="padding: 12px;">${__("Nothing in {0} matches.", [esc(picks_from(line))])}</div>`
			}</div>
			<div class="fk-pick-actions">
				<button type="button" class="btn btn-xs btn-default fk-pick-not-required">${__("Not required")}</button>
				${is_filled(line) ? `<button type="button" class="btn btn-xs btn-default fk-pick-clear">${__("Clear")}</button>` : ""}
			</div>`);
		$list.find(".fk-pick-row").on("click", (e) => {
			const i = items[+$(e.currentTarget).attr("data-index")];
			choose({ item: i.name, item_name: i.item_name, stock: i.stock });
		});
		$list.find(".fk-pick-not-required").on("click", () => choose({ value: __("Not required") }));
		$list.find(".fk-pick-clear").on("click", () => choose({ value: null }));
	};
	dialog.get_field("search").$input.on("input", frappe.utils.debounce(load, 250));
	dialog.show();
	load();
}

function bind_cell(frm, $cell, editable) {
	const line = (frm.doc.lines || []).find((l) => l.name === $cell.attr("data-cdn"));
	if (line) bind_pick(frm, $cell, line, editable);
}

function bind_spec_row(frm, $row, editable) {
	const cdn = $row.attr("data-cdn");
	const line = (frm.doc.lines || []).find((l) => l.name === cdn);
	if (!line) return;
	const cdt = line.doctype;
	const set = (fieldname, value) => {
		if ((line[fieldname] ?? "") === (value ?? "")) return;
		frappe.model.set_value(cdt, cdn, fieldname, value);
		update_spec_counts(frm);
	};
	const control = ($parent, df) => spec_control(editable, $parent, df);
	const show = show_silent;
	bind_pick(frm, $row.find(".fk-spec-main"), line, editable);

	if (line.appliance_details) {
		const fitting = control($row.find(".fk-spec-fitting"), {
			fieldtype: "Select", fieldname: "fitting", options: ["", "Built-in", "Freestanding"],
			change: () => !fitting.__fk_silent && set("fitting", fitting.get_value() || null),
		});
		show(fitting, line.fitting);
		for (const [fieldname, placeholder] of [["model_number", __("Model")], ["energy_rating", __("Rating")]]) {
			const c = control($row.find(fieldname === "model_number" ? ".fk-spec-model" : ".fk-spec-rating"), {
				fieldtype: "Data", fieldname, placeholder,
				change: () => !c.__fk_silent && set(fieldname, (c.get_value() || "").trim()),
			});
			show(c, line[fieldname]);
		}
	}

	// a note on the line: shown under its pick, edited in place
	const $note_text = $row.find(".fk-spec-note-text");
	const $note_input = $row.find(".fk-spec-note-input");
	const edit_note = () => {
		if (!editable) return;
		$row.addClass("fk-note-editing");
		$note_input.val(line.notes || "").trigger("focus");
	};
	$row.find(".fk-spec-add-note").on("click", edit_note);
	$note_text.on("click", edit_note);
	$note_input.on("keydown", (e) => e.key === "Enter" && $note_input.trigger("blur"));
	$note_input.on("blur", () => {
		set("notes", ($note_input.val() || "").trim());
		$note_text.text(line.notes || "");
		$row.removeClass("fk-note-editing").toggleClass("fk-has-note", !!line.notes);
	});

	if (line.kind !== "Attribute") {
		const $qty = $row.find(".fk-spec-qty-wrap");
		const draw_qty = () => {
			$qty.empty();
			if (!has_qty(line)) {
				if (editable) $(`<a class="fk-spec-add-qty">${__("+ Qty")}</a>`).appendTo($qty).on("click", () => {
					set("qty", 1);
					draw_qty();
				});
				return;
			}
			$qty.append(`<span class="fk-spec-times">×</span>`);
			// typed as text so a whole number shows as "19", not "19.000"
			const qty = control($("<div class='fk-spec-qty'>").appendTo($qty), {
				fieldtype: "Data",
				fieldname: "qty",
				change: () => {
					if (qty.__fk_silent) return;
					const typed = (qty.get_value() || "").trim();
					const number = typed === "" ? null : Number(typed);
					if (number !== null && (isNaN(number) || number < 0)) {
						frappe.show_alert({ message: __("Qty must be a number, 0 or more."), indicator: "orange" });
						show(qty, format_qty(line.qty));
						return;
					}
					set("qty", number);
				},
			});
			qty.$input.attr("inputmode", "decimal");
			show(qty, format_qty(line.qty));
			if (line.qty_label) $qty.append(`<span class="fk-spec-qty-label">${frappe.utils.escape_html(line.qty_label)}</span>`);
		};
		draw_qty();
	}

	if (!editable) {
		$row.find(".fk-spec-photo.has-image").on("click", () => view_photo(line.line, line.image));
		return;
	}
	$row.find(".fk-spec-factory").on("click", (e) => {
		set("show_to_factory", line.show_to_factory ? 0 : 1);
		$(e.currentTarget).toggleClass("on", !!line.show_to_factory).text(line.show_to_factory ? "✓" : "");
	});
	const $photo = $row.find(".fk-spec-photo");
	const set_photo = (url) => {
		set("image", url || null);
		draw_photo($photo, url);
	};
	const upload = () => {
		if (frm.is_new()) return frappe.msgprint(__("Save the spec sheet first, then add photos."));
		upload_photos(frm, false, (file) => set_photo(file.file_url));
	};
	$photo.on("click", () => {
		if (!line.image) return upload();
		view_photo(line.line, line.image, { replace: upload, remove: () => set_photo(null) });
	});
	// straight from the sheet's lines: the table's grid has no rows to remove while it's hidden
	$row.find(".fk-spec-remove-btn").on("click", () => {
		frm.doc.lines = frm.doc.lines.filter((l) => l.name !== cdn);
		frm.doc.lines.forEach((l, i) => (l.idx = i + 1));
		frappe.model.clear_doc(cdt, cdn);
		frm.refresh_field("lines");
		frm.dirty();
		render_spec_builder(frm);
	});
}

// drag lines (within a category or into another) and whole categories; the Lines table takes the order
function make_sortable(frm, $builder) {
	if (typeof Sortable === "undefined") return;
	const reorder = () => {
		const by_name = Object.fromEntries((frm.doc.lines || []).map((l) => [l.name, l]));
		const ordered = [];
		$builder.find(".fk-spec-card[data-category]").each((i, card) => {
			const category = $(card).attr("data-category");
			$(card).find("[data-cdn]").each((j, el) => {
				const line = by_name[$(el).attr("data-cdn")];
				if (!line) return;
				line.category = category;
				ordered.push(line);
				delete by_name[line.name];
			});
		});
		// anything not on the layout keeps its place at the end
		ordered.push(...(frm.doc.lines || []).filter((l) => by_name[l.name]));
		ordered.forEach((l, i) => (l.idx = i + 1));
		frm.doc.lines = ordered;
		frm.refresh_field("lines");
		frm.dirty();
		update_spec_counts(frm);
	};
	$builder.find(".fk-spec-lines").each((i, el) => {
		new Sortable(el, { group: "fk-spec-lines", handle: ".fk-spec-drag", animation: 150, onEnd: reorder });
	});
	new Sortable($builder.find(".fk-spec-cards").get(0), {
		handle: ".fk-spec-card-drag", draggable: ".fk-spec-card", animation: 150, onEnd: reorder,
	});
}

// the Notes box under a category, kept in the Category Notes table
function bind_category_notes(frm, $card) {
	const category = $card.attr("data-category");
	const row = () => (frm.doc.category_notes || []).find((n) => n.category === category);
	const $notes = $card.find(".fk-spec-category-notes").val(row()?.notes || "");
	$notes.on("change", () => {
		const text = ($notes.val() || "").trim();
		let note = row();
		if (!note && !text) return;
		if (!note) note = frm.add_child("category_notes", { category });
		if ((note.notes || "") === text) return;
		frappe.model.set_value(note.doctype, note.name, "notes", text);
	});
}

// the sheet's photos: its image attachments, apart from the ones on a line
function render_gallery(frm, $gallery, editable) {
	const on_lines = new Set((frm.doc.lines || []).map((l) => l.image).filter(Boolean));
	const images = (frm.get_docinfo()?.attachments || []).filter(
		(a) => /\.(png|jpe?g|gif|webp|bmp|svg|heic)$/i.test(a.file_url || "") && !on_lines.has(a.file_url)
	);
	const esc = frappe.utils.escape_html;
	$gallery.html(
		images.map((a) => `<div class="fk-spec-thumb" data-url="${esc(a.file_url)}" title="${esc(a.file_name || "")}"><img src="${esc(a.file_url)}" alt=""></div>`).join("") +
			(editable ? `<div class="fk-spec-thumb fk-spec-thumb-add">${__("+ Add photos")}</div>` : "") +
			(!images.length && !editable ? `<div class="text-muted">${__("No photos.")}</div>` : "")
	);
	$gallery.find(".fk-spec-thumb[data-url]").on("click", (e) => {
		const url = $(e.currentTarget).attr("data-url");
		const file = images.find((a) => a.file_url === url);
		view_photo(file?.file_name || __("Photo"), url, editable && file ? {
			remove: () => frm.attachments.remove_attachment(file.name, () => render_spec_builder(frm)),
		} : {});
	});
	$gallery.find(".fk-spec-thumb-add").on("click", () => {
		if (frm.is_new()) return frappe.msgprint(__("Save the spec sheet first, then add photos."));
		// Frappe adds the upload to the sheet's attachments straight away, so the gallery can redraw
		upload_photos(frm, true, () => render_spec_builder(frm));
	});
}

// upload images to the sheet (several at once for the Photos section)
function upload_photos(frm, multiple, on_success) {
	new frappe.ui.FileUploader({
		doctype: frm.doctype,
		docname: frm.doc.name,
		allow_multiple: multiple,
		restrictions: { allowed_file_types: ["image/*"] },
		on_success: (file) => {
			frm.attachments?.attachment_uploaded?.(file);
			on_success(file);
		},
	});
}

// a photo, large, with Replace / Remove where they apply
function view_photo(title, url, actions = {}) {
	const dialog = new frappe.ui.Dialog({
		title: title || __("Photo"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "photo",
			options: `<div style="text-align:center;"><img src="${frappe.utils.escape_html(url)}" style="max-width:100%;max-height:70vh;" alt=""></div>
				<div style="text-align:center;margin-top:8px;"><a href="${frappe.utils.escape_html(url)}" target="_blank" rel="noopener">${__("Open full size")}</a></div>` }],
	});
	if (actions.replace) dialog.set_primary_action(__("Replace"), () => { dialog.hide(); actions.replace(); });
	if (actions.remove) dialog.set_secondary_action_label(__("Remove")), dialog.set_secondary_action(() => { dialog.hide(); actions.remove(); });
	dialog.show();
}

function format_qty(value) {
	return value ? String(flt(value)) : "";
}

// "4 / 6" per category and "11 of 40 lines filled" at the top
function update_spec_counts(frm) {
	const $wrapper = frm.get_field("specification_builder")?.$wrapper;
	if (!$wrapper) return;
	const lines = frm.doc.lines || [];
	$wrapper.find(".fk-spec-card[data-category]").each((i, el) => {
		const category = $(el).attr("data-category");
		const in_category = lines.filter((l) => (l.category || __("Other")) === category);
		$(el).find(".fk-spec-count").text(in_category.length ? `${in_category.filter(is_filled).length} / ${in_category.length}` : "");
	});
	$wrapper.find(".fk-spec-progress").text(lines.length ? __("{0} of {1} lines filled", [lines.filter(is_filled).length, lines.length]) : "");
}

// a new line at the end of its category, then the layout redrawn
function add_line(frm, category, values) {
	const row = frappe.model.add_child(frm.doc, "Spec Sheet Line", "lines");
	Object.assign(row, { show_to_factory: 1, applies_to: "All" }, values, { category });
	const lines = frm.doc.lines;
	lines.splice(lines.indexOf(row), 1);
	let at = lines.length;
	for (let i = lines.length - 1; i >= 0; i--) {
		if (lines[i].category === row.category) {
			at = i + 1;
			break;
		}
	}
	lines.splice(at, 0, row);
	lines.forEach((l, i) => (l.idx = i + 1));
	frm.refresh_field("lines");
	frm.dirty();
	render_spec_builder(frm);
}

// a new line in a category (or a new category, when none is given)
function add_line_dialog(frm, category) {
	const kind_options = frappe.meta.get_docfield("Spec Sheet Line", "kind").options;
	const other = category === OTHER_ITEMS;
	const dialog = new frappe.ui.Dialog({
		title: other ? __("Add an item for this site") : category ? __("Add a line to {0}", [category]) : __("Add a category"),
		fields: [
			...(category ? [] : [{ fieldname: "category", fieldtype: "Data", label: __("Category"), reqd: 1 }]),
			{ fieldname: "line", fieldtype: "Data", label: other ? __("Item") : __("Line"), reqd: 1,
				description: other ? __("e.g. Bench seat. Other sites' spec sheets offer it once it's here.") : __("e.g. Painted shelves") },
			{ fieldname: "kind", fieldtype: "Select", label: __("Kind"), options: kind_options, default: other ? "Goods for Resale" : "Material" },
			{ fieldname: "picks_from_type", fieldtype: "Select", label: __("Picks From Type"), options: "\nItem Group\nSpec Group",
				depends_on: "eval:doc.kind!='Attribute'" },
			{ fieldname: "picks_from", fieldtype: "Dynamic Link", label: __("Picks From"), options: "picks_from_type",
				depends_on: "eval:doc.kind!='Attribute' && doc.picks_from_type",
				description: __("Leave empty to type what the spec says instead") },
			{ fieldname: "attribute_type", fieldtype: "Select", label: __("Attribute Type"), options: "\nText\nYes/No", depends_on: "eval:doc.kind=='Attribute'" },
			{ fieldname: "qty_label", fieldtype: "Data", label: __("Quantity Label"), depends_on: "eval:doc.kind!='Attribute'", description: __("e.g. per kitchen") },
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			if (values.kind === "Attribute" && !values.attribute_type) values.attribute_type = "Text";
			const name = category || values.category.trim();
			delete values.category;
			dialog.hide();
			add_line(frm, name, values);
		},
	});
	dialog.show();
}

const SPEC_BUILDER_STYLE = `
	<style>
		.fk-spec-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: var(--margin-sm); }
		.fk-spec-progress { color: var(--text-muted); font-size: var(--text-sm); }
		.fk-spec-drag { cursor: grab; color: var(--gray-400); margin-right: 8px; letter-spacing: -2px; user-select: none; opacity: 0; }
		.fk-spec-row:hover .fk-spec-drag, .fk-spec-head:hover .fk-spec-drag { opacity: 1; }
		.fk-spec-lines { min-height: 8px; }
		.sortable-ghost { opacity: 0.4; background: var(--subtle-accent); }
		.fk-spec-empty { padding: 40px 20px; text-align: center; color: var(--text-muted); border: 1px dashed var(--border-color); border-radius: var(--border-radius-md); }
		.fk-spec-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); background: var(--fg-color); margin-bottom: var(--margin-lg); overflow: hidden; }
		.fk-spec-head { display: flex; justify-content: space-between; align-items: baseline; padding: 10px 14px; background: var(--subtle-fg); border-bottom: 1px solid var(--border-color); font-weight: var(--weight-semibold); color: var(--heading-color); }
		.fk-spec-count { font-size: var(--text-sm); font-weight: var(--weight-regular); color: var(--text-muted); margin-left: 6px; }
		.fk-spec-head-cols { display: flex; gap: 16px; font-size: var(--text-sm); font-weight: var(--weight-regular); color: var(--text-muted); }
		.fk-spec-head-factory { font-size: var(--text-sm); font-weight: var(--weight-regular); color: var(--text-muted); }
		.fk-spec-warn { color: var(--orange-600, #c2410c); }
		.fk-spec-pick-line { display: flex; align-items: center; gap: 6px; flex: 1 1 220px; max-width: 480px; min-width: 180px; }
		.fk-spec-pick-line .fk-spec-pick { flex: 1 1 auto; max-width: none; min-width: 0; }
		.fk-spec-cell .fk-spec-pick-line { flex: none; max-width: none; min-width: 0; }
		/* the cell stacks its pick over its code, so the pick's row sizing (flex 220px) would be its height */
		.fk-spec-cell > .fk-spec-pick { flex: none; max-width: none; min-width: 0; }
		.fk-spec-search-btn { flex: none; padding: 4px 8px; }
		/* an appliance's fitting, model number and energy rating, under its pick */
		.fk-spec-appl-fields { flex-basis: 100%; display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr) 84px; gap: 4px 10px; max-width: 480px; padding: 2px 0 4px; }
		.fk-spec-appl-field { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
		.fk-spec-appl-field .frappe-control.form-group { margin-bottom: 0; }
		.fk-spec-appl-label { font-size: var(--text-xs); color: var(--text-muted); }
		/* the door grid: a row per position, a column per line */
		.fk-spec-grid-row { display: grid; grid-template-columns: 180px repeat(var(--fk-grid-cols), minmax(0, 1fr)); column-gap: 16px; align-items: center; padding: 6px 14px; border-bottom: 1px solid var(--border-color); }
		.fk-spec-grid-head { font-size: var(--text-sm); color: var(--text-muted); }
		.fk-spec-grid-head > span:first-child { color: var(--text-color); font-weight: var(--weight-medium); }
		.fk-spec-cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
		.fk-spec-cell .frappe-control.form-group { margin-bottom: 0; }
		.fk-spec-cell .fk-spec-code { white-space: normal; }
		.fk-spec-cell .fk-spec-code:empty { display: none; }
		.fk-spec-cell-label { display: none; }
		.fk-spec-empty-pick.fk-spec-cell input, .fk-spec-empty-pick.fk-spec-cell select { background: var(--yellow-50, #fffbeb); box-shadow: inset 0 0 0 1px var(--yellow-400, #f5c451); }
		.fk-spec-other-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
		.fk-spec-other-label { color: var(--text-muted); font-size: var(--text-sm); margin-left: 4px; }
		.fk-spec-line-note { flex-basis: 100%; display: none; }
		.fk-has-note .fk-spec-line-note, .fk-note-editing .fk-spec-line-note { display: block; }
		.fk-spec-note-text { font-size: var(--text-sm); color: var(--text-muted); cursor: text; white-space: pre-wrap; }
		.fk-spec-note-input { display: none; font-size: var(--text-sm) !important; max-width: 440px; }
		.fk-note-editing .fk-spec-note-text { display: none; }
		.fk-note-editing .fk-spec-note-input { display: block; }
		.fk-spec-add-note { font-size: var(--text-sm); color: var(--text-muted); cursor: pointer; opacity: 0; white-space: nowrap; }
		.fk-spec-row:hover .fk-spec-add-note { opacity: 1; }
		.fk-has-note .fk-spec-add-note { display: none; }
		.fk-spec-row, .fk-spec-notes-row { display: grid; grid-template-columns: 180px minmax(0, 1fr) 130px 110px; column-gap: 16px; align-items: center; padding: 6px 14px; border-bottom: 1px solid var(--border-color); }
		.fk-spec-notes-row { grid-template-columns: 180px minmax(0, 640px); align-items: start; padding: 10px 14px; }
		.fk-spec-label { color: var(--text-color); font-size: var(--text-md); }
		.fk-spec-main { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-width: 0; }
		.fk-spec-pick { flex: 1 1 220px; max-width: 440px; min-width: 180px; }
		.fk-spec-main .frappe-control.form-group { margin-bottom: 0; }
		.fk-spec-pick .awesomplete > ul { min-width: 360px !important; }
		.fk-spec-empty-pick .fk-spec-pick input, .fk-spec-empty-pick .fk-spec-pick select { background: var(--yellow-50, #fffbeb); box-shadow: inset 0 0 0 1px var(--yellow-400, #f5c451); }
		.fk-spec-qty-wrap { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
		.fk-spec-times { color: var(--text-muted); }
		.fk-spec-qty { width: 60px; }
		.fk-spec-qty-label, .fk-spec-code { font-size: var(--text-sm); color: var(--text-muted); white-space: nowrap; }
		.fk-spec-add-qty { font-size: var(--text-sm); color: var(--text-muted); cursor: pointer; opacity: 0; }
		.fk-spec-row:hover .fk-spec-add-qty { opacity: 1; }
		.fk-spec-photo { width: 130px; height: 56px; border: 1px dashed var(--border-color); border-radius: var(--border-radius); display: flex; align-items: center; justify-content: center; cursor: pointer; overflow: hidden; color: var(--text-muted); font-size: var(--text-sm); }
		.fk-spec-photo.has-image { border-style: solid; }
		.fk-spec-photo img { max-width: 100%; max-height: 100%; object-fit: contain; }
		.fk-spec-photo:hover { border-color: var(--primary-color); color: var(--primary-color); }
		.fk-spec-gallery { display: flex; flex-wrap: wrap; gap: 10px; padding: 12px 14px; }
		.fk-spec-thumb { width: 140px; height: 100px; border: 1px solid var(--border-color); border-radius: var(--border-radius); overflow: hidden; display: flex; align-items: center; justify-content: center; cursor: pointer; background: var(--subtle-fg); }
		.fk-spec-thumb img { width: 100%; height: 100%; object-fit: cover; }
		.fk-spec-thumb-add { border-style: dashed; color: var(--text-muted); font-size: var(--text-sm); background: transparent; }
		.fk-spec-thumb-add:hover { border-color: var(--primary-color); color: var(--primary-color); }
		.fk-spec-factory { text-align: center; font-size: 18px; color: var(--green-600, #16a34a); cursor: pointer; min-height: 24px; }
		.fk-spec-factory:not(.on)::after { content: "–"; color: var(--gray-400); }
		.fk-spec-btn { width: 26px; height: 26px; padding: 0; border: none; border-radius: var(--border-radius); background: transparent; color: var(--text-muted); display: flex; align-items: center; justify-content: center; opacity: 0; transition: opacity 0.15s; flex: none; }
		.fk-spec-row:hover .fk-spec-btn, .fk-spec-btn:focus-visible { opacity: 1; }
		.fk-spec-btn:hover { background: var(--fg-hover-color); color: var(--text-color); }
		@media (hover: none) { .fk-spec-btn, .fk-spec-add-qty, .fk-spec-drag, .fk-spec-add-note { opacity: 1; } }
		.fk-spec-card-foot { padding: 8px 14px; background: var(--subtle-fg); }
		.fk-spec-add-category { margin: var(--margin-sm) 0 var(--margin-lg); }
		/* narrow form (small window, or the sidebar open): the line's name above its pick */
		.fk-spec { container-type: inline-size; }
		@container (max-width: 760px) {
			.fk-spec-row { grid-template-columns: minmax(0, 1fr) 96px 36px; row-gap: 6px; column-gap: 10px; }
			.fk-spec-grid-row { grid-template-columns: minmax(0, 1fr); row-gap: 6px; }
			.fk-spec-grid-row > .fk-spec-label { font-weight: var(--weight-medium); }
			.fk-spec-grid-head, .fk-spec-cell-none { display: none; }
			.fk-spec-cell { display: grid; grid-template-columns: 90px minmax(0, 1fr); align-items: center; gap: 4px 8px; }
			.fk-spec-cell .fk-spec-code { grid-column: 2; }
			.fk-spec-cell-label { display: block; font-size: var(--text-sm); color: var(--text-muted); }
			.fk-spec-row > .fk-spec-label { grid-column: 1 / -1; font-weight: var(--weight-medium); }
			.fk-spec-photo { width: 96px; height: 48px; }
			.fk-spec-pick { max-width: none; }
			.fk-spec-notes-row { grid-template-columns: 1fr; row-gap: 6px; }
			.fk-spec-head-factory { display: none; }
		}
	</style>
`;
