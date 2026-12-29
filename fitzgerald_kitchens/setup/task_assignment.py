# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Who a unit project's tasks go to: a Role per task type (Saw Operator does Cut, Fitter does Fitting...).
A task of that type is assigned to everyone with the role (a ToDo each, due on the task's Expected End Date),
so the whole team sees it in My Tasks; when it's completed ERPNext closes all their ToDos, and when it's
cancelled it clears them.

The roles are the teams: someone given a role also gets its open tasks, and someone whose role is taken
away (or who's disabled) has their open ToDos for it cancelled. Frappe's Assignment Rules can't do this
(each picks one person), so the app assigns.

The roles are made on install and migrate, and by a patch; one that's already there is left as it is."""

import frappe
from frappe.utils import getdate, nowdate

# role: the task types it does. Painted Doors isn't here: the doors are painted outside (at Coolboy).
TASK_ROLES = {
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
ROLE_OF_TYPE = {task_type: role for role, types in TASK_ROLES.items() for task_type in types}
# the Assignment Rules the first version made (one person per task): replaced by assigning the whole role
OLD_RULE_PREFIX = "Task - "


def ensure_task_assignment():
	"""The task roles; the first version's Assignment Rules removed."""
	for role in TASK_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
		if frappe.db.exists("Assignment Rule", f"{OLD_RULE_PREFIX}{role}"):
			frappe.delete_doc("Assignment Rule", f"{OLD_RULE_PREFIX}{role}", ignore_permissions=True, force=True)


def role_users(role: str) -> list[str]:
	"""The enabled desk users with the role."""
	return frappe.db.sql_list(
		"""select distinct u.name from `tabUser` u join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where r.role = %s and u.enabled = 1 and u.user_type = 'System User' and u.name not in ('Administrator', 'Guest')
		order by u.name""",
		role,
	)


def _assignable(task) -> bool:
	return bool(task.get("project")) and not task.get("is_template") and task.get("status") == "Open" and task.get("type") in ROLE_OF_TYPE


def _assign(task, users) -> int:
	"""A ToDo for each of `users` without an open one for the task, due on its end date. Made directly (not
	through assign_to.add) so a team isn't sent a notification for every task of every new project."""
	if not users:
		return 0
	have = set(frappe.get_all("ToDo", filters={"reference_type": "Task", "reference_name": task.name, "status": "Open"},
	                          pluck="allocated_to"))
	made = 0
	for user in users:
		if user in have:
			continue
		frappe.get_doc({
			"doctype": "ToDo", "allocated_to": user, "reference_type": "Task", "reference_name": task.name,
			"description": task.subject, "status": "Open", "priority": "Medium",
			"date": task.get("exp_end_date") or nowdate(), "assigned_by": "Administrator",
		}).insert(ignore_permissions=True)
		if not frappe.has_permission("Task", doc=task.name, user=user):
			frappe.share.add_docshare("Task", task.name, user, write=1, flags={"ignore_share_permission": True})
		made += 1
	return made


def assign_task(doc, method=None):
	"""Task after_insert / on_update: an open unit project task goes to everyone with its type's role."""
	if _assignable(doc):
		_assign(doc, role_users(ROLE_OF_TYPE[doc.type]))


def update_todo_dates(task: str, end_date):
	"""A task moved (its project rescheduled): its open ToDos are due on its new end date."""
	frappe.db.sql("""update `tabToDo` set date = %s where reference_type = 'Task' and reference_name = %s and status = 'Open'""",
	              (getdate(end_date) if end_date else None, task))


def open_tasks_of(role: str) -> list:
	return frappe.get_all("Task", filters={"type": ["in", list(TASK_ROLES[role])], "status": "Open", "is_template": 0, "project": ["is", "set"]},
	                      fields=["name", "subject", "type", "project", "status", "is_template", "exp_end_date"])


def on_user_update(doc, method=None):
	"""User on_update / after_delete: someone given a task role gets its open tasks; someone whose role was
	taken away, or who's disabled or deleted, has their open ToDos for it cancelled."""
	deleted = method == "after_delete"
	before = None if deleted else doc.get_doc_before_save()
	now = {r.role for r in doc.get("roles") or []} & set(TASK_ROLES)
	was = {r.role for r in before.get("roles") or []} & set(TASK_ROLES) if before else set()
	active = not deleted and bool(doc.enabled) and doc.user_type == "System User"
	gained = (now if before and not before.enabled else now - was) if active else set()
	lost = (was - now) | (set() if active else now)
	for role in gained:
		for task in open_tasks_of(role):
			_assign(frappe._dict(task), [doc.name])
	for role in lost:
		names = [t.name for t in open_tasks_of(role)]
		for todo in frappe.get_all("ToDo", filters={"reference_type": "Task", "reference_name": ["in", names or [""]],
		                                             "allocated_to": doc.name, "status": "Open"}, pluck="name"):
			todo_doc = frappe.get_doc("ToDo", todo)
			todo_doc.status = "Cancelled"
			# its own on_update keeps the Task's Assigned To (_assign) in step
			todo_doc.save(ignore_permissions=True)


def assign_open_tasks():
	"""Every open unit project task to its role's people (for tasks made before the roles had anyone)."""
	for role in TASK_ROLES:
		users = role_users(role)
		if users:
			for task in open_tasks_of(role):
				_assign(frappe._dict(task), users)
