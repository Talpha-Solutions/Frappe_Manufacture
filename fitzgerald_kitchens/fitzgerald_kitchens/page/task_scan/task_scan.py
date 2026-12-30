# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import add_days, getdate, today

from fitzgerald_kitchens.fitzgerald_kitchens.page.my_tasks.my_tasks import (
	_check_my_tasks_access,
	get_task_assignee_display,
)
from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.label_scan import (
	get_task_label_scan_state,
	record_task_label_scan,
)


def _format_relative_due(exp_end_date) -> tuple[str, str]:
	"""Return (display label, css class) e.g. Today · 27 May."""
	if not exp_end_date:
		return _("No due date"), ""

	exp = getdate(exp_end_date)
	today_date = getdate(today())
	delta = (exp - today_date).days

	if exp.year != today_date.year:
		date_part = frappe.utils.formatdate(exp, "d MMM yyyy")
	else:
		date_part = frappe.utils.formatdate(exp, "d MMM")

	if delta == 0:
		relative = _("Today")
	elif delta == 1:
		relative = _("Tomorrow")
	elif delta == -1:
		relative = _("Yesterday")
	else:
		relative = frappe.utils.formatdate(exp, "EEE")

	return f"{relative} · {date_part}", ""


def _due_badge(task) -> tuple[str, str]:
	"""Header pill text and class (due-today, overdue)."""
	if task.status == "Completed":
		return _("Completed"), ""
	if not task.exp_end_date:
		return _("No due date"), ""

	exp = getdate(task.exp_end_date)
	today_date = getdate(today())
	if exp < today_date:
		return _("Overdue"), "overdue"
	if exp == today_date:
		return _("Due today"), "due-today"
	if exp == add_days(today_date, 1):
		return _("Due tomorrow"), ""
	return _("Upcoming"), ""


def _format_started_display(task) -> str:
	"""Expected / actual start from Task (exp_start_date preferred)."""
	start = task.exp_start_date or task.act_start_date
	if not start:
		return "—"

	dt = frappe.utils.get_datetime(start)
	if dt and dt.hour == 0 and dt.minute == 0 and dt.second == 0:
		return frappe.utils.formatdate(getdate(start), "d MMM")
	return frappe.utils.format_datetime(dt, "d MMM · hh:mm a")


def _get_task_header(task_name: str) -> dict:
	if not frappe.db.exists("Task", task_name):
		frappe.throw(_("Task not found"), frappe.DoesNotExistError)

	task = frappe.db.get_value(
		"Task",
		task_name,
		[
			"name",
			"subject",
			"project",
			"status",
			"type",
			"exp_end_date",
			"exp_start_date",
			"act_start_date",
			"completed_by",
			"_assign",
		],
		as_dict=True,
	)

	if not frappe.has_permission("Task", doc=task_name, ptype="read"):
		frappe.throw(_("Not permitted to access this task"), frappe.PermissionError)

	project_label = None
	unit_subtitle = None
	if task.project:
		project = frappe.db.get_value(
			"Project",
			task.project,
			["project_name", "customer"],
			as_dict=True,
		)
		if project:
			project_label = project.project_name or task.project
			unit_subtitle = project.customer or task.project

	due_display, _due_css = _format_relative_due(task.exp_end_date)
	due_badge_text, due_badge_class = _due_badge(task)
	task_subject = task.subject or task.name
	project_display = project_label or unit_subtitle or task.project or ""
	return {
		"task": task.name,
		"project": task.project,
		"title": project_display,
		"subtitle": task_subject,
		"project_label": project_label,
		"task_subject": task_subject,
		"task_type": task.type or "—",
		"due_label": due_display,
		"due_badge": due_badge_text,
		"due_class": due_badge_class,
		"started_label": _format_started_display(task),
		"assigned_to": get_task_assignee_display(
			task.name,
			completed_by=task.completed_by,
			assign_field=task._assign,
		),
		"status": task.status,
	}


@frappe.whitelist()
def get_task_scan_context(task: str):
	_check_my_tasks_access()
	header = _get_task_header(task)
	label_state = get_task_label_scan_state(task)
	return {
		**header,
		**label_state,
	}


@frappe.whitelist()
def scan_task_label(task: str, qr_text: str, materials: str | list | None = None):
	"""A label scanned on the task. On Assembly, the material used on a cabinet (from the scan's Material used
	step) is taken out of stock onto the factory floor first, so the last scan, which completes the task and makes
	the unit, finds it there."""
	_check_scan_access(task)
	piece = _assembly_piece(task, qr_text)
	stock_entry, used = None, []
	if piece and piece["is_cabinet"] and materials is not None:
		from fitzgerald_kitchens.manufacturing.kitchen_production import as_system
		from fitzgerald_kitchens.manufacturing.stage_materials import move_to_floor, parse_report

		used = parse_report(materials)
		if used:
			who = frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user
			with as_system():
				stock_entry = move_to_floor(frappe.get_doc("Task", task), used,
				                            note=_("Material used on {0} ({1}) by {2}.").format(piece["code"], piece["name"], who))
	result = record_task_label_scan(task, qr_text)
	if piece:
		log = frappe.db.get_value("Task Label Scan Log", {"task": task, "item_instance_code": piece["code"], "status": "Scanned"}, "name")
		if log:
			set_piece_time(log)
	if piece and (used or stock_entry):
		log = frappe.db.get_value("Task Label Scan Log", {"task": task, "item_instance_code": piece["code"], "status": "Scanned"}, "name")
		if log:
			doc = frappe.get_doc("Task Label Scan Log", log)
			doc.set("materials", [{"item_code": m["item_code"], "qty": m["qty"]} for m in used])
			doc.stock_entry = stock_entry
			doc.flags.ignore_permissions = True
			doc.save()
	return result


