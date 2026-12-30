// Copyright (c) 2026, talpha solutions and contributors
// For license information, please see license.txt

// Cabinet makers scan a piece's label to start it and scan it again to finish it (or pick it and use the
// buttons): they can pause and resume, and finishing takes a photo
// and, if need be, an issue. The timer counts working time only: breaks and time outside the shift don't count.

const CAB_ASM_API = "fitzgerald_kitchens.manufacturing.cabinet_assembly.";
const CAB_ASM_EMPLOYEE_KEY = "cabinet_assembly_employee";
const CAB_ASM_PROJECT_KEY = "cabinet_assembly_project";
const CAB_ASM_REFRESH_MS = 30000;

// the server's "YYYY-MM-DD HH:MM:SS" as the same wall-clock time here (the shift is in factory time)
function cab_asm_wall_clock(value) {
	const [date, time = "0:0:0"] = String(value).split(" ");
	const [y, mo, d] = date.split("-").map(Number);
	const [h, mi, sec] = time.split(":").map(Number);
	return new Date(y, mo - 1, d, h, mi, Math.floor(sec || 0));
}

frappe.pages["cabinet-assembly"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Cabinet Assembly"),
		single_column: true,
	});
	frappe.cabinet_assembly_page = new CabinetAssemblyPage(page);
};

frappe.pages["cabinet-assembly"].on_page_show = function () {
	const me = frappe.cabinet_assembly_page;
	if (!me) {
		return;
	}
	if (frappe.route_options?.project) {
		me.project = frappe.route_options.project;
		frappe.route_options = null;
	}
	me.start_timers();
	me.load_kitchens();
};

frappe.pages["cabinet-assembly"].on_page_hide = function () {
	frappe.cabinet_assembly_page?.stop_timers();
};

class CabinetAssemblyPage {
	constructor(page) {
		this.page = page;
		this.project = localStorage.getItem(CAB_ASM_PROJECT_KEY) || "";
		this.selected = null; // label code of the cabinet picked
		this.data = null;
		this.clock_offset = 0;
		this.$wrapper = $(frappe.render_template("cabinet_assembly")).appendTo(this.page.main);
		this.page.set_secondary_action(__("Refresh"), () => this.refresh(), "refresh");
		this.make_employee_field();
		this.bind_events();
		this.render();
	}

	// ------------------------------------------------------------ setup

	make_employee_field() {
		this.employee_field = frappe.ui.form.make_control({
			parent: this.$wrapper.find(".cab-asm-employee-field"),
			df: {
				fieldtype: "Link",
				options: "Employee",
				fieldname: "employee",
				placeholder: __("Your name"),
				filters: { status: "Active" },
				change: () => {
					const value = this.employee_field.get_value() || "";
					if (value === (this.employee || "")) {
						return;
					}
					this.employee = value;
					localStorage.setItem(CAB_ASM_EMPLOYEE_KEY, value);
					this.refresh();
				},
			},
			render_input: true,
		});
		this.employee = localStorage.getItem(CAB_ASM_EMPLOYEE_KEY) || "";
		if (this.employee) {
			this.employee_field.set_value(this.employee);
		}
	}

	bind_events() {
		const me = this;
		this.$scan = this.$wrapper.find(".cab-asm-scan-input");
		this.$scan.on("keydown", (e) => {
			if (e.key === "Enter") {
				e.preventDefault();
				me.scan();
			}
		});
		this.$wrapper.find(".cab-asm-scan-go").on("click", () => me.scan());

		// a hardware scanner types into the page: send its keystrokes to the scan box
		$(document).on("keydown.cabinet_assembly", (e) => {
			if (!me.$wrapper.is(":visible") || $(".modal:visible").length) {
				return;
			}
			if ($(e.target).is("input, textarea, select, [contenteditable]")) {
				return;
			}
			if (e.key && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
				me.$scan.focus();
			}
		});

		this.$wrapper.find(".cab-asm-kitchen-select").on("change", function () {
			me.project = $(this).val() || "";
			me.selected = null;
			localStorage.setItem(CAB_ASM_PROJECT_KEY, me.project);
			me.refresh();
		});

		this.$wrapper.on("click", ".cab-asm-check-row", function () {
			me.selected = $(this).data("label");
			me.render();
		});

		this.$wrapper.find(".cab-asm-btn-on").on("click", () => me.clock_on());
		this.$wrapper.find(".cab-asm-btn-pause").on("click", () => me.pause());
		this.$wrapper.find(".cab-asm-btn-off").on("click", () => me.clock_off());
	}

