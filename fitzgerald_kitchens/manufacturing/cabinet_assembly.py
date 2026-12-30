# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Assembly, tracked per cabinet (factory calls, 23 Dec).

- A cabinet maker scans or picks a cabinet's label (a line of the unit's Delivery Manifest) and clocks on. They
  can pause and resume; when finished they clock off with a photo of the cabinet and, if need be, an issue.
- Several makers work at once, each on their own cabinet of the same unit. A maker is on one cabinet at a time.
- The timer doesn't count breaks or time after the shift (shift.working_minutes).
- When every cabinet of the unit is done, its Assembly task is completed: the task's on_update completes the
  Assembly Job Card (kitchen_production.complete_stage) and makes the unit, ready for packaging.

The Job Card gets the cabinets' time through time_logs_for_task. ERPNext totals a Job Card's time as the span its
time logs cover (overlapping logs count once) and refuses an employee's logs that overlap their logs on any
Job Card, so each maker's sessions are merged, cut to working periods and laid out without overlapping: at the
real time where it's free on the card, the rest after the shift. The minutes are exact; only the clock times of
overlapping work move. Kitchens assembled at the same time share the Assembly workstation: ensure_assembly_capacity
lets them (ERPNext otherwise refuses a workstation's logs that overlap another Job Card's)."""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from fitzgerald_kitchens.manufacturing.shift import is_break, shift_bounds, shift_summary, working_minutes, working_periods

ACCESS_ROLES = frozenset({"My Tasks User", "Manufacturing User", "Manufacturing Manager", "System Manager", "Administrator"})
# the Delivery Manifest lines assembled one by one (panels, worktops, appliances aren't)
CABINET_CATEGORIES = {"cabinet"}
ASSEMBLY = "Assembly"
CLOSED_TASK = ("Completed", "Cancelled", "Template")
# how many units' Job Cards can run on the Assembly workstation at once (benches in use at the same time)
ASSEMBLY_CAPACITY = 20


# ------------------------------------------------------------------ setup


def ensure_assembly_capacity(capacity: int = ASSEMBLY_CAPACITY):
	"""Let several units' Assembly Job Cards overlap on the Assembly workstation(s): each Assembly Bench
	workstation's production capacity raised to `capacity` (a higher one already set is kept)."""
	for ws in frappe.get_all("Workstation", filters={"workstation_type": "Assembly Bench"}, fields=["name", "production_capacity"]):
		if cint(ws.production_capacity) < capacity:
			frappe.db.set_value("Workstation", ws.name, "production_capacity", capacity)


# ------------------------------------------------------------------ lookups


def _check_access():
	if frappe.session.user == "Guest" or not ACCESS_ROLES.intersection(frappe.get_roles()):
		frappe.throw(_("Not permitted to use Cabinet Assembly"), frappe.PermissionError)


def _employee(employee: str | None = None) -> dict:
	"""The cabinet maker: the one picked (a shared tablet), else the Employee linked to the user."""
	if not employee:
		employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
	if not employee:
		frappe.throw(_("Pick the cabinet maker: no Employee is linked to your user."), title=_("Who's working?"))
	row = frappe.db.get_value("Employee", employee, ["name", "employee_name", "status"], as_dict=True)
	if not row or row.status != "Active":
		frappe.throw(_("Employee {0} isn't an active employee.").format(employee))
	return row


def _is_cabinet(line) -> bool:
	"""A piece the factory makes, so scanned at Assembly: a cabinet, and every other line with its own Item (a
	filler, plinth, gable, panel, door: CAB-/PNL- Items); not the appliances and accessories (no Item of theirs)."""
	return bool(line.get("item")) or (line.get("category") or "").strip().lower() in CABINET_CATEGORIES


def _describe(line) -> str:
	return " · ".join(x for x in (line.get("description"), line.get("cabinet_type")) if x) or line.get("label_code")


def _manifest(project: str) -> str | None:
	return frappe.db.get_value("Delivery Manifest", {"project": project}, "name")


