<script setup>
// Procurement dashboard, for the purchase manager's morning: what to order now, requests to action, what's
// arriving this week, what's late, materials still unmapped, the procurement KPIs Fitzgerald ranked
// Important (supplier on time in full, supplier quality, cost variance), and which suppliers deliver on
// time. Reads fitzgerald_kitchens.api.procurement_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { NumberCard } from "frappe-ui/charts";

import { __, call, formatMoney, notMeasured, route } from "../desk.js";

const m = window.moment;
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.procurement_dashboard.get");
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}

const money = (v) => formatMoney(v || 0, data.value?.currency);
const day = (d) => m(d).format("ddd D MMM");
const qty = (n) => window.format_number(n || 0, null, Number.isInteger(n || 0) ? 0 : 2);

const pct = (v) => `${v}%`;

// the purchaser's day first, then Theo's procurement KPIs (18 Dec); one with no data says so rather than 0
const cards = computed(() => {
	const d = data.value;
	if (!d) return [];
	return [
		{
			title: __("To order now"),
			value: d.order_now.count,
			caption: d.order_now.soon ? __("{0} more due soon", [d.order_now.soon]) : __("From the Material Order Plan"),
		},
		{
			title: __("Unmapped materials"),
			value: d.order_now.unmapped,
			caption: d.order_now.unmapped ? __("Manifest materials with no Item: they can't be ordered until mapped") : __("Every manifest material has an Item"),
		},
		{
			title: __("Requests to action"),
			value: d.requests.to_approve + d.requests.to_order,
			caption: __("{0} to approve · {1} to order", [d.requests.to_approve, d.requests.to_order]),
		},
		{ title: __("Arriving this week"), value: d.arriving_count, caption: __("Open orders due by Sunday") },
		{
			title: __("Late deliveries"),
			value: d.late_count,
			caption: d.late_count ? __("{0} still to come in", [money(d.late_value)]) : __("Nothing late"),
		},
		d.otif.pct === null
			? { title: __("Supplier on time in full"), ...notMeasured(__("No data")), caption: __("Shows once orders are received in full") }
			: {
					title: __("Supplier on time in full"),
					value: d.otif.pct,
					format: pct,
					caption: __("{0} of {1} orders by their date with nothing rejected, last {2} days", [d.otif.otif, d.otif.orders, d.days]),
			  },
		d.quality.pct === null
			? { title: __("Supplier quality"), ...notMeasured(__("No data")), caption: __("Shows once goods are received") }
			: {
					title: __("Supplier quality"),
					value: d.quality.pct,
					format: pct,
					caption: __("Rejected at receipt, of everything received, last {0} days", [d.days]),
			  },
		d.variance.pct === null
			? { title: __("Cost variance"), ...notMeasured(__("No data")), caption: __("Needs Standard Buying prices on the items ordered") }
			: {
					title: __("Cost variance"),
					value: d.variance.pct,
					format: (v) => `${v > 0 ? "+" : ""}${v}%`,
					caption: __("Paid vs Standard Buying, {0} order lines, last {1} days", [d.variance.lines, d.days]),
			  },
	];
});

const STATUS = {
	Overdue: { theme: "red", label: __("Overdue") },
	"Order Now": { theme: "orange", label: __("Order now") },
	"Order Soon": { theme: "blue", label: __("Order soon") },
};
// on-time %: green when dependable, orange when patchy, red when it's a problem
const onTimeTheme = (p) => (p >= 90 ? "green" : p >= 70 ? "orange" : "red");

