<template>
	<!-- drawn in desk's own colours and sizes (desk's CSS variables reach into the island) -->
	<div class="unit-editor">
		<div v-if="!data" class="fk-empty">
			{{ __("Pick a Pre Production Plan above to set up its units.") }}
		</div>

		<template v-else>
			<!-- what's wrong with the units as they are on screen (Save refuses these) -->
			<div v-if="checks.issues.length" class="fk-issues">
				<b>{{ __("To fix") }}:</b>
				{{ checks.issues.slice(0, 6).join(" · ")
				}}<template v-if="checks.issues.length > 6">
					· {{ __("and {0} more", [checks.issues.length - 6]) }}</template
				>
			</div>

			<div class="fk-facts">
				<span class="fk-muted">
					{{ data.tender.party || "" }}
					<template v-if="data.tender.party_type === 'Lead'">
						({{ __("Lead, converted to a Customer when the projects are created") }})
					</template>
				</span>
				<span :class="{ 'fk-warn-text': countOff }">
					{{ __("{0} units", [apts.length]) }}<template v-if="target"> / {{ target }}</template>
				</span>
				<span
					v-for="type in types"
					:key="type"
					class="fk-type"
					:title="isNewType(type) ? __('Not one of the plan\'s Unit Types yet: saving adds it') : ''"
				>
					<i class="fk-swatch" :style="{ background: colour(type) }" />{{ type }}
					<span class="fk-muted">{{ apts.filter((a) => a.type === type).length }}</span>
					<span v-if="isNewType(type)" class="fk-pill orange">{{ __("new") }}</span>
				</span>
			</div>

			<!-- the last project run, save errors and the server's warnings -->
			<div v-for="(m, i) in messages" :key="i" class="fk-alert" :class="m.kind">
				<b v-if="m.title">{{ m.title }}:</b>
				<template v-if="m.text">{{ (m.title ? " " : "") + m.text }}</template>
				<ul v-if="m.items">
					<li v-for="(item, j) in m.items.slice(0, 10)" :key="j" v-html="item" />
					<li v-if="m.items.length > 10">{{ __("…and {0} more.", [m.items.length - 10]) }}</li>
				</ul>
			</div>

			<div v-if="!data.manifests.length" class="fk-empty">
				{{ __("This plan has no manifests yet.") }}
			</div>

			<template v-else>
				<div class="fk-gridbar">
					<input
						v-model="search"
						class="fk-search"
						type="search"
						:placeholder="__('Search Apt No, type, block, level, address...')"
					/>
					<span v-if="filtering" class="fk-muted fk-small">
						{{ __("{0} of {1} shown", [shownRows.length, rows.length]) }}
						<template v-if="activeFilters.length">
							· <a class="fk-link" @click="colFilters = {}">{{ __("Clear filters") }}</a>
						</template>
					</span>
					<button v-if="canWrite" class="fk-btn primary fk-push" @click="openAddUnits">
						{{ __("+ Add Units...") }}
					</button>
				</div>

				<div ref="scroller" class="fk-grid-wrap" @keydown="onGridKeydown">
					<datalist id="fk-unit-types">
						<option v-for="t in typeOptions" :key="t" :value="t" />
					</datalist>
					<table class="fk-grid">
						<thead>
							<tr class="head-row">
								<th class="fixed-col">
									<input
										type="checkbox"
										:checked="allShownTicked"
										@change="tickShown($event.target.checked)"
									/>
								</th>
								<th class="fixed-col">#</th>
								<th
									v-for="col in columns"
									:key="col.key"
									class="sortable"
									:class="{ qtycol: col.kind === 'qty' }"
									:style="widthStyle(col.key)"
									:title="__('Sort by {0}; click again to reverse, a third time to clear', [col.label])"
									@click="cycleSort(col.key)"
								>
									<span class="th-label">
										<span class="th-text">{{ col.label }}</span>
										<span v-if="sort?.key === col.key" class="sort-arrow">
											{{ sort.desc ? "↓" : "↑" }}
										</span>
										<button class="col-menu-btn" tabindex="-1" @click.stop="openColMenu($event, col.key)">
											▾
										</button>
									</span>
									<span
										class="col-resize"
										:title="__('Drag to resize; double-click to reset')"
										@click.stop
										@mousedown.stop.prevent="startResize(col.key, $event)"
										@dblclick.stop="resetWidth(col.key)"
									/>
								</th>
								<th :style="widthStyle(STATUS.key)">
									{{ __("Status") }}
									<span
										class="col-resize"
										@mousedown.stop.prevent="startResize(STATUS.key, $event)"
										@dblclick.stop="resetWidth(STATUS.key)"
									/>
								</th>
							</tr>
							<tr class="filter-row">
								<th class="fixed-col" />
								<th class="fixed-col" />
								<th v-for="col in [...columns, STATUS]" :key="col.key" :class="{ sized: widths[col.key] }" :style="widthStyle(col.key)">
									<input
										class="col-filter"
										:class="{ on: colFilters[col.key] }"
										:value="colFilters[col.key] || ''"
										:placeholder="__('Filter')"
										:title="__('Contains; or =exact, !not, >5, <=3')"
										@input="setFilter(col.key, $event.target.value)"
									/>
								</th>
							</tr>
						</thead>
						<tbody>
							<tr
								v-for="(apt, r) in rows"
								v-show="!hidden.has(apt._id)"
								:key="apt._id"
								:class="{ ticked: ticked.has(apt._id) }"
							>
								<td class="fixed-col">
									<input
										type="checkbox"
										:checked="ticked.has(apt._id)"
										@click="tickRow(apt, $event)"
									/>
								</td>
								<td class="fixed-col">
									<i class="fk-swatch" :style="{ background: colour(apt.type) }" />
									<a
										v-if="apt.unit"
										class="unit-link"
										:href="`/desk/unit/${encodeURIComponent(apt.unit)}`"
										target="_blank"
										:title="__('Open Unit {0} (new tab)', [apt.number || ''])"
										>{{ r + 1 }}</a
									>
									<template v-else>{{ r + 1 }}</template>
								</td>
								<td v-for="(col, c) in columns" :key="col.key" :class="{ sized: widths[col.key] }" :style="widthStyle(col.key)">
									<select
										v-if="col.kind === 'manifest'"
										class="cell"
										:data-r="r"
										:data-c="c"
										:disabled="!canWrite"
										:value="cellValue(apt, col)"
										@change="onCellChange(apt, col, $event)"
									>
										<option value="" />
										<option v-for="m in manifestsFor(col.pt)" :key="m.name" :value="m.name">
											{{ m.label }}
										</option>
									</select>
									<input
										v-else
										class="cell"
										:class="{ qty: col.kind === 'qty' }"
										:list="col.key === 'type' ? 'fk-unit-types' : undefined"
										autocomplete="off"
										:data-r="r"
										:data-c="c"
										:disabled="!canWrite"
										:value="cellValue(apt, col)"
										@focus="col.key === 'delivery_date' && attachDatepicker($event.target)"
										@change="onCellChange(apt, col, $event)"
										@paste="onPaste($event, r, c)"
									/>
								</td>
								<td class="status">
									<span
										v-if="syncOf(apt)"
										class="fk-pill"
										:class="syncOf(apt).colour"
										:title="(apt.changes || []).join(', ')"
										>{{ syncOf(apt).label }}</span
									>
								</td>
							</tr>
						</tbody>
					</table>
					<div v-if="!rows.length" class="fk-empty">
						{{ __("No units yet. Add a row, or paste them from Excel.") }}
					</div>
				</div>

				<div v-if="canWrite" class="fk-footer">
					<button class="fk-btn" @click="addRow">{{ __("Add Row") }}</button>
					<div v-if="tickedShown.length" class="fk-selbar">
						<span class="fk-selcount">{{ __("{0} selected", [tickedShown.length]) }}</span>
						<button class="fk-btn" @click="openBulkEdit">{{ __("Bulk Edit") }}</button>
						<button class="fk-btn" @click="duplicateTicked">{{ __("Duplicate") }}</button>
						<button
							class="fk-btn"
							:title="__('Replace their manifests with their Apt Type\'s fitted units\' manifests')"
							@click="useTypeManifests"
						>
							{{ __("Use Type's Manifests") }}
						</button>
						<button class="fk-btn danger" @click="deleteTicked">
							{{ tickedShown.length > 1 ? __("Delete {0}", [tickedShown.length]) : __("Delete") }}
						</button>
						<button class="fk-btn link" @click="ticked = new Set()">{{ __("Clear") }}</button>
					</div>
					<span v-else class="fk-muted fk-small">
						{{
							__(
								"Tip: paste rows from Excel; in a cell, Ctrl+↓ copies it down (to the ticked rows below, or the next row); Shift-click ticks a range."
							)
						}}
					</span>
				</div>
			</template>
		</template>
	</div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { __, COLOURS, SYNC, compare_floor, count_up, filter_match, natural, next_number, read_json } from "./helpers.js";

