# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Assembly Time per Cabinet: how long each piece took to assemble, across kitchens, from the Assembly scans (a
piece's time runs from the maker's previous scan, or their timer starting, to its scan, counting only while the
timer ran). Grouped by cabinet type (B40, BE90R...), by maker, by kitchen, or every piece listed."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

GROUPS = ("Cabinet Type", "Maker", "Kitchen", "Every Piece")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	group_by = filters.get("group_by") or "Cabinet Type"
	pieces = get_pieces(filters)
	if group_by == "Every Piece":
		data = sorted(pieces, key=lambda p: p["scanned"], reverse=True)
		return piece_columns(), data, None, None, summary(pieces)
	data = group(pieces, group_by)
	return group_columns(group_by), data, None, chart(data, group_by), summary(pieces)


def get_pieces(filters) -> list[dict]:
	from fitzgerald_kitchens.setup.project_qr_labels import expand_manifest_item_instances

	task_filters = {"type": "Assembly", "project": ["is", "set"]}
	if filters.get("project"):
		task_filters["project"] = filters.project
	tasks = {t.name: t.project for t in frappe.get_all("Task", filters=task_filters, fields=["name", "project"])}
	if not tasks:
		return []
	log_filters = {"task": ["in", list(tasks)], "status": "Scanned", "piece_minutes": [">", 0]}
	if filters.get("from_date"):
		log_filters["scan_datetime"] = [">=", getdate(filters.from_date)]
	if filters.get("to_date"):
		log_filters.setdefault("scan_datetime", [">=", "2000-01-01"])
		log_filters["scan_datetime"] = ["between", [log_filters["scan_datetime"][1], add_days(getdate(filters.to_date), 1)]]
	if filters.get("maker"):
		log_filters["scanned_by"] = filters.maker
	logs = frappe.get_all("Task Label Scan Log", filters=log_filters,
	                      fields=["name", "task", "item_instance_code", "item_code", "item_name", "scanned_by", "scan_datetime", "piece_minutes"])
	projects = {p.name: p for p in frappe.get_all("Project", filters={"name": ["in", list(set(tasks.values()))]},
	                                              fields=["name", "project_name", "fk_unit"])}
	plans = dict(frappe.get_all("Unit", filters={"name": ["in", [p.fk_unit for p in projects.values() if p.fk_unit] or [""]]},
	                            fields=["name", "pre_production_plan"], as_list=True))
	categories, users, out = {}, {}, []
	for l in logs:
		project = tasks[l.task]
		p = projects.get(project) or frappe._dict()
		if filters.get("pre_production_plan") and plans.get(p.fk_unit) != filters.pre_production_plan:
			continue
		if project not in categories:
			categories[project] = {r["item_instance_code"]: r.get("category") for r in expand_manifest_item_instances(project)}
		is_cabinet = categories[project].get(l.item_instance_code) == "Cabinet"
		if not filters.get("include_panels") and not is_cabinet:
			continue
		if l.scanned_by not in users:
			users[l.scanned_by] = frappe.db.get_value("User", l.scanned_by, "full_name") or l.scanned_by
		out.append({
			"piece": l.item_instance_code, "cabinet_type": l.item_name or l.item_code, "item_code": l.item_code,
			"kind": _("Cabinet") if is_cabinet else _("Panel / other"), "maker": users[l.scanned_by], "user": l.scanned_by,
			"project": project, "kitchen": p.project_name or project, "plan": plans.get(p.fk_unit),
			"scanned": l.scan_datetime, "minutes": flt(l.piece_minutes, 1), "scan": l.name,
		})
	return out


def group(pieces: list[dict], group_by: str) -> list[dict]:
	key = {"Cabinet Type": "cabinet_type", "Maker": "maker", "Kitchen": "kitchen"}[group_by]
	groups = defaultdict(list)
	for p in pieces:
		groups[p[key]].append(p)
	rows = []
	for name, items in groups.items():
		minutes = [i["minutes"] for i in items]
		row = {"group": name, "pieces": len(items), "kitchens": len({i["project"] for i in items}),
		       "makers": len({i["user"] for i in items}), "avg": flt(sum(minutes) / len(minutes), 1),
		       "fastest": min(minutes), "slowest": max(minutes), "total_hours": flt(sum(minutes) / 60, 2)}
		if group_by == "Kitchen":
			row["project"] = items[0]["project"]
		if group_by == "Maker":
			days = {(i["user"], getdate(i["scanned"])) for i in items}
			row["per_day"] = flt(len(items) / len(days), 1) if days else 0
		rows.append(row)
	return sorted(rows, key=lambda r: (-r["pieces"], r["group"] or ""))