def _cabinet_lines(manifest: str | None) -> list[dict]:
	if not manifest:
		return []
	lines = frappe.get_all("Delivery Manifest Line", filters={"parent": manifest, "parenttype": "Delivery Manifest"},
	                       fields=["name", "label_code", "description", "room", "category", "cabinet_type", "size", "copy_no", "idx", "item"],
	                       order_by="idx")
	return [l for l in lines if l.label_code and _is_cabinet(l)]


def _assembly_task(project: str) -> dict | None:
	return frappe.db.get_value("Task", {"project": project, "type": ASSEMBLY, "status": ["!=", "Template"]},
	                           ["name", "subject", "status", "fk_job_card"], as_dict=True, order_by="creation asc")


def _find_line(label: str) -> dict | None:
	"""The Delivery Manifest line of a scanned or typed label (a scanned link or a code; any case)."""
	from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.label_scan import normalize_scanned_qr_text

	code = normalize_scanned_qr_text(label)
	if not code:
		return None
	fields = ["name", "parent", "label_code", "description", "room", "category", "cabinet_type", "size", "copy_no", "item"]
	rows = frappe.get_all("Delivery Manifest Line", filters={"label_code": code, "parenttype": "Delivery Manifest"}, fields=fields, limit=1)
	if not rows:
		rows = frappe.db.sql(f"""select {", ".join(f"`{f}`" for f in fields)} from `tabDelivery Manifest Line`
			where parenttype = 'Delivery Manifest' and upper(label_code) = upper(%s) limit 1""", (code,), as_dict=True)
	return rows[0] if rows else None


def _kitchen_title(project: str) -> str:
	return frappe.db.get_value("Project", project, "project_name") or project


# ------------------------------------------------------------------ page API


@frappe.whitelist()
def lookup_label(label: str) -> dict:
	"""A scanned or typed label: its cabinet and its unit (project and Assembly task)."""
	_check_access()
	line = _find_line(label)
	if not line:
		frappe.throw(_("No cabinet has the label {0}.").format(frappe.bold(label)), title=_("Unknown label"))
	if not _is_cabinet(line):
		frappe.throw(_("{0} ({1}) isn't made in the factory (an appliance or accessory), so it isn't scanned here.").format(
			frappe.bold(line.label_code), _describe(line)), title=_("Not made here"))
	project = frappe.db.get_value("Delivery Manifest", line.parent, "project")
	task = _assembly_task(project) if project else None
	if not task:
		frappe.throw(_("{0}'s unit has no Assembly task.").format(frappe.bold(line.label_code)), title=_("No Assembly task"))
	return {"label_code": line.label_code, "cabinet": _describe(line), "room": line.room, "size": line.size,
	        "project": project, "kitchen": _kitchen_title(project), "task": task.name}


@frappe.whitelist()
def get_kitchens() -> list[dict]:
	"""Units with cabinets to assemble: an Assembly task still open and a Delivery Manifest with cabinets."""
	_check_access()
	out = []
	tasks = frappe.get_all("Task", filters={"type": ASSEMBLY, "status": ["not in", CLOSED_TASK], "project": ["is", "set"]},
	                       fields=["name", "project", "status"], order_by="exp_start_date asc, creation asc")
	for t in tasks:
		lines = _cabinet_lines(_manifest(t.project))
		if not lines:
			continue
		done = frappe.db.count("Cabinet Assembly Log", {"task": t.name, "status": "Done",
		                                               "label_code": ["in", [l.label_code for l in lines]]})
		working = frappe.db.count("Cabinet Assembly Log", {"task": t.name, "status": "Working"})
		out.append({"project": t.project, "kitchen": _kitchen_title(t.project), "task": t.name, "total": len(lines),
		            "done": done, "working": working})
	return out


def _session_minutes(log, at) -> float:
	"""A log's working minutes so far, its open session counted up to `at`."""
	total = 0.0
	for s in log.get("sessions") or []:
		total += working_minutes(s.from_time, s.to_time or at, s.employee)
	return round(total, 2)


def _open_session(log):
	return next((s for s in log.sessions if not s.to_time), None)