// `data` is what the server's get_unit_editor returns; a new `version` means it was (re)loaded, so
// the edits on screen are dropped. `saveErrors` are the last Save's refusals.
const props = defineProps({
	data: { type: Object, default: null },
	version: { type: Number, default: 0 },
	saveErrors: { type: Array, default: null },
});
// `ready` hands the page what it needs at Save and Create Projects; `dirty` says the units changed
const emit = defineEmits(["ready", "dirty"]);

const STATUS = { key: "status", label: __("Status") };
const WIDTHS_KEY = "fk-tender-units-widths";

const apts = ref([]);
const order = ref([]); // the grid's row order, by _id: kept while editing, so a row doesn't jump
const ticked = ref(new Set());
const dirty = ref(false);
const search = ref("");
const colFilters = ref({});
const sort = ref(null);
const widths = ref(read_json(WIDTHS_KEY, {}));
const scroller = ref(null);
let nextId = 1;
let lastTicked = null;

const canWrite = computed(() => !!props.data?.tender?.can_write);
const target = computed(() => props.data?.tender?.number_of_units || 0);
const countOff = computed(() => target.value && apts.value.length !== target.value);
const sortKey = computed(() => `fk-tender-units-sort:${props.data?.tender?.name || ""}`);

function touch(apt) {
	apt.sync = "edited";
	apt.changes = [];
	if (!dirty.value) {
		dirty.value = true;
		emit("dirty");
	}
}

// ------------------------------------------------------------------ the model

const columns = computed(() => {
	const cols = [
		{ key: "type", label: __("Apt Type") },
		{ key: "block", label: __("Block") },
		{ key: "core", label: __("Core") },
		{ key: "floor", label: __("Level") },
		{ key: "number", label: __("Apt No") },
		{ key: "name", label: __("Address") },
		{ key: "delivery_date", label: __("Delivery Date") },
	];
	for (const pt of props.data?.project_types || []) {
		cols.push({ key: `m:${pt}`, label: __("{0} Manifest", [pt]), pt, kind: "manifest" });
		cols.push({ key: `q:${pt}`, label: __("{0} Qty", [pt]), pt, kind: "qty" });
	}
	return cols;
});

const types = computed(() => [...new Set(apts.value.map((a) => a.type).filter(Boolean))].sort());

function colour(type) {
	const i = types.value.indexOf(type);
	return i < 0 ? "var(--outline-gray-3, #c7c7c7)" : COLOURS[i % COLOURS.length];
}

// the plan's unit types, and any typed here that are new
const typeOptions = computed(() => {
	const plan = props.data?.unit_types || [];
	const upper = new Set(plan.map((t) => t.toUpperCase()));
	return [...plan, ...types.value.filter((t) => !upper.has(t.toUpperCase()))].sort();
});

