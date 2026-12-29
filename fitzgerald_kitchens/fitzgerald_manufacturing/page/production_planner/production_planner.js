// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// Production Planner: the open Job Cards on the factory's machines by working day. A band per workstation type,
// a swim lane per workstation (and Unassigned, for Job Cards with no machine yet). Drag a Job Card to a lane and
// a day to plan it there: its machine, and its dates (and its stage task's) keep its length. A day over a
// machine's capacity is shaded; a job starting before its unit's previous stage ends is flagged.

const PLANNER_API = "fitzgerald_kitchens.manufacturing.planner.";
const UNASSIGNED = "";

frappe.pages["production-planner"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Production Planner"), single_column: true });
	frappe.production_planner = new ProductionPlanner(page);
};

frappe.pages["production-planner"].on_page_show = function () {
	frappe.production_planner?.load();
};

class ProductionPlanner {
	constructor(page) {
		this.page = page;
		this.start = frappe.datetime.get_today();
		this.weeks = 2;
		this.dragging = null;
		this.$body = $(`<div class="fk-planner"></div>`).appendTo(page.main);
		page.add_inner_button(__("‹ Previous"), () => this.shift(-7 * this.weeks));
		page.add_inner_button(__("This Week"), () => { this.start = frappe.datetime.get_today(); this.load(); });
		page.add_inner_button(__("Next ›"), () => this.shift(7 * this.weeks));
		this.weeks_field = page.add_field({
			fieldname: "weeks", label: __("Weeks"), fieldtype: "Select", options: ["1", "2", "3", "4"], default: "2",
			change: () => { this.weeks = cint(this.weeks_field.get_value()) || 2; this.load(); },
		});
		page.set_secondary_action(__("Refresh"), () => this.load());
	}

	shift(days) {
		this.start = frappe.datetime.add_days(this.start, days);
		this.load();
	}

	load() {
		frappe.call({ method: `${PLANNER_API}get_planner`, args: { start: this.start, weeks: this.weeks } }).then((r) => {
			this.data = r.message;
			this.start = this.data.start;
			this.render();
		});
	}

