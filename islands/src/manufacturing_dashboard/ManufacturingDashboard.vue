<script setup>
// Manufacturing dashboard, for the factory manager: the factory KPIs Fitzgerald ranked Very Important
// (output, labour and assembly productivity, manufacturing lead time, waste and right first time), hours
// and downtime in the week, the units on the floor and the labour per stage, the factory queue and the
// workstations. Reads fitzgerald_kitchens.api.manufacturing_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { BarChart, ChartCard, NumberCard } from "frappe-ui/charts";

import { __, call, notMeasured, route } from "../desk.js";

const m = window.moment;
const offset = ref(0);
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.manufacturing_dashboard.get", { week_offset: offset.value });
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}
function shift(by) {
	offset.value = by === 0 ? 0 : offset.value + by;
	load();
}

const short = (d) => m(d).format("D MMM");
const hours = (v) => window.format_number(v || 0, null, 1);
const weekLabel = computed(() => {
	const w = data.value?.week;
	if (!w) return "";
	const when = { 0: __("This week"), 1: __("Next week"), "-1": __("Last week") }[w.offset] || __("Week of {0}", [short(w.from)]);
	return `${when} · ${short(w.from)} – ${short(w.to)}`;
});

// Theo's Very Important factory KPIs (18 Dec); one that isn't recorded yet says so rather than showing 0
const cards = computed(() => {
	const c = data.value?.cards;
	const k = data.value?.kpis;
	if (!c || !k) return [];
	const rate = (v) => window.format_number(v, null, 2);
	return [
		{
			title: __("Output"),
			value: k.output.total,
			caption: __("{0} kitchens, {1} wardrobes assembled in the week", [k.output.kitchens, k.output.wardrobes]),
		},
		k.labour.value === null
			? { title: __("Labour productivity"), ...notMeasured(__("No data")), caption: __("Cabinets per factory hour: needs assembled units with a Delivery Manifest and timesheets") }
			: {
					title: __("Labour productivity"),
					value: k.labour.value,
					format: rate,
					caption: __("Cabinets per factory hour: {0} cabinets in {1} h, last {2} days", [k.labour.cabinets, hours(k.labour.hours), k.days]),
			  },
		k.assembly.value === null
			? { title: __("Assembly productivity"), ...notMeasured(__("No data")), caption: __("Cabinets per person per day: needs assembled units with a Delivery Manifest and timesheets") }
			: {
					title: __("Assembly productivity"),
					value: k.assembly.value,
					format: hours,
					caption: __("Cabinets per person per day: {0} cabinets in {1} person-days, last {2} days", [k.assembly.cabinets, k.assembly.person_days, k.days]),
			  },
		k.lead_time.days === null
			? { title: __("Manufacturing lead time"), ...notMeasured(__("No data")), caption: __("Shows once a unit has gone from programmed to assembled") }
			: {
					title: __("Manufacturing lead time"),
					value: k.lead_time.days,
					format: (v) => __("{0} days", [hours(v)]),
					caption: __("Programmed to assembled, average of {0} units, last {1} days", [k.lead_time.units, k.days]),
			  },
		{
			title: __("Factory hours"),
			value: c.factory_hours,
			format: hours,
			caption: c.factory_hours_live ? __("Submitted, plus {0} h live or draft", [hours(c.factory_hours_live)]) : __("Submitted timesheets on factory stages"),
		},
		c.downtime === null
			? { title: __("Machine downtime"), ...notMeasured(__("Not configured")), caption: __("Add workstations to record downtime") }
			: { title: __("Machine downtime"), value: c.downtime, format: hours, caption: __("Hours recorded in the week") },
		{ title: __("Material waste"), ...notMeasured(__("Not recorded yet")), caption: __("Board waste, recorded in machining, isn't in the system yet") },
		{ title: __("Right first time"), ...notMeasured(__("Not recorded yet")), caption: __("Defects and missing items aren't recorded yet") },
	];
});
const stages = computed(() => (data.value?.stages || []).map((s) => ({ stage: __(s.stage), units: s.units })));
const hasStages = computed(() => stages.value.some((s) => s.units));
const stageHours = computed(() => (data.value?.stage_hours || []).filter((s) => s.units).map((s) => ({ stage: __(s.stage), hours: s.hours })));