function isNewType(type) {
	return !!type && !(props.data?.unit_types || []).some((t) => t.toUpperCase() === type.toUpperCase());
}

// the manifests that can go in a column: its fitted unit's (or, without fitted units, its project type's)
function manifestsFor(slot) {
	return (props.data?.manifests || []).filter((m) => (m.slot || m.project_type) === slot);
}

function slotIsKitchen(slot) {
	return (props.data?.slot_types?.[slot] || slot) === "Kitchen";
}

// a unit of a type with fitted units gets their manifests, in the columns it has none in
function fillFromType(apt) {
	const defaults = props.data?.type_defaults?.[(apt.type || "").toUpperCase()];
	if (!defaults) return;
	apt.manifests = apt.manifests || {};
	for (const [slot, m] of Object.entries(defaults)) {
		if (!apt.manifests[slot]?.manifest) apt.manifests[slot] = { manifest: m.manifest, qty: m.qty || 1 };
	}
}

// a manifest typed or pasted by name or label
function findManifest(slot, text) {
	text = (text || "").trim().toLowerCase();
	if (!text) return null;
	const list = manifestsFor(slot);
	return (
		(
			list.find((m) => m.name.toLowerCase() === text) ||
			list.find((m) => m.label.toLowerCase() === text) ||
			list.find((m) => m.label.toLowerCase().includes(text)) ||
			{}
		).name || null
	);
}

function cellValue(apt, col) {
	if (col.kind === "manifest") return apt.manifests?.[col.pt]?.manifest || "";
	if (col.kind === "qty") return apt.manifests?.[col.pt]?.manifest ? apt.manifests[col.pt].qty || 1 : "";
	return apt[col.key] || "";
}

// writes a cell; false when a manifest isn't one of the column's
function setCell(apt, col, value) {
	value = (value ?? "").toString().trim();
	const snapshot = () =>
		JSON.stringify([apt.type, apt.block, apt.core, apt.floor, apt.number, apt.name, apt.delivery_date, apt.manifests]);
	const before = snapshot();
	apt.manifests = apt.manifests || {};
	if (col.kind === "manifest") {
		const name = value ? findManifest(col.pt, value) : null;
		if (value && !name) return false;
		if (!name) delete apt.manifests[col.pt];
		else apt.manifests[col.pt] = { manifest: name, qty: apt.manifests[col.pt]?.qty || 1 };
	} else if (col.kind === "qty") {
		const qty = parseInt(value, 10);
		if (apt.manifests[col.pt] && qty > 0) apt.manifests[col.pt].qty = qty;
	} else {
		apt[col.key] = value;
		if (col.key === "type") fillFromType(apt);
	}
	// moving through a cell fires change too; only a real change marks the unit edited
	if (snapshot() !== before) touch(apt);
	return true;
}

function syncOf(apt) {
	const s = SYNC[apt.sync];
	if (!s || (!props.data?.tender?.project && apt.sync !== "edited")) return null;
	return { colour: s.colour, label: __(s.label) };
}

// ------------------------------------------------------------------ order, sort and filters

// by block and core, then top level down, then Apt No
function blockOrder(list) {
	return [...list].sort(
		(a, b) =>
			natural(a.block, b.block) ||
			natural(a.core, b.core) ||
			compare_floor(b.floor, a.floor) ||
			natural(a.number, b.number)
	);
}

// by the sorted column (blanks last, ties in block / level order), else block / level
function ordered(list) {
	const base = blockOrder(list);
	const col = sort.value && columns.value.find((c) => c.key === sort.value.key);
	if (!col) return base.map((a) => a._id);
	const rank = new Map(base.map((a, i) => [a._id, i]));
	const cmp = col.key === "floor" ? compare_floor : natural;
	const dir = sort.value.desc ? -1 : 1;
	return base
		.sort((a, b) => {
			const x = String(cellValue(a, col)), y = String(cellValue(b, col));
			if (!x !== !y) return x ? -1 : 1;
			return dir * cmp(x, y) || rank.get(a._id) - rank.get(b._id);
		})
		.map((a) => a._id);
}

const byId = computed(() => new Map(apts.value.map((a) => [a._id, a])));
const rows = computed(() => order.value.map((id) => byId.value.get(id)).filter(Boolean));

function setSort(next) {
	sort.value = next;
	localStorage.setItem(sortKey.value, JSON.stringify(next));
	order.value = ordered(apts.value);
}

// a heading click: ascending, then descending, then back to block / level order
function cycleSort(key) {
	const now = sort.value?.key === key ? sort.value : null;
	setSort(!now ? { key, desc: false } : !now.desc ? { key, desc: true } : null);
}

// each heading's menu, as in a report: sort either way, remove the sort, clear the filter. Desk's
// own dropdown, on desk's page (outside the island), so it looks like every other desk menu.
function openColMenu(event, key) {
	const $ = window.$;
	$(".fk-tu-colmenu-pop").remove();
	const sorted = sort.value?.key === key ? sort.value : null;
	const items = [
		["asc", __("Sort Ascending"), sorted && !sorted.desc],
		["desc", __("Sort Descending"), sorted?.desc],
		sorted && ["reset", __("Remove Sort")],
		colFilters.value[key] && ["clear", __("Clear Filter")],
	].filter(Boolean);
	const $menu = $(`<div class="dropdown-menu show fk-tu-colmenu-pop">${items
		.map(([act, label, on]) => `<a class="dropdown-item" data-do="${act}" style="cursor: pointer">${on ? "✓ " : ""}${label}</a>`)
		.join("")}</div>`).appendTo(document.body);
	const r = event.currentTarget.getBoundingClientRect();
	$menu.css({ position: "fixed", top: r.bottom + 4, left: Math.max(8, Math.min(r.right - 180, window.innerWidth - 200)), zIndex: 1060, minWidth: 170 });
	$menu.on("click", "[data-do]", (e) => {
		const act = e.currentTarget.dataset.do;
		$menu.remove();
		if (act === "asc" || act === "desc") setSort({ key, desc: act === "desc" });
		else if (act === "reset") setSort(null);
		else if (act === "clear") setFilter(key, "");
	});
	setTimeout(() => $(document).one("click", () => $menu.remove()), 0);
}

