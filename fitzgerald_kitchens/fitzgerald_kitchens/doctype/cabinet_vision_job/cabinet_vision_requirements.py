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

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import type_name

DECOR_CODE = re.compile(r"(?<![A-Z0-9])([A-Z]{1,2}\d{3,4})(?![0-9])")
THICKNESS = re.compile(r"(\d+(?:\.\d+)?)\s*mm", re.I)
BOARD_TYPES = {"Sheet", "Door & Solid Stock"}

# spec category -> the project type its manifest is for, and the manifest section its spec rows go in
CATEGORY_PROJECT_TYPE = {"Wardrobe": "Robe", "Utility": "Utility"}
DEFAULT_PROJECT_TYPE = "Kitchen"
CATEGORY_SECTION = {"Appliances": "APPLIANCES", "Accessories": "APPLIANCES", "Worktop": "WORKTOPS"}
DEFAULT_SECTION = "CABINETS"
PROJECT_TYPE_ORDER = ["Kitchen", "Robe", "Utility"]
# the rules name v1 spec lines; Standard Spec Sheet v2 has one Handle / Colour line per door position
SPEC_LINE_ALIASES = {"handle / knob": "handle", "door colour": "colour"}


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

	def type_job_items(self) -> dict:
		"""For a unit's own drawing: the Items set by hand on its type's drawing, by (room, material)."""
		if not self.job.unit or not self.job.unit_type:
			return {}
		type_job = frappe.get_all("Cabinet Vision Job", filters={"unit_type": self.job.unit_type, "unit": ["is", "not set"]},
		                          pluck="name", order_by="creation desc", limit=1)
		if not type_job:
			return {}
		rows = frappe.get_all("Cabinet Vision Job Material", filters={"parent": type_job[0], "parenttype": "Cabinet Vision Job", "item": ["is", "set"]},
		                      fields=["room", "material_name", "item"])
		return {(r.room, r.material_name): r.item for r in rows}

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
		"""The spec line by name (or its v2 name), in the room's category first, a filled line before a blank one."""
		wanted = {(name or "").strip().lower()}
		wanted |= {alias for old, alias in SPEC_LINE_ALIASES.items() if old in wanted}
		named = [l for l in self.spec_lines if (l.line or "").strip().lower() in wanted]
		named.sort(key=lambda l: not (l.item or l.value))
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
		type_items = self.type_job_items()
		for m in materials:
			m.category = self.category(m.room)
			# a unit's drawing takes the Items set by hand on its type's drawing (same room and material)
			if not m.item and type_items.get((m.room, m.material_name)):
				m.item, m.from_type_job = type_items[(m.room, m.material_name)], True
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
			"picks_from_type": spec_line.picks_from_type if spec_line else None,
			"picks_from": spec_line.picks_from if spec_line else None,
			"sources": [[m.room, m.material_name]],
			"material_type": m.material_type,
			"note": note,
			"flagged": not item,
		})

	def resolve(self, m, rule):
		if not m.category:
			self.add_row(m, m.item, m.material_name, _("Cabinet Vision"),
			             _("Room {0} isn't in the Room Rules (Cabinet Vision Settings).").format(m.room or "-"))
			return
		if m.item:
			source = _("Set on the type's job") if getattr(m, "from_type_job", False) else _("Set on the job")
			self.add_row(m, m.item, m.material_name, source)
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
		# no board to follow (e.g. doors bought in): the edging's own decor and thickness find its Item
		by_name = None if board_row and board_row["item"] else _edging_item_for(m.material_name, thickness)
		if not board_row:
			if by_name:
				self.add_row(m, by_name, label, _("Edging (by its name)"))
			else:
				self.add_row(m, None, label, _("Edging"), _("No board in {0} matches this edging, and no edging Item is named like it.").format(m.room or "-"))
			return
		label = f"{label} - {board_row['label']}"
		if not board_row["item"]:
			if by_name:
				self.add_row(m, by_name, label, _("Edging (by its name)"))
			else:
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
			if not line.item and not line.picks_from:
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
				"picks_from_type": line.picks_from_type, "picks_from": line.picks_from, "sources": [], "material_type": None,
			})

	def result(self) -> dict:
		names = dict(frappe.get_all("Item", filters={"name": ["in", [r["item"] for r in self.rows if r["item"]] or [""]]},
		                            fields=["name", "item_name"], as_list=True))
		fitted_units = {f.name: f for f in plan_fitted_units(self.job)}
		room_unit = {r.room_name: r.fitted_unit_type for r in self.job.rooms if r.fitted_unit_type in fitted_units}

		def unit_of(row, project_type):
			"""A CV row goes to its room's fitted unit; a spec row (appliances, worktop) to the first of
			the job's fitted units of its project type."""
			if row["room"]:
				return room_unit.get(row["room"])
			used = [room_unit[r] for r in room_unit]
			return next((u for u in used if fitted_units[u].project_type == project_type), None)

		# the same Item (or unresolved material) in a fitted unit is one row
		merged: dict[tuple, dict] = {}
		for row in self.rows:
			project_type = CATEGORY_PROJECT_TYPE.get(row["category"], DEFAULT_PROJECT_TYPE)
			unit = unit_of(row, project_type)
			if unit:
				project_type = fitted_units[unit].project_type
			key = (unit or project_type, row["item"] or f"?{row['cv_material'] or row['label']}", row["label"])
			if key in merged:
				merged[key]["qty"] += row["qty"]
				merged[key]["rooms"] = sorted(set(merged[key]["rooms"]) | {row["room"]} - {None})
				merged[key]["sources"] = merged[key]["sources"] + row["sources"]
				continue
			merged[key] = {**row, "project_type": project_type, "fitted_unit_type": unit, "item_name": names.get(row["item"]),
			               "section": CATEGORY_SECTION.get(row["category"], DEFAULT_SECTION) if row["source"] == _("Spec") and not row["cv_material"] else DEFAULT_SECTION,
			               "rooms": [row["room"]] if row["room"] else []}
		groups = defaultdict(list)
		for row in merged.values():
			row["qty"] = round(row["qty"], 3)
			groups[(row["fitted_unit_type"], row["project_type"])].append(row)
		order = lambda key: (PROJECT_TYPE_ORDER.index(key[1]) if key[1] in PROJECT_TYPE_ORDER else 99,
		                     fitted_units[key[0]].fitted_unit_name if key[0] else key[1])
		# a manifest made before fitted units (one per project type) is taken over by its fitted unit
		legacy = {m.project_type: m.name for m in frappe.get_all("Pre Production Manifest",
		          filters={"cabinet_vision_job": self.job.name, "fitted_unit_type": ["is", "not set"]}, fields=["name", "project_type"])}
		def manifest_of(unit, project_type):
			if unit and fitted_units[unit].manifest and frappe.db.exists("Pre Production Manifest", fitted_units[unit].manifest):
				return fitted_units[unit].manifest
			return legacy.pop(project_type, None)

		def title_of(unit, project_type):
			return fitted_units[unit].title if unit else f"{type_name(self.job.unit_type)} {project_type}".strip()

		if self.job.unit:
			# a unit's own drawing: its final manifests, one per fitted unit, titled by its number (101 · Kitchen)
			number = frappe.db.get_value("Unit", self.job.unit, "number")
			finals = {m.fitted_unit_type or m.project_type: m.name for m in frappe.get_all(
				"Pre Production Manifest", filters={"unit": self.job.unit}, fields=["name", "fitted_unit_type", "project_type"])}

			def manifest_of(unit, project_type):  # noqa: F811
				return finals.get(unit or project_type)

			def title_of(unit, project_type):  # noqa: F811
				return f"{number} · {fitted_units[unit].fitted_unit_name if unit else _(project_type)}"
		rooms_used = {row["room"] for row in self.rows if row["room"]}
		return {
			"rooms": [{"room": r.room_name, "category": r.spec_category or self.category(r.room_name),
			           "rule_category": rule_category(r.room_name, self.settings), "used": r.room_name in rooms_used,
			           "fitted_unit_type": r.fitted_unit_type}
			          for r in self.job.rooms],
			"fitted_units": [{"name": f.name, "title": f.fitted_unit_name, "project_type": f.project_type} for f in fitted_units.values()],
			"spec_lines": [{"category": l.category, "line": l.line, "picks_from_type": l.picks_from_type, "picks_from": l.picks_from} for l in self.spec_lines if l.kind != "Attribute"],
			"categories": sorted({l.category for l in self.spec_lines if l.category} | {r.category.strip() for r in self.settings.room_rules if r.category}),
			"job": self.job.name, "job_name": self.job.job_name, "plan": self.job.pre_production_plan,
			"unit_type": self.job.unit_type, "unit_type_name": type_name(self.job.unit_type), "spec_sheet": self.job.spec_sheet,
			"unit": self.job.unit,
			"groups": [{"fitted_unit_type": unit, "title": title_of(unit, pt),
			            "project_type": pt, "rows": groups[(unit, pt)], "manifest": manifest_of(unit, pt)}
			           for unit, pt in sorted(groups, key=order)],
			"flagged": sum(1 for r in merged.values() if r["flagged"]),
			"issues": self.issues,
		}


