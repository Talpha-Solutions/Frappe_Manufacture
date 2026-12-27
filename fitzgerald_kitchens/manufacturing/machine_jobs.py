# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Timing the factory's machines (factory calls, 23 Dec): the production manager puts kitchens on a machine for
the day as a Machine Job; its operators sign on at the machine (Machine Jobs page), pick their role and start,
pause and stop it. The timer counts working minutes only (see shift.py: no breaks, nothing after 15:30).

- A saw job is a book of up to 4 identical kitchens cut together, so its time is split equally across them.
  An edge bander or the Skipper takes one kitchen at a time.
- Machine time that isn't for a kitchen (Snag, Stock, Worktop, Maintenance) is a job of that kind: it counts
  towards the machine's capacity and downtime, never a kitchen's cost. Maintenance during a kitchen job is a
  pause with reason Maintenance, so it isn't charged to the kitchen either.
- Finishing a kitchen job completes each kitchen's task for that operation (unless it carries on in another
  job): the task's on_update completes its Job Card with the time from time_logs_for_task().
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, now_datetime, nowdate

from fitzgerald_kitchens.manufacturing.shift import working_minutes, working_periods

# the kinds of machine timed here and the operation each does
MACHINE_OPERATIONS = {"Saw": "Cut", "Edge Bander": "Edge", "Drill": "Drill"}
# the roles on each machine: a saw and an edge bander take 2 operators, the Skipper 1
ROLES = {"Cut": ["Operator", "Stacker"], "Edge": ["Infeed", "Outfeed"], "Drill": ["Operator"]}
# kitchens on one job: a book of up to 4 on a saw, one at a time elsewhere
MAX_UNITS = {"Cut": 4, "Edge": 1, "Drill": 1}
KITCHEN = "Kitchen"
OTHER_KINDS = ["Snag", "Stock", "Worktop", "Maintenance"]
PAUSE_REASONS = ["Break", "Maintenance", "Material", "Other"]
OPEN = ("Planned", "Running", "Paused")
# how far ahead the page lists planned jobs
DAYS_AHEAD = 7


def _now():
	return now_datetime().replace(microsecond=0)


# ------------------------------------------------------------------ the doctype's rules


def validate_machine_job(doc):
	"""Machine Job validate: operation from the machine, the kitchens checked and filled in, roles, each log's
	working minutes, the totals and the status (from the open log, so a manager's edit keeps it right)."""
	machine_type = frappe.db.get_value("Workstation", doc.workstation, "workstation_type") if doc.workstation else None
	doc.workstation_type = machine_type
	if machine_type not in MACHINE_OPERATIONS:
		frappe.throw(_("{0} isn't a saw, edge bander or Skipper.").format(doc.workstation))
	# the machine decides the operation (a new doc's Select starts on its first option, Cut)
	doc.operation = MACHINE_OPERATIONS[machine_type]
	_validate_units(doc)
	for row in doc.operators:
		if row.role not in ROLES.get(doc.operation, []):
			frappe.throw(_("Operators: row {0}: on a {1} job the roles are {2}.").format(
				row.idx, doc.operation, ", ".join(ROLES.get(doc.operation, []))))
		if row.signed_off and get_datetime(row.signed_off) < get_datetime(row.signed_on):
			frappe.throw(_("Operators: row {0}: signed off before signing on.").format(row.idx))
	_set_minutes(doc)
	_set_status(doc)
	labels = ", ".join(u.unit_label or u.project or u.task for u in doc.units) if doc.job_kind == KITCHEN else doc.job_kind
	doc.title = f"{doc.workstation} · {labels}"[:140]