function setFilter(key, value) {
	const next = { ...colFilters.value };
	if (value.trim()) next[key] = value;
	else delete next[key];
	colFilters.value = next;
}

const activeFilters = computed(() =>
	Object.entries(colFilters.value)
		.map(([key, rule]) => [[...columns.value, STATUS].find((c) => c.key === key), rule])
		.filter(([col]) => col)
);
const filtering = computed(() => !!search.value.trim() || activeFilters.value.length > 0);

// what a column's filter matches against: the manifest's label, the status's words, else the cell
function filterText(apt, col) {
	if (col.key === STATUS.key) return syncOf(apt)?.label || "";
	const value = cellValue(apt, col);
	if (col.kind === "manifest") return props.data.manifests.find((m) => m.name === value)?.label || String(value);
	return String(value);
}

// the rows the search and filters hide (they stay in the table and are saved)
const hidden = computed(() => {
	const text = search.value.trim().toLowerCase();
	const out = new Set();
	for (const a of apts.value) {
		const hit =
			(!text || [a.number, a.type, a.block, a.core, a.floor, a.name].some((v) => (v || "").toLowerCase().includes(text))) &&
			activeFilters.value.every(([col, rule]) => filter_match(filterText(a, col), rule));
		if (!hit) out.add(a._id);
	}
	return out;
});
const shownRows = computed(() => rows.value.filter((a) => !hidden.value.has(a._id)));

// ------------------------------------------------------------------ ticking

const tickedShown = computed(() => shownRows.value.filter((a) => ticked.value.has(a._id)));
const allShownTicked = computed(() => shownRows.value.length > 0 && shownRows.value.every((a) => ticked.value.has(a._id)));

function tickShown(on) {
	const next = new Set(ticked.value);
	shownRows.value.forEach((a) => (on ? next.add(a._id) : next.delete(a._id)));
	ticked.value = next;
}

// Shift-click: everything shown between the last tick and this one, too
function tickRow(apt, event) {
	const on = event.target.checked;
	let ids = [apt._id];
	if (event.shiftKey && lastTicked != null) {
		const ids_shown = shownRows.value.map((a) => a._id);
		const [from, to] = [ids_shown.indexOf(lastTicked), ids_shown.indexOf(apt._id)].sort((a, b) => a - b);
		if (from >= 0 && to >= 0) ids = ids_shown.slice(from, to + 1);
	}
	lastTicked = apt._id;
	const next = new Set(ticked.value);
	ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
	ticked.value = next;
}

// ------------------------------------------------------------------ editing

function onCellChange(apt, col, event) {
	if (!setCell(apt, col, event.target.value)) {
		window.frappe?.show_alert({ message: __("{0} isn't a {1} manifest on this plan.", [event.target.value, col.pt]), indicator: "red" });
	}
	// the input shows the model again (a refused manifest goes back, a qty without a manifest clears)
	event.target.value = cellValue(apt, col);
}

function focusCell(r, c) {
	nextTick(() => {
		const el = scroller.value?.querySelector(`.cell[data-r="${r}"][data-c="${c}"]`);
		el?.focus();
		el?.select?.();
	});
}

function onGridKeydown(e) {
	const el = e.target;
	if (el.classList?.contains("cell")) {
		const r = Number(el.dataset.r), c = Number(el.dataset.c);
		// copy the cell down: Ctrl+Down (Ctrl+D too, as in Excel)
		if ((e.ctrlKey || e.metaKey) && (e.key === "ArrowDown" || e.key.toLowerCase() === "d")) {
			e.preventDefault();
			el.dispatchEvent(new Event("change"));
			return fillDown(r, c);
		}
		const move = { Enter: 1, ArrowDown: 1, ArrowUp: -1 }[e.key];
		if (!move || (el.tagName === "SELECT" && e.key !== "Enter") || (el.type === "date" && e.key !== "Enter")) return;
		e.preventDefault();
		el.dispatchEvent(new Event("change"));
		focusCell(nextShown(r, e.shiftKey && e.key === "Enter" ? -1 : move), c);
		return;
	}
	// Delete on a tick box, or Ctrl+Delete anywhere: the ticked units go
	if (e.key === "Delete" && (el.type === "checkbox" || e.ctrlKey || e.metaKey)) {
		e.preventDefault();
		deleteTicked();
	}
}

// the next shown row up or down from row index r
function nextShown(r, step) {
	for (let i = r + step; i >= 0 && i < rows.value.length; i += step) {
		if (!hidden.value.has(rows.value[i]._id)) return i;
	}
	return r;
}

// Ctrl+Down: the cell to the ticked rows below it, or the next row (and move there)
function fillDown(r, c) {
	const col = columns.value[c];
	const from = rows.value[r];
	if (!from) return;
	if (col.key === "number") {
		return window.frappe?.show_alert({ message: __("Apt No can't be copied down; each unit needs its own."), indicator: "orange" });
	}
	const value = cellValue(from, col);
	const below = rows.value.slice(r + 1).filter((a) => !hidden.value.has(a._id));
	const tickedBelow = below.filter((a) => ticked.value.has(a._id));
	const targets = tickedBelow.length ? tickedBelow : below.slice(0, 1);
	if (!targets.length) return;
	targets.forEach((a) => setCell(a, col, value));
	focusCell(tickedBelow.length ? r : rows.value.indexOf(targets[0]), c);
}

function blankUnit() {
	return { _id: nextId++, type: "", block: "", core: "", floor: "", number: "", name: "", delivery_date: "", manifests: {} };
}

