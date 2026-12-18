// Islands run inside desk, so they reach the server through desk's own `frappe.call`: it carries
// the CSRF token (frappe-ui's fetch does not read desk's) and shows server errors the desk way.

export const __ = (text, args) => window.__(text, args);

/** `frappe.call` as a promise of its `message`. */
export function call(method, args = {}) {
	return window.frappe.call({ method, args }).then((r) => r.message);
}

export const formatMoney = (value, currency) => window.format_currency(value, currency);

export const route = (...args) => window.frappe.set_route(...args);

/** Bars in a ranked list: each row's share of the biggest, at least a sliver so it shows. */
export function share(rows, key) {
	const max = Math.max(...rows.map((r) => r[key] || 0), 0);
	return (r) => (max ? Math.max(2, (100 * (r[key] || 0)) / max) : 0) + "%";
}

/** A number card for something that isn't measured yet: shows the reason, never a 0 that looks measured. */
export const notMeasured = (text) => ({ value: 0, format: () => text });
