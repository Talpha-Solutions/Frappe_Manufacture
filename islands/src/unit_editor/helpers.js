// Plain helpers for the unit editor: sorting, column filters and Apt No counting.

export const __ = (text, args) => (window.__ ? window.__(text, args) : text);

export const COLOURS = ["#4C6EF5", "#12B886", "#F59F00", "#E64980", "#7950F2", "#15AABF", "#FA5252", "#82C91E", "#FD7E14", "#868E96"];

// the sync badges, in desk's indicator colours
export const SYNC = {
	new: { label: "New", colour: "blue" },
	changed: { label: "To sync", colour: "orange" },
	synced: { label: "In sync", colour: "green" },
	edited: { label: "Edited", colour: "purple" },
	undated: { label: "No date", colour: "gray" },
};

export function natural(a, b) {
	return String(a || "").localeCompare(String(b || ""), undefined, { numeric: true, sensitivity: "base" });
}

// levels compare as numbers when they are numbers ("10" after "9"), otherwise as text; no level sorts lowest
export function compare_floor(a, b) {
	if (!a !== !b) return a ? 1 : -1;
	const na = Number(a), nb = Number(b);
	if (!isNaN(na) && !isNaN(nb)) return na - nb;
	return natural(a, b);
}

// a report-style column filter: contains, or =exact, = (blank), !not containing, ! (not blank), >5, <=3
export function filter_match(text, rule) {
	rule = (rule || "").trim();
	if (!rule) return true;
	const t = (text || "").toLowerCase();
	let m = rule.match(/^(>=|<=|>|<)\s*(-?\d+(?:\.\d+)?)$/);
	if (m) {
		// the first number in the cell (Floor 3 -> 3, A-102 -> 102); Ground / G is 0
		const found = String(text || "").match(/^\s*-\d+(?:\.\d+)?|\d+(?:\.\d+)?/);
		const n = found ? parseFloat(found[0]) : /^\s*(g|gf|ground)\b/i.test(text || "") ? 0 : NaN;
		const v = parseFloat(m[2]);
		if (isNaN(n)) return false;
		return { ">": n > v, "<": n < v, ">=": n >= v, "<=": n <= v }[m[1]];
	}
	if ((m = rule.match(/^!=?\s*(.*)$/))) return m[1] ? !t.includes(m[1].toLowerCase()) : t !== "";
	if ((m = rule.match(/^=\s*(.*)$/))) return t === m[1].toLowerCase();
	return t.includes(rule.toLowerCase());
}

// the Apt No counting up from `number` by `step` steps (101 -> 102, A-09 -> A-10), or null without a number in it
export function count_up(number, steps) {
	const m = /^(.*?)(\d+)(\D*)$/.exec(number || "");
	if (!m) return null;
	return `${m[1]}${String(Number(m[2]) + steps).padStart(m[2].length, "0")}${m[3]}`;
}

// the next Apt No after `number` that isn't taken
export function next_number(number, taken) {
	let candidate = number || "1";
	for (let n = 1; n < 10000; n++) {
		candidate = count_up(number, n) ?? `${number || ""}-${n + 1}`;
		if (!taken.has(candidate.toUpperCase())) break;
	}
	return candidate;
}

export function read_json(key, fallback) {
	try {
		return JSON.parse(localStorage.getItem(key) || "null") ?? fallback;
	} catch (e) {
		return fallback;
	}
}