// a block pasted from Excel fills the cells from here, adding rows past the end
function onPaste(event, r0, c0) {
	const text = event.clipboardData?.getData("text") || "";
	if (!/[\t\n]/.test(text.trim())) return;
	event.preventDefault();
	const lines = text.replace(/\r/g, "").replace(/\n$/, "").split("\n").map((l) => l.split("\t"));
	const bad = [];
	const list = [...rows.value];
	lines.forEach((cells, i) => {
		let apt = list[r0 + i];
		if (!apt) {
			apt = blankUnit();
			touch(apt);
			apts.value.push(apt);
			order.value.push(apt._id);
			list.push(apt);
		}
		cells.forEach((value, j) => {
			const col = columns.value[c0 + j];
			if (col && !setCell(apt, col, value)) bad.push(value);
		});
	});
	if (bad.length) {
		window.frappe?.msgprint(
			__("These manifests weren't recognised and were left empty: {0}", [[...new Set(bad)].map(escape).join(", ")])
		);
	}
}

// a new, empty row at the bottom, and straight into its first cell
function addRow() {
	const apt = blankUnit();
	touch(apt);
	apts.value.push(apt);
	order.value.push(apt._id);
	const r = rows.value.length - 1;
	focusCell(r, 0);
	nextTick(() => scroller.value && (scroller.value.scrollTop = 1e6));
}

function insertAfter(src, apt) {
	touch(apt);
	apts.value.splice(apts.value.indexOf(src) + 1, 0, apt);
	const at = order.value.indexOf(src._id);
	order.value.splice(at < 0 ? order.value.length : at + 1, 0, apt._id);
}

function takenNumbers() {
	return new Set(apts.value.map((a) => (a.number || "").toUpperCase()));
}

// a copy below each ticked unit with the next free Apt No; the copies are new Units
function duplicateTicked() {
	const copies = tickedShown.value.map((src) => {
		const { _id, sync, changes, unit, ...fields } = src;
		const apt = { ...JSON.parse(JSON.stringify(fields)), _id: nextId++ };
		apt.number = next_number(src.number, takenNumbers());
		insertAfter(src, apt);
		return apt;
	});
	ticked.value = new Set(copies.map((a) => a._id));
	window.frappe?.show_alert({ message: __("Duplicated {0} unit(s); the copies are ticked.", [copies.length]), indicator: "green" });
}

function useTypeManifests() {
	const list = tickedShown.value;
	const missing = list.filter((a) => !props.data.type_defaults?.[(a.type || "").toUpperCase()]);
	list.forEach((a) => {
		if (missing.includes(a)) return;
		a.manifests = {};
		fillFromType(a);
		touch(a);
	});
	if (missing.length) {
		window.frappe?.msgprint(
			__("These have no Apt Type with fitted units and were left as they were: {0}", [missing.map((a) => escape(a.number || "-")).join(", ")])
		);
	}
}

function deleteTicked() {
	const ids = tickedShown.value.map((a) => a._id);
	if (!ids.length || !canWrite.value) return;
	window.frappe.confirm(__("Delete {0} unit(s)?", [ids.length]), () => {
		apts.value = apts.value.filter((a) => !ids.includes(a._id));
		order.value = order.value.filter((id) => !ids.includes(id));
		const next = new Set(ticked.value);
		ids.forEach((id) => next.delete(id));
		ticked.value = next;
		if (!dirty.value) {
			dirty.value = true;
			emit("dirty");
		}
	});
}

// many units at once: N of a type, numbered from a first Apt No
function addUnits(v) {
	const count = Math.max(1, Math.min(500, parseInt(v.count, 10) || 1));
	const step = Math.max(1, parseInt(v.step, 10) || 1);
	const first = (v.first || "").trim();
	if (count > 1 && count_up(first, 0) == null) {
		return window.frappe?.msgprint(__("The first Apt No needs a number in it to count up from."));
	}
	const taken = takenNumbers();
	const added = [], clashes = [];
	for (let i = 0; i < count; i++) {
		const number = count_up(first, i * step) ?? first;
		if (taken.has(number.toUpperCase())) {
			clashes.push(number);
			continue;
		}
		taken.add(number.toUpperCase());
		const apt = {
			...blankUnit(),
			type: (v.type || "").trim(),
			block: v.block || "",
			core: v.core || "",
			floor: v.floor || "",
			number,
			name: (v.name || "").replaceAll("{n}", number),
			delivery_date: v.delivery_date || "",
		};
		fillFromType(apt);
		touch(apt);
		apts.value.push(apt);
		added.push(apt);
	}
	ticked.value = new Set(added.map((a) => a._id));
	order.value = ordered(apts.value);
	const noManifests = added.filter((a) => !Object.keys(a.manifests).length).length;
	window.frappe?.show_alert({ message: __("Added {0} unit(s); they're ticked.", [added.length]), indicator: "green" }, 6);
	if (clashes.length || noManifests) {
		window.frappe?.msgprint(
			[
				clashes.length ? __("Already used, so skipped: {0}", [clashes.map(escape).join(", ")]) : "",
				noManifests
					? __("{0} have no manifests yet: their Apt Type has no fitted units. Pick them in the grid, or with Bulk Edit.", [noManifests])
					: "",
			]
				.filter(Boolean)
				.join("<br>")
		);
	}
}

// the fields filled in, on all the ticked units; blank ones are left as they are
function bulkEdit(v) {
	const list = tickedShown.value;
	const slots = props.data.project_types || [];
	for (const apt of list) {
		for (const key of ["block", "core", "floor", "delivery_date"]) if (v[key]) apt[key] = v[key];
		if (v.name) apt.name = v.name.replaceAll("{n}", apt.number || "");
		if (v.type) {
			apt.type = v.type.trim();
			if (v.type_manifests) {
				apt.manifests = {};
				fillFromType(apt);
			}
		}
		slots.forEach((slot) => {
			const value = v.manifests?.[slot];
			if (!value) return;
			apt.manifests = apt.manifests || {};
			if (value === "__clear") delete apt.manifests[slot];
			else apt.manifests[slot] = { manifest: value, qty: apt.manifests[slot]?.qty || 1 };
		});
		touch(apt);
	}
	window.frappe?.show_alert({ message: __("Updated {0} unit(s).", [list.length]), indicator: "green" });
}

