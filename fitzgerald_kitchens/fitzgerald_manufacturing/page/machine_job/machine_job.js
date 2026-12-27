// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// The tablet at a machine: pick the machine, sign on in a role, start / pause / stop its job. The timer counts
// working time only (no breaks, nothing after 15:30), the same way the server does (shift.py).

const MJ_METHOD = "fitzgerald_kitchens.manufacturing.machine_jobs";
const MJ_CUT_RESULT = "fitzgerald_kitchens.manufacturing.offcuts.record_cut_result";
const MJ_MACHINE_KEY = "machine_job_machine";

frappe.pages["machine-job"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Machine Jobs"), single_column: true });
	frappe.machine_job_page = new MachineJobPage(page);
};

frappe.pages["machine-job"].on_page_show = function () {
	const p = frappe.machine_job_page;
	if (!p) return;
	if (frappe.route_options && frappe.route_options.machine) {
		p.machine = frappe.route_options.machine;
		localStorage.setItem(MJ_MACHINE_KEY, p.machine);
		frappe.route_options = null;
	}
	p.refresh();
};

frappe.pages["machine-job"].on_page_hide = function () {
	if (frappe.machine_job_page) frappe.machine_job_page.stop_ticking();
};

// "YYYY-MM-DD HH:MM:SS" as a local Date: server times and the shift periods are read the same way, so the
// difference between them is right whatever the tablet's time zone
function mj_parse(value) {
	const [d, t = "00:00:00"] = String(value).split(" ");
	const [y, m, day] = d.split("-").map(Number);
	const [h, mi, s] = t.split(".")[0].split(":").map(Number);
	return new Date(y, m - 1, day, h, mi, s || 0);
}

function mj_clock(seconds) {
	seconds = Math.max(0, Math.floor(seconds));
	const h = Math.floor(seconds / 3600);
	const m = Math.floor((seconds % 3600) / 60);
	const s = seconds % 60;
	const pad = (n) => String(n).padStart(2, "0");
	return `${h}:${pad(m)}:${pad(s)}`;
}

function mj_minutes(minutes) {
	minutes = Math.round(minutes || 0);
	const h = Math.floor(minutes / 60);
	return h ? __("{0}h {1}m", [h, minutes % 60]) : __("{0}m", [minutes]);
}

const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

class MachineJobPage {
	constructor(page) {
		this.page = page;
		this.machine = localStorage.getItem(MJ_MACHINE_KEY) || null;
		this.board = null;
		this._tick = null;
		this.$w = $(frappe.render_template("machine_job")).appendTo(this.page.main);
		this.bind();
	}

	bind() {
		this.$w.on("click", ".mj-machine-tile", (e) => {
			this.machine = $(e.currentTarget).data("machine");
			localStorage.setItem(MJ_MACHINE_KEY, this.machine);
			this.refresh();
		});
		this.$w.on("click", ".mj-btn-change", () => {
			this.machine = null;
			localStorage.removeItem(MJ_MACHINE_KEY);
			this.refresh();
		});
		this.$w.on("click", ".mj-btn-other", () => this.log_other_work());
		this.$w.on("click", "[data-action]", (e) => {
			const $b = $(e.currentTarget);
			this.act($b.data("action"), $b.closest("[data-job]").data("job"), $b.data("employee"));
		});
	}

	// ------------------------------------------------------------ loading

	refresh() {
		this.stop_ticking();
		if (!this.machine) return this.load_machines();
		frappe.call({
			method: `${MJ_METHOD}.get_board`,
			args: { workstation: this.machine },
			callback: (r) => {
				if (!r.message) return;
				this.board = r.message;
				// the tablet's clock against the server's, so the timer runs on server time
				this.board.offset = Date.now() - mj_parse(r.message.server_now).getTime();
				this.board.periods = r.message.periods.map(([s, e]) => [mj_parse(s), mj_parse(e)]);
				this.board.loaded_at = Date.now();
				this.render_board();
			},
			error: () => {
				// a machine taken away or renamed: back to the list
				this.machine = null;
				localStorage.removeItem(MJ_MACHINE_KEY);
				this.load_machines();
			},
		});
	}