def _validate_units(doc):
	if doc.job_kind != KITCHEN:
		if doc.units:
			frappe.throw(_("Only a Kitchen job has kitchens on it: a {0} job's time isn't charged to any kitchen.").format(doc.job_kind))
		return
	limit = MAX_UNITS.get(doc.operation, 1)
	if len(doc.units) > limit:
		frappe.throw(_("A {0} job takes at most {1} kitchen(s).").format(doc.operation, limit), title=_("Too many kitchens"))
	if doc.status == "Done":
		# its Job Cards are done: nothing left to check
		return
	before = doc.get_doc_before_save()
	had = {u.task for u in before.units} if before else set()
	seen = set()
	for row in doc.units:
		# a row may give just the kitchen: its task for the operation is looked up
		details = unit_details(task=row.task, project=row.project, operation=doc.operation)
		row.task = details["task"]
		if row.task in seen:
			frappe.throw(_("Kitchens: row {0}: {1} is on this job twice.").format(row.idx, details["unit_label"]))
		seen.add(row.task)
		if row.task not in had and details["job_card_status"] != 0:
			frappe.throw(_("Kitchens: row {0}: {1}'s {2} Job Card {3} is already completed.").format(
				row.idx, details["unit_label"], doc.operation, details["job_card"]))
		row.project, row.job_card, row.unit_label = details["project"], details["job_card"], details["unit_label"]
	if doc.operation == "Cut" and len(doc.units) > 1 and seen != had:
		_warn_boards(doc)


def unit_details(task: str | None = None, project: str | None = None, operation: str | None = None) -> dict:
	"""A kitchen's task for an operation, its Job Card and a short label. Throws for a kitchen that can't go on
	a machine job: the wrong kind of task, or not released to production (no Job Card)."""
	if not task and project:
		task = frappe.db.get_value("Task", {"project": project, "type": operation, "status": ["!=", "Cancelled"]}, "name")
		if not task:
			frappe.throw(_("{0} has no {1} task.").format(project, operation))
	t = frappe.db.get_value("Task", task, ["name", "type", "project", "subject", "fk_job_card"], as_dict=True)
	if not t:
		frappe.throw(_("Task {0} not found.").format(task))
	if operation and t.type != operation:
		frappe.throw(_("{0} is a {1} task, not {2}.").format(t.subject or t.name, t.type or _("(no type)"), operation))
	if not t.fk_job_card:
		frappe.throw(_("{0} isn't released to production yet: its task has no Job Card.").format(t.project or t.name),
		             title=_("Not released"))
	name = frappe.db.get_value("Project", t.project, "project_name") if t.project else None
	return {"task": t.name, "project": t.project, "job_card": t.fk_job_card, "unit_label": name or t.project or t.subject,
	        "job_card_status": frappe.db.get_value("Job Card", t.fk_job_card, "docstatus")}


def _boards(job_card: str) -> set:
	"""The boards a kitchen's BOM cuts: its lines on the Cut operation (or, without one, in a Cut Item Group)."""
	from fitzgerald_kitchens.manufacturing.kitchen_production import _stage_of_groups

	bom = frappe.db.get_value("Job Card", job_card, "bom_no")
	lines = frappe.db.sql(
		"""select bi.item_code, bi.operation, i.item_group from `tabBOM Item` bi left join `tabItem` i on i.name = bi.item_code
		where bi.parent = %s and bi.parenttype = 'BOM'""", (bom,), as_dict=True) if bom else []
	stage_of = _stage_of_groups({l.item_group for l in lines if not l.operation and l.item_group})
	return {l.item_code for l in lines if (l.operation or stage_of.get(l.item_group)) == "Cut"}


def _warn_boards(doc):
	"""A book is cut from the same sheets: warn (not stop: the manager knows the job) when its kitchens' boards differ."""
	boards = {row.unit_label: _boards(row.job_card) for row in doc.units if row.job_card}
	if len({frozenset(b) for b in boards.values()}) > 1:
		lines = "".join(f"<li>{frappe.bold(label)}: {', '.join(sorted(b)) or _('no boards')}</li>" for label, b in boards.items())
		frappe.msgprint(_("These kitchens don't use the same boards, so they may not cut as one book:") + f"<ul>{lines}</ul>",
		                title=_("Different boards"), indicator="orange")