// ------------------------------------------------------------------ desk's dialogs and date picker

// many units at once: N of a type, numbered from a first Apt No
function openAddUnits() {
	const dialog = new window.frappe.ui.Dialog({
		title: __("Add Units"),
		fields: [
			{ fieldname: "count", fieldtype: "Int", label: __("How many"), reqd: 1, default: 1 },
			{ fieldname: "type", fieldtype: "Autocomplete", label: __("Apt Type"), reqd: 1, options: typeOptions.value,
				description: __("A type with fitted units gets their manifests") },
			{ fieldname: "first", fieldtype: "Data", label: __("First Apt No"), reqd: 1, description: __("e.g. 101 or B20-01; the rest count up from it") },
			{ fieldname: "step", fieldtype: "Int", label: __("Count up by"), default: 1 },
			{ fieldtype: "Column Break" },
			{ fieldname: "block", fieldtype: "Data", label: __("Block") },
			{ fieldname: "core", fieldtype: "Data", label: __("Core") },
			{ fieldname: "floor", fieldtype: "Data", label: __("Level") },
			{ fieldname: "delivery_date", fieldtype: "Date", label: __("Delivery Date") },
			{ fieldname: "name", fieldtype: "Data", label: __("Address"), description: __("{n} is replaced by the Apt No, e.g. Apt {n}, Main Street") },
		],
		primary_action_label: __("Add"),
		primary_action: (v) => {
			dialog.hide();
			addUnits(v);
		},
	});
	dialog.show();
}

// set fields (and manifests) on all the ticked units; blank fields are left as they are
function openBulkEdit() {
	const list = tickedShown.value;
	if (!list.length) return;
	const slots = props.data.project_types || [];
	const dialog = new window.frappe.ui.Dialog({
		title: __("Bulk Edit {0} Units", [list.length]),
		size: "large",
		fields: [
			{ fieldtype: "HTML", options: `<p class="text-muted">${__("Only the fields you fill in are changed, on all {0} ticked units.", [list.length])}</p>` },
			{ fieldname: "type", fieldtype: "Autocomplete", label: __("Apt Type"), options: typeOptions.value },
			{ fieldname: "type_manifests", fieldtype: "Check", label: __("Also use the Apt Type's manifests"), default: 1, depends_on: "type" },
			{ fieldname: "block", fieldtype: "Data", label: __("Block") },
			{ fieldname: "core", fieldtype: "Data", label: __("Core") },
			{ fieldtype: "Column Break" },
			{ fieldname: "floor", fieldtype: "Data", label: __("Level") },
			{ fieldname: "delivery_date", fieldtype: "Date", label: __("Delivery Date") },
			{ fieldname: "name", fieldtype: "Data", label: __("Address"), description: __("{n} is replaced by each Apt No") },
			{ fieldtype: "Section Break", label: __("Manifests"), collapsible: 1 },
			...slots.flatMap((slot, i) => [
				...(i % 2 === 1 ? [{ fieldtype: "Column Break" }] : i ? [{ fieldtype: "Section Break" }] : []),
				{ fieldname: `m_${i}`, fieldtype: "Select", label: __("{0} Manifest", [slot]),
					options: [{ value: "", label: "" }, ...manifestsFor(slot).map((m) => ({ value: m.name, label: m.label })), { value: "__clear", label: __("(remove)") }] },
			]),
		],
		primary_action_label: __("Apply"),
		primary_action: (v) => {
			dialog.hide();
			bulkEdit({ ...v, manifests: Object.fromEntries(slots.map((slot, i) => [slot, v[`m_${i}`]])) });
		},
	});
	dialog.show();
}

// desk's calendar on a Delivery Date cell, the first time it's focused; picking a date fires change,
// same as typing one
function attachDatepicker(el) {
	if (el._fk_datepicker || !window.$?.fn?.datepicker) return;
	el._fk_datepicker = true;
	const $el = window.$(el);
	$el.datepicker({
		language: "en",
		autoClose: true,
		todayButton: true,
		dateFormat: "yyyy-mm-dd",
		firstDay: window.frappe.datetime.get_first_day_of_the_week_index(),
		onSelect: () => el.dispatchEvent(new Event("change")),
	});
	$el.data("datepicker")?.show();
}

// ------------------------------------------------------------------ column widths (kept in this browser)

function widthStyle(key) {
	const w = widths.value[key];
	return w ? { width: `${w}px`, minWidth: `${w}px`, maxWidth: `${w}px` } : {};
}

let resizing = null;
function startResize(key, e) {
	resizing = { key, x: e.pageX, w: e.target.closest("th").offsetWidth };
	window.addEventListener("mousemove", onResize);
	window.addEventListener("mouseup", stopResize);
	document.body.style.cursor = "col-resize";
}
function onResize(e) {
	if (!resizing) return;
	widths.value = { ...widths.value, [resizing.key]: Math.max(40, Math.round(resizing.w + e.pageX - resizing.x)) };
}
function stopResize() {
	resizing = null;
	window.removeEventListener("mousemove", onResize);
	window.removeEventListener("mouseup", stopResize);
	document.body.style.cursor = "";
	localStorage.setItem(WIDTHS_KEY, JSON.stringify(widths.value));
}
function resetWidth(key) {
	const next = { ...widths.value };
	delete next[key];
	widths.value = next;
	localStorage.setItem(WIDTHS_KEY, JSON.stringify(next));
}
onBeforeUnmount(stopResize);

// ------------------------------------------------------------------ checks and messages

