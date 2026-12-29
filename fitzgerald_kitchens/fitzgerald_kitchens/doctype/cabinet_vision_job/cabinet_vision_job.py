# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import os

import frappe
from frappe import _
from frappe.model.document import Document

from fitzgerald_kitchens.fitzgerald_kitchens.doctype.unit_type.unit_type import type_name, type_names

EXPORT_SCRIPT = "export_cabinet_vision.ps1"


class CabinetVisionJob(Document):
	def validate(self):
		if not self.job_name:
			self.job_name = _("New Cabinet Vision Job")
		self._set_unit()
		self._set_spec_sheet()
		self._set_room_categories()

	def _set_room_categories(self):
		"""A room without a spec category takes the Room Rules' (changed per job on the room, or in Requirements)."""
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements import rule_category

		for room in self.rooms:
			room.spec_category = (room.spec_category or "").strip() or rule_category(room.room_name)
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements import ensure_fitted_units

		ensure_fitted_units(self)

	def on_update(self):
		from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements import sync_fitted_unit_rooms

		# a unit's own drawing doesn't change its type's fitted units
		if not self.unit:
			sync_fitted_unit_rooms(self)

	def _set_unit(self):
		"""A unit's own drawing: the Unit is the plan's, and the job takes its Unit Type."""
		if not self.unit:
			return
		plan, unit_type = frappe.db.get_value("Unit", self.unit, ["pre_production_plan", "unit_type"]) or (None, None)
		if plan != self.pre_production_plan:
			frappe.throw(_("Unit {0} isn't on Pre Production Plan {1}.").format(frappe.bold(self.unit), self.pre_production_plan))
		self.unit_type = unit_type

	def _set_spec_sheet(self):
		"""The unit type must be one of the plan's; the job takes that type's spec sheet."""
		if not self.unit_type or not self.pre_production_plan:
			self.spec_sheet = None
			return
		if frappe.db.get_value("Unit Type", self.unit_type, "pre_production_plan") != self.pre_production_plan:
			frappe.throw(_("Unit Type {0} isn't one of Pre Production Plan {1}'s.").format(
				frappe.bold(type_name(self.unit_type) or self.unit_type), self.pre_production_plan))
		self.spec_sheet = spec_sheet_for(self.pre_production_plan, self.unit_type)

	def on_trash(self):
		with_bom = [c.cabinet_name or str(c.cv_cabinet_id) for c in self.cabinets if c.bom]
		if with_bom:
			frappe.throw(
				_("Cabinets {0} have BOMs made from them, so this job can't be deleted.").format(", ".join(with_bom))
			)
		# the fitted units and manifests made from it keep going (a new job can rebuild them): unlinked
		frappe.db.set_value("Fitted Unit Type", {"cabinet_vision_job": self.name}, "cabinet_vision_job", None, update_modified=False)
		frappe.db.set_value("Pre Production Manifest", {"cabinet_vision_job": self.name}, "cabinet_vision_job", None, update_modified=False)


@frappe.whitelist()
def import_export_file(job: str) -> dict:
	"""Build the job's rooms, cabinets, parts and materials from its attached export, then its manifests."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_import import import_job

	result = import_job(job)
	return {**result, **auto_manifests(job)}


def auto_manifests(job: str) -> dict:
	"""The manifests made from a drawing as soon as it's imported (what Create Manifests does): the type's for
	a type's drawing, the unit's final ones for a unit's own. Lines without an Item go in as they are, shown
	as Unmapped, to be mapped in Requirements later (then Update Manifests). If they can't be made, the
	import still stands and it says why."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_requirements import make_manifests

	frappe.db.savepoint("fk_auto_manifests")
	try:
		made = make_manifests(job)
	except Exception as e:
		frappe.db.rollback(save_point="fk_auto_manifests")
		frappe.log_error(title=f"Manifests from {job}", message=frappe.get_traceback())
		frappe.clear_last_message()
		return {"manifests_made": 0, "manifests_error": str(e) or _("see the Error Log")}
	return {"manifests_made": len(made.get("manifests") or []), "flagged": made.get("flagged") or 0}


