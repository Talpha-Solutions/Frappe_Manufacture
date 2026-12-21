<script setup>
// Planning dashboard, for the production manager: the planning KPIs Fitzgerald ranked Very Important
// (schedule adherence, material availability, production readiness, capacity utilisation, pre-production
// lead time), the rough-cut plan against actual deliveries, where every kitchen is, which units are behind,
// the week's tasks and who has what. Reads fitzgerald_kitchens.api.planning_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { BarChart, ChartCard, NumberCard } from "frappe-ui/charts";

import { __, call, notMeasured, route, share } from "../desk.js";

const m = window.moment;
const offset = ref(0);
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.planning_dashboard.get", { week_offset: offset.value });
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}
function shift(by) {
	offset.value = by === 0 ? 0 : offset.value + by;
	load();
}

const day = (d) => m(d).format("ddd D MMM");
const short = (d) => m(d).format("D MMM");
const hours = (v) => window.format_number(v || 0, null, 1);

const weekLabel = computed(() => {
	const w = data.value?.week;
	if (!w) return "";
	const when = { 0: __("This week"), 1: __("Next week"), "-1": __("Last week") }[w.offset] || __("Week of {0}", [short(w.from)]);
	return `${when} · ${short(w.from)} – ${short(w.to)}`;
});

const pct = (v) => `${v}%`;

// Theo's Very Important planning KPIs (18 Dec); one that isn't measured yet says so rather than showing 0
const cards = computed(() => {
	const c = data.value?.cards;
	const k = data.value?.kpis;
	if (!c || !k) return [];
	return [
		k.adherence.pct === null
			? { title: __("Schedule adherence"), ...notMeasured(__("No data")), caption: __("Shows once assemblies are planned") }
			: {
					title: __("Schedule adherence"),
					value: k.adherence.pct,
					format: pct,
					caption: __("{0} of {1} planned assemblies done, last {2} weeks", [k.adherence.actual, k.adherence.planned, k.adherence.weeks]),
			  },
		!k.rough_cut || (!k.rough_cut.planned && !k.rough_cut.delivered)
			? { title: __("Rough-cut plan"), ...notMeasured(__("None this week")), caption: __("No units planned on site in the week") }
			: k.rough_cut.delivered === null
			? { title: __("Rough-cut plan"), value: k.rough_cut.planned, caption: __("Units planned on site in the week") }
			: {
					title: __("Rough-cut plan"),
					value: k.rough_cut.delivered,
					caption: __("Units delivered, of {0} planned on site in the week", [k.rough_cut.planned]),
			  },
		k.availability.pct === null
			? { title: __("Material availability"), ...notMeasured(__("No data")), caption: __("Shows once units are needed in the next {0} weeks", [k.availability.weeks]) }
			: {
					title: __("Material availability"),
					value: k.availability.pct,
					format: pct,
					caption: __("{0} of {1} units needed in the next {2} weeks have all materials", [k.availability.ready, k.availability.units, k.availability.weeks]),
			  },
		{ title: __("Production ready"), value: k.ready, caption: __("Fitted units programmed in the week, ready for the factory") },
		k.pre_production.days === null
			? { title: __("Pre-production lead time"), ...notMeasured(__("No data")), caption: __("Shows once a unit has gone from survey to programmed") }
			: {
					title: __("Pre-production lead time"),
					value: k.pre_production.days,
					format: (v) => __("{0} days", [hours(v)]),
					caption: __("Survey to programmed, average of {0} units, last {1} days", [k.pre_production.units, k.days]),
			  },
		k.capacity.pct === null
			? { title: __("Capacity utilisation"), ...notMeasured(__("Not set up")), caption: __("Needs the workstations and their working hours") }
			: {
					title: __("Capacity utilisation"),
					value: k.capacity.pct,
					format: pct,
					caption: __("{0} h booked of {1} h open in the week", [hours(k.capacity.booked), hours(k.capacity.available)]),
			  },
		{
			title: __("Behind schedule"),
			value: c.behind,
			caption: c.behind ? __("Units with a stage past its expected end") : __("Every unit is on schedule"),
		},
		{
			title: __("Hours booked"),
			value: c.hours,
			format: hours,
			caption: c.hours_live ? __("Submitted timesheets, plus {0} h live or draft", [hours(c.hours_live)]) : __("Submitted timesheets in the week"),
		},
	];
});

const stages = computed(() => (data.value?.stages || []).map((s) => ({ stage: __(s.stage), units: s.units })));
const hasStages = computed(() => stages.value.some((s) => s.units));
// planned units on site per week (rough cut) and units delivered; weeks ahead have nothing delivered yet
const roughCut = computed(() => (data.value?.rough_cut || []).map((w) => ({ week: w.week, Planned: w.planned, Delivered: w.delivered ?? 0 })));
const hasRoughCut = computed(() => roughCut.value.some((w) => w.Planned || w.Delivered));
const workBar = computed(() => share(data.value?.workload || [], "tasks"));

function tag(t) {
	if (t.days_late) return { theme: "red", label: t.days_late === 1 ? __("1 day late") : __("{0} days late", [t.days_late]) };
	if (t.status === "Working") return { theme: "blue", label: __("In progress") };
	if (t.status === "Pending Review") return { theme: "orange", label: __("Pending review") };
	return { theme: "gray", label: __("Due {0}", [short(t.end || t.start)]) };
}

