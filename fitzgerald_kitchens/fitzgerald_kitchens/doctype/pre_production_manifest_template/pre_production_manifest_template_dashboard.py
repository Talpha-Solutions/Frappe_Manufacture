from frappe import _


def get_data():
	return {
		"fieldname": "template",
		"transactions": [
			{"label": _("Used On"), "items": ["Pre Production Plan", "Pre Production Manifest"]},
		],
	}