def plan_fitted_units(job) -> list:
	"""The fitted unit types of the job's plan and apartment type."""
	if not (job.pre_production_plan and job.unit_type):
		return []
	return frappe.get_all("Fitted Unit Type", filters={"pre_production_plan": job.pre_production_plan, "unit_type": job.unit_type},
	                      fields=["name", "title", "fitted_unit_name", "project_type", "qty", "manifest"], order_by="creation asc")


def _is_accessories(room: str | None) -> bool:
	return "access" in (room or "").lower()


def ensure_fitted_units(job):
	"""Give each of the job's rooms (that has none) its fitted unit, making the plan's Fitted Unit Type
	when it's new: the kitchen rooms (and extras) the Kitchen, each bedroom its own Robe ("Bedroom 1
	Robe"), an accessories room the last bedroom's robe, the utility the Utility.

	A unit's own drawing uses its type's fitted units rather than adding to them (its rooms may be named
	differently, "Bedroom 1 (Walk-In)"): the one of the same name, else the next one of the same project
	type its other rooms haven't taken. A room left over keeps none (it's set in Requirements); only a
	type with no fitted units yet takes them from a unit's drawing."""
	if not (job.pre_production_plan and job.unit_type):
		return
	fits = plan_fitted_units(job)
	existing = {(f.fitted_unit_name or "").lower(): f.name for f in fits}
	can_create = not job.unit or not fits
	wardrobe = lambda r: (r.spec_category or rule_category(r.room_name)) == "Wardrobe"
	bedrooms = [r for r in job.rooms if wardrobe(r) and not _is_accessories(r.room_name)]
	used = {r.fitted_unit_type for r in job.rooms if r.fitted_unit_type}
	by_room = {r.room_name: r.fitted_unit_type for r in job.rooms if r.fitted_unit_type}
	# names first, then the next free one of the project type; the bedrooms before their accessories room
	for room, fallback in [(r, f) for f in (False, True) for r in sorted(job.rooms, key=lambda r: _is_accessories(r.room_name))]:
		if room.fitted_unit_type and frappe.db.exists("Fitted Unit Type", room.fitted_unit_type):
			continue
		category = room.spec_category or rule_category(room.room_name)
		project_type = CATEGORY_PROJECT_TYPE.get(category, DEFAULT_PROJECT_TYPE)
		if category == "Wardrobe":
			bedroom = bedrooms[-1].room_name if _is_accessories(room.room_name) and bedrooms else room.room_name
			if bedroom != room.room_name and by_room.get(bedroom):
				room.fitted_unit_type = by_room[bedroom]
				continue
			name = _("{0} Robe").format(bedroom)
		else:
			name = _(project_type)
		unit = existing.get(name.lower())
		if not unit and not can_create:
			if not fallback:
				continue
			unit = next((f.name for f in fits if f.project_type == project_type and f.name not in used), None)
			if not unit:
				continue
		if not unit:
			doc = frappe.get_doc({"doctype": "Fitted Unit Type", "fitted_unit_name": name, "pre_production_plan": job.pre_production_plan,
			                      "unit_type": job.unit_type, "project_type": project_type, "qty": 1, "cabinet_vision_job": job.name})
			doc.insert()
			existing[name.lower()] = unit = doc.name
		room.fitted_unit_type = unit
		used.add(unit)
		by_room[room.room_name] = unit