	load_machines() {
		frappe.call({ method: `${MJ_METHOD}.get_machines` }).then(({ message }) => this.render_machines(message || []));
	}

	server_now() {
		return new Date(Date.now() - (this.board?.offset || 0));
	}

	// ------------------------------------------------------------ machine picker

	render_machines(machines) {
		this.$w.find(".mj-board").hide();
		this.$w.find(".mj-machine-name").text(__("Pick your machine"));
		this.$w.find(".mj-machine-sub").text(__("Saws, edge banders and the Skipper"));
		this.render_shift(null);
		const $m = this.$w.find(".mj-machines").empty().show();
		if (!machines.length) {
			$m.html(`<div class="mj-empty text-muted text-center">${__("No saws, edge banders or Skippers set up yet (Workstations).")}</div>`);
			return;
		}
		let group = null;
		for (const m of machines) {
			if (m.workstation_type !== group) {
				group = m.workstation_type;
				$m.append(`<div class="mj-machine-group">${esc(__(group))}</div>`);
			}
			const state = m.active
				? `${esc(__(m.active.status))}: ${esc(m.active.title)}`
				: m.planned_today
					? __("{0} job(s) planned", [m.planned_today])
					: __("Nothing planned");
			const cls = m.active ? m.active.status.toLowerCase() : "";
			$m.append(`<button type="button" class="mj-machine-tile ${cls}" data-machine="${esc(m.name)}">
				<div class="mj-machine-tile-name">${esc(m.name)}</div>
				<div class="mj-machine-tile-state">${state}</div>
			</button>`);
		}
	}

	// ------------------------------------------------------------ the machine's jobs

	render_board() {
		const b = this.board;
		this.$w.find(".mj-machines").hide();
		this.$w.find(".mj-board").show();
		this.$w.find(".mj-machine-name").text(b.machine.name);
		this.$w.find(".mj-machine-sub").text(`${__(b.machine.workstation_type)} · ${__(b.machine.operation)}`);
		this.$w.find(".mj-date").text(frappe.datetime.str_to_user(frappe.datetime.get_today()));

		const $jobs = this.$w.find(".mj-jobs").empty();
		const live = b.jobs.filter((j) => j.status !== "Done");
		const done = b.jobs.filter((j) => j.status === "Done");
		this.$w.find(".mj-empty").toggle(!live.length);
		live.forEach((j, i) => $jobs.append(this.job_card(j, i === 0 && j.status !== "Planned")));
		if (done.length) {
			$jobs.append(`<div class="mj-section-title">${__("Done today")}</div>`);
			done.forEach((j) => $jobs.append(this.job_card(j, false)));
		}
		const $ahead = this.$w.find(".mj-coming-up").empty();
		if (b.coming_up.length) {
			$ahead.append(`<div class="mj-section-title">${__("Coming up")}</div>`);
			b.coming_up.forEach((j) => $ahead.append(this.job_card(j, false)));
		}
		this.start_ticking();
	}

	job_card(j, active) {
		const units = j.units.length
			? j.units.map((u) => `<span class="mj-badge">${esc(u.label)}</span>`).join("")
			: `<span class="mj-badge">${esc(__(j.job_kind))}</span>`;
		const on = j.operators.filter((o) => o.on);
		const operators = on
			.map((o) => `<span class="mj-operator">${esc(o.employee_name)} · ${esc(__(o.role))}
				${j.status !== "Done" ? `<button type="button" class="mj-sign-off" data-action="sign_off" data-employee="${esc(o.employee)}" title="${__("Sign off")}">×</button>` : ""}
			</span>`)
			.join("");
		const sub = [
			j.job_kind === "Kitchen" ? __("{0} kitchen(s)", [j.units.length]) : __(j.job_kind),
			j.planned_date && j.planned_date !== frappe.datetime.get_today() ? frappe.datetime.str_to_user(j.planned_date) : null,
			j.remarks ? esc(j.remarks) : null,
		].filter(Boolean).join(" · ");

		let body = "";
		if (j.status === "Done") {
			body = `<div class="mj-card-sub">${__("Working time {0}", [mj_minutes(j.total_working_minutes)])}${
				j.total_pause_minutes ? " · " + __("paused {0}", [mj_minutes(j.total_pause_minutes)]) : ""}</div>`;
		} else {
			body = `
				${active || j.status !== "Planned" ? `<div class="mj-timer" data-timer></div><div class="mj-timer-note" data-timer-note></div>` : ""}
				<div class="mj-operators">${operators || `<span class="text-muted small">${__("No one signed on")}</span>`}</div>
				<div class="mj-actions ${active ? "" : "mj-small-actions"}">${this.buttons(j)}</div>`;
		}
		return `<div class="mj-card ${active ? "active" : ""} ${j.status === "Done" ? "done" : ""}" data-job="${esc(j.name)}">
			<div class="mj-card-top">
				<div>
					<p class="mj-card-title">${esc(j.job_kind === "Kitchen" ? __("{0} job", [__(j.operation)]) : __(j.job_kind))}
						<span class="text-muted small">${esc(j.name)}</span></p>
					<div class="mj-card-sub">${sub}</div>
				</div>
				<span class="mj-pill ${j.status.toLowerCase()}" data-pill>${esc(this.status_label(j))}</span>
			</div>
			<div class="mj-units">${units}</div>
			${body}
		</div>`;
	}