const STATUS = {
	Production: "green",
	Idle: "gray",
	Setup: "blue",
	Off: "gray",
	Problem: "red",
	Maintenance: "orange",
};
function tag(t) {
	if (t.days_late) return { theme: "red", label: t.days_late === 1 ? __("1 day late") : __("{0} days late", [t.days_late]) };
	if (t.status === "Working") return { theme: "blue", label: __("In progress") };
	return { theme: "gray", label: t.start ? __("Starts {0}", [short(t.start)]) : __("Not scheduled") };
}

const open = {
	task: (name) => route("Form", "Task", name),
	workstation: (name) => route("Form", "Workstation", name),
	workstations: () => route("List", "Workstation"),
	downtime: () => window.frappe.new_doc("Downtime Entry"),
	myTasks: () => route("my-tasks"),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<div class="flex items-center gap-1">
				<Button icon="lucide-chevron-left" :tooltip="__('Previous week')" @click="shift(-1)" />
				<Button :label="__('This week')" :disabled="offset === 0" @click="shift(0)" />
				<Button icon="lucide-chevron-right" :tooltip="__('Next week')" @click="shift(1)" />
			</div>
			<span class="text-sm text-ink-gray-5">{{ weekLabel }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-circle-pause" :label="__('Record downtime')" @click="open.downtime" />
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

			<div class="grid gap-4 lg:grid-cols-2">
				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="hasStages"
						:title="__('Units by factory stage')"
						:subtitle="__('Where each unit on the floor is now')"
						:data="stages"
						x="stage"
						y="units"
						:x-axis="{ type: 'category' }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-factory size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No units on the floor") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Units show here from Programming to Assembly.") }}</p>
					</div>
				</ChartCard>

				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="stageHours.length"
						:title="__('Hours per unit, by factory stage')"
						:subtitle="__('Average timesheet hours a unit takes at each stage, last 90 days')"
						:data="stageHours"
						x="stage"
						y="hours"
						:x-axis="{ type: 'category' }"
						:y-axis="{ format: hours }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-timer size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Timers started in My Tasks book time against each stage.") }}</p>
					</div>
				</ChartCard>
			</div>

			<div class="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Factory queue')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Factory queue") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Open Programming, Cut, Edge and Assembly tasks, in the order they start") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 4" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.queue.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Nothing waiting in the factory") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="t in data.queue" :key="t.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="open.task(t.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ __(t.type) }} · {{ t.project_name }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ t.assignees.length ? t.assignees.join(", ") : __("Not assigned") }}</span>
								</span>
								<Badge v-bind="tag(t)" />
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Workstations')">
					<div class="flex items-start justify-between gap-2 border-b border-outline-gray-1 p-4">
						<div>
							<h3 class="text-base-semibold text-ink-gray-9">{{ __("Workstations") }}</h3>
							<p class="text-sm text-ink-gray-5">{{ __("Status, and downtime in the week") }}</p>
						</div>
						<Button variant="ghost" icon-right="lucide-arrow-right" :label="__('All')" @click="open.workstations" />
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-8 rounded-4" />
					</div>
					<div v-else-if="!data.workstations.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-cog size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No workstations yet") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Add the saws, edge banders and drill in Setup → Manufacturing.") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="w in data.workstations" :key="w.name">
							<button type="button" class="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-surface-gray-1" @click="open.workstation(w.name)">
								<span class="min-w-0">
									<span class="block truncate text-sm text-ink-gray-8">{{ w.name }}</span>
									<span class="block truncate text-xs text-ink-gray-5"
										>{{ w.downtime ? __("{0} h down", [hours(w.downtime)]) : __("No downtime")
										}}<template v-if="w.last_reason"> · {{ w.last_reason }}</template></span
									>
								</span>
								<Badge :theme="STATUS[w.status] || 'gray'" :label="__(w.status)" />
							</button>
						</li>
					</ul>
				</section>
			</div>
		</div>
	</div>
</template>
