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
	},

	refresh(frm) {
		if (frm.doc.pre_production_plan) {
			frm.add_custom_button(__("Pre Production Plan"), () => frappe.set_route("Form", "Pre Production Plan", frm.doc.pre_production_plan), __("View"));
		}
		// the grid keeps one button per label, so adding it on every refresh is fine
		frm.fields_dict.unit_types.grid.add_custom_button(__("Add the Plan's Apt Types"), () => {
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
		},
	});
}

frappe.ui.form.on("Spec Sheet Line", {
	item_group(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.item) frappe.model.set_value(cdt, cdn, "item", null);
	},
});

frappe.ui.form.on("Spec Sheet Change", {
	changes_add(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "changed_by", frappe.session.user);
	},
});

// add the plan's apartment types that no other spec sheet has
function add_plan_unit_types(frm) {
	frappe.call({
		method: `${SPEC_SHEET_METHOD}.get_unit_types`,
		args: { plan: frm.doc.pre_production_plan, sheet: frm.is_new() ? null : frm.doc.name },
		callback: (r) => {
			const have = new Set((frm.doc.unit_types || []).map((t) => (t.unit_type || "").toUpperCase()));
			const free = (r.message || []).filter((t) => !t.spec_sheet && !have.has(t.unit_type.toUpperCase()));
			if (!free.length) {
				return frappe.show_alert({
					message: (r.message || []).length
						? __("All the plan's apartment types are on a spec sheet already.")
						: __("The plan has no apartment types yet: add its Units first, or type the types in."),
					indicator: "orange",
				});
			}
			free.forEach((t) => frm.add_child("unit_types", { unit_type: t.unit_type, units: t.units }));
			frm.refresh_field("unit_types");
			frappe.show_alert({ message: __("Added {0} apartment types.", [free.length]), indicator: "green" });
		},
	});
}
