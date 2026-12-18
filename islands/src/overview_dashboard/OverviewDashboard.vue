<script setup>
// Overview, the management view: developments in progress and where their units are, what's late,
// deliveries coming up, what purchasing must do, and the labour each stage takes per kitchen.
// Reads fitzgerald_kitchens.api.overview_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { BarChart, ChartCard, NumberCard } from "frappe-ui/charts";

import { __, call, route } from "../desk.js";

const m = window.moment;
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.overview_dashboard.get");
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}

const hours = (v) => window.format_number(v || 0, null, 1);
const short = (d) => m(d).format("ddd D MMM");

const cards = computed(() => {
	const c = data.value?.cards;
	if (!c) return [];
	return [
		{ title: __("Active developments"), value: c.developments, caption: __("Pre-production plans still in progress") },
		{ title: __("Fitted units in progress"), value: c.units, caption: __("Kitchens, wardrobes, utilities… with a stage still to do") },
		{ title: __("Deliveries"), value: c.deliveries, caption: __("Due in the next {0} days", [data.value.upcoming_days]) },
		{ title: __("Behind schedule"), value: c.behind, caption: c.behind ? __("Units with a stage past its date") : __("Every unit is on schedule") },
		{ title: __("Overdue tasks"), value: c.overdue, caption: __("Across every stage") },
		{ title: __("Materials to order"), value: c.to_order, caption: __("Overdue or due now on the Material Order Plan") },
	];
});

// one shade per phase, darkest at the end of the life
const SHADES = ["bg-surface-gray-3", "bg-surface-gray-5", "bg-surface-gray-7", "bg-ink-gray-9"];
const phases = computed(() => (data.value?.phases || []).map((p, i) => ({ key: p, label: __(p), shade: SHADES[i] })));
const width = (row, phase) => (row.units ? (100 * row[phase]) / row.units : 0) + "%";

const stageHours = computed(() => (data.value?.stage_hours || []).map((s) => ({ stage: __(s.stage), hours: s.hours })));

function alertRow(a) {
	if (a.kind === "late_stage") return { icon: "lucide-clock-alert", text: a.title, badge: { theme: "red", label: __("{0} days late", [a.days]) } };
	if (a.kind === "late_order") return { icon: "lucide-truck", text: __("Supplier delivery: {0}", [a.title]), badge: { theme: "red", label: __("{0} days late", [a.days]) } };
	return { icon: "lucide-shopping-cart", text: __("{0} materials to order now", [a.title]), badge: { theme: "orange", label: __("Order") } };
}

const open = {
	plan: (name) => route("Form", "Pre Production Plan", name),
	task: (name) => route("Form", "Task", name),
	alert: (a) => (a.doctype ? route("Form", a.doctype, a.name) : route("query-report", "Material Order Plan")),
	timeline: () => route("query-report", "Project Actual Timeline"),
	cost: () => route("query-report", "Production Cost Summary"),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<span class="text-sm text-ink-gray-5">{{ __("The business at a glance") }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-gantt-chart" :label="__('Timeline')" @click="open.timeline" />
				<Button icon-left="lucide-euro" :label="__('Production cost')" @click="open.cost" />
			</div>
		</div>

		<div class="flex flex-col gap-4 px-4 py-4 sm:px-6">
			<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
				<template v-if="loading">
					<NumberCard v-for="i in 6" :key="i" title="" :value="0" loading />
				</template>
				<NumberCard v-for="c in cards" v-else :key="c.title" v-bind="c" />
			</div>

			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base p-4" :aria-label="__('Development progress')">
					<h3 class="text-base-semibold text-ink-gray-9">{{ __("Development progress") }}</h3>
					<p class="mb-3 text-sm text-ink-gray-5">{{ __("Where each development's units are") }}</p>
					<div v-if="loading" class="flex flex-col gap-3">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.progress.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-building-2 size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Developments show here once their unit projects are created") }}</p>
					</div>
					<template v-else>
						<ul class="flex flex-col gap-3">
							<li v-for="row in data.progress" :key="row.plan">
								<button type="button" class="w-full rounded-4 px-2 py-1.5 text-left hover:bg-surface-gray-1" @click="open.plan(row.plan)">
									<span class="flex justify-between gap-2 text-sm">
										<span class="truncate text-ink-gray-8">{{ row.title }}</span>
										<span class="shrink-0 tabular-nums text-ink-gray-6">{{ row.units === 1 ? __("1 unit") : __("{0} units", [row.units]) }}</span>
									</span>
									<span class="mt-1.5 flex h-2 overflow-hidden rounded-full bg-surface-gray-2">
										<span v-for="p in phases" :key="p.key" :class="['block h-full', p.shade]" :style="{ width: width(row, p.key) }" :title="`${p.label}: ${row[p.key]}`" />
									</span>
								</button>
							</li>
						</ul>
						<div class="mt-3 flex flex-wrap gap-3 px-2 text-xs text-ink-gray-6">
							<span v-for="p in phases" :key="p.key" class="flex items-center gap-1.5"><span :class="['size-2 rounded-full', p.shade]" />{{ p.label }}</span>
						</div>
					</template>
				</section>

				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="stageHours.length"
						:title="__('Labour per kitchen, by stage')"
						:subtitle="__('Average timesheet hours a unit takes at each stage, last 90 days')"
						:data="stageHours"
						x="stage"
						y="hours"
						:x-axis="{ type: 'category' }"
						:y-axis="{ format: hours }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-timer size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Labour per stage shows here as timesheets are booked.") }}</p>
					</div>
				</ChartCard>
			</div>

			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Needs attention')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Needs attention") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Late stages, late supplier deliveries and materials to order") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.alerts.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing needs attention") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Every stage and supplier is on time, and nothing needs ordering now.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="(a, i) in data.alerts" :key="i">
							<button type="button" class="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-surface-gray-1" @click="open.alert(a)">
								<span class="flex min-w-0 items-center gap-2">
									<span :class="[alertRow(a).icon, 'size-4 shrink-0 text-ink-gray-5']" aria-hidden="true" />
									<span class="truncate text-sm text-ink-gray-8">{{ alertRow(a).text }}</span>
								</span>
								<Badge v-bind="alertRow(a).badge" />
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Upcoming deliveries')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Upcoming deliveries") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("The next {0} days", [data?.upcoming_days || 14]) }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.deliveries.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-truck size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("No deliveries in the next two weeks") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="d in data.deliveries" :key="d.task">
							<button type="button" class="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-surface-gray-1" @click="open.task(d.task)">
								<span class="min-w-0 truncate text-sm text-ink-gray-8">{{ d.project_name }}</span>
								<Badge :theme="d.days < 0 ? 'red' : d.days <= 2 ? 'orange' : 'gray'" :label="short(d.date)" />
							</button>
						</li>
					</ul>
				</section>
			</div>
		</div>
	</div>
</template>