def _check_scan_access(task: str):
	_check_my_tasks_access()
	if not frappe.db.exists("Task", task):
		frappe.throw(_("Task not found"), frappe.DoesNotExistError)
	if not frappe.has_permission("Task", doc=task, ptype="read"):
		frappe.throw(_("Not permitted to access this task"), frappe.PermissionError)


def _assembly_piece(task: str, qr_text: str) -> dict | None:
	"""The Assembly piece a scan would record ({code, name, is_cabinet}), None when it isn't one or won't record
	(not Assembly, an unknown label, one already scanned)."""
	from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.label_scan import (
		_build_manifest_code_maps,
		_get_manifest_rows_for_task,
		_get_task_scan_meta,
		_resolve_manifest_code,
		normalize_scanned_qr_text,
	)

	meta = _get_task_scan_meta(task)
	if not meta or meta.type != "Assembly" or not meta.project or meta.status == "Completed":
		return None
	rows = _get_manifest_rows_for_task(task, meta.project, meta.type)
	by_code, canonical = _build_manifest_code_maps(rows)
	code = _resolve_manifest_code(normalize_scanned_qr_text(qr_text), by_code, canonical)
	if not code or frappe.db.exists("Task Label Scan Log", {"task": task, "item_instance_code": code, "status": "Scanned"}):
		return None
	row = by_code[code]
	return {"code": code, "name": row.get("item_name") or row.get("item_code"), "is_cabinet": row.get("category") == "Cabinet"}


@frappe.whitelist()
def get_scan_materials(task: str, qr_text: str) -> dict:
	"""Before an Assembly scan records: whether to ask for the material used (a cabinet), with the unit's Assembly
	lines (hinges, plates, legs, handles) to fill in, each at 0."""
	_check_scan_access(task)
	piece = _assembly_piece(task, qr_text)
	if not piece or not piece["is_cabinet"]:
		return {"ask": False}
	from fitzgerald_kitchens.manufacturing.stage_materials import planned_lines

	lines = planned_lines(frappe.get_doc("Task", task))
	return {"ask": True, "code": piece["code"], "name": piece["name"],
	        "lines": [{"item_code": l["item_code"], "item_name": l["item_name"], "qty": 0, "uom": l["uom"]} for l in lines]}


def set_piece_time(log: str) -> float | None:
	"""An Assembly scan's time on its piece: from the maker's previous scan on the task (or when their timer started,
	for their first piece) to this scan, counting only while their timer ran (pauses left out). Saved on the log."""
	from frappe.utils import get_datetime, now_datetime

	row = frappe.db.get_value("Task Label Scan Log", log, ["name", "task", "scanned_by", "scan_datetime"], as_dict=True)
	if not row or not row.scan_datetime:
		return None
	at = get_datetime(row.scan_datetime)
	employee = frappe.db.get_value("Employee", {"user_id": row.scanned_by}, "name")
	sessions = frappe.db.sql(
		"""select td.from_time, td.to_time from `tabTimesheet Detail` td join `tabTimesheet` ts on ts.name = td.parent
		where td.task = %s and ts.docstatus < 2 and ts.employee = %s and td.from_time is not null order by td.from_time""",
		(row.task, employee), as_dict=True) if employee else []
	previous = frappe.db.sql(
		"""select max(scan_datetime) from `tabTask Label Scan Log` where task = %s and scanned_by = %s and status = 'Scanned'
		and scan_datetime < %s and name != %s""", (row.task, row.scanned_by, at, row.name))[0][0]
	start = get_datetime(previous) if previous else (get_datetime(sessions[0].from_time) if sessions else None)
	if not start or start >= at:
		return None
	seconds = 0.0
	for s in sessions:
		s_from, s_to = get_datetime(s.from_time), get_datetime(s.to_time) if s.to_time else now_datetime()
		overlap = (min(at, s_to) - max(start, s_from)).total_seconds()
		if overlap > 0:
			seconds += overlap
	minutes = round(seconds / 60, 1) if sessions else round((at - start).total_seconds() / 60, 1)
	frappe.db.set_value("Task Label Scan Log", row.name, {"piece_started": start, "piece_minutes": minutes}, update_modified=False)
	return minutes
