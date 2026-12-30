// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// The "material used" form, made for a phone: one card per item with big − / + buttons and a number box
// (no grid to scroll sideways), "Same as planned" in one tap, and "Add another item" with an item search.
// Full screen on a phone, a normal dialog on a laptop. Used by My Tasks (finishing Cut / Edge / Drill) and the
// Assembly scan page (a cabinet scanned).
//
// fitzgerald_kitchens.material_sheet.open({
//   title, intro,
//   lines: [{ item_code, item_name, planned, qty, uom }],   // planned is optional (shown as a hint)
//   primary_label,
//   on_submit(materials)                                    // [{ item_code, qty }] with qty > 0 only
// })

frappe.provide("fitzgerald_kitchens.material_sheet");

fitzgerald_kitchens.material_sheet.open = function (opts) {
	add_material_sheet_style();
	const esc = frappe.utils.escape_html;
	const rows = (opts.lines || []).map((l) => ({
		item_code: l.item_code,
		item_name: l.item_name || l.item_code,
		planned: l.planned != null ? flt(l.planned) : null,
		qty: flt(l.qty),
		uom: l.uom || "",
		added: false,
	}));

	const dialog = new frappe.ui.Dialog({
		title: opts.title || __("Material used"),
		fields: [{ fieldtype: "HTML", fieldname: "sheet" }],
		primary_action_label: opts.primary_label || __("Save"),
		primary_action: () => {
			const materials = rows.filter((r) => r.item_code && flt(r.qty) > 0).map((r) => ({ item_code: r.item_code, qty: flt(r.qty) }));
			dialog.hide();
			opts.on_submit && opts.on_submit(materials);
		},
	});
	dialog.$wrapper.addClass("fk-mat-dialog");
	const $sheet = $(`
		<div class="fk-mat">
			${opts.intro ? `<div class="fk-mat-intro">${esc(opts.intro)}</div>` : ""}
			<div class="fk-mat-tools"></div>
			<div class="fk-mat-list"></div>
			<div class="fk-mat-add">
				<button type="button" class="btn btn-default btn-block fk-mat-add-btn">+ ${__("Add another item")}</button>
				<div class="fk-mat-add-field" style="display:none"></div>
			</div>
			<div class="fk-mat-summary text-muted"></div>
		</div>`).appendTo(dialog.fields_dict.sheet.$wrapper);

	const fmt = (n) => {
		const v = flt(n, 3);
		return Number.isInteger(v) ? String(v) : String(v);
	};

	const render = () => {
		const has_planned = rows.some((r) => r.planned);
		$sheet.find(".fk-mat-tools").html(
			has_planned ? `<button type="button" class="btn btn-xs btn-default fk-mat-all-planned">${__("All as planned")}</button>` : ""
		);
		const $list = $sheet.find(".fk-mat-list").empty();
		if (!rows.length) {
			$list.html(`<div class="fk-mat-empty text-muted">${__("Nothing planned for this step. Add what you used, or save with nothing.")}</div>`);
		}
		rows.forEach((r, i) => {
			const used = flt(r.qty) > 0;
			$list.append(`
				<div class="fk-mat-card ${used ? "is-used" : ""}" data-i="${i}">
					<div class="fk-mat-head">
						<div class="fk-mat-name">${esc(r.item_name)}</div>
						${r.added ? `<button type="button" class="btn btn-link fk-mat-remove" aria-label="${__("Remove")}">✕</button>` : ""}
					</div>
					<div class="fk-mat-sub">
						<span class="fk-mat-code">${esc(r.item_code)}</span>
						${r.planned ? `<button type="button" class="fk-mat-planned">${__("Planned")} ${fmt(r.planned)} ${esc(r.uom)} · ${__("use this")}</button>` : ""}
					</div>
					<div class="fk-mat-stepper">
						<button type="button" class="btn fk-mat-minus" aria-label="${__("Less")}">−</button>
						<input type="number" class="form-control fk-mat-qty" inputmode="decimal" min="0" step="any" value="${fmt(r.qty)}">
						<button type="button" class="btn fk-mat-plus" aria-label="${__("More")}">+</button>
						<span class="fk-mat-uom">${esc(r.uom)}</span>
					</div>
				</div>`);
		});
		const used = rows.filter((r) => flt(r.qty) > 0).length;
		$sheet.find(".fk-mat-summary").text(used ? __("{0} of {1} items used", [used, rows.length]) : __("Nothing entered yet"));
	};

	const set_qty = (i, qty) => {
		rows[i].qty = Math.max(0, flt(qty, 3));
		const $card = $sheet.find(`.fk-mat-card[data-i="${i}"]`);
		$card.toggleClass("is-used", rows[i].qty > 0);
		const $input = $card.find(".fk-mat-qty");
		if (flt($input.val()) !== rows[i].qty) {
			$input.val(fmt(rows[i].qty));
		}
		const used = rows.filter((r) => flt(r.qty) > 0).length;
		$sheet.find(".fk-mat-summary").text(used ? __("{0} of {1} items used", [used, rows.length]) : __("Nothing entered yet"));
	};

	$sheet.on("click", ".fk-mat-plus, .fk-mat-minus", function () {
		const i = cint($(this).closest(".fk-mat-card").data("i"));
		set_qty(i, flt(rows[i].qty) + ($(this).hasClass("fk-mat-plus") ? 1 : -1));
	});
	$sheet.on("input change", ".fk-mat-qty", function () {
		set_qty(cint($(this).closest(".fk-mat-card").data("i")), $(this).val());
	});
	$sheet.on("focus", ".fk-mat-qty", function () {
		this.select();
	});
	$sheet.on("click", ".fk-mat-planned", function () {
		const i = cint($(this).closest(".fk-mat-card").data("i"));
		set_qty(i, rows[i].planned);
	});
	$sheet.on("click", ".fk-mat-all-planned", () => {
		rows.forEach((r, i) => r.planned && set_qty(i, r.planned));
	});
	$sheet.on("click", ".fk-mat-remove", function () {
		rows.splice(cint($(this).closest(".fk-mat-card").data("i")), 1);
		render();
	});

	// another item: a search box; picking one adds its card at 1
	let picker = null;
	$sheet.find(".fk-mat-add-btn").on("click", function () {
		$(this).hide();
		const $field = $sheet.find(".fk-mat-add-field").show();
		if (!picker) {
			picker = frappe.ui.form.make_control({
				parent: $field,
				df: {
					fieldtype: "Link",
					options: "Item",
					fieldname: "fk_mat_item",
					placeholder: __("Search an item"),
					get_query: () => ({ filters: { is_stock_item: 1, disabled: 0 } }),
					change: () => {
						const code = picker.get_value();
						if (!code) {
							return;
						}
						const existing = rows.findIndex((r) => r.item_code === code);
						picker.set_value("");
						$field.hide();
						$sheet.find(".fk-mat-add-btn").show();
						if (existing >= 0) {
							set_qty(existing, flt(rows[existing].qty) + 1);
							return;
						}
						frappe.db.get_value("Item", code, ["item_name", "stock_uom"]).then((r) => {
							const v = r.message || {};
							rows.push({ item_code: code, item_name: v.item_name || code, planned: null, qty: 1, uom: v.stock_uom || "", added: true });
							render();
						});
					},
				},
				render_input: true,
			});
		}
		setTimeout(() => {
			picker.$input && picker.$input.focus();
			$field[0].scrollIntoView({ block: "start", behavior: "smooth" });
		}, 50);
	});

	render();
	dialog.show();
	return dialog;
};

