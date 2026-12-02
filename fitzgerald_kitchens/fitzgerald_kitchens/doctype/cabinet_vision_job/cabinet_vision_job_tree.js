// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// The Cabinet Vision Browser: /app/cabinet-vision-job/view/tree
// Job → Room → Base / Wall / Tall … → Cabinet → Parts by material / Doors / Drawers / Accessories,
// with the clicked node's details on the right.

const CV_BROWSER = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_browser";
const cv_esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
const cv_num = (v, dp = 0) => (v == null || v === "" ? "" : format_number(v, null, dp));

frappe.treeview_settings["Cabinet Vision Job"] = {
	get_tree_nodes: `${CV_BROWSER}.get_children`,
	filters: [
		{
			fieldname: "job",
			fieldtype: "Link",
			options: "Cabinet Vision Job",
			label: __("Job"),
			// the tree rebuilds itself on change; refresh the panel once it has the new job
			onchange: () =>
				setTimeout(() => {
					const view = frappe.views.trees["Cabinet Vision Job"];
					if (!view) return;
					// on a first visit the filter's default is the raw route option ("CVJ-…" in quotes,
					// see cv_take_route_job); onload sets the decoded job straight after, so skip this one
					if (String(view.args.job || "").startsWith('"')) return;
					if (view.args.job) cv_show_detail(view, view.args.job);
					else cv_panel_message(view, __("Pick a job to browse."));
				}, 0),
		},
	],
	title: __("Cabinet Vision Browser"),
	root_label: "Cabinet Vision Job",
	get_tree_root: false,
	show_expand_all: false,
	disable_add_node: true,
	do_not_setup_menu: true,

	get_label(node) {
		if (node.is_root) return `<b>${cv_esc(node.data.job_name || node.label)}</b>`;
		const d = node.data;
		let label = cv_esc(d.title || node.label);
		if (d.by_others) label = `<span class="text-muted">${label}</span>`;
		if (d.badge !== undefined && d.badge !== "") {
			label += ` <span class="cv-badge">${cv_esc(d.badge)}</span>`;
		}
		return label;
	},

	onrender(node) {
		if (!node.is_root || !node.data.value || node.data.value === "Cabinet Vision Job") return;
		frappe.db.get_value("Cabinet Vision Job", node.data.value, "job_name").then((r) => {
			const name = r.message && r.message.job_name;
			if (name) node.$tree_link.find(".tree-label").html(` <b>${cv_esc(name)}</b>`);
		});
	},

	toolbar: [
		{
			label: __("Open Job"),
			condition: (node) => node.is_root && node.data.value !== "Cabinet Vision Job",
			click: (node) => frappe.set_route("Form", "Cabinet Vision Job", node.data.value),
		},
	],

	onload(view) {
		cv_add_styles();
		// the tree view's card is capped at 900px and clips overflow; the tree and panel need the room,
		// and the panel stays in view while the tree scrolls
		view.page.main.addClass("cv-browser-main");
		const $row = $('<div class="row cv-browser"></div>').appendTo(view.page.main);
		view.body = $('<div class="col-lg-5 col-md-6 col-12 cv-browser-tree"></div>').appendTo($row);
		view.$panel = $('<div class="col-lg-7 col-md-6 col-12 cv-browser-panel"></div>').appendTo($row);
		cv_panel_message(view, __("Pick a job to browse."));
		view.$panel.on("click", ".cv-set-item", (e) => {
			const $b = $(e.currentTarget);
			cv_set_item_dialog(view, $b.attr("data-material"), $b.attr("data-room") || null, $b.attr("data-item") || null);
		});

		view.page.add_inner_button(__("Open Job"), () => {
			if (view.args.job) frappe.set_route("Form", "Cabinet Vision Job", view.args.job);
		});

		// the job to open: from the route (View → Browser on a job), else the latest imported one
		const from_route = cv_take_route_job();
		const pick = from_route
			? Promise.resolve(from_route)
			: frappe.db
					.get_list("Cabinet Vision Job", {
						fields: ["name"],
						filters: { import_status: "Imported" },
						order_by: "imported_on desc",
						limit: 1,
					})
					.then((r) => r[0] && r[0].name);
		pick.then((job) => {
			if (!job) {
				cv_panel_message(view, __("No imported Cabinet Vision jobs yet."));
				view.make_tree();
				return;
			}
			view.page.fields_dict.job.set_input(job);
			view.args.job = job;
			view.root_label = job;
			view.make_tree();
			cv_show_detail(view, job);
		});
	},

	click(node) {
		const view = frappe.views.trees["Cabinet Vision Job"];
		if (!view || !view.args.job) {
			cv_panel_message(view, __("Pick a job to browse."));
			return;
		}
		cv_show_detail(view, node.is_root ? view.args.job : node.data.value);
	},
};

