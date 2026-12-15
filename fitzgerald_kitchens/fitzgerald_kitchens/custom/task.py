import frappe
import base64
from frappe import _
from frappe.utils.file_manager import save_file

@frappe.whitelist()
def get_attached_files(doctype, name):
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": doctype, "attached_to_name": name},
		fields=["name", "file_url", "file_name"]
	)

@frappe.whitelist()
def delete_all_files(doctype, name):
	files = frappe.get_all("File", filters={"attached_to_doctype": doctype, "attached_to_name": name})
	for f in files:
		frappe.delete_doc("File", f.name)
	return True

@frappe.whitelist()
def upload_camera_snapshot(doctype, name, filename, base64_data):
	if "," in base64_data:
		base64_data = base64_data.split(",")[1]
	
	file_content = base64.b64decode(base64_data)
	
	file_doc = save_file(
		fname=filename,
		content=file_content,
		dt=doctype,
		dn=name,
		folder="Home/Attachments",
		is_private=0
	)
	return file_doc.name


def fit_project_dates(doc, method=None):
	"""Task before_validate: stretch its project's Expected Start / End Date to cover the task's planned and
	actual dates. ERPNext refuses a task dated before its project's Expected Start (or after its End), but work
	starting early or finishing late is normal; the task keeps its own dates."""
	if not doc.project:
		return
	from frappe.utils import getdate

	start, end = frappe.db.get_value("Project", doc.project, ["expected_start_date", "expected_end_date"]) or (None, None)
	dates = [getdate(doc.get(f)) for f in ("exp_start_date", "exp_end_date", "act_start_date", "act_end_date") if doc.get(f)]
	if not dates:
		return
	values = {}
	if start and min(dates) < getdate(start):
		values["expected_start_date"] = min(dates)
	if end and max(dates) > getdate(end):
		values["expected_end_date"] = max(dates)
	if values:
		frappe.db.set_value("Project", doc.project, values, update_modified=False)