def _set_minutes(doc):
	now = _now()
	work = pause = 0.0
	for log in doc.time_logs:
		if log.to_time and get_datetime(log.to_time) < get_datetime(log.from_time):
			frappe.throw(_("Time Log: row {0}: To is before From.").format(log.idx))
		# an open log counts up to now
		log.minutes = working_minutes(log.from_time, log.to_time or now)
		if log.kind == "Work":
			work += log.minutes
		else:
			pause += log.minutes
	spans = sorted((get_datetime(l.from_time), get_datetime(l.to_time) if l.to_time else now) for l in doc.time_logs if l.kind == "Work")
	for (_s1, e1), (s2, _e2) in zip(spans, spans[1:]):
		if s2 < e1:
			frappe.throw(_("Time Log: two working stretches overlap ({0}). A machine works one stretch at a time.").format(s2))
	doc.total_working_minutes, doc.total_pause_minutes = round(work, 2), round(pause, 2)


def _open_log(doc):
	return next((l for l in doc.time_logs if not l.to_time), None)


def _set_status(doc):
	if doc.time_logs:
		doc.started_on = min(get_datetime(l.from_time) for l in doc.time_logs)
	if doc.status == "Done":
		return
	log = _open_log(doc)
	if log:
		doc.status = "Running" if log.kind == "Work" else "Paused"
	else:
		doc.status = "Paused" if doc.time_logs else "Planned"


# ------------------------------------------------------------------ planning (the form)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def unit_task_query(doctype, txt, searchfield, start, page_len, filters):
	"""Task picker on a Machine Job: the operation's tasks of released kitchens whose Job Card is still a draft."""
	operation = (filters or {}).get("operation")
	return frappe.db.sql(
		"""select t.name, p.project_name, t.subject
		from `tabTask` t
		join `tabJob Card` jc on jc.name = t.fk_job_card and jc.docstatus = 0
		left join `tabProject` p on p.name = t.project
		where t.type = %(operation)s and t.status not in ('Completed', 'Cancelled')
			and (t.name like %(txt)s or t.subject like %(txt)s or p.project_name like %(txt)s or t.project like %(txt)s)
		order by p.project_name
		limit %(start)s, %(page_len)s""",
		{"operation": operation, "txt": f"%{txt}%", "start": cint(start), "page_len": cint(page_len)})


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def unit_project_query(doctype, txt, searchfield, start, page_len, filters):
	"""Kitchen picker on a Machine Job: projects with a task as in unit_task_query."""
	operation = (filters or {}).get("operation")
	return frappe.db.sql(
		"""select distinct p.name, p.project_name
		from `tabProject` p
		join `tabTask` t on t.project = p.name and t.type = %(operation)s and t.status not in ('Completed', 'Cancelled')
		join `tabJob Card` jc on jc.name = t.fk_job_card and jc.docstatus = 0
		where (p.name like %(txt)s or p.project_name like %(txt)s)
		order by p.project_name
		limit %(start)s, %(page_len)s""",
		{"operation": operation, "txt": f"%{txt}%", "start": cint(start), "page_len": cint(page_len)})


@frappe.whitelist()
def get_unit(operation: str, task: str | None = None, project: str | None = None) -> dict:
	"""For the form: the kitchen row filled from a picked task or project."""
	frappe.has_permission("Machine Job", "read", throw=True)
	return unit_details(task=task, project=project, operation=operation)


# ------------------------------------------------------------------ the page


def _my_employee():
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, ["name", "employee_name"], as_dict=True)


def _job(name: str):
	doc = frappe.get_doc("Machine Job", name)
	doc.check_permission("write")
	return doc


def _machines():
	return frappe.get_all("Workstation", filters={"workstation_type": ["in", list(MACHINE_OPERATIONS)], "disabled": 0},
	                      fields=["name", "workstation_type"], order_by="workstation_type, name")