// Frappe keeps the tree page once it's built and only re-shows it, so onload doesn't run again when
// View → Browser is used on another job. Pick up the job from the route each time the page is shown.
if (!frappe.cv_browser_route_hooked) {
	frappe.cv_browser_route_hooked = true;
	frappe.router.on("change", () => {
		const route = frappe.get_route();
		if (route[0] !== "Tree" || route[1] !== "Cabinet Vision Job") return;
		const view = frappe.views.trees["Cabinet Vision Job"];
		if (!view || !view.page || !view.page.fields_dict.job) return; // first visit: onload handles it
		const job = cv_take_route_job();
		if (!job) return;
		// setting the filter rebuilds the tree (TreeView's filter change) and refreshes the panel (our onchange)
		if (view.args.job !== job) view.page.fields_dict.job.set_value(job);
	});
}

// The job passed in frappe.route_options (and removes it, so it isn't applied twice). set_route puts
// route options in the URL as JSON and the router reads them back as text, so the value arrives
// wrapped in quotes ("CVJ-2026-0001") and has to be decoded, as the list view does.
function cv_take_route_job() {
	let job = frappe.route_options && frappe.route_options.job;
	if (!job) return null;
	delete frappe.route_options.job;
	if (typeof job === "string") {
		try {
			job = JSON.parse(job);
		} catch (e) {
			// plain text, e.g. ?job=CVJ-2026-0001 typed into the URL
		}
	}
	return typeof job === "string" ? job : null;
}

// ------------------------------------------------------------------------------------- panel

function cv_panel_message(view, message) {
	if (view && view.$panel) view.$panel.html(`<div class="cv-empty text-muted">${cv_esc(message)}</div>`);
}

function cv_show_detail(view, value) {
	view.cv_value = value; // so the panel can be refreshed after an Item is set
	view.$panel.html(`<div class="cv-empty text-muted">${__("Loading...")}</div>`);
	frappe
		.call({ method: `${CV_BROWSER}.get_node_detail`, args: { job: view.args.job, value } })
		.then((r) => {
			const d = r.message || {};
			const render = {
				job: cv_render_job,
				room: cv_render_room,
				group: cv_render_group,
				cabinet: cv_render_cabinet,
				part_material: cv_render_part_material,
			}[d.kind] || cv_render_row;
			view.$panel.html(`<div class="cv-panel">${render(d)}</div>`);
		});
}

function cv_header(d, links = "") {
	return `
		<div class="cv-head">
			<div>
				<div class="cv-title">${cv_esc(d.title)}${d.by_others ? ` <span class="indicator-pill gray">${__("By Others")}</span>` : ""}</div>
				${d.subtitle ? `<div class="text-muted small">${cv_esc(d.subtitle)}</div>` : ""}
			</div>
			<div>${links}</div>
		</div>`;
}

function cv_cards(cards) {
	if (!cards || !cards.length) return "";
	return `<div class="cv-cards">${cards
		.map((c) => `<div class="cv-card"><div class="cv-card-value">${cv_esc(c.value)}</div><div class="cv-card-label">${cv_esc(c.label)}</div></div>`)
		.join("")}</div>`;
}