const checks = computed(() => {
	const issues = [], seen = {};
	apts.value.forEach((a, i) => {
		const label = a.number ? __("Apt {0}", [a.number]) : __("Row {0}", [i + 1]);
		if (!a.number) issues.push(__("{0} has no Apt No.", [label]));
		else if (seen[a.number.toUpperCase()]) issues.push(__("Apt No {0} is used twice.", [a.number]));
		if (a.number) seen[a.number.toUpperCase()] = true;
		if (!a.type) issues.push(__("{0} has no Apt Type.", [label]));
		if (!Object.entries(a.manifests || {}).some(([slot, m]) => m?.manifest && slotIsKitchen(slot))) {
			issues.push(__("{0} has no Kitchen manifest.", [label]));
		}
	});
	const counts = [];
	if (target.value) {
		counts.push({
			ok: apts.value.length === target.value,
			text: __("{0} units; the plan has {1} units.", [apts.value.length, target.value]),
		});
	}
	return { issues, counts };
});

const messages = computed(() => {
	const d = props.data;
	if (!d) return [];
	const out = [];
	const t = d.tender;
	if (t.summary && !dirty.value) {
		out.push({ kind: t.status === "Failed" ? "error" : "info", title: __("Last run"), text: t.summary });
	}
	const errors = props.saveErrors || (dirty.value ? [] : d.errors || []);
	if (errors.length) out.push({ kind: "error", items: errors });
	// the counts against the plan show live above
	const warnings = dirty.value ? [] : (d.warnings || []).filter((w) => !(d.count_warnings || []).includes(w));
	if (warnings.length) out.push({ kind: "warning", items: warnings });
	if (!dirty.value && d.not_in_table?.length) {
		out.push({ kind: "warning", text: __("These projects no longer have a unit here: {0}. Sync keeps them.", [d.not_in_table.join(", ")]) });
	}
	return out;
});

function escape(text) {
	return window.frappe?.utils?.escape_html ? window.frappe.utils.escape_html(text) : String(text);
}

// ------------------------------------------------------------------ loading

let loadedTender = null;
watch(
	() => props.version,
	() => {
		const sameTender = props.data?.tender?.name === loadedTender;
		loadedTender = props.data?.tender?.name;
		apts.value = (props.data?.apartments || []).map((a) => ({ ...a, _id: nextId++ }));
		ticked.value = new Set();
		dirty.value = false;
		// another plan: its own saved sort, and no filters (a save reloads the same one, which keeps them)
		if (!sameTender) {
			colFilters.value = {};
			sort.value = read_json(sortKey.value, null);
		}
		order.value = ordered(apts.value);
	},
	{ immediate: true }
);

// ------------------------------------------------------------------ what the page asks for

emit("ready", {
	// the units as Save sends them: in block / level order, manifests that are set
	payload: () =>
		blockOrder(apts.value).map((a) => ({
			unit: a.unit,
			number: a.number,
			type: a.type,
			block: a.block,
			core: a.core,
			floor: a.floor,
			name: a.name,
			delivery_date: a.delivery_date,
			manifests: Object.fromEntries(Object.entries(a.manifests || {}).filter(([, m]) => m && m.manifest)),
		})),
	checks: () => checks.value,
	count: () => apts.value.length,
});
</script>