@frappe.whitelist()
def get_machines() -> list[dict]:
	"""The saws, edge banders and Skippers, with the job each is on now (if any)."""
	frappe.has_permission("Machine Job", "read", throw=True)
	out = []
	for m in _machines():
		active = frappe.get_all("Machine Job", filters={"workstation": m.name, "status": ["in", ["Running", "Paused"]]},
		                        fields=["name", "status", "title", "job_kind"], order_by="status desc, modified desc", limit=1)
		planned = frappe.db.count("Machine Job", {"workstation": m.name, "status": "Planned", "planned_date": ["<=", nowdate()]})
		out.append({"name": m.name, "workstation_type": m.workstation_type, "operation": MACHINE_OPERATIONS[m.workstation_type],
		            "active": active[0] if active else None, "planned_today": planned})
	return out


def _job_payload(doc) -> dict:
	log = _open_log(doc)
	closed = sum(flt(l.minutes) for l in doc.time_logs if l.kind == "Work" and l.to_time)
	return {
		"name": doc.name, "title": doc.title, "job_kind": doc.job_kind, "operation": doc.operation, "status": doc.status,
		"planned_date": str(doc.planned_date) if doc.planned_date else None, "remarks": doc.remarks,
		"units": [{"label": u.unit_label, "project": u.project, "task": u.task, "job_card": u.job_card} for u in doc.units],
		"operators": [{"employee": o.employee, "employee_name": o.employee_name or o.employee, "role": o.role,
		               "signed_on": str(o.signed_on), "on": not o.signed_off} for o in doc.operators],
		"open_log": {"kind": log.kind, "reason": log.reason, "from_time": str(get_datetime(log.from_time))} if log else None,
		"closed_work_minutes": round(closed, 2),
		"open_minutes": working_minutes(log.from_time, _now()) if log else 0,
		"total_working_minutes": flt(doc.total_working_minutes), "total_pause_minutes": flt(doc.total_pause_minutes),
		"planned_boards": _planned_boards(doc) if doc.operation == "Cut" and doc.job_kind == KITCHEN and doc.status != "Done" else {},
	}


def _planned_boards(doc) -> dict:
	"""{board: sheets needed} for a Cut book, to start the Cut result with (nothing when it can't be worked out)."""
	try:
		from fitzgerald_kitchens.manufacturing.offcuts import _job_sources, planned_sheets

		return {code: flt(qty) for code, qty in planned_sheets(_job_sources(doc.name)).items()}
	except Exception:
		return {}


@frappe.whitelist()
def get_board(workstation: str) -> dict:
	"""A machine's jobs: running, paused and planned up to today, done today, then planned for the days ahead.
	With the shift's working periods today, so the page's timer counts the way the server does."""
	frappe.has_permission("Machine Job", "read", throw=True)
	machine_type = frappe.db.get_value("Workstation", workstation, "workstation_type")
	if machine_type not in MACHINE_OPERATIONS:
		frappe.throw(_("{0} isn't a saw, edge bander or Skipper.").format(workstation))
	today = nowdate()
	names = frappe.get_all("Machine Job", filters={"workstation": workstation, "status": ["in", OPEN], "planned_date": ["<=", today]},
	                       pluck="name", order_by="planned_date asc, creation asc")
	names += frappe.get_all("Machine Job", filters={"workstation": workstation, "status": "Done", "finished_on": [">=", today]},
	                        pluck="name", order_by="finished_on desc")
	ahead = frappe.get_all("Machine Job", filters={"workstation": workstation, "status": "Planned",
	                                               "planned_date": ["between", [add_days(today, 1), add_days(today, DAYS_AHEAD)]]},
	                       pluck="name", order_by="planned_date asc, creation asc")
	rank = {"Running": 0, "Paused": 1, "Planned": 2, "Done": 3}
	jobs = sorted((_job_payload(frappe.get_doc("Machine Job", n)) for n in names), key=lambda j: rank[j["status"]])
	operation = MACHINE_OPERATIONS[machine_type]
	return {
		"machine": {"name": workstation, "workstation_type": machine_type, "operation": operation},
		"jobs": jobs, "coming_up": [_job_payload(frappe.get_doc("Machine Job", n)) for n in ahead],
		"roles": ROLES[operation], "pause_reasons": PAUSE_REASONS, "other_kinds": OTHER_KINDS,
		"me": _my_employee(), "server_now": str(_now()),
		"periods": [[str(s), str(e)] for s, e in working_periods(today)],
	}