function cv_specs(specs) {
	const rows = (specs || []).filter((s) => s.value !== null && s.value !== undefined && s.value !== "");
	if (!rows.length) return "";
	return `<table class="table table-sm cv-specs"><tbody>${rows
		.map((s) => `<tr><td class="text-muted">${cv_esc(s.label)}</td><td>${cv_esc(s.value)}</td></tr>`)
		.join("")}</tbody></table>`;
}

function cv_section(title, body) {
	return body ? `<div class="cv-section-title">${cv_esc(title)}</div>${body}` : "";
}

function cv_link(doctype, name, label) {
	return `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${cv_esc(label || name)}</a>`;
}

function cv_open_button(doctype, name, label) {
	return `<a class="btn btn-default btn-xs" href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${cv_esc(label)}</a>`;
}

// CV's units of issue, as shown next to a quantity
const CV_UNITS = { Each: __("pcs"), Pair: __("pairs"), Sheet: __("sheets"), M: "m", "Per M": "m", "Sq M": "m²", "SQ M": "m²" };

function cv_qty(v, unit) {
	return `${cv_num(v, Number.isInteger(flt(v)) ? 0 : 2)} ${CV_UNITS[unit] || unit || ""}`.trim();
}

function cv_quantity(r) {
	// from a Material Summary: CV's quantity before and after waste, in its unit of issue
	if (flt(r.net_qty)) {
		if (flt(r.qty) <= flt(r.net_qty)) return cv_qty(r.qty, r.unit_of_issue);
		return `${cv_qty(r.net_qty, r.unit_of_issue)} · ${cv_qty(r.qty, r.unit_of_issue)} ${__("incl. waste")}`;
	}
	const out = [];
	if (flt(r.area_m2)) out.push(`${cv_num(r.area_m2, 3)} m²`);
	if (flt(r.length_m)) out.push(`${cv_num(r.length_m, 2)} m`);
	if (flt(r.qty)) out.push(`${cv_num(r.qty)} ${__("pcs")}`);
	return out.join(" · ");
}

function cv_takeoff(rows) {
	if (!rows || !rows.length) return "";
	return `<table class="table table-sm cv-table">
		<thead><tr><th>${__("Material")}</th><th>${__("Type")}</th><th>${__("Item")}</th><th class="text-right">${__("Parts")}</th><th class="text-right">${__("Quantity")}</th></tr></thead>
		<tbody>${rows
			.map(
				(r) => `<tr>
					<td>${cv_esc(r.material_name)}</td>
					<td class="text-muted">${cv_esc(r.material_type)}</td>
					<td>${cv_item_cell(r)}</td>
					<td class="text-right">${cv_esc(r.part_count)}</td>
					<td class="text-right">${cv_quantity(r)}</td>
				</tr>`
			)
			.join("")}</tbody></table>`;
}

// ------------------------------------------------------------------------------- item mapping

// a material's ERPNext Item, with a button to set it where the row is one of the job's Materials rows
function cv_item_cell(r) {
	const item = r.item ? cv_link("Item", r.item) : `<span class="text-muted">${__("Not set")}</span>`;
	if (!r.mappable || !frappe.model.can_write("Cabinet Vision Job")) return item;
	return `${item} <button class="btn btn-xs btn-default cv-set-item"
		data-material="${cv_esc(r.material_name)}" data-room="${cv_esc(r.room || "")}" data-item="${cv_esc(r.item || "")}"
		title="${__("Map this placeholder material to an ERPNext Item")}">${r.item ? __("Change") : __("Set Item")}</button>`;
}