def sync_fitted_unit_rooms(job):
	"""Each of the plan's fitted units of the job's apartment type lists the job's rooms that go to it."""
	for unit in plan_fitted_units(job):
		rooms = [r.room_name for r in job.rooms if r.fitted_unit_type == unit.name]
		doc = frappe.get_doc("Fitted Unit Type", unit.name)
		if [r.room_name for r in doc.rooms] == rooms and doc.cabinet_vision_job:
			continue
		doc.set("rooms", [{"room_name": r} for r in rooms])
		doc.cabinet_vision_job = doc.cabinet_vision_job or job.name
		doc.save(ignore_permissions=True)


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
	return _edging_item_for(f"{board_item} {board_name}", thickness, words_of=board_name)


def _edging_item_for(text: str, thickness: str | None, words_of: str | None = None) -> str | None:
	"""The edging Item named like `text` (a board, or the edging's own Cabinet Vision name): its decor code,
	else all its distinctive words (PVC - Cambrian Oak 2mm: Cambrian, Oak), the nearest thickness first."""
	codes = _codes(text)
	words = _words(words_of if words_of is not None else text)
	if not codes and not words:
		return None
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
	doc = frappe.get_doc("Cabinet Vision Job", job)
	doc.check_permission("read")
	# a job imported before fitted units gets them now (saving the job makes them), when it can be saved
	if doc.pre_production_plan and doc.unit_type and any(not r.fitted_unit_type for r in doc.rooms) and doc.has_permission("write"):
		doc.save()
	return Requirements(job).build()


