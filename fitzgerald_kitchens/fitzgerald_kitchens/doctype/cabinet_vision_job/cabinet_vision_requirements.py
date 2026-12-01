# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""What one unit of an apartment type needs: its Cabinet Vision job's materials with the Items its
spec sheet chose, plus the spec's goods for resale. Written into the plan's Pre Production Manifests
(one per project type), which the Units, projects and Material Order Plan already use.

Each Cabinet Vision material gets its Item from, in order:
1. an Item set on the job's material line by hand;
2. the matching rule in Cabinet Vision Settings, when it says Standard Item, Edging or Ignore;
3. a spec line in the room's category that names the material's decor code (U216, H1714...): CV drew
   the real material, so it's the spec's choice;
4. the rule's spec line (e.g. a knob placeholder takes the Handle / knob line's Item);
otherwise it's flagged for someone to resolve.
"""

import fnmatch
import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt

DECOR_CODE = re.compile(r"(?<![A-Z0-9])([A-Z]{1,2}\d{3,4})(?![0-9])")
THICKNESS = re.compile(r"(\d+(?:\.\d+)?)\s*mm", re.I)
BOARD_TYPES = {"Sheet", "Door & Solid Stock"}

# spec category -> the project type its manifest is for, and the manifest section its spec rows go in
CATEGORY_PROJECT_TYPE = {"Wardrobe": "Robe", "Utility": "Utility"}
DEFAULT_PROJECT_TYPE = "Kitchen"
CATEGORY_SECTION = {"Appliances": "APPLIANCES", "Accessories": "APPLIANCES", "Worktop": "WORKTOPS"}
DEFAULT_SECTION = "CABINETS"
PROJECT_TYPE_ORDER = ["Kitchen", "Robe", "Utility"]


def _matches(pattern: str | None, text: str | None) -> bool:
	return fnmatch.fnmatchcase((text or "").strip().lower(), (pattern or "").strip().lower())


def _codes(text: str | None) -> set[str]:
	return set(DECOR_CODE.findall((text or "").upper()))


class Requirements:
	def __init__(self, job_name: str):
		self.job = frappe.get_doc("Cabinet Vision Job", job_name)
		self.settings = frappe.get_single("Cabinet Vision Settings")
		self.spec = frappe.get_doc("Spec Sheet", self.job.spec_sheet) if self.job.spec_sheet else None
		self.spec_lines = list(self.spec.lines) if self.spec else []
		self.used_spec_lines: set[str] = set()
		self.issues: list[str] = []
		self.rows: list[dict] = []

	# ------------------------------------------------------------ lookups

	def category(self, room: str | None) -> str | None:
		"""The room's category on the job, else the Room Rules'."""
		for r in self.job.rooms:
			if r.room_name == room and r.spec_category:
				return r.spec_category.strip()
		return rule_category(room, self.settings)

	def rule(self, material) -> object | None:
		for rule in self.settings.material_rules:
			if not _matches(rule.material_pattern, material.material_name):
				continue
			if rule.category and rule.category.strip().lower() != (material.category or "").lower():
				continue
			if rule.material_type and rule.material_type != material.material_type:
				continue
			return rule
		return None

	def spec_line(self, name: str, category: str | None):
		"""The spec line by name, in the room's category first."""
		named = [l for l in self.spec_lines if (l.line or "").strip().lower() == (name or "").strip().lower()]
		return next((l for l in named if l.category == category), None) or (named[0] if named else None)

	def decor_line(self, codes: set[str], category: str | None):
		"""A spec line in the category that names one of the decor codes (in its Item or its value)."""
		if not codes:
			return None
		for line in self.spec_lines:
			if line.category != category or line.kind == "Attribute":
				continue
			if codes & _codes(" ".join(filter(None, [line.item, line.item_name, line.value]))):
				return line
		return None

	# ------------------------------------------------------------ building

	def build(self) -> dict:
		if not self.job.pre_production_plan:
			self.issues.append(_("The job isn't linked to a Pre Production Plan."))
		if not self.spec:
			self.issues.append(_("The job has no spec sheet (set its Apt Type to one on a spec sheet), so only the rules apply."))
		materials = list(self.job.materials)
		for m in materials:
			m.category = self.category(m.room)
		# boards first, so the edging can follow them
		edging = []
		for m in materials:
			rule = self.rule(m)
			if not m.item and (m.material_type == "Edge Banding" or (rule and rule.action == "Edging")):
				edging.append((m, rule))
				continue
			self.resolve(m, rule)
		for m, rule in edging:
			self.resolve_edging(m, materials)
		self.add_spec_goods()
		return self.result()

	def add_row(self, m, item: str | None, label: str, source: str, note: str = "", spec_line=None):
		self.rows.append({
			"category": m.category or _("Unassigned"),
			"room": m.room,
			"cv_material": m.material_name,
			"cv_unit": m.unit_of_issue,
			"qty": flt(m.qty) or flt(m.net_qty),
			"item": item,
			"label": label,
			"source": source,
			"spec_line": spec_line.line if spec_line else None,
			"note": note,
			"flagged": not item,
		})

	def resolve(self, m, rule):
		if not m.category:
			self.add_row(m, m.item, m.material_name, _("Cabinet Vision"),
			             _("Room {0} isn't in the Room Rules (Cabinet Vision Settings).").format(m.room or "-"))
			return
		if m.item:
			self.add_row(m, m.item, m.material_name, _("Set on the job"))
			return
		if rule and rule.action == "Ignore":
			return
		if rule and rule.action == "Standard Item":
			note = "" if rule.item else _("Set the Standard Item for {0} in Cabinet Vision Settings.").format(rule.material_pattern)
			self.add_row(m, rule.item, m.material_name, _("Standard Item"), note)
			return
		# the spec names this decor: CV drew the real material
		line = self.decor_line(_codes(m.material_name), m.category) if m.material_type in BOARD_TYPES else None
		source = _("Spec (decor {0})").format(", ".join(sorted(_codes(m.material_name)))) if line else _("Spec")
		if not line and rule and rule.action == "Spec Line":
			line = self.spec_line(rule.spec_line, m.category)
			if not line:
				self.add_row(m, None, rule.spec_line, _("Spec"), _("The spec sheet has no {0} line.").format(rule.spec_line))
				return
		if not line:
			self.add_row(m, None, m.material_name, _("Cabinet Vision"), _("No rule matches this material; add one in Cabinet Vision Settings, or set its Item on the job."))
			return
		self.used_spec_lines.add(line.name)
		# a board CV names by its decor, which isn't the decor of the spec line it was routed to by a
		# rule (e.g. U216 doors and an H1714 carcass in one bedroom): left for someone to place
		cv_codes, line_codes = _codes(m.material_name), _codes(" ".join(filter(None, [line.item, line.item_name, line.value])))
		if m.material_type in BOARD_TYPES and cv_codes and line_codes and not cv_codes & line_codes:
			self.add_row(m, None, m.material_name, _("Cabinet Vision"),
			             _("Decor {0} isn't the spec's {1} ({2}): set its Item on the job, or add it to the spec sheet.").format(
			             	", ".join(sorted(cv_codes)), line.line, line.item_name or line.item or line.value), line)
			return
		note = "" if line.item else (
			_("The spec's {0} line has no Item yet (it says: {1}).").format(line.line, line.value) if line.value
			else _("The spec's {0} line is empty.").format(line.line))
		self.add_row(m, line.item, line.line, source, note, line)

	def resolve_edging(self, m, materials):
		"""Edging takes the board it edges (same decor in the same room) and finds that Item's edging."""
		board_row = None
		codes = _codes(m.material_name)
		for row in self.rows:
			if row["room"] != m.room or not row["cv_material"]:
				continue
			if codes & _codes(row["cv_material"]) or _words(m.material_name) & _words(row["cv_material"]):
				board_row = row
				break
		thickness = (THICKNESS.findall(m.material_name) or [None])[-1]
		label = _("Edging{0}").format(f" {thickness}mm" if thickness else "")
		if not board_row:
			self.add_row(m, None, label, _("Edging"), _("No board in {0} matches this edging.").format(m.room or "-"))
			return
		label = f"{label} - {board_row['label']}"
		if not board_row["item"]:
			self.add_row(m, None, label, _("Edging (follows {0})").format(board_row["label"]),
			             _("Its board ({0}) has no Item yet.").format(board_row["cv_material"]))
			return
		item = _edging_item(board_row["item"], thickness)
		note = "" if item else _("No edging Item found for {0}{1}; set the Item on the job's material line.").format(
			board_row["item"], f" ({thickness}mm)" if thickness else "")
		self.add_row(m, item, label, _("Edging (follows {0})").format(board_row["label"]), note)

	def add_spec_goods(self):
		"""The spec's lines Cabinet Vision doesn't supply: its goods for resale (sink, tap, appliances...),
		every line in a category CV doesn't draw (e.g. the worktop: a Material Summary has none), and
		any other line with a quantity of its own (e.g. painted shelves). One without a quantity is
		flagged rather than left out (goods for resale count 1 each)."""
		drawn = {row["category"] for row in self.rows if row["cv_material"]}
		for line in self.spec_lines:
			if line.kind == "Attribute" or line.name in self.used_spec_lines or not (line.item or line.value):
				continue
			# a description with nothing to pick (e.g. Worktop type: "solid surface") isn't ordered
			if not line.item and not line.item_group:
				continue
			goods = line.kind == "Goods for Resale"
			if not (goods or line.category not in drawn or (line.item and flt(line.qty))):
				continue
			qty = flt(line.qty) or (1 if goods else 0)
			notes = []
			if not line.item:
				notes.append(_("No Item yet (the spec says: {0}).").format(line.value))
			if not qty:
				notes.append(_("Quantity needed: Cabinet Vision doesn't draw {0}; set it on the spec line.").format(line.category))
			if line.model_number:
				notes.append(_("Model {0}.").format(line.model_number))
			self.rows.append({
				"category": line.category, "room": None, "cv_material": None, "cv_unit": None,
				"qty": qty, "item": line.item, "label": line.line, "source": _("Spec"),
				"spec_line": line.line, "note": " ".join(notes), "flagged": not line.item or not qty,
			})

	def result(self) -> dict:
		names = dict(frappe.get_all("Item", filters={"name": ["in", [r["item"] for r in self.rows if r["item"]] or [""]]},
		                            fields=["name", "item_name"], as_list=True))
		# the same Item (or unresolved material) in a project type is one row
		merged: dict[tuple, dict] = {}
		for row in self.rows:
			project_type = CATEGORY_PROJECT_TYPE.get(row["category"], DEFAULT_PROJECT_TYPE)
			key = (project_type, row["item"] or f"?{row['cv_material'] or row['label']}", row["label"])
			if key in merged:
				merged[key]["qty"] += row["qty"]
				merged[key]["rooms"] = sorted(set(merged[key]["rooms"]) | {row["room"]} - {None})
				continue
			merged[key] = {**row, "project_type": project_type, "item_name": names.get(row["item"]),
			               "section": CATEGORY_SECTION.get(row["category"], DEFAULT_SECTION) if row["source"] == _("Spec") and not row["cv_material"] else DEFAULT_SECTION,
			               "rooms": [row["room"]] if row["room"] else []}
		groups = defaultdict(list)
		for row in merged.values():
			row["qty"] = round(row["qty"], 3)
			groups[row["project_type"]].append(row)
		ordered = sorted(groups, key=lambda pt: (PROJECT_TYPE_ORDER.index(pt) if pt in PROJECT_TYPE_ORDER else 99, pt))
		manifests = {m.project_type: m.name for m in frappe.get_all(
			"Pre Production Manifest", filters={"cabinet_vision_job": self.job.name}, fields=["name", "project_type"])}
		rooms_used = {row["room"] for row in self.rows if row["room"]}
		return {
			"rooms": [{"room": r.room_name, "category": r.spec_category or self.category(r.room_name),
			           "rule_category": rule_category(r.room_name, self.settings), "used": r.room_name in rooms_used}
			          for r in self.job.rooms],
			"categories": sorted({l.category for l in self.spec_lines if l.category} | {r.category.strip() for r in self.settings.room_rules if r.category}),
			"job": self.job.name, "job_name": self.job.job_name, "plan": self.job.pre_production_plan,
			"unit_type": self.job.unit_type, "spec_sheet": self.job.spec_sheet,
			"groups": [{"project_type": pt, "rows": groups[pt], "manifest": manifests.get(pt)} for pt in ordered],
			"flagged": sum(1 for r in merged.values() if r["flagged"]),
			"issues": self.issues,
		}