	start_timers() {
		this.stop_timers();
		this._tick = setInterval(() => this.tick(), 1000);
		this._refresh = setInterval(() => {
			if (this.$wrapper.is(":visible") && !$(".modal:visible").length) {
				this.refresh(true);
			}
		}, CAB_ASM_REFRESH_MS);
	}

	stop_timers() {
		clearInterval(this._tick);
		clearInterval(this._refresh);
	}

	// ------------------------------------------------------------ data

	load_kitchens() {
		frappe.call({
			method: CAB_ASM_API + "get_kitchens",
			callback: (r) => {
				this.kitchens = r.message || [];
				// a kitchen remembered on this device that's no longer waiting (done, or deleted) is forgotten
				if (this.project && !this.kitchens.some((k) => k.project === this.project)) {
					this.project = "";
					this.selected = null;
					localStorage.removeItem(CAB_ASM_PROJECT_KEY);
				}
				this.render_kitchen_select();
				this.refresh();
			},
		});
	}

	render_kitchen_select() {
		const $select = this.$wrapper.find(".cab-asm-kitchen-select").empty();
		$select.append(`<option value="">${__("Pick a kitchen")}</option>`);
		const listed = new Set();
		for (const k of this.kitchens || []) {
			listed.add(k.project);
			$select.append(
				$("<option>")
					.val(k.project)
					.text(`${k.kitchen} (${k.done}/${k.total})`)
			);
		}
		// a kitchen reached by scanning that isn't in the list (e.g. just completed)
		if (this.project && !listed.has(this.project) && this.data?.project === this.project) {
			$select.append($("<option>").val(this.project).text(this.data.kitchen));
		}
		$select.val(this.project || "");
	}

	refresh(quiet) {
		if (!this.project) {
			this.data = null;
			this.render();
			return Promise.resolve();
		}
		return frappe.call({
			method: CAB_ASM_API + "get_kitchen",
			args: { project: this.project, employee: this.employee || null },
			freeze: !quiet,
			callback: (r) => {
				this.data = r.message;
				this.set_clock(this.data.server_now);
				if (!this.employee && this.data.employee) {
					this.employee = this.data.employee;
					this.employee_field.set_value(this.employee);
				}
				if (!this.selected && this.data.current && this.data.current.project === this.project) {
					this.selected = this.data.current.label_code;
				}
				this.render_kitchen_select();
				this.render();
			},
		});
	}

	set_clock(server_now) {
		if (server_now) {
			this.clock_offset = cab_asm_wall_clock(server_now).getTime() - Date.now();
		}
	}

	now() {
		// the server's wall-clock time (the shift is in the factory's time)
		return new Date(Date.now() + this.clock_offset);
	}

	scan() {
		const label = (this.$scan.val() || "").trim();
		this.$scan.val("");
		if (!label) {
			return;
		}
		frappe.call({
			method: CAB_ASM_API + "lookup_label",
			args: { label },
			callback: (r) => {
				const info = r.message;
				this.project = info.project;
				this.selected = info.label_code;
				localStorage.setItem(CAB_ASM_PROJECT_KEY, this.project);
				this.refresh().then(() => this.scanned(info));
			},
		});
	}