function cv_set_item_dialog(view, material, room, item) {
	const dialog = new frappe.ui.Dialog({
		title: __("Item for {0}", [material]),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${
					room
						? __("The ERPNext Item this placeholder material stands for in {0}.", [`<b>${cv_esc(room)}</b>`])
						: __("The ERPNext Item this placeholder material stands for.")
				}</p>`,
			},
			{ fieldname: "item", fieldtype: "Link", options: "Item", label: __("Item"), default: item },
			{
				fieldname: "all_rooms",
				fieldtype: "Check",
				label: __("Use it for this material in every room"),
				hidden: room ? 0 : 1,
			},
		],
		primary_action_label: __("Save"),
		primary_action(values) {
			frappe
				.call({
					method: `${CV_BROWSER}.set_material_item`,
					args: { job: view.args.job, material_name: material, room, item: values.item || "", all_rooms: values.all_rooms ? 1 : 0 },
					freeze: true,
				})
				.then((r) => {
					dialog.hide();
					frappe.show_alert({
						message: values.item
							? __("{0} mapped to {1} ({2} row(s))", [material, values.item, r.message])
							: __("Item cleared for {0}", [material]),
						indicator: "green",
					});
					if (view.cv_value) cv_show_detail(view, view.cv_value);
				});
		},
	});
	dialog.show();
}

function cv_cabinet_table(cabinets) {
	if (!cabinets || !cabinets.length) return "";
	return `<table class="table table-sm cv-table">
		<thead><tr><th>${__("Cabinet")}</th><th>${__("W × H × D (mm)")}</th><th class="text-right">${__("Parts")}</th></tr></thead>
		<tbody>${cabinets
			.map(
				(c) => `<tr class="${c.by_others ? "text-muted" : ""}">
					<td>${cv_esc(c.cabinet_name)}${c.by_others ? ` <small>(${__("by others")})</small>` : ""}</td>
					<td>${cv_esc(c.size)}</td>
					<td class="text-right">${cv_esc(c.part_count)}</td>
				</tr>`
			)
			.join("")}</tbody></table>`;
}

function cv_render_job(d) {
	const moldings = (d.moldings || []).length
		? `<table class="table table-sm cv-table"><thead><tr><th>${__("Molding")}</th><th class="text-right">${__("Length (m)")}</th><th class="text-right">${__("Miters")}</th></tr></thead><tbody>${d.moldings
				.map((m) => `<tr><td>${cv_esc(m.style)}</td><td class="text-right">${cv_num(m.length_m, 3)}</td><td class="text-right">${cv_esc(m.miters)}</td></tr>`)
				.join("")}</tbody></table>`
		: "";
	return (
		cv_header(d, cv_open_button("Cabinet Vision Job", d.name, __("Open Job"))) +
		cv_cards(d.cards) +
		cv_section(__("Cabinets"), cv_cards(d.groups)) +
		cv_takeoff_by_room(d.takeoff) +
		cv_section(__("Moldings"), moldings)
	);
}

// the job's take-off, a table per room (each room's materials take their own Item)
function cv_takeoff_by_room(rows) {
	const rooms = new Map();
	for (const r of rows || []) {
		const room = r.room || __("No room");
		if (!rooms.has(room)) rooms.set(room, []);
		rooms.get(room).push(r);
	}
	return [...rooms]
		.map(([room, room_rows]) => cv_section(__("Material take-off: {0}", [room]), cv_takeoff(room_rows)))
		.join("");
}

function cv_render_room(d) {
	return (
		cv_header(d) +
		cv_section(__("Room specification"), cv_specs(d.specs)) +
		cv_section(__("Cabinets"), cv_cabinet_table(d.cabinets)) +
		cv_section(__("Material take-off"), cv_takeoff(d.takeoff))
	);
}

function cv_render_group(d) {
	return cv_header(d) + cv_cabinet_table(d.cabinets);
}

function cv_render_cabinet(d) {
	const drawers = (d.drawers || []).length
		? `<table class="table table-sm cv-table"><tbody>${d.drawers
				.map((r) => `<tr><td>${cv_esc(__(r.kind))}</td><td>${cv_esc(r.name)}</td><td class="text-right">${cv_esc(r.size)} mm</td></tr>`)
				.join("")}</tbody></table>`
		: "";
	const accessories = (d.accessories || []).length
		? `<table class="table table-sm cv-table"><tbody>${d.accessories
				.map((a) => `<tr><td>${cv_esc(a.name)}</td><td class="text-right">× ${cv_num(a.qty)}</td></tr>`)
				.join("")}</tbody></table>`
		: "";
	return (
		cv_header(d) +
		cv_cards(d.cards) +
		cv_specs(d.specs) +
		cv_section(__("Material take-off"), cv_takeoff(d.takeoff)) +
		cv_section(__("Drawers & roll-outs"), drawers) +
		cv_section(__("Accessories"), accessories)
	);
}

function cv_render_part_material(d) {
	const parts = `<table class="table table-sm cv-table">
		<thead><tr><th>${__("Part")}</th><th class="text-right">${__("W × L (mm)")}</th><th class="text-right">${__("Area (m²)")}</th><th>${__("Edge Band")}</th></tr></thead>
		<tbody>${(d.parts || [])
			.map(
				(p) => `<tr>
					<td>${cv_esc(p.description)}</td>
					<td class="text-right">${p.is_hardware ? `<span class="text-muted">${__("hardware")}</span>` : `${cv_num(p.w, 1)} × ${cv_num(p.l, 1)}`}</td>
					<td class="text-right">${p.is_hardware ? "" : cv_num(p.area_m2, 4)}</td>
					<td>${cv_esc(p.edge_band)}</td>
				</tr>`
			)
			.join("")}</tbody></table>`;
	const links = d.job ? cv_open_button("Cabinet Vision Job", d.job, __("Open Job")) : "";
	const item = d.material
		? `<div class="small text-muted cv-item">${__("ERPNext Item")}: ${cv_item_cell({ ...d, material_name: d.material })}</div>`
		: "";
	return cv_header(d, links) + item + cv_takeoff(d.takeoff) + parts;
}

function cv_render_row(d) {
	return cv_header(d) + cv_specs(d.specs);
}

// ------------------------------------------------------------------------------------- styles

function cv_add_styles() {
	if (document.getElementById("cv-browser-styles")) return;
	$(`<style id="cv-browser-styles">
		.layout-main-section.cv-browser-main { max-width: none !important; overflow: visible !important; }
		.cv-browser { margin: 0; align-items: flex-start; }
		.cv-browser-tree { border-right: 1px solid var(--border-color); padding: var(--padding-md); min-height: 60vh; overflow-x: auto; }
		.cv-browser-tree .tree-label { white-space: nowrap; }
		.cv-browser-panel { padding: var(--padding-md) var(--padding-lg); position: sticky; top: var(--navbar-height, 60px);
			max-height: calc(100vh - var(--navbar-height, 60px) - 16px); overflow-y: auto; }
		.cv-table td.text-right, .cv-table th.text-right { white-space: nowrap; }
		.cv-badge { font-size: var(--text-xs); color: var(--text-muted); background: var(--subtle-fg); border-radius: 8px; padding: 1px 6px; margin-left: 4px; }
		.cv-empty { padding: var(--padding-xl) 0; text-align: center; }
		.cv-head { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--padding-md); margin-bottom: var(--padding-md); }
		.cv-title { font-size: var(--text-xl); font-weight: 600; color: var(--heading-color); }
		.cv-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: var(--padding-sm); margin-bottom: var(--padding-md); }
		.cv-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: var(--padding-sm) var(--padding-md); }
		.cv-card-value { font-size: var(--text-lg); font-weight: 600; color: var(--heading-color); }
		.cv-card-label { font-size: var(--text-xs); color: var(--text-muted); }
		.cv-section-title { font-weight: 600; color: var(--heading-color); margin: var(--padding-md) 0 var(--padding-xs); }
		.cv-table td, .cv-table th, .cv-specs td { font-size: var(--text-sm); }
		.cv-specs td:first-child { width: 40%; }
		.cv-item { margin-bottom: var(--padding-sm); }
		@media (max-width: 767px) {
			.cv-browser-tree { border-right: 0; border-bottom: 1px solid var(--border-color); min-height: 0; }
			.cv-browser-panel { position: static; max-height: none; }
		}
	</style>`).appendTo("head");
}