def rule_category(room: str | None, settings=None) -> str | None:
	"""The spec category the Room Rules give a Cabinet Vision room (the first rule that matches)."""
	settings = settings or frappe.get_cached_doc("Cabinet Vision Settings")
	for rule in settings.room_rules:
		if _matches(rule.room_pattern, room):
			return rule.category.strip()
	return None


def _words(text: str | None) -> set[str]:
	"""A material name's distinctive words (no thicknesses, codes or filler), to pair edging with its board."""
	skip = {"pvc", "mm", "st9", "st10", "st19", "st40", "st76", "foil", "edging", "edge", "the", "and"}
	return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in skip}


def _edging_item(board_item: str, thickness: str | None) -> str | None:
	"""The edging Item for a board Item: one in an edging group (or named as edging) with the board's
	decor code (else its name's words), the right thickness first."""
	board_name = frappe.db.get_value("Item", board_item, "item_name") or board_item
	codes = _codes(f"{board_item} {board_name}")
	words = _words(board_name)
	candidates = frappe.db.sql(
		"""select name, item_name from tabItem where disabled = 0 and has_variants = 0
		and (item_group like %s or item_name like %s or item_name like %s or name like %s)""",
		("%Edg%", "%Edg%", "PVC%", "PVC%"), as_dict=True)
	want = flt(thickness) if thickness else None

	def score(c):
		"""A decor match first, then the nearest thickness (2mm takes "2.0mm" over "0.4mm")."""
		text = f"{c.name} {c.item_name}"
		hit = bool(codes & _codes(text)) or (bool(words) and words <= _words(text))
		sizes = [flt(t) for t in THICKNESS.findall(text)]
		nearest = min((abs(t - want) for t in sizes), default=99) if want else 99
		return (hit, -nearest)
	best = max(candidates, key=score, default=None)
	return best.name if best and score(best)[0] else None