def _close_open_log(doc, at):
	log = _open_log(doc)
	if log:
		log.to_time = max(at, get_datetime(log.from_time))


def _pause_others(workstation: str, name: str, at, reason: str = "Other"):
	"""One job runs on a machine at a time: starting one pauses whatever else was running on it, so its time
	never overlaps another job's (the Job Cards wouldn't take it)."""
	for other in frappe.get_all("Machine Job", filters={"workstation": workstation, "status": "Running", "name": ["!=", name]}, pluck="name"):
		doc = _job(other)
		_close_open_log(doc, at)
		doc.append("time_logs", {"kind": "Pause", "reason": reason, "from_time": at})
		doc.save()


def _add_work(doc, at):
	if not any(not o.signed_off for o in doc.operators):
		frappe.throw(_("Sign on to the machine first."), title=_("No one signed on"))
	_pause_others(doc.workstation, doc.name, at, "Maintenance" if doc.job_kind == "Maintenance" else "Other")
	_close_open_log(doc, at)
	doc.append("time_logs", {"kind": "Work", "from_time": at})


@frappe.whitelist(methods=["POST"])
def sign_on(machine_job: str, role: str, employee: str | None = None) -> dict:
	"""An operator on the job in a role (the tablet's user, or whoever is picked on a shared tablet). Signing on
	here signs them off any other job they were still on."""
	doc = _job(machine_job)
	if doc.status == "Done":
		frappe.throw(_("This job is done."))
	if not employee:
		me = _my_employee()
		if not me:
			frappe.throw(_("Your user isn't linked to an Employee: pick who is signing on."), title=_("Who is signing on?"))
		employee = me.name
	at = _now()
	others = frappe.db.sql(
		"""select distinct o.parent from `tabMachine Job Operator` o join `tabMachine Job` mj on mj.name = o.parent
		where o.parenttype = 'Machine Job' and o.employee = %s and o.signed_off is null and mj.name != %s""",
		(employee, doc.name), pluck=True)
	for other in others:
		_sign_off(_job(other), employee, at).save()
	row = next((o for o in doc.operators if o.employee == employee and not o.signed_off), None)
	if row:
		row.role = role
	else:
		doc.append("operators", {"employee": employee, "role": role, "signed_on": at})
	doc.save()
	return _job_payload(doc)


def _sign_off(doc, employee, at):
	for o in doc.operators:
		if o.employee == employee and not o.signed_off:
			o.signed_off = max(at, get_datetime(o.signed_on))
	return doc


@frappe.whitelist(methods=["POST"])
def sign_off(machine_job: str, employee: str) -> dict:
	doc = _sign_off(_job(machine_job), employee, _now())
	doc.save()
	return _job_payload(doc)


@frappe.whitelist(methods=["POST"])
def start(machine_job: str) -> dict:
	"""Start the job (or carry on with it after a stop)."""
	doc = _job(machine_job)
	if doc.status == "Done":
		frappe.throw(_("This job is done."))
	log = _open_log(doc)
	if log and log.kind == "Work":
		return _job_payload(doc)
	_add_work(doc, _now())
	doc.save()
	return _job_payload(doc)


@frappe.whitelist(methods=["POST"])
def pause(machine_job: str, reason: str) -> dict:
	"""Paused, with why: the minutes until it resumes are downtime, never charged to a kitchen."""
	if reason not in PAUSE_REASONS:
		frappe.throw(_("Pick a reason: {0}.").format(", ".join(PAUSE_REASONS)))
	doc = _job(machine_job)
	log = _open_log(doc)
	if not log or log.kind != "Work":
		frappe.throw(_("The job isn't running."))
	at = _now()
	_close_open_log(doc, at)
	doc.append("time_logs", {"kind": "Pause", "reason": reason, "from_time": at})
	doc.save()
	return _job_payload(doc)


