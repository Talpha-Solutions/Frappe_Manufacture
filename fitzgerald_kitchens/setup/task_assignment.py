# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Who a unit project's tasks go to: a Role per task type (Saw Operator does Cut, Fitter does Fitting...), and
one of Frappe's Assignment Rules on Task per role. A task of that type is assigned (a ToDo, so it shows in My
Tasks) to the least busy of the role's people when it's made, due on its Expected End Date, and the ToDo
closes when the task is completed.

The roles say who's in each team; Frappe's rules pick from named users, so each rule's users are kept in step
with its role: giving someone the Saw Operator role (or taking it away) updates the Cut rule. A rule with
nobody in its role is disabled until someone is.

Made on install and migrate, and by a patch: a role or rule that's already there is left as it is (its
condition or method may have been changed on the site), only its users are kept in step."""

import frappe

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
RULE_PREFIX = "Task - "
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def rule_name(role: str) -> str:
	return f"{RULE_PREFIX}{role}"


def ensure_task_assignment():
	"""The task roles and their Assignment Rules, each rule's users those with its role."""
	for role, task_types in TASK_ROLES.items():
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
		if not frappe.db.exists("Assignment Rule", rule_name(role)):
			types = ", ".join(repr(t) for t in task_types)
			frappe.get_doc({
				"doctype": "Assignment Rule",
				"__newname": rule_name(role),
				"document_type": "Task",
				"description": f"{{{{ subject }}}} ({' / '.join(task_types)}) for the {role}s",
				"priority": 1,
				# a unit project's task of the role's type (not a template's), while it's still to do
				"assign_condition": f"type in ({types},) and status == 'Open' and not is_template",
				"unassign_condition": "status == 'Cancelled'",
				"close_condition": "status == 'Completed'",
				"rule": "Load Balancing",
				"due_date_based_on": "exp_end_date",
				# any day: projects are made whenever a unit gets its delivery date
				"assignment_days": [{"day": d} for d in DAYS],
				"disabled": 1,
			}).insert(ignore_permissions=True)
		sync_rule_users(role)


def role_users(role: str) -> list[str]:
	"""The enabled desk users with the role."""
	return frappe.db.sql_list(
		"""select distinct u.name from `tabUser` u join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where r.role = %s and u.enabled = 1 and u.user_type = 'System User' and u.name not in ('Administrator', 'Guest')
		order by u.name""",
		role,
	)


def sync_rule_users(role: str):
	"""The role's rule picks from the people with the role; with nobody, it's off."""
	name = rule_name(role)
	if not frappe.db.exists("Assignment Rule", name):
		return
	rule = frappe.get_doc("Assignment Rule", name)
	users = role_users(role)
	if [u.user for u in rule.users] == users and bool(rule.disabled) == (not users):
		return
	rule.set("users", [{"user": u} for u in users])
	rule.disabled = 0 if users else 1
	rule.flags.ignore_permissions = True
	rule.save()


def on_user_update(doc, method=None):
	"""User on_update / after_delete: a task role given or taken away (or the user enabled, disabled or deleted)
	updates the rules of the roles involved."""
	deleted = method == "after_delete"
	before = None if deleted else doc.get_doc_before_save()
	now = {r.role for r in doc.get("roles") or []}
	was = {r.role for r in before.get("roles") or []} if before else set()
	changed = now ^ was
	if deleted or (before and before.enabled != doc.enabled):
		changed |= now | was
	for role in changed & set(TASK_ROLES):
		sync_rule_users(role)
