// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

const SPEC_SHEET_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_sheet.spec_sheet";
const SPEC_TEMPLATE_METHOD = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_template.spec_template";

frappe.ui.form.on("Spec Sheet", {
	setup(frm) {
		frm.set_query("spec_template", () => ({ filters: { disabled: 0 } }));
		// a line's Item comes from its Item Group (or a group under it)
		frm.set_query("item", "lines", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			const filters = { disabled: 0 };
			if (row.item_group) filters.item_group = ["descendants of (inclusive)", row.item_group];
			return { filters };
		});
		// the plan's own unit types
		frm.set_query("unit_type", "unit_types", () => ({ filters: { pre_production_plan: frm.doc.pre_production_plan || "" } }));
		frm.get_docfield("unit_types", "unit_type").get_route_options_for_new_doc = (field) => ({ pre_production_plan: frm.doc.pre_production_plan, unit_type_name: field.get_label_value() });
	},

	refresh(frm) {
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
	item_group(frm, cdt, cdn) {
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

frappe.ui.form.on("Spec Sheet Change", {
	changes_add(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "changed_by", frappe.session.user);
	},
});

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
// from the line's group, or what the spec says), a quantity where there is one, a photo and whether
// the factory sees it, and the category's notes at the bottom. Every edit goes into the Lines and
// Category Notes tables, which stay the record (Edit as Table shows them).

const SPEC_TABLE_SETTING = "fk_spec_as_table";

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
		if (!by_category[category]) {
			by_category[category] = [];
			categories.push(category);
		}
		by_category[category].push(line);
	}
	// the picked Items' names, so a pick reads "MT507 Brush Nickel", with its code beside it
	const codes = [...new Set(lines.map((l) => l.item).filter(Boolean))];
	if (codes.length) {
		const items = await frappe.db.get_list("Item", { filters: { name: ["in", codes] }, fields: ["name", "item_name"], limit: codes.length });
		items.forEach((i) => frappe.utils.add_link_title("Item", i.name, i.item_name));
	}
	if (frm.__fk_spec_render !== render_id) return;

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
						${by_category[category].some((l) => l.appliance_details) ? `<span class="fk-spec-col-model">${__("Model number")}</span><span class="fk-spec-col-rating">${__("Energy rating")}</span>` : ""}
						<span class="fk-spec-head-factory">${__("Shown to factory")}</span>
					</span>
				</div>
				<div class="fk-spec-lines">${by_category[category].map((line) => spec_row_html(line, editable)).join("")}</div>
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
	$builder.find(".fk-spec-card").each((i, el) => bind_category_notes(frm, $(el)));
	$builder.find(".fk-spec-add-line").on("click", (e) => add_line_dialog(frm, $(e.currentTarget).attr("data-category")));
	$builder.find(".fk-spec-add-category-btn").on("click", () => add_line_dialog(frm, null));
	if (editable) make_sortable(frm, $builder);
	render_gallery(frm, $builder.find(".fk-spec-gallery"), editable);
	field.$wrapper.empty().append($builder);
	update_spec_counts(frm);
}