def _log_state(log, at=None) -> dict:
	at = at or now_datetime()
	running = _open_session(log)
	return {"name": log.name, "label_code": log.label_code, "cabinet": log.cabinet, "room": log.room, "size": log.size,
	        "project": log.project, "kitchen": _kitchen_title(log.project), "task": log.task, "status": log.status,
	        "employee": log.employee, "employee_name": log.employee_name, "working_minutes": _session_minutes(log, at),
	        "running_since": running.from_time if running else None, "photo": log.photo, "has_issue": cint(log.has_issue),
	        "issue": log.issue}


def _current_log(employee: str) -> str | None:
	"""The cabinet the maker is clocked on to (else the one they paused last)."""
	return (frappe.db.get_value("Cabinet Assembly Log", {"employee": employee, "status": "Working"}, "name")
	        or frappe.db.get_value("Cabinet Assembly Log", {"employee": employee, "status": "Paused"}, "name", order_by="modified desc"))


@frappe.whitelist()
def get_kitchen(project: str, employee: str | None = None) -> dict:
	"""A unit's cabinets, each not started, working, paused or done, its progress, and the maker's current cabinet."""
	_check_access()
	at = now_datetime()
	task = _assembly_task(project)
	lines = _cabinet_lines(_manifest(project))
	logs = {}
	if task:
		for name in frappe.get_all("Cabinet Assembly Log", filters={"task": task.name}, pluck="name"):
			log = frappe.get_doc("Cabinet Assembly Log", name)
			logs[log.label_code] = log
	cabinets = []
	for l in lines:
		log = logs.get(l.label_code)
		state = _log_state(log, at) if log else {"status": "Not Started", "working_minutes": 0}
		cabinets.append({**state, "label_code": l.label_code, "cabinet": _describe(l), "room": l.room, "size": l.size})
	done = sum(1 for c in cabinets if c["status"] == "Done")
	me = None
	try:
		me = _employee(employee).name
	except frappe.ValidationError:
		frappe.clear_messages()
	current = _current_log(me) if me else None
	return {"project": project, "kitchen": _kitchen_title(project), "task": task.name if task else None,
	        "task_status": task.status if task else None, "cabinets": cabinets, "total": len(cabinets), "done": done,
	        "progress": round(done / len(cabinets) * 100) if cabinets else 0,
	        "current": _log_state(frappe.get_doc("Cabinet Assembly Log", current), at) if current else None,
	        "employee": me, "on_break": is_break(at, me), "server_now": str(at), "shift": shift_summary(me, at)}


@frappe.whitelist()
def get_current(employee: str | None = None) -> dict | None:
	"""The maker's current cabinet (clocked on or paused), if any."""
	_check_access()
	name = _current_log(_employee(employee).name)
	return _log_state(frappe.get_doc("Cabinet Assembly Log", name)) if name else None


def _get_log(log: str):
	doc = frappe.get_doc("Cabinet Assembly Log", log)
	doc.flags.ignore_permissions = True
	return doc


def _close_session(doc, at):
	running = _open_session(doc)
	if running:
		running.to_time = max(get_datetime(at), get_datetime(running.from_time))