<style scoped>
/* Desk's look, from desk's own CSS variables: they inherit into the island's shadow root. */
.unit-editor {
	display: flex;
	flex-direction: column;
	gap: 12px;
	padding: var(--padding-md, 15px) 0;
	font-family: var(--font-stack);
	font-size: var(--text-base, 14px);
	line-height: 1.5;
	color: var(--text-color);
}
.fk-empty {
	padding: 40px;
	text-align: center;
	color: var(--text-muted);
}
.fk-muted {
	color: var(--text-muted);
}
.fk-small {
	font-size: var(--text-sm, 13px);
}
.fk-warn-text {
	color: var(--text-on-orange);
}
.fk-link {
	cursor: pointer;
	color: var(--text-color);
	text-decoration: underline;
}
.fk-issues {
	background: var(--bg-red);
	color: var(--text-on-red);
	border-radius: var(--border-radius-md);
	padding: 6px 12px;
	font-size: var(--text-sm, 13px);
}
.fk-facts {
	display: flex;
	gap: 16px;
	align-items: center;
	flex-wrap: wrap;
}
.fk-type {
	display: inline-flex;
	align-items: center;
	gap: 4px;
}
.fk-swatch {
	display: inline-block;
	width: 10px;
	height: 10px;
	border-radius: 3px;
	margin-right: 4px;
	vertical-align: middle;
}
/* desk's indicator pill */
.fk-pill {
	display: inline-flex;
	align-items: center;
	padding: 2px 8px;
	border-radius: 999px;
	font-size: var(--text-xs, 12px);
	font-weight: var(--weight-medium, 500);
	white-space: nowrap;
	background: var(--bg-gray, var(--subtle-fg));
	color: var(--text-muted);
}
.fk-pill.blue {
	background: var(--bg-blue);
	color: var(--text-on-blue);
}
.fk-pill.orange {
	background: var(--bg-orange);
	color: var(--text-on-orange);
}
.fk-pill.green {
	background: var(--bg-green);
	color: var(--text-on-green);
}
.fk-pill.purple {
	background: var(--bg-purple);
	color: var(--text-on-purple);
}
/* desk's alerts */
.fk-alert {
	padding: 8px 12px;
	border-radius: var(--border-radius-md);
	font-size: var(--text-base, 14px);
}
.fk-alert.info {
	background: var(--bg-blue);
	color: var(--text-on-blue);
}
.fk-alert.error {
	background: var(--bg-red);
	color: var(--text-on-red);
}
.fk-alert.warning {
	background: var(--bg-yellow);
	color: var(--text-on-yellow);
}
.fk-alert ul {
	margin: 0;
	padding-left: 18px;
	list-style: disc;
}
.fk-gridbar {
	display: flex;
	gap: 10px;
	align-items: center;
	flex-wrap: wrap;
}
.fk-push {
	margin-left: auto;
}
/* desk's form-control (input-sm) */
.fk-search {
	width: 320px;
	max-width: 100%;
	height: 28px;
	padding: 4px 8px;
	border: 1px solid transparent;
	border-radius: var(--border-radius);
	background: var(--control-bg);
	color: var(--text-color);
	font-size: var(--text-base, 14px);
	outline: none;
}
.fk-search:focus {
	background: var(--card-bg);
	border-color: var(--gray-400, #c7c7c7);
}
/* desk's buttons (btn-xs) */
.fk-btn {
	display: inline-flex;
	align-items: center;
	height: 28px;
	padding: 4px 10px;
	border: none;
	border-radius: var(--border-radius);
	background: var(--btn-default-bg);
	color: var(--text-color);
	font-size: var(--text-base, 14px);
	font-weight: var(--weight-regular, 400);
	white-space: nowrap;
	cursor: pointer;
}
.fk-btn:hover {
	background: var(--gray-300, #e2e2e2);
}
.fk-btn.primary {
	background: var(--btn-primary);
	color: var(--neutral, #fff);
}
.fk-btn.primary:hover {
	opacity: 0.9;
}
.fk-btn.danger {
	background: var(--bg-red);
	color: var(--text-on-red);
}
.fk-btn.link {
	background: transparent;
	color: var(--text-muted);
}
.fk-footer {
	display: flex;
	gap: 10px;
	align-items: center;
	flex-wrap: wrap;
}
.fk-selbar {
	display: flex;
	gap: 6px;
	align-items: center;
	padding: 3px 8px;
	border-radius: var(--border-radius-md);
	background: var(--subtle-accent);
}
.fk-selcount {
	font-size: var(--text-sm, 13px);
	font-weight: var(--weight-medium, 500);
	margin-right: 4px;
}
/* the grid: the old editor's look */
.fk-grid-wrap {
	overflow: auto;
	max-height: calc(100vh - 260px);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
}
.fk-grid {
	border-collapse: collapse;
	width: 100%;
	font-size: var(--text-sm, 13px);
}
.fk-grid th {
	position: sticky;
	top: 0;
	z-index: 1;
	background: var(--subtle-fg);
	padding: 6px 8px;
	height: 33px;
	text-align: left;
	white-space: nowrap;
	font-weight: 600;
	color: var(--text-color);
	border-bottom: 1px solid var(--border-color);
}
.fk-grid .filter-row th {
	top: 33px;
	height: auto;
	padding: 3px 4px;
	background: var(--card-bg);
}
.fk-grid th.sortable {
	cursor: pointer;
	user-select: none;
}
.fk-grid th.sortable:hover {
	background: var(--fg-hover-color);
}
.fk-grid th.qtycol {
	width: 90px;
}
.th-label {
	display: inline-flex;
	align-items: center;
	gap: 2px;
	max-width: 100%;
	overflow: hidden;
}
.th-text {
	overflow: hidden;
	text-overflow: ellipsis;
}
.sort-arrow {
	font-size: 11px;
	font-weight: 700;
	color: var(--primary);
}
.col-menu-btn {
	border: none;
	background: transparent;
	color: var(--text-muted);
	padding: 0 4px;
	margin-left: 2px;
	border-radius: 4px;
	opacity: 0;
	font-size: 11px;
	line-height: 18px;
	cursor: pointer;
}
.fk-grid th:hover .col-menu-btn {
	opacity: 1;
}
.col-menu-btn:hover {
	background: var(--gray-300, #e2e2e2);
	color: var(--text-color);
}
.col-resize {
	position: absolute;
	top: 0;
	right: 0;
	width: 6px;
	height: 100%;
	cursor: col-resize;
	z-index: 2;
}
.col-resize:hover {
	background: var(--primary);
	opacity: 0.4;
}
.col-filter {
	width: 100%;
	min-width: 50px;
	height: 24px;
	border: 1px solid var(--border-color);
	border-radius: 4px;
	padding: 0 6px;
	font-size: 11px;
	font-weight: 400;
	background: var(--control-bg);
	color: var(--text-color);
	outline: none;
}
.col-filter:focus {
	border-color: var(--primary);
	background: var(--card-bg);
}
.col-filter.on {
	border-color: var(--primary);
	background: var(--bg-blue);
}
.fk-grid td {
	padding: 0;
	overflow: hidden;
	border-bottom: 1px solid var(--border-color);
	border-right: 1px solid var(--border-color);
}
.fk-grid tr.ticked td {
	background: var(--subtle-accent);
}
.fk-grid .fixed-col {
	width: 1%;
	padding: 0 6px;
	white-space: nowrap;
	color: var(--text-muted);
}
.fk-grid .status {
	padding: 0 6px;
	white-space: nowrap;
}
.fk-grid input[type="checkbox"] {
	appearance: auto;
	width: 13px;
	height: 13px;
	margin: 0;
	vertical-align: middle;
	accent-color: var(--primary);
}
.unit-link {
	color: var(--text-muted);
	text-decoration: underline dotted;
	text-underline-offset: 3px;
}
.unit-link:hover {
	color: var(--primary);
	text-decoration: underline;
}
.cell {
	display: block;
	width: 100%;
	height: 32px;
	box-sizing: border-box;
	min-width: 80px;
	border: 0;
	border-radius: 0;
	background: transparent;
	padding: 5px 8px;
	outline: none;
	font-size: var(--text-sm, 13px);
	color: var(--text-color);
}
select.cell {
	min-width: 240px;
	appearance: auto;
}
.cell.qty {
	min-width: 70px;
	text-align: right;
}
.cell:focus {
	box-shadow: inset 0 0 0 2px var(--primary);
	background: var(--card-bg);
}
/* a column dragged narrower than a cell's own minimum: the cell shrinks with it */
.sized .cell,
.sized .col-filter {
	min-width: 0;
}
.cell:disabled {
	opacity: 1;
}
</style>