function spec_row_html(line, editable) {
	const esc = frappe.utils.escape_html;
	const image = line.image
		? `<img src="${esc(line.image)}" alt="">`
		: editable ? `<span class="fk-spec-photo-add">${__("+ Add photo")}</span>` : "";
	return `
		<div class="fk-spec-row${line.appliance_details ? " fk-spec-appliance" : ""}${line.notes ? " fk-has-note" : ""}" data-cdn="${esc(line.name)}">
			<div class="fk-spec-label" title="${esc(line.item_group ? __("Picks from {0}", [line.item_group]) : "")}">${editable ? `<span class="fk-spec-drag" title="${__("Drag to move")}">⋮⋮</span>` : ""}${esc(line.line || "")}</div>
			<div class="fk-spec-main">
				<div class="fk-spec-pick"></div>
				<div class="fk-spec-qty-wrap"></div>
				<div class="fk-spec-code"></div>
				${editable ? `<a class="fk-spec-add-note">${__("+ Note")}</a>
					<button type="button" class="fk-spec-btn fk-spec-remove-btn" title="${__("Remove line")}">${frappe.utils.icon("close", "sm")}</button>` : ""}
				<div class="fk-spec-line-note">
					<div class="fk-spec-note-text" title="${editable ? __("Click to edit") : ""}">${esc(line.notes || "")}</div>
					<input class="form-control fk-spec-note-input" type="text" placeholder="${__("A note on this line")}">
				</div>
			</div>
			${line.appliance_details
				? `<div class="fk-spec-model"></div><div class="fk-spec-rating"></div>`
				: `<div class="fk-spec-photo${line.image ? " has-image" : ""}" title="${line.image ? __("Click to view") : editable ? __("Click to add a photo") : ""}">${image}</div>`}
			<div class="fk-spec-factory${line.show_to_factory ? " on" : ""}" title="${editable ? __("Click to change") : ""}">${line.show_to_factory ? "✓" : ""}</div>
		</div>`;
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
		show_pick_state();
	};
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
	// a value from the sheet, set without running the control's change handler
	const show = (c, value) => {
		c.__fk_silent = true;
		return Promise.resolve(c.set_value(value ?? "")).finally(() => (c.__fk_silent = false));
	};
	const $code = $row.find(".fk-spec-code");
	const show_code = () => {
		const name = line.item && frappe.utils.get_link_title("Item", line.item);
		$code.text(line.item && name && name !== line.item ? __("Code {0}", [line.item]) : "");
	};
	// an empty pick is highlighted until it's chosen
	const show_pick_state = () => $row.toggleClass("fk-spec-empty-pick", !is_filled(line) && line.kind !== "Attribute");

	const $pick = $row.find(".fk-spec-pick");
	if (line.kind === "Attribute" && line.attribute_type === "Yes/No") {
		const yes_no = control($pick, { fieldtype: "Select", fieldname: "value", options: ["", "Yes", "No"],
			change: () => !yes_no.__fk_silent && set("value", yes_no.get_value()) });
		show(yes_no, line.value);
	} else if (line.item_group) {
		// the Item, from the line's group
		const item = control($pick, {
			fieldtype: "Link",
			fieldname: "item",
			options: "Item",
			placeholder: line.value ? line.value : __("Pick one..."),
			get_query: () => ({ filters: { disabled: 0, item_group: ["descendants of (inclusive)", line.item_group] } }),
			change: async () => {
				if (item.__fk_silent) return;
				const code = item.get_value() || null;
				set("item", code);
				// picking from the dropdown caches the code itself as the Item's title (Items have no
				// title field), so the name is put back and the pick shown by it, as the others are
				if (code) {
					const name = (await frappe.db.get_value("Item", code, "item_name")).message?.item_name;
					if (name) {
						frappe.utils.add_link_title("Item", code, name);
						item.set_formatted_input(code);
					}
				}
				show_code();
			},
		});
		item.is_title_link = () => true;
		show(item, line.item).then(show_code);
	} else {
		const text = control($pick, { fieldtype: "Data", fieldname: "value", placeholder: __("Pick one..."),
			change: () => !text.__fk_silent && set("value", text.get_value()) });
		show(text, line.value);
	}

	if (line.appliance_details) {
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
	show_pick_state();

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
		$builder.find(".fk-spec-cards .fk-spec-card").each((i, card) => {
			const category = $(card).attr("data-category");
			$(card).find(".fk-spec-row").each((j, row) => {
				const line = by_name[$(row).attr("data-cdn")];
				if (!line) return;
				line.category = category;
				ordered.push(line);
			});
		});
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
	$wrapper.find(".fk-spec-card").each((i, el) => {
		const category = $(el).attr("data-category");
		const in_category = lines.filter((l) => (l.category || __("Other")) === category);
		$(el).find(".fk-spec-count").text(`${in_category.filter(is_filled).length} / ${in_category.length}`);
	});
	$wrapper.find(".fk-spec-progress").text(lines.length ? __("{0} of {1} lines filled", [lines.filter(is_filled).length, lines.length]) : "");
}

// a new line in a category (or a new category, when none is given)
function add_line_dialog(frm, category) {
	const kind_options = frappe.meta.get_docfield("Spec Sheet Line", "kind").options;
	const dialog = new frappe.ui.Dialog({
		title: category ? __("Add a line to {0}", [category]) : __("Add a category"),
		fields: [
			...(category ? [] : [{ fieldname: "category", fieldtype: "Data", label: __("Category"), reqd: 1 }]),
			{ fieldname: "line", fieldtype: "Data", label: __("Line"), reqd: 1, description: __("e.g. Painted shelves") },
			{ fieldname: "kind", fieldtype: "Select", label: __("Kind"), options: kind_options, default: "Material" },
			{ fieldname: "item_group", fieldtype: "Link", label: __("Picks From"), options: "Item Group", depends_on: "eval:doc.kind!='Attribute'",
				description: __("Leave empty to type what the spec says instead") },
			{ fieldname: "attribute_type", fieldtype: "Select", label: __("Attribute Type"), options: "\nText\nYes/No", depends_on: "eval:doc.kind=='Attribute'" },
			{ fieldname: "qty_label", fieldtype: "Data", label: __("Quantity Label"), depends_on: "eval:doc.kind!='Attribute'", description: __("e.g. per kitchen") },
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			if (values.kind === "Attribute" && !values.attribute_type) values.attribute_type = "Text";
			const row = frappe.model.add_child(frm.doc, "Spec Sheet Line", "lines");
			Object.assign(row, { category: category || values.category.trim(), show_to_factory: 1, applies_to: "All" }, values);
			// a new line goes after the last one of its category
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
			dialog.hide();
			render_spec_builder(frm);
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
		.fk-spec-col-model { width: 150px; }
		.fk-spec-col-rating { width: 80px; }
		.fk-spec-head-factory { font-size: var(--text-sm); font-weight: var(--weight-regular); color: var(--text-muted); }
		.fk-spec-row.fk-spec-appliance { grid-template-columns: 180px minmax(0, 1fr) 150px 80px 110px; }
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
			.fk-spec-row.fk-spec-appliance { grid-template-columns: minmax(0, 1fr) 110px 60px 36px; }
			.fk-spec-col-model, .fk-spec-col-rating { display: none; }
			.fk-spec-row > .fk-spec-label { grid-column: 1 / -1; font-weight: var(--weight-medium); }
			.fk-spec-photo { width: 96px; height: 48px; }
			.fk-spec-pick { max-width: none; }
			.fk-spec-notes-row { grid-template-columns: 1fr; row-gap: 6px; }
			.fk-spec-head-factory { display: none; }
		}
	</style>
`;