	status_label(j) {
		if (j.status === "Paused") return j.open_log ? __("Paused · {0}", [__(j.open_log.reason || "Other")]) : __("Stopped");
		return __(j.status);
	}

	buttons(j) {
		const out = [`<button type="button" class="btn btn-default" data-action="sign_on">${__("Sign on")}</button>`];
		const log = j.open_log;
		if (!log) out.push(`<button type="button" class="btn btn-start" data-action="start">${j.status === "Planned" ? __("Start") : __("Carry on")}</button>`);
		if (log && log.kind === "Work") out.push(`<button type="button" class="btn btn-pause" data-action="pause">${__("Pause")}</button>`);
		if (log && log.kind === "Pause") out.push(`<button type="button" class="btn btn-start" data-action="resume">${__("Resume")}</button>`);
		if (j.status !== "Planned") out.push(`<button type="button" class="btn btn-stop" data-action="stop">${__("Stop")}</button>`);
		return out.join("");
	}

	// ------------------------------------------------------------ the live timer

	start_ticking() {
		this.stop_ticking();
		this.tick();
		this._tick = setInterval(() => this.tick(), 1000);
	}

	stop_ticking() {
		if (this._tick) clearInterval(this._tick);
		this._tick = null;
	}

	// working seconds between two moments: the parts of them inside today's working periods
	working_seconds(from, to) {
		let total = 0;
		for (const [s, e] of this.board.periods) {
			const overlap = Math.min(to, e) - Math.max(from, s);
			if (overlap > 0) total += overlap;
		}
		return total / 1000;
	}

	shift_state(now) {
		const p = this.board.periods;
		if (p.some(([s, e]) => now >= s && now < e)) return "on";
		if (now >= p[0][0] && now < p[p.length - 1][1]) return "break";
		return "off";
	}

	render_shift(state) {
		const $s = this.$w.find(".mj-shift").removeClass("on break off");
		if (!state) return $s.hide();
		const label = { on: __("On shift"), break: __("Break"), off: __("Off shift") }[state];
		$s.addClass(state).text(label).show();
	}

	tick() {
		if (!this.board) return;
		const now = this.server_now();
		const state = this.shift_state(now);
		this.render_shift(state);
		const rendered = new Date(this.board.loaded_at - this.board.offset);
		for (const j of this.board.jobs) {
			const $card = this.$w.find(`.mj-card[data-job="${CSS.escape(j.name)}"]`);
			const $t = $card.find("[data-timer]");
			if (!$t.length) continue;
			const running = j.open_log && j.open_log.kind === "Work";
			// minutes up to the last load, plus the working time since (on today's periods)
			let seconds = (j.closed_work_minutes + (running ? j.open_minutes : 0)) * 60;
			if (running) seconds += this.working_seconds(rendered, now);
			$t.text(mj_clock(seconds));
			const on_break = running && state !== "on";
			$t.toggleClass("on-break", on_break);
			let note = __("Working time");
			if (on_break) note = state === "break" ? __("Break: the timer is held") : __("Off shift: the timer is held");
			else if (j.status === "Paused") note = this.status_label(j);
			else if (j.status === "Planned") note = __("Not started");
			$card.find("[data-timer-note]").text(note);
			if (running) $card.find("[data-pill]").text(on_break ? __("Break") : __("Running")).toggleClass("break", on_break);
		}
	}