@frappe.whitelist(methods=["POST"])
def resume(machine_job: str) -> dict:
	return start(machine_job)


@frappe.whitelist(methods=["POST"])
def stop(machine_job: str) -> dict:
	"""Stopped for now (end of the day, or moving to another job): the job stays open to carry on later."""
	doc = _job(machine_job)
	_close_open_log(doc, _now())
	doc.save()
	return _job_payload(doc)


@frappe.whitelist(methods=["POST"])
def finish(machine_job: str) -> dict:
	"""The job done: its timer stopped, everyone signed off, and each kitchen's task for the operation completed
	when this was its last open job for it (which completes the Job Card with its share of the time)."""
	doc = _job(machine_job)
	if doc.status == "Done":
		return _job_payload(doc)
	at = _now()
	_close_open_log(doc, at)
	for o in doc.operators:
		if not o.signed_off:
			o.signed_off = max(at, get_datetime(o.signed_on))
	doc.status, doc.finished_on = "Done", at
	doc.save()
	completed = complete_kitchen_tasks(doc)
	payload = _job_payload(doc)
	payload["completed_tasks"] = completed
	return payload


def complete_kitchen_tasks(doc) -> list[str]:
	"""Each kitchen's task completed (saved, so its on_update completes the Job Card), unless the kitchen carries
	on in another job. A task that won't complete is flagged; the job stays done."""
	completed = []
	if doc.job_kind != KITCHEN:
		return completed
	for unit in doc.units:
		if not cint(unit.completes_stage) or not unit.task:
			continue
		still_open = frappe.db.sql(
			"""select mj.name from `tabMachine Job Unit` u join `tabMachine Job` mj on mj.name = u.parent
			where u.parenttype = 'Machine Job' and u.task = %s and mj.name != %s and mj.status != 'Done' limit 1""",
			(unit.task, doc.name))
		if still_open or frappe.db.get_value("Task", unit.task, "status") in ("Completed", "Cancelled"):
			continue
		frappe.db.savepoint("fk_machine_task")
		try:
			task = frappe.get_doc("Task", unit.task)
			task.status = "Completed"
			task.flags.ignore_permissions = True
			task.save()
			completed.append(task.name)
		except Exception:
			frappe.db.rollback(save_point="fk_machine_task")
			frappe.log_error(title=f"Machine Job {doc.name}: task {unit.task}", message=frappe.get_traceback())
			frappe.msgprint(_("The job is done, but {0}'s {1} task {2} couldn't be completed: complete it from the task.").format(
				frappe.bold(unit.unit_label or unit.project), doc.operation, unit.task), indicator="orange", alert=True)
	return completed


@frappe.whitelist(methods=["POST"])
def log_other_work(workstation: str, kind: str, remarks: str | None = None, role: str | None = None, employee: str | None = None,
                   from_time: str | None = None, to_time: str | None = None) -> dict:
	"""Machine time that isn't for a kitchen (a snag, stock parts, a worktop, maintenance), as a job of its own:
	started now, or, given From and To, logged as already done."""
	if kind not in OTHER_KINDS:
		frappe.throw(_("Pick what the work was: {0}.").format(", ".join(OTHER_KINDS)))
	frappe.has_permission("Machine Job", "create", throw=True)
	machine_type = frappe.db.get_value("Workstation", workstation, "workstation_type")
	if machine_type not in MACHINE_OPERATIONS:
		frappe.throw(_("{0} isn't a saw, edge bander or Skipper.").format(workstation))
	operation = MACHINE_OPERATIONS[machine_type]
	role = role or ROLES[operation][0]
	if not employee:
		me = _my_employee()
		if not me:
			frappe.throw(_("Your user isn't linked to an Employee: pick who did the work."), title=_("Who did the work?"))
		employee = me.name
	doc = frappe.get_doc({"doctype": "Machine Job", "workstation": workstation, "operation": operation, "job_kind": kind,
	                      "planned_date": nowdate(), "remarks": remarks})
	if from_time and to_time:
		start_at, end_at = get_datetime(from_time), get_datetime(to_time)
		if end_at <= start_at:
			frappe.throw(_("To must be after From."))
		doc.append("operators", {"employee": employee, "role": role, "signed_on": start_at, "signed_off": end_at})
		doc.append("time_logs", {"kind": "Work", "from_time": start_at, "to_time": end_at})
		doc.status, doc.finished_on = "Done", end_at
		doc.insert()
		return _job_payload(doc)
	doc.insert()
	sign_on(doc.name, role, employee)
	return start(doc.name)