	render() {
		const esc = frappe.utils.escape_html;
		const { days, bands, jobs } = this.data;
		const n = days.length;
		const col = Object.fromEntries(days.map((d, i) => [d.date, i]));
		const cols = `grid-template-columns: repeat(${n}, minmax(96px, 1fr));`;
		const undated = jobs.filter((j) => !j.start);

		// where a job sits: its first and last day shown (clamped to the window), or nothing if it's outside it
		const span = (job) => {
			if (!job.start) return null;
			const first = days[0].date, last = days[n - 1].date;
			if (job.end < first || job.start > last) return null;
			const from = days.findIndex((d) => d.date >= job.start);
			let to = -1;
			days.forEach((d, i) => { if (d.date <= (job.end || job.start)) to = i; });
			return from < 0 || to < from ? null : { from, to, before: job.start < first, after: (job.end || job.start) > last };
		};

		const header = `<div class="fk-pl-row fk-pl-head">
			<div class="fk-pl-label"></div>
			<div class="fk-pl-days" style="${cols}">${days.map((d) => `<div class="fk-pl-day ${d.holiday ? "holiday" : ""} ${d.date === frappe.datetime.get_today() ? "today" : ""}">
				${esc(frappe.datetime.str_to_user(d.date).slice(0, 5))}<span>${esc(moment(d.date).format("ddd"))}</span></div>`).join("")}</div>
		</div>`;

		const lane_html = (band, lane) => {
			const mine = jobs.filter((j) => j.workstation_type === band.workstation_type && (j.workstation || UNASSIGNED) === lane.workstation);
			const load = new Array(n).fill(0);
			const blocks = mine.map((j) => {
				const s = span(j);
				if (!s) return "";
				for (let i = s.from; i <= s.to; i++) load[i]++;
				const hue = [...(j.project || "")].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
				const title = [j.label, `${j.operation} · ${j.name}`, `${frappe.datetime.str_to_user(j.start)} – ${frappe.datetime.str_to_user(j.end)}`, j.out_of_order ? `⚠ ${j.out_of_order}` : ""].filter(Boolean).join("\n");
				return `<div class="fk-pl-job ${j.out_of_order ? "late" : ""} ${s.before ? "cut-left" : ""} ${s.after ? "cut-right" : ""}" draggable="true"
					data-job="${esc(j.name)}" data-type="${esc(j.workstation_type)}" title="${esc(title)}"
					style="grid-column: ${s.from + 1} / ${s.to + 2}; --hue: ${hue};">
					${j.out_of_order ? "⚠ " : ""}<b>${esc(j.unit ? `${j.unit} ${j.project_type || ""}` : j.label || j.project || "")}</b> · ${esc(j.operation)}
				</div>`;
			}).join("");
			const cells = days.map((d, i) => {
				const over = lane.workstation && load[i] > (lane.capacity || 1);
				return `<div class="fk-pl-cell ${d.holiday ? "holiday" : ""} ${over ? "over" : ""}" title="${over ? esc(__("{0} jobs, capacity {1}", [load[i], lane.capacity])) : ""}"></div>`;
			}).join("");
			const name = lane.workstation || __("Unassigned");
			return `<div class="fk-pl-row" data-type="${esc(band.workstation_type)}" data-workstation="${esc(lane.workstation)}">
				<div class="fk-pl-label ${lane.workstation ? "" : "unassigned"}">
					${lane.workstation ? `<a href="/app/workstation/${encodeURIComponent(lane.workstation)}">${esc(name)}</a>` : esc(name)}
					${lane.workstation ? `<span class="fk-pl-cap">${__("cap {0}", [lane.capacity])}</span>` : ""}
				</div>
				<div class="fk-pl-lane" style="${cols}">
					<div class="fk-pl-cells" style="${cols}">${cells}</div>
					${blocks}
				</div>
			</div>`;
		};

		const body = bands.map((band) => {
			const lanes = [{ workstation: UNASSIGNED, capacity: 0 }, ...band.lanes];
			const count = jobs.filter((j) => j.workstation_type === band.workstation_type).length;
			return `<div class="fk-pl-band">
				<div class="fk-pl-band-head">${esc(band.workstation_type)} <span class="text-muted">${__("{0} jobs", [count])}</span></div>
				${lanes.map((lane) => lane_html(band, lane)).join("")}
			</div>`;
		}).join("");

		this.$body.html(`
			<div class="fk-pl-note text-muted small">${__("Drag a job to a machine and a day to plan it. Its task in My Tasks moves with it.")}
				${undated.length ? `<span class="text-warning">${__("{0} jobs have no dates yet.", [undated.length])}</span>` : ""}</div>
			<div class="fk-pl-scroll"><div class="fk-pl-grid">${header}${body}</div></div>
			${jobs.length ? "" : `<div class="fk-pl-empty">${__("No open Job Cards: units get theirs when they're released to production (their Programming completed).")}</div>`}
			${this.styles()}`);
		this.bind(n);
	}

	bind(n) {
		const me = this;
		this.$body.find(".fk-pl-job").on("dragstart", function (e) {
			me.dragging = { job: $(this).attr("data-job"), type: $(this).attr("data-type") };
			e.originalEvent.dataTransfer.setData("text/plain", me.dragging.job);
			e.originalEvent.dataTransfer.effectAllowed = "move";
			me.$body.find(`.fk-pl-row[data-type]`).each(function () {
				$(this).toggleClass("can-drop", $(this).attr("data-type") === me.dragging.type);
			});
		}).on("dragend", () => {
			this.dragging = null;
			this.$body.find(".can-drop, .drop-here").removeClass("can-drop drop-here");
		}).on("click", function () {
			frappe.set_route("Form", "Job Card", $(this).attr("data-job"));
		});

		this.$body.find(".fk-pl-lane").on("dragover", function (e) {
			const $row = $(this).closest(".fk-pl-row");
			if (!me.dragging || $row.attr("data-type") !== me.dragging.type) return;
			e.preventDefault();
			e.originalEvent.dataTransfer.dropEffect = "move";
			$(this).find(".fk-pl-cell").removeClass("drop-here").eq(me.column(this, e, n)).addClass("drop-here");
		}).on("dragleave", function () {
			$(this).find(".drop-here").removeClass("drop-here");
		}).on("drop", function (e) {
			e.preventDefault();
			const $row = $(this).closest(".fk-pl-row");
			if (!me.dragging || $row.attr("data-type") !== me.dragging.type) return;
			const day = me.data.days[me.column(this, e, n)].date;
			const job = me.dragging.job;
			me.dragging = null;
			frappe.call({
				method: `${PLANNER_API}move_job`,
				args: { job_card: job, start: day, workstation: $row.attr("data-workstation") || "" },
				freeze: true,
			}).then((r) => {
				const res = r.message || {};
				frappe.show_alert({
					message: __("{0} planned on {1} from {2}", [job, res.workstation || __("Unassigned"), frappe.datetime.str_to_user(res.start)]),
					indicator: "green",
				});
				me.load();
			});
		});
	}