@frappe.whitelist()
def get_requirements(job: str) -> dict:
	"""What one unit of the job's apartment type needs (for the job's Build Requirements view)."""
	frappe.get_doc("Cabinet Vision Job", job).check_permission("read")
	return Requirements(job).build()


@frappe.whitelist()
def set_room_categories(job: str, rooms: str | dict, remember: int | bool = 0) -> dict:
	"""Set the job's rooms' spec categories ({room: category}); with remember, also add a Room Rule
	for each room whose category isn't what the rules already give, so future jobs map themselves."""
	import json

	rooms = json.loads(rooms) if isinstance(rooms, str) else rooms
	doc = frappe.get_doc("Cabinet Vision Job", job)
	doc.check_permission("write")
	for room in doc.rooms:
		if room.room_name in rooms:
			room.spec_category = (rooms[room.room_name] or "").strip() or None
	doc.save()
	added = []
	if cint(remember):
		settings = frappe.get_single("Cabinet Vision Settings")
		settings.check_permission("write")
		new_rules = [{"room_pattern": r.room_name, "category": r.spec_category} for r in doc.rooms
		             if r.spec_category and rule_category(r.room_name, settings) != r.spec_category]
		if new_rules:
			# ahead of the patterns, so a named room wins
			old = list(settings.room_rules)
			settings.room_rules = []
			for rule in new_rules:
				settings.append("room_rules", rule)
			settings.room_rules.extend(old)
			for i, rule in enumerate(settings.room_rules, start=1):
				rule.idx = i
			settings.save()
			added = [r["room_pattern"] for r in new_rules]
	return {"added_rules": added}


