# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""Working time, from the shifts set up in the system (HR > Shift Type), not from code. A person's shift on a
day is their active Shift Assignment, else their Employee's Default Shift, else the "Factory Shift"; its start
and end, and its Breaks (a table added to Shift Type). A running timer (a cabinet being assembled) counts only
the shift with its breaks cut out: working_minutes() is the one place that rule lives, so every timer measures
time the same way. A shift that Allows Overtime (its tick on Shift Type) counts time outside it too, as
overtime: only its breaks are left out. A night shift (ending before it starts) runs over midnight. With no
shift at all, every minute counts.

The Factory Shift is made once, on install and migrate, as the factory gave it (23 Dec): 07:00 to 15:30, breaks
10:00-10:20 and 13:00-13:40, overtime allowed as "Factory Overtime" (paid to the "Overtime" salary component off
Basic: 1.5x, 2x at weekends and on public holidays, placeholders to confirm). It's edited in Shift Type from then on, never put back."""

from datetime import datetime, time, timedelta

import frappe
from frappe.utils import get_datetime, getdate

DEFAULT_SHIFT = "Factory Shift"
FACTORY_SHIFT = {"start_time": "07:00:00", "end_time": "15:30:00",
                 "breaks": [("Tea break", "10:00:00", "10:20:00"), ("Lunch", "13:00:00", "13:40:00")]}


OVERTIME_COMPONENT = "Overtime"
OVERTIME_TYPE = "Factory Overtime"
# placeholders until the factory confirms its overtime rates: time and a half, double at weekends and on public holidays
OVERTIME_RATES = {"standard_multiplier": 1.5, "weekend_multiplier": 2.0, "public_holiday_multiplier": 2.0}


def ensure_overtime():
	"""The Overtime salary component and the Factory Overtime type (paid off Basic), the first time: edited in
	HR afterwards. Returns the Overtime Type (None without HRMS's overtime)."""
	if not frappe.db.exists("DocType", "Overtime Type") or not frappe.db.exists("DocType", "Salary Component"):
		return None
	if not frappe.db.exists("Salary Component", OVERTIME_COMPONENT):
		frappe.get_doc({"doctype": "Salary Component", "salary_component": OVERTIME_COMPONENT, "salary_component_abbr": "OT",
		                "type": "Earning", "depends_on_payment_days": 0,
		                "description": "Overtime pay, from Overtime Slips (hours worked outside the shift)"}).insert(ignore_permissions=True)
	if not frappe.db.exists("Overtime Type", OVERTIME_TYPE):
		if not frappe.db.exists("Salary Component", "Basic"):
			frappe.get_doc({"doctype": "Salary Component", "salary_component": "Basic", "salary_component_abbr": "B",
			                "type": "Earning"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Overtime Type", "__newname": OVERTIME_TYPE, "overtime_salary_component": OVERTIME_COMPONENT,
		                "overtime_calculation_method": "Salary Component Based",
		                "applicable_salary_component": [{"salary_component": "Basic"}],
		                "applicable_for_weekend": 1, "applicable_for_public_holiday": 1, **OVERTIME_RATES}).insert(ignore_permissions=True)
	return OVERTIME_TYPE


def ensure_factory_shift():
	"""The Factory Shift, the first time (with its breaks), overtime allowed as Factory Overtime: edited in Shift
	Type afterwards (only a missing overtime type is filled in)."""
	if not frappe.db.exists("DocType", "Shift Type"):
		return
	overtime_type = ensure_overtime()
	if frappe.db.exists("Shift Type", DEFAULT_SHIFT):
		if overtime_type and frappe.db.get_value("Shift Type", DEFAULT_SHIFT, "allow_overtime") \
				and not frappe.db.get_value("Shift Type", DEFAULT_SHIFT, "overtime_type"):
			frappe.db.set_value("Shift Type", DEFAULT_SHIFT, "overtime_type", overtime_type)
		return
	doc = frappe.get_doc({"doctype": "Shift Type", "__newname": DEFAULT_SHIFT, "start_time": FACTORY_SHIFT["start_time"],
	                      "end_time": FACTORY_SHIFT["end_time"], "allow_overtime": 1 if overtime_type else 0,
	                      "overtime_type": overtime_type})
	if frappe.get_meta("Shift Type").has_field("fk_breaks"):
		for name, start, end in FACTORY_SHIFT["breaks"]:
			doc.append("fk_breaks", {"break_name": name, "start_time": start, "end_time": end})
	doc.insert(ignore_permissions=True)


def _time(value) -> time:
	"""A Time field's value (a timedelta from the database, or "HH:MM:SS") as a time."""
	if isinstance(value, time):
		return value
	if isinstance(value, timedelta):
		return (datetime.min + value).time()
	return datetime.strptime(str(value).split(".")[0], "%H:%M:%S").time()


def _shift_type(employee: str | None, day) -> str | None:
	"""The person's shift on the day: their active Shift Assignment, their Default Shift, else the Factory Shift."""
	if employee and frappe.db.exists("DocType", "Shift Assignment"):
		assigned = frappe.db.sql(
			"""select shift_type from `tabShift Assignment` where employee = %s and docstatus = 1 and status = 'Active'
			and start_date <= %s and (end_date is null or end_date >= %s) order by start_date desc limit 1""",
			(employee, day, day))
		if assigned:
			return assigned[0][0]
		default = frappe.db.get_value("Employee", employee, "default_shift")
		if default:
			return default
	return DEFAULT_SHIFT if frappe.db.exists("Shift Type", DEFAULT_SHIFT) else None