@frappe.whitelist(methods=["POST"])
def clock_on(label: str, employee: str | None = None) -> dict:
	"""Clock the maker on to a cabinet: a new log, or a paused one resumed. Refused while the unit waits for its
	final drawing, once its Assembly is complete, for a cabinet already done or with someone else on it, or
	while the maker is still clocked on to another cabinet."""
	from fitzgerald_kitchens.fitzgerald_kitchens.utils.final_manifest import check_task_can_start

	_check_access()
	at = now_datetime()
	maker = _employee(employee)
	info = lookup_label(label)
	check_task_can_start(info["task"])
	task_status = frappe.db.get_value("Task", info["task"], "status")
	if task_status in CLOSED_TASK:
		frappe.throw(_("Assembly of {0} is already {1}.").format(frappe.bold(info["kitchen"]), _(task_status).lower()),
		             title=_("Assembly closed"))

	name = frappe.db.get_value("Cabinet Assembly Log", {"task": info["task"], "label_code": info["label_code"]}, "name")
	other = frappe.db.get_value("Cabinet Assembly Log", {"employee": maker.name, "status": "Working", "name": ["!=", name or ""]},
	                            ["name", "label_code"], as_dict=True)
	if other:
		frappe.throw(_("{0} is still clocked on to cabinet {1}: pause it or clock off first.").format(
			maker.employee_name, frappe.bold(other.label_code)), title=_("Already clocked on"))

	if name:
		doc = _get_log(name)
		if doc.status == "Done":
			frappe.throw(_("Cabinet {0} is already done.").format(frappe.bold(doc.label_code)), title=_("Already done"))
		if doc.status == "Working":
			if doc.employee != maker.name:
				frappe.throw(_("{0} is working on cabinet {1}.").format(doc.employee_name or doc.employee, frappe.bold(doc.label_code)),
				             title=_("Someone's on it"))
			return _log_state(doc, at)
	else:
		line = _find_line(info["label_code"])
		doc = frappe.new_doc("Cabinet Assembly Log")
		doc.update({"project": info["project"], "task": info["task"], "delivery_manifest": line.parent, "manifest_line": line.name,
		            "label_code": line.label_code, "cabinet": info["cabinet"], "room": line.room, "size": line.size})
		doc.flags.ignore_permissions = True
	doc.employee = maker.name
	doc.status = "Working"
	doc.append("sessions", {"employee": maker.name, "from_time": at})
	doc.save()
	_start_task(info["task"], at)
	return _log_state(doc, at)


def _start_task(task: str, at):
	"""The Assembly task shows as Working from the first clock-on."""
	t = frappe.get_doc("Task", task)
	if t.status not in ("Open", "Overdue"):
		return
	t.status = "Working"
	if not t.act_start_date:
		t.act_start_date = get_datetime(at).date()
	t.flags.ignore_permissions = True
	t.save()


@frappe.whitelist(methods=["POST"])
def pause(log: str) -> dict:
	_check_access()
	at = now_datetime()
	doc = _get_log(log)
	if doc.status != "Working":
		frappe.throw(_("Cabinet {0} isn't clocked on.").format(frappe.bold(doc.label_code)))
	_close_session(doc, at)
	doc.status = "Paused"
	doc.save()
	return _log_state(doc, at)


@frappe.whitelist(methods=["POST"])
def resume(log: str, employee: str | None = None) -> dict:
	return clock_on(frappe.db.get_value("Cabinet Assembly Log", log, "label_code"), employee)


def _is_cabinet_log(doc) -> bool:
	return (frappe.db.get_value("Delivery Manifest Line", doc.manifest_line, "category") or "").strip().lower() in CABINET_CATEGORIES


@frappe.whitelist()
def get_cabinet_materials(log: str) -> dict:
	"""For clocking off: whether it's a cabinet (only cabinets report material), and its unit's Assembly lines
	(hinges, plates, legs, handles) to fill in, each at 0."""
	_check_access()
	doc = _get_log(log)
	if not _is_cabinet_log(doc):
		return {"is_cabinet": False, "lines": []}
	from fitzgerald_kitchens.manufacturing.stage_materials import planned_lines

	lines = planned_lines(frappe.get_doc("Task", doc.task))
	return {"is_cabinet": True, "lines": [{"item_code": l["item_code"], "item_name": l["item_name"], "qty": 0, "uom": l["uom"]} for l in lines]}


def _take_material(doc, materials) -> str | None:
	"""The material used on the cabinet, out of stock now (onto the factory floor), recorded on its log."""
	from fitzgerald_kitchens.manufacturing.kitchen_production import as_system
	from fitzgerald_kitchens.manufacturing.stage_materials import move_to_floor, parse_report

	used = parse_report(materials)
	doc.set("materials", [{"item_code": m["item_code"], "qty": m["qty"]} for m in used])
	if not used:
		return None
	task = frappe.get_doc("Task", doc.task)
	with as_system():
		return move_to_floor(task, used, note=_("Material used on {0} ({1}) by {2}.").format(doc.label_code, doc.cabinet, doc.employee_name))