function add_material_sheet_style() {
	if (document.getElementById("fk-material-sheet-style")) {
		return;
	}
	const css = `
		.fk-mat-intro { color: var(--text-muted); font-size: 13px; margin-bottom: 10px; }
		.fk-mat-tools { display: flex; justify-content: flex-end; margin-bottom: 8px; }
		.fk-mat-list { display: flex; flex-direction: column; gap: 10px; }
		.fk-mat-card { border: 1px solid var(--border-color); border-radius: 12px; padding: 12px; background: var(--card-bg, #fff); }
		.fk-mat-card.is-used { border-color: var(--green-400, #48bb78); background: var(--green-50, #f0fff4); }
		.fk-mat-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
		.fk-mat-name { font-weight: 600; font-size: 15px; line-height: 1.3; }
		.fk-mat-remove { padding: 0 4px; color: var(--text-muted); font-size: 16px; }
		.fk-mat-sub { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 4px 0 10px; font-size: 12px; color: var(--text-muted); }
		.fk-mat-planned { border: 1px dashed var(--gray-400); border-radius: 999px; background: transparent; padding: 2px 10px; font-size: 12px; color: var(--text-color); }
		.fk-mat-stepper { display: flex; align-items: center; gap: 8px; }
		.fk-mat-stepper .btn { width: 48px; height: 48px; border-radius: 12px; font-size: 24px; line-height: 1; padding: 0; background: var(--control-bg); }
		.fk-mat-qty.form-control { height: 48px; width: 90px; text-align: center; font-size: 20px; font-weight: 600; border-radius: 12px; }
		.fk-mat-uom { color: var(--text-muted); font-size: 13px; min-width: 36px; }
		.fk-mat-add { margin-top: 12px; padding-bottom: 4px; }
		.fk-mat-add-field .awesomplete > ul { position: static; max-height: 220px; overflow-y: auto; }
		.fk-mat-add-btn { height: 44px; border-radius: 12px; border-style: dashed; }
		.fk-mat-summary { margin-top: 10px; font-size: 12px; text-align: center; }
		.fk-mat-empty { padding: 16px; text-align: center; }
		@media (max-width: 576px) {
			.fk-mat-dialog .modal-dialog { margin: 0; max-width: 100%; height: 100%; }
			.fk-mat-dialog .modal-content { min-height: 100%; border-radius: 0; display: flex; flex-direction: column; }
			.fk-mat-dialog .modal-body { flex: 1; overflow-y: auto; }
			.fk-mat-dialog .modal-footer { position: sticky; bottom: 0; background: var(--modal-bg, #fff); }
			.fk-mat-dialog .modal-footer .standard-actions { width: 100%; }
			.fk-mat-dialog .modal-footer .btn-modal-primary { width: 100%; height: 48px; font-size: 16px; border-radius: 12px; justify-content: center; }
		}`;
	$("<style>").attr("id", "fk-material-sheet-style").text(css).appendTo("head");
}