const open = {
	plan: () => route("query-report", "Material Order Plan"),
	requests: () => route("List", "Material Request", { material_request_type: "Purchase", status: ["in", ["Draft", "Pending", "Partially Ordered"]] }),
	po: (name) => route("Form", "Purchase Order", name),
	pos: () => route("List", "Purchase Order", { status: ["in", ["To Receive and Bill", "To Receive"]] }),
	supplier: (name) => route("Form", "Supplier", name),
	item: (name) => route("Form", "Item", name),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<!-- toolbar -->
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<span class="text-sm text-ink-gray-5">{{ data ? __("As of {0}", [day(data.today)]) : "" }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-clipboard-list" :label="__('Requests')" @click="open.requests" />
				<Button variant="solid" icon-left="lucide-calendar-check" :label="__('Material Order Plan')" @click="open.plan" />
			</div>
		</div>

		<div class="flex flex-col gap-4 px-4 py-4 sm:px-6">
			<!-- number cards -->
			<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
				<template v-if="loading">
					<NumberCard v-for="i in 8" :key="i" title="" :value="0" loading />
				</template>
				<NumberCard v-for="c in cards" v-else :key="c.title" v-bind="c" />
			</div>

			<!-- to order; arriving this week -->
			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('To order')">
					<div class="flex items-start justify-between gap-2 border-b border-outline-gray-1 p-4">
						<div>
							<h3 class="text-base-semibold text-ink-gray-9">{{ __("To order") }}</h3>
							<p class="text-sm text-ink-gray-5">{{ __("What the plans need that stock and open orders don't cover") }}</p>
						</div>
						<Button variant="ghost" icon-right="lucide-arrow-right" :label="__('Open plan')" @click="open.plan" />
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.order_now.rows.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing to order") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Stock and open orders cover every plan for now.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="r in data.order_now.rows" :key="r.item_code">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 sm:grid-cols-[minmax(0,1fr)_7rem_7rem]"
								@click="open.item(r.item_code)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ r.item_name || r.item_code }}</span>
									<span class="block truncate text-sm text-ink-gray-5"
										>{{ r.order_by ? __("order by {0}", [day(r.order_by)]) : r.item_code
										}}<template v-if="r.lead_time_days"> · {{ __("{0} days lead time", [r.lead_time_days]) }}</template></span
									>
								</span>
								<span class="hidden justify-self-start sm:block"><Badge v-bind="STATUS[r.status]" /></span>
								<span class="text-right text-base-medium tabular-nums text-ink-gray-8">{{ qty(r.to_order) }} {{ r.uom }}</span>
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Arriving this week')">
					<div class="flex items-start justify-between gap-2 border-b border-outline-gray-1 p-4">
						<div>
							<h3 class="text-base-semibold text-ink-gray-9">{{ __("Arriving this week") }}</h3>
							<p class="text-sm text-ink-gray-5">{{ __("Open orders due in by Sunday: have the space and the receipt ready") }}</p>
						</div>
						<Button variant="ghost" icon-right="lucide-arrow-right" :label="__('Open orders')" @click="open.pos" />
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.arriving.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-package size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing due in this week") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Open orders show here in the week they're due.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="o in data.arriving" :key="o.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 sm:grid-cols-[minmax(0,1fr)_8rem_8rem]"
								@click="open.po(o.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ o.supplier_name || o.supplier }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ o.name }}</span>
								</span>
								<span class="hidden text-sm text-ink-gray-7 sm:block">{{ day(o.schedule_date) }}</span>
								<span class="text-right text-base-medium tabular-nums text-ink-gray-8">{{ money(o.to_receive) }}</span>
							</button>
						</li>
					</ul>
				</section>
			</div>

			<!-- late deliveries; supplier performance -->
			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Late deliveries')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Late deliveries") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Open orders past their required date: chase these") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.late_orders.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-package-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing late") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Every open order is still within its required date.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="o in data.late_orders" :key="o.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 sm:grid-cols-[minmax(0,1fr)_8rem_8rem]"
								@click="open.po(o.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ o.supplier_name || o.supplier }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ o.name }} · {{ __("needed {0}", [day(o.schedule_date)]) }}</span>
								</span>
								<span class="hidden justify-self-start sm:block"
									><Badge theme="red" :label="o.days_late === 1 ? __('1 day late') : __('{0} days late', [o.days_late])"
								/></span>
								<span class="text-right text-base-medium tabular-nums text-ink-gray-8">{{ money(o.to_receive) }}</span>
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Supplier performance')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Supplier performance") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Last 90 days of receipts, the ones to talk to first") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 4" :key="i" class="h-8 rounded-4" />
					</div>
					<div v-else-if="!data.suppliers.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-truck size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("No receipts against orders in the last 90 days") }}</p>
					</div>
					<table v-else class="w-full text-sm">
						<thead>
							<tr class="text-left text-xs text-ink-gray-5">
								<th class="px-4 py-2 font-normal">{{ __("Supplier") }}</th>
								<th class="px-2 py-2 text-right font-normal" :title="__('Orders fully received in the last 90 days')">{{ __("Received") }}</th>
								<th class="px-2 py-2 text-right font-normal">{{ __("On time") }}</th>
								<th class="px-2 py-2 text-right font-normal" :title="__('Fully received, but after the required date')">{{ __("Delivered late") }}</th>
								<th class="px-2 py-2 text-right font-normal" :title="__('Still outstanding past the required date')">{{ __("Late now") }}</th>
								<th class="px-4 py-2 text-right font-normal">{{ __("Rejected") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-outline-gray-1">
							<tr v-for="s in data.suppliers" :key="s.supplier" class="cursor-pointer hover:bg-surface-gray-1" @click="open.supplier(s.supplier)">
								<td class="max-w-0 truncate px-4 py-2.5 text-ink-gray-8">{{ s.supplier_name }}</td>
								<td class="px-2 py-2.5 text-right tabular-nums text-ink-gray-7">{{ s.orders }}</td>
								<td class="px-2 py-2.5 text-right">
									<Badge v-if="s.on_time !== null" :theme="onTimeTheme(s.on_time)" :label="s.on_time + '%'" />
									<span v-else class="text-ink-gray-5">–</span>
								</td>
								<td class="px-2 py-2.5 text-right tabular-nums" :class="s.delivered_late ? 'text-ink-amber-4' : 'text-ink-gray-5'">
									{{ s.delivered_late || "–" }}
								</td>
								<td class="px-2 py-2.5 text-right tabular-nums" :class="s.late_now ? 'text-ink-red-4' : 'text-ink-gray-5'">
									{{ s.late_now || "–" }}
								</td>
								<td class="px-4 py-2.5 text-right tabular-nums" :class="s.rejected ? 'text-ink-red-4' : 'text-ink-gray-5'">
									{{ s.rejected ? s.rejected + "%" : "–" }}
								</td>
							</tr>
						</tbody>
					</table>
				</section>
			</div>
		</div>
	</div>
</template>