@frappe.whitelist(methods=["POST"])
def clock_off(log: str, photo: str | None = None, issue: str | None = None, materials: str | list | None = None) -> dict:
	"""The cabinet done: its open session closed, the photo attached, the issue (if any) noted and, for a cabinet,
	the material used on it taken out of stock. The unit's last piece completes its Assembly task."""
	_check_access()
	at = now_datetime()
	doc = _get_log(log)
	if doc.status == "Done":
		frappe.throw(_("Cabinet {0} is already done.").format(frappe.bold(doc.label_code)), title=_("Already done"))
	if materials is not None and _is_cabinet_log(doc):
		doc.stock_entry = _take_material(doc, materials)
	_close_session(doc, at)
	doc.status = "Done"
	doc.to_time = at
	issue = (issue or "").strip()
	doc.has_issue = 1 if issue else 0
	doc.issue = issue or None
	if photo:
		doc.photo = photo
	doc.save()
	if photo:
		_attach_photo(doc, photo)
	result = _log_state(doc, at)
	result.update(_complete_if_all_done(doc.task, doc.project))
	return result


def _attach_photo(doc, file_url: str):
	"""The uploaded photo's File attached to the log (it's uploaded before the log is done, unattached)."""
	name = frappe.db.get_value("File", {"file_url": file_url, "attached_to_name": ["is", "not set"]}, "name", order_by="creation desc")
	if name:
		frappe.db.set_value("File", name, {"attached_to_doctype": doc.doctype, "attached_to_name": doc.name,
		                                   "attached_to_field": "photo"})


def _complete_if_all_done(task: str, project: str) -> dict:
	"""Every cabinet done: the Assembly task completed (its on_update completes the Job Card and makes the
	unit). A task that can't complete (e.g. a task it depends on still open) is flagged; the cabinet stays done."""
	codes = [l.label_code for l in _cabinet_lines(_manifest(project))]
	done = set(frappe.get_all("Cabinet Assembly Log", filters={"task": task, "status": "Done"}, pluck="label_code"))
	left = [c for c in codes if c not in done]
	result = {"cabinets_left": len(left), "assembly_complete": False}
	if left or not codes:
		return result
	t = frappe.get_doc("Task", task)
	if t.status == "Completed":
		result["assembly_complete"] = True
		return result
	frappe.db.savepoint("fk_assembly_done")
	try:
		t.status = "Completed"
		t.progress = 100
		t.flags.ignore_permissions = True
		t.save()
	except Exception as e:
		frappe.db.rollback(save_point="fk_assembly_done")
		frappe.log_error(title=f"Assembly task {task} not completed", message=frappe.get_traceback())
		frappe.clear_messages()
		result["message"] = _("Every cabinet is done, but the Assembly task {0} couldn't be completed: {1}").format(task, str(e))
		return result
	result["assembly_complete"] = True
	result["message"] = _("Every cabinet of {0} is done: Assembly is complete and it's ready for packaging.").format(_kitchen_title(project))
	return result


# ------------------------------------------------------------------ the Assembly Job Card's time


def _merge(intervals: list[tuple]) -> list[tuple]:
	out = []
	for start, end in sorted(intervals):
		if out and start <= out[-1][1]:
			out[-1] = (out[-1][0], max(out[-1][1], end))
		else:
			out.append((start, end))
	return out


def _working_parts(start: datetime, end: datetime, employee: str | None = None) -> list[tuple]:
	"""The parts of a stretch that fall in the person's working periods (the same rule as working_minutes)."""
	parts, day = [], start.date() - timedelta(days=1)
	while day <= end.date():
		for p_start, p_end in working_periods(day, employee):
			s, e = max(start, p_start), min(end, p_end)
			if e > s:
				parts.append((s, e))
		day += timedelta(days=1)
	return parts


def _free(start: datetime, end: datetime, blocked: list[tuple]) -> list[tuple]:
	"""The parts of [start, end) not covered by `blocked` (merged, sorted)."""
	out, cursor = [], start
	for b_start, b_end in blocked:
		if b_end <= cursor or b_start >= end:
			continue
		if b_start > cursor:
			out.append((cursor, b_start))
		cursor = max(cursor, b_end)
		if cursor >= end:
			break
	if cursor < end:
		out.append((cursor, end))
	return out


