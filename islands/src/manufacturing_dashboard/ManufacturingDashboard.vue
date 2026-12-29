<script setup>
// Manufacturing dashboard, for the factory manager, in the Production Planner's layout: the week picked with
// capsules; the factory KPIs Fitzgerald ranked Very Important (output, labour and assembly productivity,
// manufacturing lead time, factory hours, downtime; waste and right first time once they're recorded) as cards;
// the floor as a board, a column per stage (Programming, Cut, Edge, Drill, Assembly) with its open tasks; and
// a side panel of the machines with their week from the planner. Reads fitzgerald_kitchens.api.manufacturing_dashboard.get.
import { computed, onMounted, ref, watch } from "vue";
import { Badge, Button, Skeleton, TabButtons } from "frappe-ui";

import { __, call, route } from "../desk.js";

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
watch(offset, load);
onMounted(load);

const weekOptions = [
	{ value: -1, label: __("Last week") },
	{ value: 0, label: __("This week") },
	{ value: 1, label: __("Next week") },
];
const short = (d) => (d ? m(d).format("ddd D MMM") : "");
const hours = (v) => window.format_number(v || 0, null, 1);
const weekLabel = computed(() => {
	const w = data.value?.week;
	return w ? `${m(w.from).format("D MMM")} – ${m(w.to).format("D MMM YYYY")}` : "";
});

// the KPI cards: a figure that isn't measured yet says why rather than showing 0
const cards = computed(() => {
	const c = data.value?.cards;
	const k = data.value?.kpis;
	if (!c || !k) return [];
	const rate = (v) => window.format_number(v, null, 2);
	return [
		{ title: __("Output"), value: k.output.total, caption: __("{0} kitchens, {1} wardrobes assembled in the week", [k.output.kitchens, k.output.wardrobes]) },
		k.labour.value === null
			? { title: __("Labour productivity"), missing: __("No data yet"), caption: __("Cabinets per factory hour: needs assembled units and timesheets") }
			: { title: __("Labour productivity"), value: rate(k.labour.value), caption: __("Cabinets per factory hour: {0} cabinets in {1} h", [k.labour.cabinets, hours(k.labour.hours)]) },
		k.assembly.value === null
			? { title: __("Assembly productivity"), missing: __("No data yet"), caption: __("Cabinets per person per day: needs assembled units and timesheets") }
			: { title: __("Assembly productivity"), value: hours(k.assembly.value), caption: __("{0} cabinets in {1} person-days", [k.assembly.cabinets, k.assembly.person_days]) },
		k.lead_time.days === null
			? { title: __("Manufacturing lead time"), missing: __("No data yet"), caption: __("Shows once a unit has gone from programmed to assembled") }
			: { title: __("Manufacturing lead time"), value: __("{0} days", [hours(k.lead_time.days)]), caption: __("Programmed to assembled, {0} units", [k.lead_time.units]) },
		{
			title: __("Factory hours"),
			value: hours(c.factory_hours),
			caption: c.factory_hours_live ? __("Submitted, plus {0} h live or draft", [hours(c.factory_hours_live)]) : __("Timers on factory stages, in the week"),
		},
		c.downtime === null
			? { title: __("Machine downtime"), missing: __("Not configured"), caption: __("Add workstations to record downtime") }
			: { title: __("Machine downtime"), value: hours(c.downtime), caption: __("Hours recorded in the week") },
		{ title: __("Material waste"), missing: __("Not recorded yet"), caption: __("Board waste isn't recorded in the system yet") },
		{ title: __("Right first time"), missing: __("Not recorded yet"), caption: __("Defects and missing items aren't recorded yet") },
	];
});

const board = computed(() => data.value?.board || []);
const machinesByType = computed(() => {
	const groups = {};
	for (const w of data.value?.machines || []) (groups[w.type] ||= []).push(w);
	return Object.entries(groups);
});
const stageHours = computed(() => (data.value?.stage_hours || []).filter((s) => s.units));
const maxStageHours = computed(() => Math.max(...stageHours.value.map((s) => s.hours || 0), 1));

