__version__ = "0.0.1"


def check_app_permission() -> bool:
	"""The app's tile on the apps screen: for desk users, not website users."""
	import frappe

	if frappe.session.user == "Administrator":
		return True
	return frappe.get_cached_value("User", frappe.session.user, "user_type") == "System User"
