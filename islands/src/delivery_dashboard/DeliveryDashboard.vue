<script setup>
// Delivery & Fitting dashboard: the delivery and installation KPIs Fitzgerald ranked Very Important (on-time
// delivery, installation completion, productivity and lead time, missing items, snags), units ready to go,
// deliveries coming up (by day), units waiting for the fitter and for sign-off, and what's in transit.
// Reads fitzgerald_kitchens.api.delivery_dashboard.get.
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
		data.value = await call("fitzgerald_kitchens.api.delivery_dashboard.get");
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}

const money = (v) => formatMoney(v || 0, data.value?.currency);
const short = (d) => m(d).format("D MMM");

const pct = (v) => `${v}%`;
const num = (v) => window.format_number(v, null, 1);

// Theo's Very Important delivery and installation KPIs (18 Dec); one that isn't recorded yet says so
const cards = computed(() => {
	const c = data.value?.cards;
	const k = data.value?.kpis;
	if (!c || !k) return [];
	return [
		k.on_time.pct === null
			? { title: __("On-time delivery"), ...notMeasured(__("No data")), caption: __("Shows once units are delivered") }
			: {
					title: __("On-time delivery"),
					value: k.on_time.pct,
					format: pct,
					caption: __("{0} of {1} on the agreed date, last {2} days", [k.on_time.on_time, k.on_time.total, k.days]),
			  },
		k.completion.pct === null
			? { title: __("Installation completion"), ...notMeasured(__("No data")), caption: __("Shows once properties are due to be finished") }
			: {
					title: __("Installation completion"),
					value: k.completion.pct,
					format: pct,
					caption: __("{0} of {1} properties due finished, last {2} weeks", [k.completion.done, k.completion.due, k.completion.weeks]),
			  },
		k.productivity.value === null
			? { title: __("Installation productivity"), ...notMeasured(__("No data")), caption: __("Kitchens per fitter per day: needs fitting time booked by employed fitters") }
			: {
					title: __("Installation productivity"),
					value: k.productivity.value,
					format: (v) => window.format_number(v, null, 2),
					caption: __("Kitchens per fitter per day: {0} kitchens in {1} fitter-days", [k.productivity.kitchens, k.productivity.fitter_days]),
			  },
		k.lead_time.days === null
			? { title: __("Installation lead time"), ...notMeasured(__("No data")), caption: __("Shows once a unit has gone from despatch to sign-off") }
			: {
					title: __("Installation lead time"),
					value: k.lead_time.days,
					format: (v) => __("{0} days", [num(v)]),
					caption: __("Despatch to sign-off, average of {0} units, last {1} days", [k.lead_time.units, k.days]),
			  },
		{ title: __("Missing items"), ...notMeasured(__("Not recorded yet")), caption: __("Missing components per kitchen delivered aren't recorded yet") },
		{ title: __("Snags"), ...notMeasured(__("Not recorded yet")), caption: __("Snag turnaround, snags per contracts manager and remedial costs need snags recorded") },
		{ title: __("Deliveries"), value: c.deliveries, caption: __("Due in the next {0} days", [data.value.upcoming_days]) },
		{
			title: __("On the road"),
			value: c.in_transit,
			caption: c.transit_value ? __("{0} of stock in transit", [money(c.transit_value)]) : __("Transferred to transit, delivery not yet confirmed"),
		},
	];
});

// deliveries grouped by day, soonest first
const byDay = computed(() => {
	const groups = [];
	for (const d of data.value?.upcoming || []) {
		const key = String(d.date).slice(0, 10);
		let g = groups.find((x) => x.key === key);
		if (!g) groups.push((g = { key, date: d.date, days: d.days, rows: [] }));
		g.rows.push(d);
	}
	return groups;
});
function dayLabel(g) {
	if (g.days < 0) return __("Overdue · {0}", [short(g.date)]);
	if (g.days === 0) return __("Today");
	if (g.days === 1) return __("Tomorrow");
	return m(g.date).format("dddd D MMM");
}