const STATUS = { Production: "green", Idle: "gray", Setup: "blue", Off: "gray", Problem: "red", Maintenance: "amber" };
function tag(t) {
	if (t.days_late) return { theme: "red", label: t.days_late === 1 ? __("1 day late") : __("{0} days late", [t.days_late]) };
	if (t.status === "Working") return { theme: "blue", label: __("In progress") };
	return { theme: "gray", label: t.start ? short(t.start) : __("Not scheduled") };
}
const loadPct = (w) => (w.capacity ? Math.min(100, Math.round((100 * w.jobs) / w.capacity)) : 0);

const open = {
	task: (name) => route("Form", "Task", name),
	unit: (t) => (t.unit_name ? route("Form", "Unit", t.unit_name) : route("Form", "Project", t.project)),
	workstation: (name) => route("Form", "Workstation", name),
	planner: () => route("production-planner"),
	downtime: () => window.frappe.new_doc("Downtime Entry"),
	myTasks: () => route("my-tasks"),
};
</script>

<template>
	<div class="flex h-full flex-col bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<TabButtons v-model="offset" :options="weekOptions" />
			<span class="text-sm text-ink-gray-6">{{ weekLabel }}</span>
			<div class="ml-auto flex flex-wrap gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-circle-pause" :label="__('Record downtime')" @click="open.downtime" />
				<Button icon-left="lucide-calendar-range" :label="__('Production Planner')" @click="open.planner" />
				<Button variant="solid" icon-left="lucide-clipboard-check" :label="__('My Tasks')" @click="open.myTasks" />
			</div>
		</div>

		<div class="flex min-h-0 flex-1 flex-col overflow-y-auto">
			<!-- the KPIs -->
			<div class="grid grid-cols-1 gap-3 px-4 pt-4 sm:grid-cols-2 sm:px-6 lg:grid-cols-4">
				<template v-if="loading">
					<Skeleton v-for="i in 8" :key="i" class="h-24 rounded-7" />
				</template>
				<div v-for="c in cards" v-else :key="c.title" class="rounded-7 border border-outline-gray-2 bg-surface-white p-3 shadow-sm">
					<div class="flex items-center justify-between gap-2">
						<span class="truncate text-sm text-ink-gray-6">{{ c.title }}</span>
						<Badge v-if="c.missing" theme="gray" :label="c.missing" />
					</div>
					<div class="mt-1 text-2xl-semibold" :class="c.missing ? 'text-ink-gray-4' : 'text-ink-gray-9'">{{ c.missing ? "—" : c.value }}</div>
					<div class="mt-1 truncate text-xs text-ink-gray-5" :title="c.caption">{{ c.caption }}</div>
				</div>
			</div>

			<div class="flex min-h-0 flex-1 gap-4 p-4 sm:px-6">
				<!-- the floor: a column per stage with its open tasks -->
				<div class="flex min-w-0 flex-1 gap-3 overflow-x-auto pb-2">
					<section v-for="col in board" :key="col.stage" class="flex w-64 shrink-0 flex-col rounded-7 border border-outline-gray-2 bg-surface-gray-1">
						<header class="flex items-center justify-between gap-2 border-b border-outline-gray-2 p-3">
							<span class="text-base-semibold text-ink-gray-9">{{ __(col.stage) }}</span>
							<span class="flex gap-1">
								<Badge v-if="col.late" theme="red" :label="__('{0} late', [col.late])" />
								<Badge v-if="col.working" theme="blue" :label="__('{0} on', [col.working])" />
								<Badge theme="gray" :label="String(col.tasks.length)" />
							</span>
						</header>
						<div class="flex-1 space-y-2 overflow-y-auto p-2">
							<template v-if="loading">
								<Skeleton v-for="i in 2" :key="i" class="h-20 rounded-5" />
							</template>
							<div
								v-for="t in col.tasks"
								v-else
								:key="t.task"
								class="cursor-pointer rounded-5 border bg-surface-white p-2.5 shadow-sm hover:border-outline-gray-3"
								:class="t.days_late ? 'border-outline-red-2' : 'border-outline-gray-2'"
								@click="open.task(t.task)"
							>
								<div class="flex items-start justify-between gap-2">
									<button type="button" class="truncate text-left text-base-medium text-ink-gray-9 hover:underline" @click.stop="open.unit(t)">
										{{ t.unit ? `${__("Unit")} ${t.unit}` : t.project_name }} · {{ __(t.fitted_unit || "") }}
									</button>
									<Badge v-bind="tag(t)" />
								</div>
								<div class="truncate text-sm text-ink-gray-5">{{ t.plan_name || __("No plan") }}</div>
								<div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-gray-6">
									<span v-if="t.machine" class="flex items-center gap-1"><span class="lucide-cog size-3" aria-hidden="true" />{{ t.machine }}</span>
									<span v-else-if="col.stage !== 'Programming'" class="text-ink-amber-4">{{ __("No machine") }}</span>
									<span class="truncate">{{ t.assignees.length ? t.assignees.join(", ") : __("Not assigned") }}</span>
								</div>
							</div>
							<p v-if="!loading && !col.tasks.length" class="py-6 text-center text-xs text-ink-gray-4">{{ __("Nothing waiting") }}</p>
						</div>
					</section>
				</div>

				<!-- the machines' week, and the labour per stage -->
				<aside class="flex w-80 shrink-0 flex-col gap-3">
					<section class="rounded-7 border border-outline-gray-2 bg-surface-gray-1">
						<header class="flex items-center justify-between border-b border-outline-gray-2 p-3">
							<div>
								<div class="text-base-semibold text-ink-gray-9">{{ __("Machines this week") }}</div>
								<div class="text-xs text-ink-gray-5">{{ __("Jobs planned in the Production Planner") }}</div>
							</div>
							<Button variant="ghost" icon-right="lucide-arrow-right" :label="__('Plan')" @click="open.planner" />
						</header>
						<div class="space-y-3 p-2">
							<div v-for="[type, machines] in machinesByType" :key="type">
								<div class="px-1 pb-1 text-xs font-medium uppercase text-ink-gray-5">{{ __(type) }}</div>
								<button
									v-for="w in machines"
									:key="w.name"
									type="button"
									class="mb-1.5 w-full rounded-5 border border-outline-gray-2 bg-surface-white p-2 text-left shadow-sm hover:border-outline-gray-3"
									@click="open.workstation(w.name)"
								>
									<div class="flex items-center justify-between gap-2">
										<span class="truncate text-sm text-ink-gray-8">{{ w.name }}</span>
										<Badge :theme="STATUS[w.status] || 'gray'" :label="__(w.status)" />
									</div>
									<div class="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface-gray-3">
										<div class="h-full rounded-full bg-surface-blue-5" :style="{ width: loadPct(w) + '%' }" />
									</div>
									<div class="mt-1 truncate text-xs text-ink-gray-5">
										{{ w.jobs ? __("{0} jobs: {1}", [w.jobs, w.units.join(", ")]) : __("Nothing planned") }}
									</div>
								</button>
							</div>
						</div>
					</section>

					<section class="rounded-7 border border-outline-gray-2 bg-surface-gray-1">
						<header class="border-b border-outline-gray-2 p-3">
							<div class="text-base-semibold text-ink-gray-9">{{ __("Hours per unit, by stage") }}</div>
							<div class="text-xs text-ink-gray-5">{{ __("Average timesheet hours a unit takes, last 90 days") }}</div>
						</header>
						<div class="space-y-2 p-3">
							<div v-for="s in stageHours" :key="s.stage">
								<div class="flex justify-between text-xs text-ink-gray-6">
									<span>{{ __(s.stage) }}</span><span>{{ hours(s.hours) }} h</span>
								</div>
								<div class="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-gray-3">
									<div class="h-full rounded-full bg-surface-violet-5" :style="{ width: Math.round((100 * s.hours) / maxStageHours) + '%' }" />
								</div>
							</div>
							<p v-if="!stageHours.length" class="py-4 text-center text-xs text-ink-gray-4">
								{{ __("Timers started in My Tasks book time against each stage.") }}
							</p>
						</div>
					</section>
				</aside>
			</div>
		</div>
	</div>
</template>
