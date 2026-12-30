# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""How a task is completed, set on each Project Template task row and copied onto the tasks made from it:

- Completion: "Complete button" (Complete is shown), "Time tracking only" (no Complete: it's finished from
  its timer with Stop & Finish, so its time is always booked) or "Cabinet scans" (Assembly: the cabinet makers
  scan each cabinet in Cabinet Assembly, and it completes itself when every cabinet of the unit is done).
- File Required: "Any file" attached to the task, or the unit's "Cabinet Vision drawing" (uploaded from the
  task with Upload Drawing: it becomes the unit's own drawing, which makes its final manifests).
- Photo Required: at least one photo (Open Camera) on the task.
- Time Logged Required: some time booked on it.

They're checked whenever a task is completed (My Tasks, the form, the list): one that isn't met stops it."""

import frappe
from frappe import _

COMPLETE_BUTTON, TIME_TRACKING, CABINET_SCANS = "Complete button", "Time tracking only", "Cabinet scans"
ANY_FILE, CV_DRAWING = "Any file", "Cabinet Vision drawing"
FIELDS = ("fk_completion", "fk_required_file", "fk_requires_photo", "fk_requires_time")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".gif")
# the app's templates: the Drawing is done when the unit's own drawing is in; the factory stages are finished
# from their timer only (no Complete button), so their time always reaches the Job Card
DEFAULTS_BY_TYPE = {
	"Drawing": {"fk_required_file": CV_DRAWING},
	**{stage: {"fk_completion": TIME_TRACKING} for stage in ("Cut", "Edge", "Drill")},
	# the cabinet makers scan each cabinet (Cabinet Assembly); the last one done completes it
	"Assembly": {"fk_completion": CABINET_SCANS},
}


def copy_from_template(doc, method=None):
	"""Task before_insert: a task made from a Project Template takes its row's completion settings."""
	if not doc.get("template_task") or not doc.get("project"):
		return
	template = frappe.db.get_value("Project", doc.project, "project_template")
	row = template and frappe.db.get_value("Project Template Task", {"parent": template, "parenttype": "Project Template",
	                                                                 "task": doc.template_task}, list(FIELDS), as_dict=True)
	if row:
		doc.update({f: row.get(f) for f in FIELDS})
	doc.fk_completion = doc.get("fk_completion") or COMPLETE_BUTTON


def fill_template_completion(template: str, only_defaults: bool = False):
	"""An app template's rows take the default completion settings of their task's type (Drawing: the drawing;
	the factory stages: time tracking only). With only_defaults, a row's setting the defaults name is set
	even when it has one (to put a new default on existing templates)."""
	doc = frappe.get_doc("Project Template", template)
	changed = False
	for row in doc.tasks:
		defaults = DEFAULTS_BY_TYPE.get(frappe.db.get_value("Task", row.task, "type"), {})
		for field, value in {"fk_completion": COMPLETE_BUTTON, **defaults}.items():
			if not row.get(field) or (only_defaults and field in defaults and row.get(field) != value):
				row.set(field, value)
				changed = True
	if changed:
		doc.flags.ignore_permissions = True
		doc.save()


# ------------------------------------------------------------------ what's met


def _unit_of(task) -> str | None:
	return frappe.db.get_value("Project", task.get("project"), "fk_unit") if task.get("project") else None


def has_drawing(task) -> bool:
	unit = _unit_of(task)
	return bool(unit and frappe.db.exists("Cabinet Vision Job", {"unit": unit, "import_status": "Imported"}))


def has_file(task_name: str) -> bool:
	return bool(frappe.db.exists("File", {"attached_to_doctype": "Task", "attached_to_name": task_name, "is_folder": 0}))


def has_photo(task_name: str) -> bool:
	files = frappe.get_all("File", filters={"attached_to_doctype": "Task", "attached_to_name": task_name, "is_folder": 0}, pluck="file_name")
	return any((f or "").lower().endswith(IMAGE_EXTENSIONS) for f in files)


def has_time(task_name: str) -> bool:
	"""Time booked on it: a timesheet line, or another time source's (a cabinet's scans in Cabinet Assembly)."""
	if frappe.db.sql(
		"""select 1 from `tabTimesheet Detail` d join `tabTimesheet` t on t.name = d.parent
		where d.task = %s and t.docstatus < 2 and d.hours > 0 limit 1""", task_name):
		return True
	from fitzgerald_kitchens.manufacturing.kitchen_production import TIME_SOURCES

	for path in TIME_SOURCES:
		try:
			if frappe.get_attr(path)(task_name):
				return True
		except (ImportError, AttributeError):
			continue
	return False


def cabinets_done(task) -> tuple[int, int]:
	"""(done, total): the unit's pieces scanned for its Assembly task, on the task's Scan page (My Tasks) or done
	in Cabinet Assembly, whichever is further on."""
	from fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.label_scan import get_task_label_scan_state
	from fitzgerald_kitchens.manufacturing.cabinet_assembly import _cabinet_lines, _manifest

	state = get_task_label_scan_state(task.name) if task.get("name") else {}
	by_label = (state.get("scanned", 0), state.get("total_labels", 0))
	codes = {l.label_code for l in _cabinet_lines(_manifest(task.get("project")))} if task.get("project") else set()
	done = set(frappe.get_all("Cabinet Assembly Log", filters={"task": task.name, "status": "Done"}, pluck="label_code"))
	by_log = (len(codes & done), len(codes))
	ratio = lambda d: d[0] / d[1] if d[1] else 0
	return by_label if by_label[1] and ratio(by_label) >= ratio(by_log) else by_log