REMAKE_MANIFESTS = "fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_job.remake_plan_manifests"


def queue_manifest_refresh(plan: str | None):
	"""Remake the plan's manifests from its drawings in the background (a spec sheet or a Requirements mapping
	changed, so the Items they take may have): one job per plan at a time, however many saves."""
	if not plan or not frappe.db.exists("Cabinet Vision Job", {"pre_production_plan": plan, "import_status": "Imported"}):
		return
	queued = frappe.flags.fk_manifest_refresh_queued = frappe.flags.fk_manifest_refresh_queued or set()
	if plan in queued:
		return
	queued.add(plan)
	frappe.enqueue(REMAKE_MANIFESTS, queue="long", timeout=3600, job_id=f"fk_remake_manifests::{plan}", deduplicate=True,
	               enqueue_after_commit=True, plan=plan, now=frappe.flags.in_test)


def current_drawings(plan: str) -> list[str]:
	"""The plan's drawings its manifests come from: each type's latest, and each unit's own latest."""
	jobs = frappe.get_all("Cabinet Vision Job", filters={"pre_production_plan": plan, "import_status": "Imported"},
	                      fields=["name", "unit_type", "unit"], order_by="creation desc")
	latest = {}
	for j in jobs:
		latest.setdefault((j.unit_type, j.unit), j.name)
	# the types' first: a unit's own drawing takes the Items set on its type's
	return [name for (unit_type, unit), name in sorted(latest.items(), key=lambda kv: bool(kv[0][1]))]


def remake_plan_manifests(plan: str):
	"""Background job: Create Manifests again on each of the plan's current drawings, so the manifests follow
	the spec sheets and the Requirements mappings. One that fails is logged and the rest still go."""
	done, failed = 0, []
	for job in current_drawings(plan):
		result = auto_manifests(job)
		if result.get("manifests_error"):
			failed.append(job)
		else:
			done += 1
		frappe.db.commit()
	if not (done or failed):
		return
	message = _("Manifests updated from {0} drawings.").format(done)
	if failed:
		message += " " + _("Couldn't update from {0}: see the Error Log.").format(", ".join(failed))
	frappe.publish_realtime("msgprint", {"message": message, "indicator": "orange" if failed else "green", "alert": True},
	                        user=frappe.session.user)


@frappe.whitelist()
def download_export_script():
	"""The PowerShell script that exports a restored Cabinet Vision report database to JSON."""
	with open(os.path.join(os.path.dirname(__file__), EXPORT_SCRIPT), "rb") as fh:
		content = fh.read()
	frappe.response["filename"] = EXPORT_SCRIPT
	frappe.response["filecontent"] = content
	frappe.response["type"] = "download"


def plan_apt_types(plan: str) -> dict:
	"""{Unit Type: its name} for a plan."""
	return type_names(plan)


def spec_sheet_for(plan: str, unit_type: str) -> str | None:
	"""The plan's spec sheet that covers the unit type."""
	rows = frappe.db.sql(
		"""select s.name from `tabSpec Sheet` s join `tabSpec Sheet Unit Type` t on t.parent = s.name and t.parenttype = 'Spec Sheet'
		where s.pre_production_plan = %s and t.unit_type = %s limit 1""",
		(plan, unit_type),
	)
	return rows[0][0] if rows else None


@frappe.whitelist()
def create_job_from_file(unit_type: str, file_url: str) -> dict:
	"""From a Unit Type: a Cabinet Vision Job for it (and its plan), built from a file just uploaded to
	the Unit Type. The file moves to the job, which is then imported."""
	type_doc = frappe.get_doc("Unit Type", unit_type)
	type_doc.check_permission("read")
	return _job_from_file("Unit Type", unit_type, type_doc.pre_production_plan, unit_type, None, file_url)


@frappe.whitelist()
def create_unit_job_from_file(unit: str, file_url: str) -> dict:
	"""From a Unit: its own Cabinet Vision Job (the drawing after its site survey), built from a file just
	uploaded to the Unit. The file moves to the job, which is then imported."""
	unit_doc = frappe.get_doc("Unit", unit)
	unit_doc.check_permission("read")
	return _job_from_file("Unit", unit, unit_doc.pre_production_plan, unit_doc.unit_type, unit, file_url)


