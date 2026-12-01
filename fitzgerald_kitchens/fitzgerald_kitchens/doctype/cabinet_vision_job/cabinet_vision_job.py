# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

import os

import frappe
from frappe import _
from frappe.model.document import Document

EXPORT_SCRIPT = "export_cabinet_vision.ps1"


class CabinetVisionJob(Document):
	def validate(self):
		if not self.job_name:
			self.job_name = _("New Cabinet Vision Job")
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

		sync_fitted_unit_rooms(self)

	def _set_spec_sheet(self):
		"""The apartment type must be one of the plan's; the job takes that type's spec sheet."""
		self.unit_type = (self.unit_type or "").strip() or None
		if not self.unit_type or not self.pre_production_plan:
			self.spec_sheet = None
			return
		types = plan_apt_types(self.pre_production_plan)
		if types and self.unit_type.upper() not in types:
			frappe.throw(_("Apt Type {0} isn't on Pre Production Plan {1} (its Units or Spec Sheets).").format(
				frappe.bold(self.unit_type), self.pre_production_plan))
		self.unit_type = types.get(self.unit_type.upper(), self.unit_type)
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
	"""Build the job's rooms, cabinets, parts and materials from its attached export."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_import import import_job

	return import_job(job)


@frappe.whitelist()
def download_export_script():
	"""The PowerShell script that exports a restored Cabinet Vision report database to JSON."""
	with open(os.path.join(os.path.dirname(__file__), EXPORT_SCRIPT), "rb") as fh:
		content = fh.read()
	frappe.response["filename"] = EXPORT_SCRIPT
	frappe.response["filecontent"] = content
	frappe.response["type"] = "download"


def plan_apt_types(plan: str) -> dict:
	"""{TYPE: type} for a plan: the types on its Units table and on its spec sheets."""
	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.spec_sheet.spec_sheet import plan_unit_types

	types = {key: t["unit_type"] for key, t in plan_unit_types(plan).items()}
	for unit_type in frappe.get_all("Spec Sheet Unit Type", filters={"parenttype": "Spec Sheet", "parent": ["in",
	                                frappe.get_all("Spec Sheet", filters={"pre_production_plan": plan}, pluck="name") or [""]]},
	                                pluck="unit_type"):
		types.setdefault((unit_type or "").strip().upper(), (unit_type or "").strip())
	types.pop("", None)
	return types


def spec_sheet_for(plan: str, unit_type: str) -> str | None:
	"""The plan's spec sheet that covers the apartment type."""
	rows = frappe.db.sql(
		"""select s.name from `tabSpec Sheet` s join `tabSpec Sheet Unit Type` t on t.parent = s.name and t.parenttype = 'Spec Sheet'
		where s.pre_production_plan = %s and upper(trim(t.unit_type)) = %s limit 1""",
		(plan, unit_type.strip().upper()),
	)
	return rows[0][0] if rows else None


@frappe.whitelist()
def create_job_from_file(plan: str, file_url: str, unit_type: str | None = None) -> dict:
	"""From the Pre Production Plan: a Cabinet Vision Job for the plan (and an apartment type), built
	from a file just uploaded to the plan. The file moves to the job, which is then imported."""
	plan_doc = frappe.get_doc("Pre Production Plan", plan)
	plan_doc.check_permission("read")
	frappe.has_permission("Cabinet Vision Job", "create", throw=True)
	file = frappe.db.get_value("File", {"file_url": file_url, "attached_to_doctype": "Pre Production Plan", "attached_to_name": plan}, "name")
	if not file:
		frappe.throw(_("That file isn't attached to this plan."))
	if not file_url.lower().endswith((".xlsx", ".json", ".txt")):
		frappe.throw(_("Upload Cabinet Vision's Material Summary (.xlsx) or the report database export (.json)."))

	# detached first: saving the job attaches a detached File with its Export File's URL (Frappe's
	# attach_files_to_document), where an attached one would be copied
	frappe.db.set_value("File", file, {"attached_to_doctype": None, "attached_to_name": None, "attached_to_field": None})
	job = frappe.get_doc({"doctype": "Cabinet Vision Job", "pre_production_plan": plan, "unit_type": unit_type or None,
	                      "customer": plan_doc.party_name if plan_doc.party_type == "Customer" else None, "export_file": file_url})
	job.insert()

	from fitzgerald_kitchens.fitzgerald_kitchens.doctype.cabinet_vision_job.cabinet_vision_import import import_job

	result = import_job(job.name)
	return {"job": job.name, **result}


@frappe.whitelist()
def get_plan_jobs(plan: str) -> dict:
	"""Rows for the Cabinet Vision table on the Pre Production Plan form, and the plan's apartment types."""
	frappe.get_doc("Pre Production Plan", plan).check_permission("read")
	if not frappe.has_permission("Cabinet Vision Job", "read"):
		return {"jobs": [], "apt_types": [], "can_read": False}
	jobs = frappe.get_all("Cabinet Vision Job", filters={"pre_production_plan": plan},
	                      fields=["name", "job_name", "unit_type", "spec_sheet", "source", "import_status", "imported_on", "cabinet_count"],
	                      order_by="creation asc")
	names = [j.name for j in jobs] or [""]
	counts = {}
	for table, key in (("Cabinet Vision Room", "rooms"), ("Cabinet Vision Job Material", "materials")):
		for parent, n in frappe.db.sql(f"select parent, count(*) from `tab{table}` where parent in %s and parenttype = 'Cabinet Vision Job' group by parent", (names,)):
			counts.setdefault(parent, {})[key] = n
	for j in jobs:
		j.update({"rooms": 0, "materials": 0, **counts.get(j.name, {})})
	return {"jobs": jobs, "apt_types": sorted(plan_apt_types(plan).values()), "can_read": True,
	        "can_create": bool(frappe.has_permission("Cabinet Vision Job", "create"))}