def requirements(task) -> list[dict]:
	"""What the task needs before it's completed: [{key, label, met}]."""
	out = []
	required_file = task.get("fk_required_file")
	if required_file == CV_DRAWING:
		out.append({"key": "drawing", "label": _("Unit's Cabinet Vision drawing uploaded"), "met": has_drawing(task)})
	elif required_file == ANY_FILE:
		out.append({"key": "file", "label": _("A file uploaded"), "met": has_file(task.name)})
	if task.get("fk_requires_photo"):
		out.append({"key": "photo", "label": _("A photo taken"), "met": has_photo(task.name)})
	if task.get("fk_completion") == CABINET_SCANS:
		done, total = cabinets_done(task)
		out.append({"key": "cabinets", "label": _("Every piece scanned ({0} of {1})").format(done, total),
		            "met": bool(total) and done >= total, "done": done, "total": total})
	if task.get("fk_requires_time") or task.get("fk_completion") == TIME_TRACKING:
		out.append({"key": "time", "label": _("Time booked on it"), "met": has_time(task.name)})
	return out


def check_completion(doc, method=None):
	"""Task validate: a task being completed has everything its completion settings ask for."""
	if doc.status != "Completed" or doc.is_new() or doc.get_db_value("status") == "Completed":
		return
	missing = [r["label"] for r in requirements(doc) if not r["met"]]
	if missing:
		frappe.throw(_("{0} can't be completed yet. It still needs: {1}.").format(frappe.bold(doc.subject), ", ".join(missing)),
		             title=_("Not ready to complete"))


# ------------------------------------------------------------------ the drawing, from the task


DRAWING_EXTENSIONS = (".xlsx", ".json", ".txt")


def on_file_upload(doc, method=None):
	"""File after_insert: a Cabinet Vision export attached to a task that needs the unit's drawing is made the
	unit's own drawing, however it was attached (My Tasks, the form's attachments, its uploads tab). If it can't
	be, the file stays on the task and the reason is shown."""
	if doc.attached_to_doctype != "Task" or not doc.attached_to_name or doc.is_folder:
		return
	if frappe.db.get_value("Task", doc.attached_to_name, "fk_required_file") != CV_DRAWING:
		return
	if not (doc.file_name or doc.file_url or "").lower().endswith(DRAWING_EXTENSIONS):
		frappe.msgprint(_("{0} is attached, but it isn't a Cabinet Vision export (.xlsx or .json), so it isn't the unit's drawing.").format(
			frappe.bold(doc.file_name)), indicator="orange", alert=True)
		return
	frappe.db.savepoint("fk_task_drawing")
	try:
		result = upload_task_drawing(doc.attached_to_name, doc.file_url)
	except Exception as e:
		frappe.db.rollback(save_point="fk_task_drawing")
		frappe.log_error(title=f"Drawing from {doc.attached_to_name}", message=frappe.get_traceback())
		frappe.msgprint(_("{0} is attached, but it couldn't be made the unit's drawing: {1}").format(frappe.bold(doc.file_name), str(e)),
		                indicator="red", title=_("Drawing not imported"))
		return
	message = _("Drawing {0} imported from {1}: {2} manifests made.").format(result.get("job"), doc.file_name, result.get("manifests_made") or 0)
	if result.get("manifests_error"):
		message = _("Drawing {0} imported from {1}, but its manifests couldn't be made: {2}").format(result.get("job"), doc.file_name, result["manifests_error"])
	frappe.msgprint(message, indicator="orange" if result.get("manifests_error") else "green", alert=True)


@frappe.whitelist(methods=["POST"])
def upload_task_drawing(task: str, file_url: str) -> dict:
	"""A file just uploaded to a task that needs the unit's Cabinet Vision drawing: made the unit's own drawing
	(imported, its final manifests made), as uploading it on the Unit does. The task's people may do this
	without rights on Cabinet Vision Jobs themselves."""
	doc = frappe.get_doc("Task", task)
	doc.check_permission("read")
	if doc.get("fk_required_file") != CV_DRAWING:
		frappe.throw(_("{0} doesn't take a Cabinet Vision drawing.").format(doc.subject))
	unit = _unit_of(doc)
	if not unit:
		frappe.throw(_("{0}'s project isn't a unit's, so there's no unit to give the drawing to.").format(doc.subject))
	plan, unit_type = frappe.db.get_value("Unit", unit, ["pre_production_plan", "unit_type"])
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import _job_from_file

	user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		result = _job_from_file("Task", task, plan, unit_type, unit, file_url)
	finally:
		frappe.set_user(user)
	frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Task", "reference_name": task,
	                "content": _("Uploaded the unit's Cabinet Vision drawing: {0}").format(result.get("job"))}).insert(ignore_permissions=True)
	return result


@frappe.whitelist()
def get_task_requirements(task: str) -> list[dict]:
	"""For the Task form: what it still needs before it's completed."""
	doc = frappe.get_doc("Task", task)
	doc.check_permission("read")
	return requirements(doc)


@frappe.whitelist()
def get_task_files(task: str) -> list[dict]:
	"""For My Tasks: the files on a task the user can see (everyone's uploads to it, not only their own)."""
	frappe.get_doc("Task", task).check_permission("read")
	return frappe.get_all("File", filters={"attached_to_doctype": "Task", "attached_to_name": task, "is_folder": 0},
	                      fields=["file_name", "file_url", "creation"], order_by="creation desc", limit=50)


def requirements_of(task_names: list[str]) -> dict:
	"""For My Tasks: {task: [{key, label, met}]} of the tasks with any."""
	tasks = frappe.get_all("Task", filters={"name": ["in", task_names or [""]]}, fields=["name", "project", *FIELDS])
	return {t.name: r for t in tasks if (r := requirements(t))}
