<script setup>
// Inventory dashboard: what the stock is worth and where, the inventory KPIs Fitzgerald ranked Important
// (inventory accuracy, stock turnover), finished goods waiting to go out, what's in transit, items below their
// reorder level, inspections still open, and the latest stock movements.
// Reads fitzgerald_kitchens.api.inventory_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { BarChart, ChartCard, DonutChart, NumberCard } from "frappe-ui/charts";

import { __, call, formatMoney, notMeasured, route } from "../desk.js";

const m = window.moment;
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.inventory_dashboard.get");
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}

const money = (v) => formatMoney(v || 0, data.value?.currency);
const compact = (v) => new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(v);
const qty = (n) => window.format_number(n || 0, null, Number.isInteger(n || 0) ? 0 : 2);
const day = (d) => m(d).format("D MMM");

const cards = computed(() => {
	const c = data.value?.cards;
	if (!c) return [];
	const acc = data.value.accuracy;
	const turn = data.value.turnover;
	return [
		{ title: __("Stock value"), value: c.value, format: money, caption: __("{0} items in stock", [c.items_in_stock]) },
		// Theo's inventory KPIs (18 Dec)
		acc.pct === null
			? { title: __("Inventory accuracy"), ...notMeasured(__("No data")), caption: __("Shows once stock is counted (a Stock Reconciliation)") }
			: {
					title: __("Inventory accuracy"),
					value: acc.pct,
					format: (v) => `${window.format_number(v, null, 1)}%`,
					caption: __("{0} items off by {1} in {2} stock counts, last {3} days", [acc.differences, money(acc.value_off), acc.counts, data.value.kpi_days]),
			  },
		turn.times === null
			? { title: __("Stock turnover"), ...notMeasured(__("No data")), caption: __("Shows once stock is used, delivered or issued") }
			: {
					title: __("Stock turnover"),
					value: turn.times,
					format: (v) => __("{0}× a year", [window.format_number(v, null, 1)]),
					caption: __("{0} used in the last {1} days, against today's stock value", [money(turn.used), data.value.kpi_days]),
			  },
		{ title: __("In transit"), value: c.transit, format: money, caption: __("On the way between sites or to customers") },
		{
			title: __("Finished goods"),
			value: c.finished,
			format: money,
			caption: c.finished_units ? __("{0} units awaiting despatch", [qty(c.finished_units)]) : __("Nothing waiting to go out"),
		},
		c.below_reorder === null
			? { title: __("Below reorder level"), ...notMeasured(__("Not configured")), caption: __("No item has a reorder level yet") }
			: { title: __("Below reorder level"), value: c.below_reorder, caption: c.below_reorder ? __("Reorder these") : __("Every reorder level is covered") },
		{ title: __("Inspections open"), value: c.inspections_open, caption: __("Quality inspections not yet submitted") },
		{ title: __("Stock movements"), value: c.movements, caption: __("Stock entries in the last {0} days", [data.value.movement_days]) },
	];
});

const sites = computed(() => data.value?.by_site || []);
const groups = computed(() => (data.value?.by_group || []).map((g) => ({ ...g, group: g.group === "Not set" || g.group === "Other" ? __(g.group) : g.group })));

const open = {
	item: (name) => route("Form", "Item", name),
	doc: (doctype, name) => route("Form", doctype, name),
	balance: () => route("query-report", "Stock Balance"),
	ledger: () => route("query-report", "Stock Ledger"),
	newEntry: () => window.frappe.new_doc("Stock Entry"),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<span class="text-sm text-ink-gray-5">{{ __("Tinahely, Coolboy, Hacketstown and in transit") }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-sheet" :label="__('Stock Ledger')" @click="open.ledger" />
				<Button icon-left="lucide-boxes" :label="__('Stock Balance')" @click="open.balance" />
				<Button variant="solid" icon-left="lucide-plus" :label="__('Stock Entry')" @click="open.newEntry" />
			</div>
		</div>

		<div class="flex flex-col gap-4 px-4 py-4 sm:px-6">
			<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
				<template v-if="loading">
					<NumberCard v-for="i in 8" :key="i" title="" :value="0" loading />
				</template>
				<NumberCard v-for="c in cards" v-else :key="c.title" v-bind="c" />
			</div>

			<div class="grid gap-4 lg:grid-cols-2">
				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="sites.length"
						:title="__('Stock value by site')"
						:subtitle="__('Each site\'s warehouses, and goods in transit')"
						:data="sites"
						x="site"
						y="value"
						:x-axis="{ type: 'category' }"
						:y-axis="{ format: compact }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-warehouse size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No stock yet") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Purchase receipts and stock entries put stock here.") }}</p>
					</div>
				</ChartCard>

				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<DonutChart
						v-if="groups.length"
						:title="__('Stock value by category')"
						:data="groups"
						category="group"
						value="value"
						:format="money"
						:center-label="__('in stock')"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-chart-pie size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Stock is grouped by item category here.") }}</p>
					</div>
				</ChartCard>
			</div>

			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Below reorder level')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Below reorder level") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Projected stock at or under the item's reorder level for the warehouse") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.below_reorder.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing below its reorder level") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Set reorder levels on items (Inventory tab) for the Kanban stock.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="r in data.below_reorder" :key="r.item_code + r.warehouse">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="open.item(r.item_code)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ r.item_name || r.item_code }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ r.warehouse }} · {{ __("reorder {0}", [qty(r.reorder_qty)]) }}</span>
								</span>
								<Badge theme="orange" :label="__('{0} of {1} {2}', [qty(r.projected), qty(r.level), r.uom || ''])" />
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Latest movements')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Latest movements") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Stock entries and purchase receipts, newest first") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.movements.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-arrow-left-right size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("No stock has moved yet") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="r in data.movements" :key="r.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 sm:grid-cols-[minmax(0,1fr)_5rem_7rem]"
								@click="open.doc(r.doctype, r.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ __(r.type || r.doctype) }}</span>
									<span class="block truncate text-sm text-ink-gray-5"
										>{{ r.name }}<template v-if="r.from || r.to"> · {{ [r.from, r.to].filter(Boolean).join(" → ") }}</template></span
									>
								</span>
								<span class="hidden text-sm text-ink-gray-5 sm:block">{{ day(r.date) }}</span>
								<span class="text-right text-base-medium tabular-nums text-ink-gray-8">{{ money(r.value) }}</span>
							</button>
						</li>
					</ul>
				</section>
			</div>
		</div>
	</div>
</template>
