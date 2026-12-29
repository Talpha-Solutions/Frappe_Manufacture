# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Task roles (Surveyor, Saw Operator, Fitter...) and an Assignment Rule on Task for each, so a unit project's
tasks are assigned to the role's people (see setup/task_assignment.py). Install and migrate make them too."""

from fitzgerald_kitchens.setup.task_assignment import ensure_task_assignment


def execute():
	ensure_task_assignment()