def _job_from_file(attached_to: str, attached_name: str, plan: str, unit_type: str, unit: str | None, file_url: str) -> dict:
	frappe.has_permission("Cabinet Vision Job", "create", throw=True)
	file = frappe.db.get_value("File", {"file_url": file_url, "attached_to_doctype": attached_to, "attached_to_name": attached_name}, "name")
	if not file:
		frappe.throw(_("That file isn't attached to this {0}.").format(_(attached_to).lower()))
	if not file_url.lower().endswith((".xlsx", ".json", ".txt")):
		frappe.throw(_("Upload Cabinet Vision's Material Summary (.xlsx) or the report database export (.json)."))
	plan_doc = frappe.get_doc("Pre Production Plan", plan)

	# detached first: saving the job attaches a detached File with its Export File's URL (Frappe's
	# attach_files_to_document), where an attached one would be copied
	frappe.db.set_value("File", file, {"attached_to_doctype": None, "attached_to_name": None, "attached_to_field": None})
	job = frappe.get_doc({"doctype": "Cabinet Vision Job", "pre_production_plan": plan_doc.name, "unit_type": unit_type, "unit": unit,
	                      "customer": plan_doc.party_name if plan_doc.party_type == "Customer" else None, "export_file": file_url})
	job.insert()

	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_import import import_job

	result = import_job(job.name)
	return {"job": job.name, **result, **auto_manifests(job.name)}


def _job_rows(filters: dict) -> list:
	"""Cabinet Vision jobs with their room and material counts, oldest first."""
	jobs = frappe.get_all("Cabinet Vision Job", filters=filters,
	                      fields=["name", "job_name", "unit_type", "spec_sheet", "source", "import_status", "imported_on", "cabinet_count"],
	                      order_by="creation asc")
	names = [j.name for j in jobs] or [""]
	counts = {}
	for table, key in (("Cabinet Vision Room", "rooms"), ("Cabinet Vision Job Material", "materials")):
		for parent, n in frappe.db.sql(f"select parent, count(*) from `tab{table}` where parent in %s and parenttype = 'Cabinet Vision Job' group by parent", (names,)):
			counts.setdefault(parent, {})[key] = n
	for j in jobs:
		j.update({"rooms": 0, "materials": 0, **counts.get(j.name, {})})
	return jobs


@frappe.whitelist()
def get_unit_type_jobs(unit_type: str) -> dict:
	"""The Cabinet Vision section of a Unit Type: its drawings, and the fitted units they made with their manifests."""
	frappe.get_doc("Unit Type", unit_type).check_permission("read")
	if not frappe.has_permission("Cabinet Vision Job", "read"):
		return {"jobs": [], "fitted_units": [], "can_read": False}
	fitted_units = frappe.get_all("Fitted Unit Type", filters={"unit_type": unit_type},
	                              fields=["name", "fitted_unit_name", "project_type", "qty", "manifest", "cabinet_vision_job"], order_by="creation asc")
	return {"jobs": _job_rows({"unit_type": unit_type, "unit": ["is", "not set"]}), "fitted_units": fitted_units, "can_read": True,
	        "can_create": bool(frappe.has_permission("Cabinet Vision Job", "create"))}


@frappe.whitelist()
def get_plan_jobs(plan: str) -> dict:
	"""Rows for the Cabinet Vision table on the Pre Production Plan form, and the plan's apartment types."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	if not frappe.has_permission("Cabinet Vision Job", "read"):
		return {"jobs": [], "apt_types": [], "can_read": False}
	jobs = _job_rows({"pre_production_plan": plan, "unit": ["is", "not set"]})  # a unit's own drawing is on its Unit
	names_of = type_names(plan)
	for j in jobs:
		j.unit_type_name = names_of.get(j.unit_type) or ""
	apt_types = [{"value": name, "label": label} for name, label in sorted(names_of.items(), key=lambda t: t[1])]
	return {"jobs": jobs, "apt_types": apt_types, "can_read": True,
	        "can_create": bool(frappe.has_permission("Cabinet Vision Job", "create"))}
