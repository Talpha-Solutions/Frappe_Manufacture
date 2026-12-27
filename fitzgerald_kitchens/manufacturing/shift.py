# Copyright (c) 2026, talpha solutions and contributors
# For license information, please see license.txt

"""The factory's shift (Theo and Donna, 23 Dec): 07:00 to 15:30, with breaks 10:00-10:20 and 13:00-13:40.
A running timer (a machine job, a cabinet being assembled) doesn't count the breaks or the time after the
shift ends: working_minutes() is the one place that rule lives, so every timer measures time the same way."""

from datetime import datetime, time, timedelta

from frappe.utils import get_datetime

SHIFT_START = time(7, 0)
SHIFT_END = time(15, 30)
BREAKS = [(time(10, 0), time(10, 20)), (time(13, 0), time(13, 40))]


def working_periods(day) -> list[tuple[datetime, datetime]]:
	"""The day's working periods: the shift with the breaks cut out."""
	day = get_datetime(day).date()
	periods, start = [], SHIFT_START
	for b_start, b_end in BREAKS:
		periods.append((datetime.combine(day, start), datetime.combine(day, b_start)))
		start = b_end
	periods.append((datetime.combine(day, start), datetime.combine(day, SHIFT_END)))
	return periods


def working_minutes(from_time, to_time) -> float:
	"""Minutes between two moments that fall in working periods: breaks, nights and time before or after the
	shift don't count. A timer left running overnight therefore stops counting at 15:30."""
	start, end = get_datetime(from_time), get_datetime(to_time)
	if not start or not end or end <= start:
		return 0.0
	total, day = 0.0, start.date()
	while day <= end.date():
		for p_start, p_end in working_periods(day):
			overlap = (min(end, p_end) - max(start, p_start)).total_seconds()
			if overlap > 0:
				total += overlap
		day += timedelta(days=1)
	return round(total / 60, 2)


def is_break(moment) -> bool:
	"""Whether a moment is outside working time (a break, or before or after the shift)."""
	moment = get_datetime(moment)
	return not any(p_start <= moment < p_end for p_start, p_end in working_periods(moment))