def group_columns(group_by: str) -> list[dict]:
	mins = {"fieldtype": "Float", "precision": 1, "width": 110}
	cols = [{"fieldname": "group", "label": _(group_by), "fieldtype": "Data", "width": 220}]
	if group_by == "Kitchen":
		cols.append({"fieldname": "project", "label": _("Project"), "fieldtype": "Link", "options": "Project", "width": 140})
	cols += [
		{"fieldname": "pieces", "label": _("Pieces"), "fieldtype": "Int", "width": 80},
		{"fieldname": "avg", "label": _("Avg (min)"), **mins},
		{"fieldname": "fastest", "label": _("Fastest (min)"), **mins},
		{"fieldname": "slowest", "label": _("Slowest (min)"), **mins},
		{"fieldname": "total_hours", "label": _("Total (hrs)"), "fieldtype": "Float", "precision": 2, "width": 100},
	]
	if group_by == "Maker":
		cols.append({"fieldname": "per_day", "label": _("Pieces per Day"), "fieldtype": "Float", "precision": 1, "width": 120})
	if group_by != "Kitchen":
		cols.append({"fieldname": "kitchens", "label": _("Kitchens"), "fieldtype": "Int", "width": 90})
	if group_by != "Maker":
		cols.append({"fieldname": "makers", "label": _("Makers"), "fieldtype": "Int", "width": 80})
	return cols


def piece_columns() -> list[dict]:
	return [
		{"fieldname": "piece", "label": _("Label"), "fieldtype": "Data", "width": 160},
		{"fieldname": "cabinet_type", "label": _("Cabinet Type"), "fieldtype": "Data", "width": 180},
		{"fieldname": "kind", "label": _("Kind"), "fieldtype": "Data", "width": 110},
		{"fieldname": "minutes", "label": _("Minutes"), "fieldtype": "Float", "precision": 1, "width": 90},
		{"fieldname": "maker", "label": _("Maker"), "fieldtype": "Data", "width": 160},
		{"fieldname": "scanned", "label": _("Scanned"), "fieldtype": "Datetime", "width": 160},
		{"fieldname": "project", "label": _("Project"), "fieldtype": "Link", "options": "Project", "width": 140},
		{"fieldname": "plan", "label": _("Plan"), "fieldtype": "Link", "options": "Pre Production Plan", "width": 120},
		{"fieldname": "scan", "label": _("Scan"), "fieldtype": "Link", "options": "Task Label Scan Log", "width": 130},
	]


def chart(rows: list[dict], group_by: str) -> dict | None:
	rows = sorted(rows, key=lambda r: -r["avg"])[:20]
	if not rows:
		return None
	return {"data": {"labels": [r["group"] for r in rows], "datasets": [{"name": _("Avg minutes"), "values": [r["avg"] for r in rows]}]},
	        "type": "bar", "colors": ["#2490ef"]}


def summary(pieces: list[dict]) -> list[dict]:
	if not pieces:
		return []
	cabinets = [p for p in pieces if p["kind"] == _("Cabinet")]
	total = sum(p["minutes"] for p in pieces)
	return [
		{"label": _("Pieces"), "value": len(pieces), "datatype": "Int", "indicator": "Blue"},
		{"label": _("Avg per cabinet (min)"), "value": flt(sum(p["minutes"] for p in cabinets) / len(cabinets), 1) if cabinets else 0,
		 "datatype": "Float", "indicator": "Green"},
		{"label": _("Total hours"), "value": flt(total / 60, 2), "datatype": "Float", "indicator": "Grey"},
		{"label": _("Kitchens"), "value": len({p["project"] for p in pieces}), "datatype": "Int", "indicator": "Grey"},
	]
