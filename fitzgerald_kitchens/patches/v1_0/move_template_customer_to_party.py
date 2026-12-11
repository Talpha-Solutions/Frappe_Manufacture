import frappe


def execute():
	"""Tender Configuration Template's Customer became Party Type (Lead / Customer) + Party.

	Runs after model sync: the old customer column is no longer in the doctype but is still in the
	table (Frappe doesn't drop columns), so it's read with SQL. The doctype was retired later, so on a
	site without its table there's nothing to do; the party title is looked up here rather than imported.
	"""
	if not frappe.db.table_exists("Tender Configuration Template") or \
			not frappe.db.has_column("Tender Configuration Template", "customer"):
		return

	for name, customer in frappe.db.sql(
		"""select name, customer from `tabTender Configuration Template`
		where ifnull(customer, '') != '' and ifnull(party_name, '') = ''"""
	):
		frappe.db.set_value(
			"Tender Configuration Template",
			name,
			{"party_type": "Customer", "party_name": customer, "party_title": frappe.db.get_value("Customer", customer, "customer_name") or customer},
			update_modified=False,
		)