	// the day column under the pointer
	column(lane, e, n) {
		const rect = lane.getBoundingClientRect();
		return Math.min(n - 1, Math.max(0, Math.floor(((e.originalEvent.clientX - rect.left) / rect.width) * n)));
	}

	styles() {
		return `<style>
			.fk-planner { padding-bottom: 40px; }
			.fk-pl-note { margin: 4px 0 10px; display: flex; gap: 12px; }
			.fk-pl-scroll { overflow-x: auto; border: 1px solid var(--border-color); border-radius: var(--border-radius-md); background: var(--fg-color); }
			.fk-pl-grid { min-width: max-content; }
			.fk-pl-row { display: grid; grid-template-columns: 170px 1fr; border-bottom: 1px solid var(--border-color); }
			.fk-pl-label { padding: 6px 10px; font-size: var(--text-sm); border-right: 1px solid var(--border-color); position: sticky; left: 0; background: var(--fg-color); z-index: 2; display: flex; justify-content: space-between; align-items: center; gap: 6px; }
			.fk-pl-label.unassigned { color: var(--text-muted); font-style: italic; }
			.fk-pl-cap { font-size: var(--text-xs); color: var(--text-muted); }
			.fk-pl-head { position: sticky; top: 0; z-index: 3; background: var(--subtle-fg); }
			.fk-pl-days { display: grid; }
			.fk-pl-day { padding: 6px 4px; text-align: center; font-size: var(--text-xs); font-weight: var(--weight-semibold); border-right: 1px solid var(--border-color); }
			.fk-pl-day span { display: block; font-weight: var(--weight-regular); color: var(--text-muted); }
			.fk-pl-day.today { color: var(--primary); }
			.fk-pl-day.holiday, .fk-pl-cell.holiday { background: var(--gray-100); }
			.fk-pl-band-head { padding: 6px 10px; font-weight: var(--weight-semibold); background: var(--subtle-accent); border-bottom: 1px solid var(--border-color); position: sticky; left: 0; }
			.fk-pl-lane { position: relative; display: grid; grid-auto-rows: 26px; grid-auto-flow: row dense; row-gap: 3px; padding: 4px 0; min-height: 34px; }
			.fk-pl-cells { position: absolute; inset: 0; display: grid; }
			.fk-pl-cell { border-right: 1px solid var(--border-color); }
			.fk-pl-cell.over { background: var(--red-50, #fef2f2); box-shadow: inset 0 -3px 0 var(--red-400, #f87171); }
			.fk-pl-row.can-drop .fk-pl-lane { background: var(--blue-50, #eff6ff); }
			.fk-pl-cell.drop-here { background: var(--blue-100, #dbeafe); }
			.fk-pl-job { position: relative; z-index: 1; margin: 0 3px; padding: 3px 8px; border-radius: var(--border-radius); font-size: var(--text-xs); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: grab;
				background: hsl(var(--hue) 70% 92%); border-left: 4px solid hsl(var(--hue) 60% 45%); color: var(--text-color); }
			.fk-pl-job.late { box-shadow: 0 0 0 2px var(--red-400, #f87171); }
			.fk-pl-job.cut-left { border-top-left-radius: 0; border-bottom-left-radius: 0; }
			.fk-pl-job.cut-right { border-top-right-radius: 0; border-bottom-right-radius: 0; }
			.fk-pl-empty { padding: 30px; text-align: center; color: var(--text-muted); }
		</style>`;
	}
}