@frappe.whitelist()
def make_manifests(job: str) -> dict:
	"""Write the requirement into the plan's Pre Production Manifests: one per project type for the
	job, made or updated (its rows replaced), and costed by each Item's default cost source."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_manifest.pre_production_manifest import cost_row
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_sheet.spec_sheet import plan_unit_types

	job_doc = frappe.get_doc("Cabinet Vision Job", job)
	job_doc.check_permission("read")
	if not job_doc.pre_production_plan:
		frappe.throw(_("Link the job to a Pre Production Plan first."))
	data = Requirements(job).build()
	units = plan_unit_types(job_doc.pre_production_plan).get((job_doc.unit_type or "").upper(), {}).get("units") or 0
	item_groups = dict(frappe.get_all("Item", filters={"name": ["in", [r["item"] for g in data["groups"] for r in g["rows"] if r["item"]] or [""]]},
	                                  fields=["name", "item_group"], as_list=True))
	made = []
	for group in data["groups"]:
		project_type = group["project_type"]
		if group["manifest"]:
			doc = frappe.get_doc("Pre Production Manifest", group["manifest"])
			doc.check_permission("write")
		else:
			frappe.has_permission("Pre Production Manifest", "create", throw=True)
			doc = frappe.new_doc("Pre Production Manifest")
			doc.update({"pre_production_plan": job_doc.pre_production_plan, "project_type": project_type, "cabinet_vision_job": job,
			            "tender_name": f"{job_doc.unit_type or job_doc.job_name} {project_type}",
			            "kitchens_to_tender": units or 1})
		if units:
			doc.kitchens_to_tender = units
		doc.set("rows", [])
		for r in group["rows"]:
			row = {
				"section": r["section"], "tag": "MATERIAL", "label": r["label"][:140],
				"subtitle": (r["cv_material"] if r["cv_material"] and r["cv_material"] != r["label"] else r["source"])[:140],
				"item_group": item_groups.get(r["item"]), "item_code": r["item"], "qty": r["qty"], "qty_label": "QTY",
				"remark": " ".join(filter(None, [r["note"], _("CV: {0} {1}").format(r["qty"], r["cv_unit"]) if r["cv_unit"] else ""])),
			}
			if r["item"]:
				row.update(cost_row(row, 1))
			doc.append("rows", row)
		doc.save()
		made.append({"project_type": project_type, "manifest": doc.name, "rows": len(doc.rows), "new": not group["manifest"]})
	return {"manifests": made, "flagged": data["flagged"]}