def _refresh_manifests(doc):
	"""A mapping changed in Requirements: the plan's manifests made again from its drawings, in the background,
	once this drawing has made its manifests (before that, Create Manifests makes them)."""
	if frappe.db.exists("Pre Production Manifest", {"cabinet_vision_job": doc.name}):
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job import queue_manifest_refresh

		queue_manifest_refresh(doc.pre_production_plan)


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
	_refresh_manifests(doc)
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
def set_material_item(job: str, sources: str | list, item: str | None = None) -> None:
	"""Set (or clear) the Item of the job's material lines ([[room, material], ...]): this job only, and
	kept when it's imported again."""
	import json

	sources = {tuple(x) for x in (json.loads(sources) if isinstance(sources, str) else sources)}
	doc = frappe.get_doc("Cabinet Vision Job", job)
	doc.check_permission("write")
	for m in doc.materials:
		if (m.room, m.material_name) in sources:
			m.item = item or None
	doc.save()
	_refresh_manifests(doc)


@frappe.whitelist()
def set_spec_line_item(job: str, spec_line: str, category: str | None = None, item: str | None = None) -> None:
	"""Set the Item of a line on the job's spec sheet (e.g. the sink, or the worktop)."""
	doc = frappe.get_doc("Cabinet Vision Job", job)
	if not doc.spec_sheet:
		frappe.throw(_("The job has no spec sheet."))
	sheet = frappe.get_doc("Spec Sheet", doc.spec_sheet)
	sheet.check_permission("write")
	named = [l for l in sheet.lines if l.line == spec_line]
	line = next((l for l in named if l.category == category), None) or (named[0] if named else None)
	if not line:
		frappe.throw(_("Spec Sheet {0} has no {1} line.").format(sheet.name, spec_line))
	line.item = item or None
	# saving the sheet remakes the plan's manifests (Spec Sheet on_update)
	sheet.save()


