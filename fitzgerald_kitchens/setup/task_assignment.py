# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Who a unit project's tasks go to. Each Project Template's task row has its Roles (set with Set Task Roles
on the template: several per task if need be); a task made from the template takes them (Task's Roles, which
can be changed on the task itself). Everyone with one of the task's roles is assigned it (a ToDo each, due
on the task's Expected End Date, its Role saying which role it came from), so the whole team sees it in My
Tasks; when it's completed ERPNext closes all their ToDos, and when it's cancelled it clears them.

The roles are the teams: someone given a role gets its open tasks; someone whose role is taken away (or
who's disabled) loses the ToDos it gave them, unless another of the task's roles still covers them. A role
taken off a task does the same for its people. A ToDo given by hand (no Role) is never touched. Frappe's
Assignment Rules can't do this (each picks one person), so the app assigns.

The roles are made on install and migrate, and by a patch; one that's already there is left as it is.
DEFAULT_TASK_ROLES is what the app's templates start with (and what the patch puts on existing ones)."""

import frappe
from frappe import _
from frappe.utils import cstr, getdate, nowdate

# role: the task types it does, by default. Painted Doors has none: the doors are painted outside (at Coolboy).
DEFAULT_TASK_ROLES = {
	"Surveyor": ("Survey",),
	"Designer": ("Drawing",),
	"CNC Programmer": ("Programming",),
	"Saw Operator": ("Cut",),
	"Edge Bander Operator": ("Edge",),
	"Drill Operator": ("Drill",),
	"Cabinet Maker": ("Assembly",),
	"Despatch": ("Despatch",),
	"Delivery Driver": ("Delivery",),
	"Fitter": ("Fitting",),
	"Site Manager": ("Sign-off",),
}
DEFAULT_ROLES_OF_TYPE = {task_type: role for role, types in DEFAULT_TASK_ROLES.items() for task_type in types}
# the Assignment Rules the first version made (one person per task): replaced by assigning the whole role
OLD_RULE_PREFIX = "Task - "


# the people doing the tasks open the unit a task is for (from My Tasks): its drawings, manifests and progress
WORKER_ROLE = "My Tasks User"


def ensure_task_assignment():
	"""The task roles; the first version's Assignment Rules removed; My Tasks users can read Units."""
	ensure_unit_read()
	for role in DEFAULT_TASK_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
		if frappe.db.exists("Assignment Rule", f"{OLD_RULE_PREFIX}{role}"):
			frappe.delete_doc("Assignment Rule", f"{OLD_RULE_PREFIX}{role}", ignore_permissions=True, force=True)


def ensure_unit_read():
	"""My Tasks User reads Units (a Custom DocPerm, so a site's own permission changes stay)."""
	if not frappe.db.exists("Role", WORKER_ROLE) or frappe.db.exists("Custom DocPerm", {"parent": "Unit", "role": WORKER_ROLE, "permlevel": 0}):
		return
	from frappe.permissions import add_permission, update_permission_property

	add_permission("Unit", WORKER_ROLE, 0)
	update_permission_property("Unit", WORKER_ROLE, 0, "read", 1)


# ------------------------------------------------------------------ the template's roles


def split_roles(text: str | None) -> list[str]:
	"""A template row's Roles (one per line, or comma-separated) as a list, in order, no repeats."""
	seen = []
	for part in cstr(text).replace(",", "\n").split("\n"):
		role = part.strip()
		if role and role not in seen:
			seen.append(role)
	return seen


def fill_template_roles(template: str):
	"""An app template's rows without Roles take the defaults for their task's type."""
	doc = frappe.get_doc("Project Template", template)
	changed = False
	for row in doc.tasks:
		if row.get("fk_roles"):
			continue
		role = DEFAULT_ROLES_OF_TYPE.get(frappe.db.get_value("Task", row.task, "type"))
		if role:
			row.fk_roles = role
			changed = True
	if changed:
		doc.flags.ignore_permissions = True
		doc.save()


def validate_template_roles(doc, method=None):
	"""Project Template validate: each row's Roles are real roles (typed in any case: saved as the role's name),
	one per line."""
	names = {r.lower(): r for r in frappe.get_all("Role", pluck="name")}
	for row in doc.tasks:
		roles = split_roles(row.get("fk_roles"))
		missing = [r for r in roles if r.lower() not in names]
		if missing:
			frappe.throw(_("Row {0} ({1}): {2} isn't a Role.").format(row.idx, row.subject or row.task, ", ".join(missing)))
		row.fk_roles = "\n".join(dict.fromkeys(names[r.lower()] for r in roles)) or None


def set_task_roles(doc, method=None):
	"""Task before_insert: a task made from a Project Template takes its row's Roles."""
	if doc.get("fk_roles") or not doc.get("template_task") or not doc.get("project"):
		return
	template = frappe.db.get_value("Project", doc.project, "project_template")
	if not template:
		return
	text = frappe.db.get_value("Project Template Task", {"parent": template, "parenttype": "Project Template", "task": doc.template_task}, "fk_roles")
	doc.set("fk_roles", [{"role": r} for r in split_roles(text)])


# ------------------------------------------------------------------ assigning


def role_users(role: str) -> list[str]:
	"""The enabled desk users with the role."""
	return frappe.db.sql_list(
		"""select distinct u.name from `tabUser` u join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where r.role = %s and u.enabled = 1 and u.user_type = 'System User' and u.name not in ('Administrator', 'Guest')
		order by u.name""",
		role,
	)


def task_roles(task: str) -> list[str]:
	return frappe.get_all("Task Role", filters={"parent": task, "parenttype": "Task", "parentfield": "fk_roles"}, pluck="role", order_by="idx")


def _assignable(task) -> bool:
	return bool(task.get("project")) and not task.get("is_template") and task.get("status") == "Open"


def _open_todos(task: str) -> list:
	return frappe.get_all("ToDo", filters={"reference_type": "Task", "reference_name": task, "status": "Open"},
	                      fields=["name", "allocated_to", "role"])


def _assign(task, users, role: str) -> int:
	"""A ToDo for each of `users` without an open one for the task, due on its end date, saying the role it came
	from. Made directly (not through assign_to.add) so a team isn't sent a notification for every task of every
	new project."""
	if not users:
		return 0
	have = {t.allocated_to for t in _open_todos(task.name)}
	made = 0
	for user in users:
		if user in have:
			continue
		frappe.get_doc({
			"doctype": "ToDo", "allocated_to": user, "reference_type": "Task", "reference_name": task.name,
			"description": task.subject, "status": "Open", "priority": "Medium", "role": role,
			"date": task.get("exp_end_date") or nowdate(), "assigned_by": "Administrator",
		}).insert(ignore_permissions=True)
		if not frappe.has_permission("Task", doc=task.name, user=user):
			frappe.share.add_docshare("Task", task.name, user, write=1, flags={"ignore_share_permission": True})
		made += 1
	return made


def _cancel(todo: str):
	doc = frappe.get_doc("ToDo", todo)
	doc.status = "Cancelled"
	# its own on_update keeps the Task's Assigned To (_assign) in step
	doc.save(ignore_permissions=True)


def sync_task(task, roles: list[str] | None = None):
	"""The task's people: everyone with one of its roles assigned; a ToDo a role gave someone no longer covered by
	any of its roles cancelled (one given by hand, with no Role, stays)."""
	if not _assignable(task):
		return
	roles = task_roles(task.name) if roles is None else roles
	users_of = {role: role_users(role) for role in roles}
	covered = {u for users in users_of.values() for u in users}
	for todo in _open_todos(task.name):
		if todo.role and todo.allocated_to not in covered:
			_cancel(todo.name)
	for role, users in users_of.items():
		_assign(task, users, role)


def assign_task(doc, method=None):
	"""Task after_insert / on_update: its people follow its roles."""
	if method == "on_update" and not doc.is_new() and doc.get_doc_before_save() and not _roles_or_status_changed(doc):
		return
	sync_task(doc, [r.role for r in doc.get("fk_roles") or []])


def _roles_or_status_changed(doc) -> bool:
	before = doc.get_doc_before_save()
	return ([r.role for r in before.get("fk_roles") or []] != [r.role for r in doc.get("fk_roles") or []]
	        or before.status != doc.status or before.project != doc.project)


def update_todo_dates(task: str, end_date):
	"""A task moved (its project rescheduled): its open ToDos are due on its new end date."""
	frappe.db.sql("""update `tabToDo` set date = %s where reference_type = 'Task' and reference_name = %s and status = 'Open'""",
	              (getdate(end_date) if end_date else None, task))


def open_tasks_with(role: str) -> list:
	return frappe.db.sql(
		"""select t.name, t.subject, t.project, t.status, t.is_template, t.exp_end_date from `tabTask` t
		join `tabTask Role` r on r.parent = t.name and r.parenttype = 'Task' and r.parentfield = 'fk_roles'
		where r.role = %s and t.status = 'Open' and t.is_template = 0 and ifnull(t.project, '') != ''""",
		role, as_dict=True)


def on_user_update(doc, method=None):
	"""User on_update / after_delete: someone given a role gets its open tasks; someone whose role was taken
	away, or who's disabled or deleted, loses the ToDos it gave them (unless another of the task's roles
	still covers them)."""
	deleted = method == "after_delete"
	before = None if deleted else doc.get_doc_before_save()
	now = {r.role for r in doc.get("roles") or []}
	was = {r.role for r in before.get("roles") or []} if before else set()
	active = not deleted and bool(doc.enabled) and doc.user_type == "System User"
	gained = (now if before and not before.enabled else now - was) if active else set()
	lost = (was - now) | (set() if active else now)
	for role in lost:
		for todo in frappe.get_all("ToDo", filters={"reference_type": "Task", "allocated_to": doc.name, "status": "Open", "role": role},
		                           fields=["name", "reference_name"]):
			_cancel(todo.name)
			# still in the task's team by another of its roles: assigned by that one
			if active:
				other = next((r for r in task_roles(todo.reference_name) if r in now), None)
				if other:
					_assign(frappe._dict(frappe.db.get_value("Task", todo.reference_name, ["name", "subject", "exp_end_date"], as_dict=True)),
					        [doc.name], other)
	for role in gained:
		for task in open_tasks_with(role):
			_assign(task, [doc.name], role)


def assign_open_tasks():
	"""Every open unit project task to its roles' people (tasks made before the roles had anyone)."""
	names = frappe.db.sql_list(
		"""select distinct t.name from `tabTask` t join `tabTask Role` r on r.parent = t.name and r.parenttype = 'Task'
		where t.status = 'Open' and t.is_template = 0 and ifnull(t.project, '') != ''""")
	for name in names:
		sync_task(frappe._dict(frappe.db.get_value("Task", name, ["name", "subject", "project", "status", "is_template", "exp_end_date"], as_dict=True)))