const open = {
	task: (name) => route("Form", "Task", name),
	project: (name) => route("Form", "Project", name),
	myTasks: () => route("my-tasks"),
	schedule: () => route("query-report", "Rough Cut Schedule"),
	assigned: (user) => route("List", "Task", { _assign: ["like", `%${user}%`], status: ["not in", ["Completed", "Cancelled", "Template"]] }),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<!-- toolbar -->
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<div class="flex items-center gap-1">
				<Button icon="lucide-chevron-left" :tooltip="__('Previous week')" @click="shift(-1)" />
				<Button :label="__('This week')" :disabled="offset === 0" @click="shift(0)" />
				<Button icon="lucide-chevron-right" :tooltip="__('Next week')" @click="shift(1)" />
			</div>
			<span class="text-sm text-ink-gray-5">{{ weekLabel }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-calendar-range" :label="__('Rough Cut Schedule')" @click="open.schedule" />
				<Button variant="solid" icon-left="lucide-clipboard-check" :label="__('My Tasks')" @click="open.myTasks" />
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

			<!-- where the units are; how long each stage takes -->
			<div class="grid gap-4 lg:grid-cols-2">
				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="hasStages"
						:title="__('Units by stage')"
						:subtitle="__('Where each open unit is: its first stage not yet done')"
						:data="stages"
						x="stage"
						y="units"
						:x-axis="{ type: 'category' }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-chart-column size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No units in production") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Unit projects show here once their tasks are created.") }}</p>
					</div>
				</ChartCard>

				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="hasRoughCut"
						:title="__('Rough-cut plan vs delivered')"
						:subtitle="__('Units planned on site each week, and units delivered')"
						:data="roughCut"
						x="week"
						:y="['Planned', 'Delivered']"
						:x-axis="{ type: 'category' }"
						:y-axis="{ integer: true }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-calendar-range size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No rough-cut plan yet") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Give a plan its first delivery and units per week on its Rough Cut Schedule tab.") }}</p>
					</div>
				</ChartCard>
			</div>

			<!-- this week's tasks; behind schedule and workload -->
			<div class="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('This week')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("This week's tasks") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Starting or ending in the week, and anything in progress") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 4" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.this_week.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-calendar-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("Nothing scheduled") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("No tasks start or end in this week.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="t in data.this_week" :key="t.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 sm:grid-cols-[minmax(0,1fr)_9rem_8rem]"
								@click="open.task(t.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ __(t.type || "") }} · {{ t.project_name }}</span>
									<span class="block truncate text-sm text-ink-gray-5"
										>{{ t.assignees.length ? t.assignees.join(", ") : __("Not assigned")
										}}<template v-if="t.start"> · {{ day(t.start) }}</template></span
									>
								</span>
								<span class="hidden justify-self-start sm:block"><Badge v-bind="tag(t)" /></span>
								<span class="text-right text-sm text-ink-gray-5">{{ t.end ? __("ends {0}", [short(t.end)]) : "" }}</span>
							</button>
						</li>
					</ul>
				</section>

				<div class="flex flex-col gap-4">
					<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Behind schedule')">
						<div class="border-b border-outline-gray-1 p-4">
							<h3 class="text-base-semibold text-ink-gray-9">{{ __("Behind schedule") }}</h3>
							<p class="text-sm text-ink-gray-5">{{ __("Units with a stage past its expected end") }}</p>
						</div>
						<div v-if="loading" class="flex flex-col gap-3 p-4">
							<Skeleton v-for="i in 3" :key="i" class="h-8 rounded-4" />
						</div>
						<div v-else-if="!data.behind.length" class="flex flex-col items-center gap-2 py-8 text-center">
							<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
							<p class="text-sm text-ink-gray-5">{{ __("Every unit is on schedule") }}</p>
						</div>
						<ul v-else class="divide-y divide-outline-gray-1">
							<li v-for="b in data.behind" :key="b.project">
								<button
									type="button"
									class="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-surface-gray-1"
									@click="open.project(b.project)"
								>
									<span class="min-w-0">
										<span class="block truncate text-sm text-ink-gray-8">{{ b.project_name }}</span>
										<span class="block truncate text-xs text-ink-gray-5">{{ __("At {0}", [__(b.stage)]) }}</span>
									</span>
									<Badge theme="red" :label="b.days === 1 ? __('1 day') : __('{0} days', [b.days])" />
								</button>
							</li>
						</ul>
					</section>

					<section class="rounded-7 border border-outline-gray-2 bg-surface-base p-4" :aria-label="__('Workload')">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Workload") }}</h3>
						<p class="mb-3 text-sm text-ink-gray-5">{{ __("Open tasks assigned to each person") }}</p>
						<div v-if="loading" class="flex flex-col gap-3">
							<Skeleton v-for="i in 3" :key="i" class="h-6 rounded-4" />
						</div>
						<div v-else-if="!data.workload.length" class="flex flex-col items-center gap-2 py-8 text-center">
							<span class="lucide-users size-8 text-ink-gray-4" aria-hidden="true" />
							<p class="text-sm text-ink-gray-5">{{ __("No open tasks are assigned") }}</p>
						</div>
						<ul v-else class="flex flex-col gap-1">
							<li v-for="w in data.workload" :key="w.user">
								<button type="button" class="w-full rounded-4 px-2 py-1.5 text-left hover:bg-surface-gray-1" @click="open.assigned(w.user)">
									<span class="flex justify-between gap-2 text-sm">
										<span class="truncate text-ink-gray-8">{{ w.name }}</span>
										<span class="tabular-nums text-ink-gray-9">{{ w.tasks }}</span>
									</span>
									<span class="mt-1 block h-1 overflow-hidden rounded-full bg-surface-gray-2"
										><span class="block h-full rounded-full bg-surface-gray-7" :style="{ width: workBar(w) }"
									/></span>
								</button>
							</li>
						</ul>
					</section>
				</div>
			</div>
		</div>
	</div>
</template>