@frappe.whitelist()
def save_material_rule(material_pattern: str, action: str, category: str | None = None, material_type: str | None = None,
                       spec_line: str | None = None, item: str | None = None) -> None:
	"""Add a material rule to Cabinet Vision Settings, ahead of the others (or update the same rule),
	so every job maps the material this way."""
	settings = frappe.get_single("Cabinet Vision Settings")
	settings.check_permission("write")
	values = {"material_pattern": material_pattern.strip(), "category": (category or "").strip() or None,
	          "material_type": material_type or None, "action": action,
	          "spec_line": spec_line if action == "Spec Line" else None, "item": item if action == "Standard Item" else None}
	same = next((rule for rule in settings.material_rules if rule.material_pattern == values["material_pattern"]
	             and (rule.category or None) == values["category"] and (rule.material_type or None) == values["material_type"]), None)
	if same:
		same.update(values)
	else:
		old = list(settings.material_rules)
		settings.material_rules = []
		settings.append("material_rules", values)
		settings.material_rules.extend(old)
		for i, rule in enumerate(settings.material_rules, start=1):
			rule.idx = i
	settings.save()


@frappe.whitelist()
def set_room_fitted_unit(job: str, room: str, fitted_unit_type: str | None = None) -> None:
	"""Send a room's materials to another of the plan's fitted units."""
	doc = frappe.get_doc("Cabinet Vision Job", job)
	doc.check_permission("write")
	if fitted_unit_type and fitted_unit_type not in {f.name for f in plan_fitted_units(doc)}:
		frappe.throw(_("{0} isn't a fitted unit of {1} on this plan.").format(fitted_unit_type, doc.unit_type))
	for r in doc.rooms:
		if r.room_name == room:
			r.fitted_unit_type = fitted_unit_type
	doc.save()
	_refresh_manifests(doc)


@frappe.whitelist()
def new_fitted_unit(job: str, fitted_unit_name: str, project_type: str) -> str:
	"""A new fitted unit for the job's plan and apartment type (e.g. "Bedroom 3 Robe")."""
	doc = frappe.get_doc("Cabinet Vision Job", job)
	doc.check_permission("read")
	if not (doc.pre_production_plan and doc.unit_type):
		frappe.throw(_("The job needs its Pre Production Plan and Unit Type first."))
	unit = frappe.get_doc({"doctype": "Fitted Unit Type", "fitted_unit_name": fitted_unit_name, "pre_production_plan": doc.pre_production_plan,
	                       "unit_type": doc.unit_type, "project_type": project_type, "qty": 1, "cabinet_vision_job": job})
	unit.insert()
	return unit.name