	// ------------------------------------------------------------ actions

	job(name) {
		return [...this.board.jobs, ...this.board.coming_up].find((j) => j.name === name);
	}

	call(method, args) {
		return frappe.call({ method: `${MJ_METHOD}.${method}`, args, freeze: true }).then((r) => r.message);
	}

	act(action, name, employee) {
		const j = this.job(name);
		if (!j) return;
		if (action === "sign_on") return this.sign_on(j);
		if (action === "sign_off") return this.call("sign_off", { machine_job: name, employee }).then(() => this.refresh());
		if (action === "start" || action === "resume") {
			if (!j.operators.some((o) => o.on)) return this.sign_on(j, true);
			return this.call(action, { machine_job: name }).then(() => this.refresh());
		}
		if (action === "pause") return this.pause(j);
		if (action === "stop") return this.stop(j);
	}

	sign_on(j, then_start = false) {
		const me = this.board.me;
		const taken = j.operators.filter((o) => o.on).map((o) => o.role);
		const d = new frappe.ui.Dialog({
			title: __("Sign on to {0}", [this.board.machine.name]),
			fields: [
				{ fieldname: "employee", fieldtype: "Link", options: "Employee", label: __("Who"), reqd: 1, default: me ? me.name : null },
				{ fieldname: "role", fieldtype: "Select", label: __("Role"), reqd: 1, options: this.board.roles.join("\n"),
				  default: this.board.roles.find((r) => !taken.includes(r)) || this.board.roles[0] },
			],
			primary_action_label: then_start ? __("Sign on and start") : __("Sign on"),
			primary_action: (v) => {
				d.hide();
				this.call("sign_on", { machine_job: j.name, role: v.role, employee: v.employee })
					.then(() => (then_start ? this.call(j.open_log ? "resume" : "start", { machine_job: j.name }) : null))
					.then(() => this.refresh());
			},
		});
		d.show();
	}

	pause(j) {
		const d = new frappe.ui.Dialog({ title: __("Why are you pausing?"), fields: [{ fieldname: "reasons", fieldtype: "HTML" }] });
		const $g = $(`<div class="mj-reason-grid"></div>`).appendTo(d.fields_dict.reasons.$wrapper);
		for (const reason of this.board.pause_reasons) {
			$(`<button type="button" class="btn btn-default">${esc(__(reason))}</button>`).appendTo($g).on("click", () => {
				d.hide();
				this.call("pause", { machine_job: j.name, reason }).then(() => this.refresh());
			});
		}
		d.show();
	}

	stop(j) {
		const d = new frappe.ui.Dialog({
			title: __("Stop the job"),
			fields: [{
				fieldname: "info", fieldtype: "HTML",
				options: `<p>${j.job_kind === "Kitchen"
					? __("Is the job finished? Finishing completes its kitchens' {0} stage.", [__(j.operation)])
					: __("Is the job finished?")}</p>`,
			}],
			primary_action_label: __("Job finished"),
			primary_action: () => {
				d.hide();
				this.call("finish", { machine_job: j.name }).then((r) => {
					if (r && r.completed_tasks && r.completed_tasks.length) {
						frappe.show_alert({ message: __("{0} kitchen stage(s) completed", [r.completed_tasks.length]), indicator: "green" });
					}
					this.after_stop(j, true);
				});
			},
			secondary_action_label: __("Stop for now"),
			secondary_action: () => {
				d.hide();
				this.call("stop", { machine_job: j.name }).then(() => this.after_stop(j, false));
			},
		});
		d.show();
	}

	after_stop(j, finished) {
		this.refresh();
		// a book off the saw: what it used and the offcuts kept
		if (j.operation === "Cut" && j.job_kind === "Kitchen") this.cut_result(j, finished);
	}