def _after_shift_windows(start: datetime, employee: str | None = None):
	"""Time outside the person's shift from `start` on: each gap from a shift's end to the next one's start."""
	day = start.date() - timedelta(days=1)
	for _ in range(370):
		today, tomorrow = shift_bounds(day, employee), shift_bounds(day + timedelta(days=1), employee)
		if not today or not tomorrow:
			return  # no shift: there's no time outside it
		w_start, w_end = today[1], tomorrow[0]
		if w_end > start and w_end > w_start:
			yield max(w_start, start), w_end
		day += timedelta(days=1)


def _busy_on_other_cards(employee: str, job_card: str | None, since: datetime) -> list[tuple]:
	rows = frappe.db.sql(
		"""select tl.from_time, tl.to_time from `tabJob Card Time Log` tl join `tabJob Card` jc on jc.name = tl.parent
		where tl.parenttype = 'Job Card' and tl.employee = %s and jc.docstatus < 2 and jc.name != %s
		and tl.from_time is not null and tl.to_time is not null and tl.to_time > %s""",
		(employee, job_card or "", since), as_dict=True)
	return [(get_datetime(r.from_time), get_datetime(r.to_time)) for r in rows]


def time_logs_for_task(task: str) -> list[dict]:
	"""The Assembly task's cabinet time for its Job Card: [{"employee", "from_time", "to_time", "piece"}], one slice
	per stretch of each cabinet (its label as the piece), none overlapping another on the card or the maker's logs
	on other Job Cards, totalling each cabinet's working minutes (breaks and after-shift time left out)."""
	sessions = frappe.db.sql(
		"""select s.employee, s.from_time, s.to_time, l.label_code from `tabCabinet Assembly Session` s
		join `tabCabinet Assembly Log` l on l.name = s.parent
		where s.parenttype = 'Cabinet Assembly Log' and l.task = %s and s.from_time is not null and s.to_time is not null""",
		(task,), as_dict=True)
	if not sessions:
		return []
	# each cabinet's own stretches (a maker is on one cabinet at a time), so the card shows the time per piece
	by_piece = {}
	for s in sessions:
		start, end = get_datetime(s.from_time).replace(microsecond=0), get_datetime(s.to_time).replace(microsecond=0)
		if end > start:
			by_piece.setdefault((s.employee, s.label_code), []).append((start, end))
	by_maker = {employee for employee, _label in by_piece}
	pieces = []
	for (employee, label), stretches in by_piece.items():
		for start, end in _merge(stretches):
			pieces.extend((employee, s, e, label) for s, e in _working_parts(start, end, employee))
	if not pieces:
		return []
	pieces.sort(key=lambda p: (p[1], p[0] or ""))
	since = pieces[0][1]
	job_card = frappe.db.get_value("Task", task, "fk_job_card")
	# the task's My Tasks time goes on the same card
	placed = [(get_datetime(r.from_time), get_datetime(r.to_time)) for r in frappe.db.sql(
		"""select td.from_time, td.to_time from `tabTimesheet Detail` td join `tabTimesheet` ts on ts.name = td.parent
		where td.task = %s and ts.docstatus = 1 and td.from_time is not null and td.to_time is not null""", (task,), as_dict=True)]
	busy = {e: _busy_on_other_cards(e, job_card, since) for e in by_maker if e}
	logs = []
	for employee, start, end, label in pieces:
		blocked = _merge(placed + busy.get(employee, []))
		left = end - start
		# its real time, where it's free
		slots = _free(start, end, blocked)
		for s, e in slots:
			logs.append({"employee": employee, "from_time": s, "to_time": e, "piece": label})
			placed.append((s, e))
			left -= e - s
		# the rest after the shift, in the first free time
		if left > timedelta(0):
			blocked = _merge(placed + busy.get(employee, []))
			for w_start, w_end in _after_shift_windows(start, employee):
				for s, e in _free(w_start, w_end, blocked):
					take = min(e - s, left)
					logs.append({"employee": employee, "from_time": s, "to_time": s + take, "piece": label})
					placed.append((s, s + take))
					left -= take
					if left <= timedelta(0):
						break
				if left <= timedelta(0):
					break
	return logs