	// a scan starts the piece, and scanning it again finishes it: not started (or paused) clocks on, working
	// clocks off (the photo and, for a cabinet, the material used)
	scanned(info) {
		const cab = this.focus();
		if (!cab) {
			frappe.show_alert({ message: __("{0}: {1}", [info.label_code, info.cabinet]), indicator: "blue" });
			return;
		}
		const mine = !cab.employee || cab.employee === this.employee;
		if (cab.status === "Done") {
			frappe.show_alert({ message: __("{0} is already done.", [cab.label_code]), indicator: "orange" });
		} else if (cab.status === "Working" && mine) {
			this.clock_off();
		} else if (cab.status === "Working") {
			frappe.show_alert({ message: __("{0} is being worked on by {1}.", [cab.label_code, cab.employee_name || cab.employee]), indicator: "orange" });
		} else {
			this.clock_on();
		}
	}

	// ------------------------------------------------------------ actions

	need_employee() {
		if (this.employee) {
			return false;
		}
		frappe.msgprint(__("Pick the cabinet maker first."));
		return true;
	}

	act(method, args, then) {
		frappe.call({
			method: CAB_ASM_API + method,
			args,
			freeze: true,
			callback: (r) => {
				then?.(r.message || {});
				this.refresh(true);
				this.load_kitchens_quiet();
			},
		});
	}

	load_kitchens_quiet() {
		frappe.call({
			method: CAB_ASM_API + "get_kitchens",
			callback: (r) => {
				this.kitchens = r.message || [];
				this.render_kitchen_select();
			},
		});
	}

	clock_on() {
		const cab = this.focus();
		if (!cab || this.need_employee()) {
			return;
		}
		this.act("clock_on", { label: cab.label_code, employee: this.employee }, () => {
			frappe.show_alert({ message: __("Clocked on to {0}", [cab.label_code]), indicator: "green" });
		});
	}

	pause() {
		const cab = this.focus();
		if (cab?.name) {
			this.act("pause", { log: cab.name });
		}
	}

	clock_off() {
		const cab = this.focus();
		if (!cab?.name) {
			return;
		}
		// a cabinet reports the material used on it (the unit's Assembly lines, each from 0, and anything added)
		frappe.call({ method: `${CAB_ASM_API}get_cabinet_materials`, args: { log: cab.name } }).then((r) => {
			this.clock_off_dialog(cab, r.message || {});
		});
	}