	cut_result(j, finished) {
		const sheets = Object.entries(j.planned_boards || {}).map(([item_code, qty]) => ({ item_code, qty: Math.ceil(qty) }));
		const d = new frappe.ui.Dialog({
			title: __("Cut result: {0}", [j.name]),
			size: "large",
			fields: [
				{ fieldname: "help", fieldtype: "HTML",
				  options: `<p class="text-muted">${finished
					? __("The sheets this book used, and the offcuts put in the offcut store.")
					: __("Stopping for now: record the sheets and offcuts so far, or skip and record them when the job is finished.")}</p>` },
				{ fieldname: "sheets", fieldtype: "Table", label: __("Sheets used"), cannot_add_rows: false, in_place_edit: true, data: sheets,
				  fields: [
					{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Board"), in_list_view: 1, reqd: 1, columns: 6 },
					{ fieldname: "qty", fieldtype: "Float", label: __("Sheets"), in_list_view: 1, reqd: 1, columns: 3 },
				  ] },
				{ fieldname: "offcuts", fieldtype: "Table", label: __("Offcuts kept"), cannot_add_rows: false, in_place_edit: true, data: [],
				  fields: [
					{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Board"), in_list_view: 1, reqd: 1, columns: 4 },
					{ fieldname: "length", fieldtype: "Int", label: __("Length (mm)"), in_list_view: 1, reqd: 1, columns: 2 },
					{ fieldname: "width", fieldtype: "Int", label: __("Width (mm)"), in_list_view: 1, reqd: 1, columns: 2 },
					{ fieldname: "qty", fieldtype: "Int", label: __("Qty"), in_list_view: 1, default: 1, columns: 1 },
				  ] },
			],
			primary_action_label: __("Save cut result"),
			primary_action: (v) => {
				const clean = (rows, keys) => (rows || []).filter((r) => r.item_code).map((r) => Object.fromEntries(keys.map((k) => [k, r[k]])));
				const args = {
					machine_job: j.name,
					sheets: clean(v.sheets, ["item_code", "qty"]),
					offcuts: clean(v.offcuts, ["item_code", "length", "width", "qty"]).map((o) => ({ ...o, qty: o.qty || 1 })),
				};
				frappe.call({
					method: MJ_CUT_RESULT,
					args,
					freeze: true,
					callback: () => {
						d.hide();
						frappe.show_alert({ message: __("Cut result saved"), indicator: "green" });
					},
					error: () => {
						// the job is already stopped: never lose that because the cut result couldn't be saved
						d.hide();
						frappe.show_alert({ message: __("The cut result couldn't be saved yet; the job's time is kept. Tell the production manager."), indicator: "orange" }, 10);
					},
				});
			},
			secondary_action_label: __("Skip"),
			secondary_action: () => d.hide(),
		});
		d.show();
	}

	log_other_work() {
		const b = this.board;
		const me = b.me;
		const d = new frappe.ui.Dialog({
			title: __("Log other work on {0}", [b.machine.name]),
			fields: [
				{ fieldname: "kind", fieldtype: "Select", label: __("What"), reqd: 1, options: b.other_kinds.join("\n"), default: b.other_kinds[0],
				  description: __("Stock = drawer parts, backsplashes, upstands. Not charged to any kitchen.") },
				{ fieldname: "remarks", fieldtype: "Small Text", label: __("Details") },
				{ fieldname: "employee", fieldtype: "Link", options: "Employee", label: __("Who"), reqd: 1, default: me ? me.name : null },
				{ fieldname: "role", fieldtype: "Select", label: __("Role"), reqd: 1, options: b.roles.join("\n"), default: b.roles[0] },
				{ fieldname: "already_done", fieldtype: "Check", label: __("Already done (enter the times)") },
				{ fieldname: "from_time", fieldtype: "Datetime", label: __("From"), depends_on: "already_done", mandatory_depends_on: "already_done" },
				{ fieldname: "to_time", fieldtype: "Datetime", label: __("To"), depends_on: "already_done", mandatory_depends_on: "already_done" },
			],
			primary_action_label: __("Log it"),
			primary_action: (v) => {
				d.hide();
				const args = { workstation: b.machine.name, kind: v.kind, remarks: v.remarks, employee: v.employee, role: v.role };
				if (v.already_done) Object.assign(args, { from_time: v.from_time, to_time: v.to_time });
				this.call("log_other_work", args).then(() => this.refresh());
			},
		});
		d.show();
	}
}