def shift_for(employee: str | None = None, day=None) -> dict | None:
	"""{name, start, end, breaks: [(start, end)]} (times) of the person's shift on the day, None without one.
	Kept for the request: a timer asks many times."""
	day = getdate(day)
	cache = getattr(frappe.local, "fk_shift_cache", None)
	if cache is None:
		cache = frappe.local.fk_shift_cache = {}
	key = (employee, day)
	if key not in cache:
		name = _shift_type(employee, day)
		shift = None
		if name:
			fields = ["start_time", "end_time"] + (["allow_overtime"] if frappe.get_meta("Shift Type").has_field("allow_overtime") else [])
			st = frappe.db.get_value("Shift Type", name, fields, as_dict=True)
			if st and st.start_time is not None and st.end_time is not None:
				breaks = frappe.get_all("Shift Break", filters={"parent": name, "parenttype": "Shift Type"},
				                        fields=["start_time", "end_time"], order_by="start_time") if frappe.db.exists("DocType", "Shift Break") else []
				shift = {"name": name, "start": _time(st.start_time), "end": _time(st.end_time), "overtime": bool(st.get("allow_overtime")),
				         "breaks": [(_time(b.start_time), _time(b.end_time)) for b in breaks]}
		cache[key] = shift
	return cache[key]


def _on(day, t: time, start: time) -> datetime:
	"""A time of a shift that starts on `day`: on the next day when it comes before the shift's start (a night shift)."""
	return datetime.combine(day + timedelta(days=1) if t < start else day, t)


def shift_bounds(day, employee: str | None = None) -> tuple[datetime, datetime] | None:
	"""When the shift that starts on the day starts and ends (None: no shift)."""
	day = getdate(day)
	shift = shift_for(employee, day)
	if not shift:
		return None
	start = datetime.combine(day, shift["start"])
	end = _on(day, shift["end"], shift["start"]) if shift["end"] != shift["start"] else start + timedelta(days=1)
	return start, end


def working_periods(day, employee: str | None = None) -> list[tuple[datetime, datetime]]:
	"""The working periods of the shift that starts on the day: the shift with its breaks cut out (the whole
	day when there's no shift)."""
	day = getdate(day)
	bounds = shift_bounds(day, employee)
	if not bounds:
		start = datetime.combine(day, time(0, 0))
		return [(start, start + timedelta(days=1))]
	start, end = bounds
	shift = shift_for(employee, day)
	if shift["overtime"]:
		# overtime allowed: the whole day counts but the breaks (a night shift's run to its end)
		start = min(start, datetime.combine(day, time(0, 0)))
		end = max(end, datetime.combine(day + timedelta(days=1), time(0, 0)))
	periods, cursor = [], start
	for b_start, b_end in shift["breaks"]:
		bs, be = _on(day, b_start, shift["start"]), _on(day, b_end, shift["start"])
		if be <= bs or bs < cursor or be > end:
			continue
		periods.append((cursor, bs))
		cursor = be
	periods.append((cursor, end))
	return [(s, e) for s, e in periods if e > s]


def working_minutes(from_time, to_time, employee: str | None = None) -> float:
	"""Minutes between two moments that fall in the person's working periods: breaks and time outside their shift
	don't count. A timer left running overnight therefore stops counting when the shift ends."""
	start, end = get_datetime(from_time), get_datetime(to_time)
	if not start or not end or end <= start:
		return 0.0
	total, day = 0.0, start.date() - timedelta(days=1)  # a night shift from the day before
	while day <= end.date():
		for p_start, p_end in working_periods(day, employee):
			overlap = (min(end, p_end) - max(start, p_start)).total_seconds()
			if overlap > 0:
				total += overlap
		day += timedelta(days=1)
	return round(total / 60, 2)


def is_break(moment, employee: str | None = None) -> bool:
	"""Whether a moment is outside working time (a break, or before or after the person's shift)."""
	moment = get_datetime(moment)
	return not any(p_start <= moment < p_end for day in (moment.date() - timedelta(days=1), moment.date())
	               for p_start, p_end in working_periods(day, employee))


def shift_summary(employee: str | None = None, day=None) -> dict:
	"""The person's shift today for a page's live timer (it counts the way working_minutes does)."""
	shift = shift_for(employee, day)
	hm = lambda t: t.strftime("%H:%M")
	if not shift:
		return {"name": None, "start": "00:00", "end": "24:00", "breaks": [], "shift_start": None, "shift_end": None, "overtime": True}
	# what counts: with overtime allowed, the whole day but the breaks; the shift itself is for showing
	counts_from, counts_to = ("00:00", "24:00") if shift["overtime"] else (hm(shift["start"]), hm(shift["end"]))
	return {"name": shift["name"], "start": counts_from, "end": counts_to, "breaks": [[hm(a), hm(b)] for a, b in shift["breaks"]],
	        "shift_start": hm(shift["start"]), "shift_end": hm(shift["end"]), "overtime": shift["overtime"]}
