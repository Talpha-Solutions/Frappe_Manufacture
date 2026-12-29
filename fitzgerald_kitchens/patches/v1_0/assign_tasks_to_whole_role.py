# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""A unit task now goes to everyone with its type's role, not one person by an Assignment Rule: the first
version's rules removed, and the open tasks assigned to their roles' people (see setup/task_assignment.py)."""

from fitzgerald_kitchens.setup.task_assignment import assign_open_tasks, ensure_task_assignment


def execute():
	ensure_task_assignment()
	assign_open_tasks()