	clock_off_dialog(cab, materials) {
		const material_fields = materials.is_cabinet
			? [
					{ fieldtype: "Section Break", label: __("Material used on this cabinet") },
					{
						fieldname: "materials",
						fieldtype: "Table",
						in_place_edit: true,
						data: (materials.lines || []).map((l) => ({ ...l })),
						fields: [
							{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Item"), in_list_view: 1, reqd: 1, columns: 5,
								get_query: () => ({ filters: { is_stock_item: 1, disabled: 0 } }) },
							{ fieldname: "qty", fieldtype: "Float", label: __("Used"), in_list_view: 1, columns: 3 },
							{ fieldname: "uom", fieldtype: "Data", label: __("Unit"), in_list_view: 1, read_only: 1, columns: 2 },
						],
					},
					{ fieldtype: "Section Break" },
			  ]
			: [];
		const dialog = new frappe.ui.Dialog({
			title: __("Clock off {0}", [cab.label_code]),
			size: materials.is_cabinet ? "large" : undefined,
			fields: [
				...material_fields,
				{ fieldtype: "HTML", fieldname: "photo_html" },
				{ fieldtype: "Check", fieldname: "has_issue", label: __("Flag an issue") },
				{
					fieldtype: "Small Text",
					fieldname: "issue",
					label: __("What's wrong?"),
					depends_on: "eval:doc.has_issue",
					mandatory_depends_on: "eval:doc.has_issue",
				},
			],
			primary_action_label: __("Clock Off"),
			primary_action: (values) => {
				const file = $photo.find("input[type=file]")[0].files[0];
				if (!file) {
					frappe.msgprint(__("Take a photo of the finished cabinet first."));
					return;
				}
				dialog.get_primary_btn().prop("disabled", true);
				this.upload_photo(file)
					.then((file_url) => {
						dialog.hide();
						this.act(
							"clock_off",
							{
								log: cab.name,
								photo: file_url,
								issue: values.has_issue ? values.issue : "",
								...(materials.is_cabinet
									? { materials: JSON.stringify((values.materials || []).filter((m) => m.item_code && flt(m.qty) > 0).map((m) => ({ item_code: m.item_code, qty: flt(m.qty) }))) }
									: {}),
							},
							(res) => {
								frappe.show_alert({ message: __("{0} done", [cab.label_code]), indicator: "green" });
								if (res.assembly_complete) {
									frappe.msgprint({ title: __("Assembly complete"), message: res.message, indicator: "green" });
								} else if (res.message) {
									frappe.msgprint({ title: __("Cabinet done"), message: res.message, indicator: "orange" });
								}
							}
						);
					})
					.catch((err) => {
						dialog.get_primary_btn().prop("disabled", false);
						frappe.msgprint(__("The photo couldn't be uploaded: {0}", [err?.message || err]));
					});
			},
		});
		const $photo = $(`
			<div class="cab-asm-photo">
				<label class="btn btn-default btn-lg cab-asm-photo-btn">
					<span class="fa fa-camera" aria-hidden="true"></span> <span class="cab-asm-photo-label">${__("Take photo")}</span>
					<input type="file" accept="image/*" capture="environment" hidden>
				</label>
				<img class="cab-asm-photo-preview" alt="">
			</div>`);
		dialog.fields_dict.photo_html.$wrapper.append($photo);
		$photo.find("input[type=file]").on("change", function () {
			const file = this.files[0];
			if (file) {
				$photo.find(".cab-asm-photo-preview").attr("src", URL.createObjectURL(file)).show();
				$photo.find(".cab-asm-photo-label").text(__("Retake photo"));
			}
		});
		dialog.show();
	}