const open = {
	task: (name) => route("Form", "Task", name),
	project: (name) => route("Form", "Project", name),
	manifests: () => route("List", "Delivery Manifest"),
	myTasks: () => route("my-tasks"),
};
const lists = computed(() =>
	data.value
		? [
				{ key: "ready", title: __("Ready for despatch"), hint: __("Pack, load and transfer to transit"), icon: "lucide-package", empty: __("Nothing waiting to go out"), rows: data.value.ready },
				{ key: "on_road", title: __("On the road"), hint: __("Transferred to transit, delivery not yet confirmed"), icon: "lucide-truck", empty: __("Nothing on the road"), rows: data.value.on_road },
				{ key: "fitting", title: __("Awaiting fitting"), hint: __("Delivered units and their fitter"), icon: "lucide-hammer", empty: __("No units waiting for a fitter"), rows: data.value.fitting },
				{ key: "signoff", title: __("Awaiting sign-off"), hint: __("Fitted units to sign off with the client"), icon: "lucide-file-check", empty: __("Nothing waiting for sign-off"), rows: data.value.signoff },
		  ]
		: []
);

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<span class="text-sm text-ink-gray-5">{{ data ? __("As of {0}", [m(data.today).format("ddd D MMM")]) : "" }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-package" :label="__('Delivery Manifests')" @click="open.manifests" />
				<Button variant="solid" icon-left="lucide-clipboard-check" :label="__('My Tasks')" @click="open.myTasks" />
			</div>
		</div>

		<div class="flex flex-col gap-4 px-4 py-4 sm:px-6">
			<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
				<template v-if="loading">
					<NumberCard v-for="i in 8" :key="i" title="" :value="0" loading />
				</template>
				<NumberCard v-for="c in cards" v-else :key="c.title" v-bind="c" />
			</div>

			<div class="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Upcoming deliveries')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Upcoming deliveries") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Delivery stages due in the next {0} days, by day", [data?.upcoming_days || 14]) }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 4" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!byDay.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-truck size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No deliveries coming up") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Delivery stages due in the next two weeks show here.") }}</p>
					</div>
					<div v-else class="flex flex-col">
						<div v-for="g in byDay" :key="g.key">
							<p class="bg-surface-gray-1 px-4 py-1.5 text-xs font-medium" :class="g.days < 0 ? 'text-ink-red-4' : 'text-ink-gray-6'">{{ dayLabel(g) }}</p>
							<ul class="divide-y divide-outline-gray-1">
								<li v-for="d in g.rows" :key="d.task">
									<button type="button" class="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-surface-gray-1" @click="open.task(d.task)">
										<span class="min-w-0 truncate text-sm text-ink-gray-8">{{ d.project_name }}</span>
										<span class="shrink-0 text-xs text-ink-gray-5">{{ d.assignees.length ? d.assignees.join(", ") : __("No driver assigned") }}</span>
									</button>
								</li>
							</ul>
						</div>
					</div>
				</section>

				<div class="flex flex-col gap-4">
					<section v-for="l in lists" :key="l.key" class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="l.title">
						<div class="border-b border-outline-gray-1 p-4">
							<h3 class="text-base-semibold text-ink-gray-9">{{ l.title }}</h3>
							<p class="text-sm text-ink-gray-5">{{ l.hint }}</p>
						</div>
						<div v-if="!l.rows.length" class="flex items-center gap-2 px-4 py-4 text-sm text-ink-gray-5">
							<span :class="[l.icon, 'size-4 text-ink-gray-4']" aria-hidden="true" />{{ l.empty }}
						</div>
						<ul v-else class="divide-y divide-outline-gray-1">
							<li v-for="u in l.rows" :key="u.project">
								<button
									type="button"
									class="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-surface-gray-1"
									@click="u.task ? open.task(u.task) : open.project(u.project)"
								>
									<span class="min-w-0">
										<span class="block truncate text-sm text-ink-gray-8">{{ u.project_name }}</span>
										<span class="block truncate text-xs text-ink-gray-5">{{ u.assignees.length ? u.assignees.join(", ") : __("Not assigned") }}</span>
									</span>
									<Badge v-if="u.due" theme="gray" :label="__('Due {0}', [short(u.due)])" />
								</button>
							</li>
						</ul>
					</section>
				</div>
			</div>
		</div>
	</div>
</template>