@frappe.whitelist()
def make_manifests(job: str) -> dict:
	"""Write the requirement into the plan's Pre Production Manifests: one per fitted unit of the job
	(Type 10 · Kitchen, Type 10 · Bedroom 1 Robe...), made or updated (its rows replaced), and costed by
	each Item's default cost source. Each fitted unit takes its manifest. A unit's own drawing makes the
	unit's final manifests instead (_make_unit_manifests)."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import plan_unit_types

	job_doc = frappe.get_doc("Cabinet Vision Job", job)
	job_doc.check_permission("read")
	if not job_doc.pre_production_plan:
		frappe.throw(_("Link the job to a Pre Production Plan first."))
	data = Requirements(job).build()
	if job_doc.unit:
		# the type's manifests are shared by its units: a unit's own drawing makes the unit's own (final) ones
		return _make_unit_manifests(job_doc, data)
	units = plan_unit_types(job_doc.pre_production_plan).get(job_doc.unit_type, {}).get("units") or 0
	item_groups = _item_groups(data)
	made = []
	unit_qty = {f.name: f.qty or 1 for f in plan_fitted_units(job_doc)}
	for group in data["groups"]:
		project_type, unit = group["project_type"], group["fitted_unit_type"]
		count = units * unit_qty.get(unit, 1)
		if group["manifest"]:
			doc = frappe.get_doc("Pre Production Manifest", group["manifest"])
			doc.check_permission("write")
		else:
			frappe.has_permission("Pre Production Manifest", "create", throw=True)
			doc = frappe.new_doc("Pre Production Manifest")
			doc.update({"pre_production_plan": job_doc.pre_production_plan, "cabinet_vision_job": job, "kitchens_to_tender": count or 1})
		doc.update({"project_type": project_type, "fitted_unit_type": unit, "tender_name": group["title"], "cabinet_vision_job": job})
		if count:
			doc.kitchens_to_tender = count
		doc.set("rows", _manifest_rows(group, item_groups, hand_picked(group["manifest"])))
		doc.save()
		if unit:
			frappe.db.set_value("Fitted Unit Type", unit, "manifest", doc.name)
		made.append({"project_type": project_type, "title": group["title"], "manifest": doc.name, "rows": len(doc.rows), "new": not group["manifest"]})
	return {"manifests": made, "flagged": data["flagged"], "units_filled": _fill_units(job_doc)}


def _fill_units(job_doc) -> int:
	"""The plan's units with no manifests yet get their type's (these, and any other type's already made), as
	saving the Units Editor would; a unit that already has its manifests keeps them. Returns how many units
	got them."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import fill_type_manifests

	units = frappe.get_all("Unit", filters={"pre_production_plan": job_doc.pre_production_plan}, pluck="name")
	if not units:
		return 0
	with_rows = lambda: set(frappe.get_all("Unit Manifest", filters={"parenttype": "Unit", "parent": ["in", units],
	                                                                  "manifest": ["is", "set"]}, pluck="parent"))
	before = with_rows()
	if len(before) == len(units):
		return 0
	fill_type_manifests(frappe.get_doc("Pre Production Plan", job_doc.pre_production_plan))
	return len(with_rows() - before)


def _item_groups(data) -> dict:
	return dict(frappe.get_all("Item", filters={"name": ["in", [r["item"] for g in data["groups"] for r in g["rows"] if r["item"]] or [""]]},
	                           fields=["name", "item_group"], as_list=True))


# where a Cabinet Vision material type's Item is found (an Item Group whose name has this in it), for a
# manifest row without an Item yet: its picker then offers only that kind
MATERIAL_TYPE_GROUPS = {"Edge Banding": "Edg", "Sheet": "Board", "Door & Solid Stock": "Board", "Hinge": "Hardware",
                        "Hinge Plate": "Hardware"}


def _group_hint(row, cache: dict) -> str | None:
	"""The Item Group a row's Item will come from: the spec line's, else its material type's."""
	if row.get("picks_from_type") == "Item Group" and row.get("picks_from"):
		return row["picks_from"]
	part = MATERIAL_TYPE_GROUPS.get(row.get("material_type"))
	if not part:
		return None
	if part not in cache:
		cache[part] = frappe.db.get_value("Item Group", {"name": ["like", f"%{part}%"], "is_group": 0}, "name")
	return cache[part]


def _row_key(section, label, subtitle) -> tuple:
	return ((section or "").strip(), (label or "").strip().lower(), (subtitle or "").strip().lower())


def hand_picked(*manifests) -> dict:
	"""{(section, label, subtitle): Item} picked on these manifests' lines (the first manifest's win): kept when
	the manifest is made again, and taken by a unit's own manifest from its type's, for lines Requirements
	leaves without an Item."""
	picked = {}
	for manifest in reversed([m for m in manifests if m]):
		for r in frappe.get_all("Pre Production Manifest Row", filters={"parent": manifest, "parenttype": "Pre Production Manifest",
		                                                                 "item_code": ["is", "set"]},
		                        fields=["section", "label", "subtitle", "item_code"], order_by="idx desc"):
			picked[_row_key(r.section, r.label, r.subtitle)] = r.item_code
	return picked


def _manifest_rows(group, item_groups, picked: dict | None = None) -> list[dict]:
	"""A requirement group's rows as manifest rows, costed by each Item's default cost source. A line without an
	Item (or with only a guessed edging) takes the one picked by hand on the manifest (or its type's) for the
	same line."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_manifest.pre_production_manifest import cost_row

	rows, hints = [], {}
	for r in group["rows"]:
		subtitle = (r["cv_material"] if r["cv_material"] and r["cv_material"] != r["label"] else r["source"])[:140]
		# an edging's Item is a guess (from its board or its name): one picked by hand wins over it
		guessed = r["item"] and r["source"].startswith(_("Edging"))
		if (not r["item"] or guessed) and picked:
			kept = picked.get(_row_key(r["section"], r["label"][:140], subtitle))
			if kept and frappe.db.exists("Item", {"name": kept, "disabled": 0}):
				r = {**r, "item": kept, "note": " ".join(filter(None, [r["note"], _("Picked on the manifest.")])), "flagged": False}
				item_groups.setdefault(kept, frappe.db.get_value("Item", kept, "item_group"))
		row = {
			"section": r["section"], "tag": "MATERIAL", "label": r["label"][:140],
			"subtitle": subtitle,
			"item_group": item_groups.get(r["item"]) if r["item"] else _group_hint(r, hints), "item_code": r["item"], "qty": r["qty"], "qty_label": "QTY",
			"remark": " ".join(filter(None, [r["note"], _("CV: {0} {1}").format(r["qty"], r["cv_unit"]) if r["cv_unit"] else ""])),
		}
		if r["item"]:
			row.update(cost_row(row, 1))
		rows.append(row)
	return rows


def _make_unit_manifests(job_doc, data) -> dict:
	"""A unit's own drawing: its final manifests, one per fitted unit (101 · Kitchen, 101 · Bedroom 1 Robe...),
	made or updated. Each goes on the unit's rows of that fitted unit (the rows on its type's manifest), which
	use it from then on; the type's manifests and its other units aren't touched. The unit is marked Surveyed."""
	unit = frappe.get_doc("Unit", job_doc.unit)
	unit.check_permission("write")
	item_groups = _item_groups(data)
	type_manifests = {f.name: f.manifest for f in plan_fitted_units(job_doc)}
	made, unplaced = [], []
	for group in data["groups"]:
		fitted, project_type = group["fitted_unit_type"], group["project_type"]
		# the unit's rows this fitted unit stands for: those on its type's manifest (else, of its project type)
		type_manifest = type_manifests.get(fitted)
		rows = [r for r in unit.manifests if type_manifest and r.manifest == type_manifest]
		if not rows and not fitted:
			rows = [r for r in unit.manifests if r.project_type == project_type and not r.final_manifest]
		if group["manifest"]:
			doc = frappe.get_doc("Pre Production Manifest", group["manifest"])
			doc.check_permission("write")
		else:
			frappe.has_permission("Pre Production Manifest", "create", throw=True)
			doc = frappe.new_doc("Pre Production Manifest")
		doc.update({"pre_production_plan": job_doc.pre_production_plan, "unit": unit.name, "fitted_unit_type": fitted,
		            "project_type": project_type, "tender_name": group["title"], "cabinet_vision_job": job_doc.name,
		            "kitchens_to_tender": len(rows) or 1})
		doc.set("rows", _manifest_rows(group, item_groups, hand_picked(group["manifest"], type_manifest)))
		doc.save()
		for r in rows:
			r.final_manifest = doc.name
		if not rows:
			unplaced.append(group["title"])
		made.append({"project_type": project_type, "title": group["title"], "manifest": doc.name, "rows": len(doc.rows),
		             "new": not group["manifest"]})
	if unit.status == "Planned":
		unit.status = "Surveyed"
	unit.save()
	# its projects (if it has them yet) move onto these straight away
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_units import apply_final_manifests

	projects = apply_final_manifests(unit.name)
	# each project's draft BOM, from its final manifest (submitted when it's released to production)
	from fitzgerald_kitchens.manufacturing.kitchen_production import draft_bom

	boms = [b for b in (draft_bom(project) for project in projects) if b]
	return {"boms": boms, "manifests": made, "flagged": data["flagged"], "unit": unit.name, "unplaced": unplaced, "projects": projects}