	upload_photo(file) {
		// uploaded unattached; clock_off attaches the File to the log
		const form = new FormData();
		form.append("file", file, file.name || "cabinet.jpg");
		form.append("is_private", 1);
		form.append("folder", "Home/Attachments");
		return fetch("/api/method/upload_file", {
			method: "POST",
			headers: { Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
			body: form,
		})
			.then((res) => res.json().then((json) => ({ ok: res.ok, json })))
			.then(({ ok, json }) => {
				if (!ok || !json.message?.file_url) {
					throw new Error(json._server_messages || json.exception || __("upload failed"));
				}
				return json.message.file_url;
			});
	}

	// ------------------------------------------------------------ rendering

	focus() {
		// the cabinet picked, else the maker's current one
		const cabs = this.data?.cabinets || [];
		return cabs.find((c) => c.label_code === this.selected) || null;
	}

	render() {
		this.render_shift();
		this.render_focus();
		this.render_checklist();
	}

	render_shift() {
		const state = this.shift_state(this.now());
		const $badge = this.$wrapper.find(".cab-asm-shift-badge");
		$badge.removeClass("is-break is-off is-on");
		if (state === "working" && this.in_overtime(this.now())) {
			// outside the shift's hours, counted as overtime (its Shift Type allows it)
			$badge.addClass("is-on").text(__("Overtime"));
		} else if (state === "working") {
			$badge.addClass("is-on").text(__("Shift on"));
		} else if (state === "break") {
			$badge.addClass("is-break").text(__("Break"));
		} else {
			$badge.addClass("is-off").text(__("Outside shift"));
		}
	}

	render_focus() {
		const cab = this.focus();
		const $card = this.$wrapper.find(".cab-asm-focus-card");
		$card.find(".cab-asm-focus-empty").toggle(!cab);
		$card.find(".cab-asm-focus-body").toggle(!!cab);
		$card.removeClass("is-working is-paused is-done");
		if (!cab) {
			const current = this.data?.current;
			const msg = current
				? __("You're on {0} ({1}, {2}).", [current.label_code, current.kitchen, __(current.status)])
				: this.project
				? __("Pick a cabinet below, or scan its label.")
				: this.kitchens && !this.kitchens.length
				? __("No kitchens are waiting for assembly. A kitchen shows here once it's released to production (its Programming task completed) and its Delivery Manifest has cabinets.")
				: __("Pick a kitchen, or scan a cabinet's label.");
			$card.find(".cab-asm-focus-empty").text(msg);
			return;
		}
		const status = cab.status;
		$card.addClass(status === "Working" ? "is-working" : status === "Paused" ? "is-paused" : status === "Done" ? "is-done" : "");
		$card.find(".cab-asm-focus-code").text(cab.label_code);
		$card.find(".cab-asm-focus-desc").text(cab.cabinet || "");
		$card.find(".cab-asm-focus-meta").text([cab.room, cab.size ? cab.size + " mm" : ""].filter(Boolean).join(" · "));
		$card
			.find(".cab-asm-status-pill")
			.attr("class", "cab-asm-status-pill is-" + frappe.scrub(status))
			.text(__(status));
		const who = cab.employee_name || cab.employee;
		$card
			.find(".cab-asm-focus-who")
			.text(
				status === "Working"
					? __("{0} is clocked on", [who])
					: status === "Paused"
					? __("Paused by {0}", [who])
					: status === "Done"
					? __("Done by {0}", [who])
					: ""
			);
		const $done = $card.find(".cab-asm-focus-done").empty();
		if (status === "Done") {
			if (cab.photo) {
				$done.append(`<img class="cab-asm-done-photo" src="${encodeURI(cab.photo)}" alt="">`);
			}
			if (cab.has_issue) {
				$done.append($('<div class="cab-asm-issue">').text(__("Issue: {0}", [cab.issue || ""])));
			}
		}
		const done = status === "Done" || this.data?.task_status === "Completed";
		$card.find(".cab-asm-btn-on").toggle(!done && status !== "Working").text(status === "Paused" ? __("Resume") : __("Clock On"));
		$card.find(".cab-asm-btn-pause").toggle(status === "Working");
		$card.find(".cab-asm-btn-off").toggle(status === "Working" || status === "Paused");
		this.tick();
	}

	render_checklist() {
		const cabs = this.data?.cabinets || [];
		const total = cabs.length;
		const done = cabs.filter((c) => c.status === "Done").length;
		const pct = total ? Math.round((done / total) * 100) : 0;
		this.$wrapper.find(".cab-asm-progress-block").toggle(!!this.data);
		this.$wrapper
			.find(".cab-asm-progress-count")
			.text(
				this.data?.task_status === "Completed"
					? __("Assembly complete: {0} of {1} cabinets", [done, total])
					: __("{0} of {1} cabinets done", [done, total])
			);
		this.$wrapper.find(".cab-asm-progress-pct").text(`${pct}%`);
		this.$wrapper.find(".cab-asm-progress-fill").css("width", `${pct}%`);
		const $list = this.$wrapper.find(".cab-asm-checklist").empty();
		if (this.data && !total) {
			$list.append(`<div class="text-muted cab-asm-empty">${__("This kitchen's Delivery Manifest has no cabinets.")}</div>`);
		}
		for (const c of cabs) {
			const status = c.status;
			const icon =
				status === "Done" ? "fa-check-circle" : status === "Working" ? "fa-play-circle" : status === "Paused" ? "fa-pause-circle" : "fa-circle-o";
			const who = status === "Not Started" ? "" : c.employee_name || c.employee || "";
			const mins = c.working_minutes ? this.format_minutes(c.working_minutes) : "";
			const $row = $(`
				<div class="cab-asm-check-row is-${frappe.scrub(status)}" tabindex="0">
					<span class="fa ${icon} cab-asm-check-icon" aria-hidden="true"></span>
					<div class="cab-asm-check-body">
						<div class="cab-asm-check-code"></div>
						<div class="cab-asm-check-desc text-muted"></div>
					</div>
					<div class="cab-asm-check-side">
						<div class="cab-asm-check-status"></div>
						<div class="cab-asm-check-who text-muted"></div>
					</div>
				</div>`);
			$row.attr("data-label", c.label_code);
			$row.toggleClass("is-selected", c.label_code === this.selected);
			$row.find(".cab-asm-check-code").text(c.label_code + (c.has_issue ? "  ⚠" : ""));
			$row.find(".cab-asm-check-desc").text([c.cabinet, c.room].filter(Boolean).join(" · "));
			$row.find(".cab-asm-check-status").text(__(status));
			$row.find(".cab-asm-check-who").text([who, mins].filter(Boolean).join(" · "));
			$list.append($row);
		}
	}

	// ------------------------------------------------------------ the live timer

	tick() {
		this.render_shift();
		const cab = this.focus();
		if (!cab || !this.data) {
			return;
		}
		let minutes = cab.working_minutes || 0;
		const state = this.shift_state(this.now());
		if (cab.status === "Working") {
			// counted by the server up to server_now; add the working time since
			const since = cab_asm_wall_clock(this.data.server_now);
			minutes += this.working_minutes_between(since, this.now());
		}
		const total_seconds = Math.max(0, Math.floor(minutes * 60));
		const h = Math.floor(total_seconds / 3600);
		const m = Math.floor((total_seconds % 3600) / 60);
		const s = total_seconds % 60;
		this.$wrapper.find(".cab-asm-timer").text(`${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`);
		let note = "";
		if (cab.status === "Working") {
			note = state === "break" ? __("Break") : state === "off" ? __("Outside shift: not counting") : __("Counting");
		}
		this.$wrapper
			.find(".cab-asm-timer-note")
			.text(note)
			.toggleClass("is-break", cab.status === "Working" && state !== "working");
	}

	periods(day) {
		// the day's working periods: the shift with the breaks cut out (as shift.working_periods)
		const shift = this.data?.shift || { start: "07:00", end: "15:30", breaks: [] };
		const at = (hm) => {
			const [h, m] = hm.split(":").map(Number);
			const d = new Date(day);
			d.setHours(h, m, 0, 0);
			return d;
		};
		const out = [];
		let start = shift.start;
		for (const [b_start, b_end] of shift.breaks) {
			out.push([at(start), at(b_start)]);
			start = b_end;
		}
		out.push([at(start), at(shift.end)]);
		return out;
	}

	in_overtime(moment) {
		const shift = this.data?.shift;
		if (!shift?.overtime || !shift.shift_start) {
			return false;
		}
		const at = (hm) => {
			const [h, m] = hm.split(":").map(Number);
			const d = new Date(moment);
			d.setHours(h, m, 0, 0);
			return d;
		};
		return moment < at(shift.shift_start) || moment >= at(shift.shift_end);
	}

	shift_state(moment) {
		const periods = this.periods(moment);
		if (periods.some(([a, b]) => moment >= a && moment < b)) {
			return "working";
		}
		return moment > periods[0][0] && moment < periods[periods.length - 1][1] ? "break" : "off";
	}

	working_minutes_between(from, to) {
		if (!from || !to || to <= from) {
			return 0;
		}
		let total = 0;
		const day = new Date(from);
		day.setHours(0, 0, 0, 0);
		while (day <= to) {
			for (const [a, b] of this.periods(day)) {
				const overlap = Math.min(to, b) - Math.max(from, a);
				if (overlap > 0) {
					total += overlap;
				}
			}
			day.setDate(day.getDate() + 1);
		}
		return total / 60000;
	}

	format_minutes(minutes) {
		const m = Math.round(minutes);
		return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
	}
}