# ------------------------------------------------------------------ the kitchens' share of the time


def _working_spans(doc) -> list:
	"""The job's working time as real stretches: its Work logs with breaks and out-of-shift time cut out."""
	spans = []
	for log in doc.time_logs:
		if log.kind != "Work" or not log.from_time or not log.to_time:
			continue
		start_at, end_at = get_datetime(log.from_time), get_datetime(log.to_time)
		day = start_at.date()
		while day <= end_at.date():
			for p_start, p_end in working_periods(day):
				s, e = max(start_at, p_start), min(end_at, p_end)
				if s < e:
					spans.append((s, e))
			day += timedelta(days=1)
	merged = []
	for s, e in sorted(spans):
		if merged and s <= merged[-1][1]:
			merged[-1] = (merged[-1][0], max(merged[-1][1], e))
		else:
			merged.append((s, e))
	return merged


def kitchen_slices(doc, position: int) -> list:
	"""The stretches of the job's working time that are the kitchen at `position`'s share: the working time cut
	into equal consecutive parts, the first kitchen first. Laid on the real clock, inside the job, so no two
	kitchens' Job Cards overlap on the machine and every minute in them is a working minute."""
	spans = _working_spans(doc)
	n = len(doc.units) or 1
	total = sum((e - s).total_seconds() for s, e in spans)
	lo, hi = total * position / n, total * (position + 1) / n
	out, offset = [], 0.0
	for s, e in spans:
		length = (e - s).total_seconds()
		a, b = max(lo, offset), min(hi, offset + length)
		if a < b:
			# whole seconds, worked out the same way for each kitchen so neighbouring slices meet exactly
			out.append((s + timedelta(seconds=round(a - offset)), s + timedelta(seconds=round(b - offset))))
		offset += length
	return [(s, e) for s, e in out if s < e]


def time_logs_for_task(task: str) -> list[dict]:
	"""kitchen_production TIME_SOURCE: the task's share of every finished Kitchen machine job it was on, a log
	per operator per slice ({"employee", "from_time", "to_time", "workstation"}). The operators on a job work the
	kitchen's slice side by side, each for as long as they were signed on in it, so each operator's time is
	their working minutes split equally across the kitchens. Pauses are never in it."""
	if not frappe.db.exists("DocType", "Machine Job"):
		return []
	jobs = frappe.db.sql(
		"""select distinct mj.name from `tabMachine Job Unit` u join `tabMachine Job` mj on mj.name = u.parent
		where u.parenttype = 'Machine Job' and u.task = %s and mj.status = 'Done' and mj.job_kind = %s
		order by mj.started_on""", (task, KITCHEN), pluck=True)
	logs = []
	for name in jobs:
		doc = frappe.get_doc("Machine Job", name)
		position = next(i for i, u in enumerate(doc.units) if u.task == task)
		end_of_job = get_datetime(doc.finished_on) if doc.finished_on else None
		for s, e in kitchen_slices(doc, position):
			if not doc.operators:
				logs.append({"employee": None, "from_time": s, "to_time": e, "workstation": doc.workstation})
			for o in doc.operators:
				on = get_datetime(o.signed_on)
				off = get_datetime(o.signed_off) if o.signed_off else (end_of_job or e)
				a, b = max(s, on), min(e, off)
				if a < b:
					logs.append({"employee": o.employee, "from_time": a, "to_time": b, "workstation": doc.workstation})
	return logs
