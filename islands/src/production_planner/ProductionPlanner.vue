<script setup>
// Production Planner: pick a workstation type (capsules), a period (Day, Week or a Range), and plan its open
// Job Cards onto its machines. The side panel lists the type's Job Cards (unit, fitted unit, pre-production
// plan, stage and delivery dates); each machine is a column of the jobs planned on it in the period, with its
// load. Drag a card onto a machine to plan it there (Day: on that day; Week or Range: on its own date if that's
// in the period, else the period's first working day); drag it back to the side panel to take it off its
// machine. Its stage task (and its people's ToDos) move with it. Reads and writes
// fitzgerald_kitchens.manufacturing.planner.
import { computed, onMounted, ref, watch } from "vue";
import { Badge, Button, DatePicker, Dialog, Select, TabButtons, TextInput } from "frappe-ui";

import { __, call, route } from "../desk.js";

const API = "fitzgerald_kitchens.manufacturing.planner.";
const m = window.moment;
const today = () => m().format("YYYY-MM-DD");

const type = ref(null);
const period = ref("Week");
const anchor = ref(today());
const rangeFrom = ref(today());
const rangeTo = ref(m().add(13, "days").format("YYYY-MM-DD"));
const show = ref("To plan");
const search = ref("");
const data = ref(null);
const loading = ref(false);
const dragging = ref(null);
const over = ref(null);

const bounds = computed(() => {
	if (period.value === "Day") return { start: anchor.value, end: anchor.value };
	if (period.value === "Week") {
		const monday = m(anchor.value).isoWeekday(1);
		return { start: monday.format("YYYY-MM-DD"), end: monday.clone().add(6, "days").format("YYYY-MM-DD") };
	}
	return { start: rangeFrom.value, end: rangeTo.value < rangeFrom.value ? rangeFrom.value : rangeTo.value };
});

async function load() {
	loading.value = true;
	try {
		data.value = await call(`${API}get_board`, { workstation_type: type.value, start: bounds.value.start, end: bounds.value.end });
		type.value = data.value.workstation_type;
	} finally {
		loading.value = false;
	}
}
watch([type, period, anchor, rangeFrom, rangeTo], load);
onMounted(load);

function step(dir) {
	if (period.value === "Day") {
		// to the next or previous weekday
		let d = m(anchor.value).add(dir, "days");
		while (d.isoWeekday() > 5) d = d.add(dir, "days");
		anchor.value = d.format("YYYY-MM-DD");
	} else if (period.value === "Week") {
		anchor.value = m(anchor.value).add(dir * 7, "days").format("YYYY-MM-DD");
	} else {
		const days = m(rangeTo.value).diff(m(rangeFrom.value), "days") + 1;
		rangeFrom.value = m(rangeFrom.value).add(dir * days, "days").format("YYYY-MM-DD");
		rangeTo.value = m(rangeTo.value).add(dir * days, "days").format("YYYY-MM-DD");
	}
}
function thisPeriod() {
	anchor.value = today();
}

const short = (d) => (d ? m(d).format("ddd D MMM") : "");
const periodLabel = computed(() => {
	const { start, end } = bounds.value;
	return start === end ? m(start).format("dddd D MMMM YYYY") : `${m(start).format("D MMM")} – ${m(end).format("D MMM YYYY")}`;
});

const typeOptions = computed(() =>
	(data.value?.types || []).map((t) => ({ value: t.workstation_type, label: t.to_plan ? `${__(t.workstation_type)} · ${t.to_plan}` : __(t.workstation_type) }))
);
const periodOptions = [
	{ value: "Day", label: __("Day") },
	{ value: "Week", label: __("Week") },
	{ value: "Range", label: __("Range") },
];
const showOptions = [
	{ value: "To plan", label: __("To plan") },
	{ value: "All", label: __("All") },
];

const sideJobs = computed(() => {
	const q = search.value.trim().toLowerCase();
	return (data.value?.jobs || []).filter((j) => {
		if (show.value === "To plan" && j.workstation) return false;
		if (!q) return true;
		return [j.name, j.unit, j.fitted_unit, j.plan, j.plan_name, j.project_name].some((v) => (v || "").toLowerCase().includes(q));
	});
});

// where a dropped job goes: its own date if that's in the period and not past, else the period's first working
// day from today on (null: the period is over, nothing can be planned in it)
function targetDay(job) {
	const days = (data.value?.days || []).filter((d) => d >= today());
	if (!days.length) return null;
	if (job.start && job.start >= days[0] && job.start <= days[days.length - 1]) return job.start;
	return days[0];
}

function onDragStart(job, event) {
	dragging.value = job;
	event.dataTransfer.effectAllowed = "move";
	event.dataTransfer.setData("text/plain", job.name);
}
function onDragEnd() {
	dragging.value = null;
	over.value = null;
}

// a drop on a machine's day slot plans the job on that day; on the column header, on its own day (if it's in the
// period and not past) or the period's first working day from today; on the side panel, off its machine
async function plan(workstation, day = null) {
	const job = dragging.value;
	onDragEnd();
	if (!job) return;
	if (day && day < today()) {
		window.frappe.show_alert({ message: __("That day has passed: plan from today on."), indicator: "orange" });
		return;
	}
	const start = day || (workstation ? targetDay(job) : job.start || bounds.value.start);
	if (!start) {
		window.frappe.show_alert({ message: __("This period is over: move to today or later to plan."), indicator: "orange" });
		return;
	}
	if ((job.workstation || "") === (workstation || "") && job.start === start) return;
	const res = await call(`${API}move_job`, { job_card: job.name, start, workstation: workstation || "" });
	window.frappe.show_alert({
		message: workstation
			? __("{0} planned on {1}, {2}", [`${job.unit || ""} ${__(job.fitted_unit || "")} · ${__(job.operation)}`, workstation, short(res.start)])
			: __("{0} taken off its machine", [job.name]),
		indicator: "green",
	});
	load();
}

// the job's next stage (Cut -> Edge -> Drill -> Assembly), planned from the same card: its machine (the only
// one already picked, e.g. the Skipper) and its day
const next = ref({ open: false, job: null, machine: "", date: "" });
function openNext(job) {
	const n = job.next;
	next.value = { open: true, job, machine: n.workstation || (n.machines.length === 1 ? n.machines[0] : ""), date: n.suggested || n.start || bounds.value.start };
}
const nextLabel = (job) => {
	const n = job.next;
	if (!n) return "";
	return n.workstation ? __("{0}: {1} · {2}", [__(n.operation), n.workstation, short(n.start)]) : __("{0}: not on a machine yet", [__(n.operation)]);
};
async function planNext({ close }) {
	const { job, machine, date } = next.value;
	if (!machine) return window.frappe.throw(__("Pick the {0} machine.", [__(job.next.operation)]));
	const res = await call(`${API}move_job`, { job_card: job.next.name, start: date, workstation: machine });
	window.frappe.show_alert({ message: __("{0} planned on {1}, {2}", [`${__(job.next.operation)} · ${job.unit ? `${__("Unit")} ${job.unit}` : job.project_name}`, machine, short(res.start)]), indicator: "green" });
	close();
	load();
}
const nextActions = [{ label: __("Plan it"), variant: "solid", onClick: planNext }];

// a machine's jobs by day: the ones starting that day, and the ones still running from an earlier day
const covers = (job, day) => job.start <= day && day <= (job.end || job.start);
const slot = (machine, day) => ({
	starts: machine.jobs.filter((j) => j.start === day || (j.start < day && day === (data.value?.days || [])[0] && covers(j, day))),
	running: machine.jobs.filter((j) => j.start < day && covers(j, day) && day !== (data.value?.days || [])[0]),
});
const slotOver = (machine, day) => machine.jobs.filter((j) => covers(j, day)).length > machine.capacity;
const overSlot = ref(null);

// how many working days the job takes on its machine
async function setLength(job, days) {
	if (days < 1 || days === job.days) return;
	await call(`${API}move_job`, { job_card: job.name, start: job.start < today() ? today() : job.start, workstation: job.workstation || "", days });
	load();
}

function goTo(job) {
	if (period.value === "Range") period.value = "Week";
	anchor.value = job.start;
}

const load_pct = (machine) => (machine.available_days ? Math.min(100, Math.round((100 * machine.job_days) / machine.available_days)) : 0);
const openJob = (job) => route("Form", "Job Card", job.name);
const openUnit = (job) => job.unit_name && route("Form", "Unit", job.unit_name);
</script>

<template>
	<div class="flex h-full flex-col bg-surface-base text-ink-gray-8">
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<TabButtons v-model="type" :options="typeOptions" />
			<div class="ml-auto flex flex-wrap items-center gap-2">
				<TabButtons v-model="period" :options="periodOptions" />
				<template v-if="period === 'Range'">
					<DatePicker v-model="rangeFrom" class="w-36" :placeholder="__('From')" />
					<DatePicker v-model="rangeTo" class="w-36" :placeholder="__('To')" />
				</template>
				<Button icon="lucide-chevron-left" :tooltip="__('Previous')" @click="step(-1)" />
				<Button v-if="period !== 'Range'" :label="period === 'Day' ? __('Today') : __('This week')" @click="thisPeriod" />
				<Button icon="lucide-chevron-right" :tooltip="__('Next')" @click="step(1)" />
				<span class="text-sm text-ink-gray-6">{{ periodLabel }}</span>
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="loading" @click="load" />
			</div>
		</div>

		<div class="flex min-h-0 flex-1">
			<!-- the type's Job Cards: drag one onto a machine; drop one here to take it off its machine -->
			<aside
				class="flex w-80 shrink-0 flex-col border-r border-outline-gray-1"
				:class="over === '' ? 'bg-surface-gray-2' : ''"
				@dragover.prevent="dragging && dragging.workstation && (over = '')"
				@dragleave="over = null"
				@drop.prevent="dragging && dragging.workstation && plan('')"
			>
				<div class="flex flex-col gap-2 border-b border-outline-gray-1 p-3">
					<div class="flex items-center justify-between">
						<span class="text-base-semibold text-ink-gray-9">{{ __("{0} jobs", [__(data?.types.find((t) => t.workstation_type === type)?.operation || type || "")]) }}</span>
						<TabButtons v-model="show" :options="showOptions" />
					</div>
					<TextInput v-model="search" :placeholder="__('Search unit, plan or job card')" />
				</div>
				<div class="flex-1 space-y-2 overflow-y-auto p-3">
					<div
						v-for="job in sideJobs"
						:key="job.name"
						draggable="true"
						class="cursor-grab rounded-5 border bg-surface-white p-2.5 shadow-sm hover:border-outline-gray-3"
						:class="job.out_of_order ? 'border-outline-red-2' : 'border-outline-gray-2'"
						@dragstart="onDragStart(job, $event)"
						@dragend="onDragEnd"
					>
						<div class="flex items-start justify-between gap-2">
							<button type="button" class="truncate text-left text-base-medium text-ink-gray-9 hover:underline" @click="openUnit(job)">
								{{ job.unit ? `${__("Unit")} ${job.unit}` : job.project_name }} · {{ __(job.fitted_unit || "") }}
							</button>
							<Badge :theme="job.workstation ? 'blue' : 'gray'" :label="job.workstation || __('To plan')" />
						</div>
						<div class="truncate text-sm text-ink-gray-5">{{ job.plan_name || job.plan || __("No plan") }}</div>
						<div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-gray-6">
							<span>{{ __(job.operation) }} · {{ short(job.start) || __("No date") }}</span>
							<span v-if="job.delivery_date">{{ __("Delivery {0}", [short(job.delivery_date)]) }}</span>
							<button type="button" class="text-ink-gray-5 hover:underline" @click="openJob(job)">{{ job.name }}</button>
						</div>
						<div v-if="job.out_of_order" class="mt-1 text-xs text-ink-red-4">⚠ {{ job.out_of_order }}</div>
						<div v-if="job.next" class="mt-2 flex items-center justify-between gap-2 border-t border-outline-gray-1 pt-2">
							<span class="truncate text-xs text-ink-gray-5">{{ nextLabel(job) }}</span>
							<Button size="sm" variant="ghost" icon-right="lucide-arrow-right" :label="__('Plan {0}', [__(job.next.operation)])" @click.stop="openNext(job)" />
						</div>
					</div>
					<p v-if="!sideJobs.length && !loading" class="py-8 text-center text-sm text-ink-gray-5">
						{{ show === "To plan" ? __("Nothing to plan for this type.") : __("No open Job Cards for this type.") }}
					</p>
				</div>
			</aside>

			<!-- a column per machine: the jobs planned on it in the period -->
			<div class="flex min-w-0 flex-1 gap-3 overflow-x-auto p-4">
				<section
					v-for="machine in data?.machines || []"
					:key="machine.name"
					class="flex w-72 shrink-0 flex-col rounded-7 border bg-surface-gray-1"
					:class="over === machine.name ? 'border-outline-blue-2 bg-surface-blue-1' : 'border-outline-gray-2'"
					@dragover.prevent="dragging && (over = machine.name)"
					@dragleave="over === machine.name && (over = null)"
					@drop.prevent="plan(machine.name)"
				>
					<header class="border-b border-outline-gray-2 p-3">
						<div class="flex items-center justify-between gap-2">
							<button type="button" class="truncate text-base-semibold text-ink-gray-9 hover:underline" @click="route('Form', 'Workstation', machine.name)">
								{{ machine.name }}
							</button>
							<Badge :theme="machine.over ? 'red' : 'gray'" :label="__('cap {0}', [machine.capacity])" />
						</div>
						<div class="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-gray-3">
							<div class="h-full rounded-full" :class="machine.over ? 'bg-surface-red-5' : 'bg-surface-blue-5'" :style="{ width: load_pct(machine) + '%' }" />
						</div>
						<div class="mt-1 text-xs text-ink-gray-5">
							{{ __("{0} jobs · {1} of {2} job-days", [machine.jobs.length, machine.job_days, machine.available_days]) }}
							<span v-if="machine.over" class="text-ink-red-4"> · {{ __("over capacity") }}</span>
						</div>
					</header>
					<div class="flex-1 overflow-y-auto p-2">
						<!-- a slot per working day: drop on it to plan the job that day -->
						<div
							v-for="day in data.days"
							:key="day"
							class="mb-2 rounded-5 border border-dashed p-1.5"
							:class="[
								overSlot === machine.name + day ? 'border-outline-blue-3 bg-surface-blue-2' : slotOver(machine, day) ? 'border-outline-red-2 bg-surface-red-1' : 'border-outline-gray-2',
								day < today() ? 'opacity-60' : '',
							]"
							@dragover.prevent.stop="dragging && day >= today() && (overSlot = machine.name + day)"
							@dragleave.stop="overSlot === machine.name + day && (overSlot = null)"
							@drop.prevent.stop="overSlot = null; plan(machine.name, day)"
						>
							<div class="flex items-center justify-between px-1 pb-1 text-xs" :class="day === today() ? 'text-ink-blue-4' : 'text-ink-gray-5'">
								<span>{{ short(day) }}</span>
								<span v-if="slotOver(machine, day)" class="text-ink-red-4">{{ __("over capacity") }}</span>
							</div>
							<div
								v-for="job in slot(machine, day).starts"
								:key="job.name"
								draggable="true"
								class="mb-1.5 cursor-grab rounded-5 border bg-surface-white p-2 shadow-sm"
								:class="job.out_of_order ? 'border-outline-red-2' : 'border-outline-gray-2'"
								@dragstart="onDragStart(job, $event)"
								@dragend="onDragEnd"
								@click="openJob(job)"
							>
								<div class="flex items-center justify-between gap-2">
									<span class="truncate text-base-medium text-ink-gray-9">
										{{ job.unit ? `${__("Unit")} ${job.unit}` : job.project_name }} · {{ __(job.fitted_unit || "") }}
									</span>
									<!-- its length in working days -->
									<span class="flex shrink-0 items-center gap-0.5" @click.stop>
										<Button size="sm" variant="ghost" icon="lucide-minus" :disabled="job.days <= 1" :tooltip="__('A day shorter')" @click="setLength(job, job.days - 1)" />
										<span class="text-xs text-ink-gray-6">{{ job.days === 1 ? __("1 day") : __("{0} days", [job.days]) }}</span>
										<Button size="sm" variant="ghost" icon="lucide-plus" :tooltip="__('A day longer')" @click="setLength(job, job.days + 1)" />
									</span>
								</div>
								<div class="truncate text-xs text-ink-gray-5">
									{{ job.plan_name || job.plan }} · {{ job.name }}<template v-if="job.end && job.end !== job.start"> · {{ __("to {0}", [short(job.end)]) }}</template>
								</div>
								<div v-if="job.out_of_order" class="mt-1 text-xs text-ink-red-4">⚠ {{ job.out_of_order }}</div>
								<div v-if="job.next" class="mt-2 flex items-center justify-between gap-2 border-t border-outline-gray-1 pt-2">
									<span class="truncate text-xs text-ink-gray-5">{{ nextLabel(job) }}</span>
									<Button size="sm" variant="ghost" icon-right="lucide-arrow-right" :label="__('Plan {0}', [__(job.next.operation)])" @click.stop="openNext(job)" />
								</div>
							</div>
							<!-- still running from an earlier day -->
							<div
								v-for="job in slot(machine, day).running"
								:key="job.name + day"
								class="mb-1.5 truncate rounded-4 bg-surface-gray-2 px-2 py-1 text-xs text-ink-gray-6"
							>
								↳ {{ job.unit ? `${__("Unit")} ${job.unit}` : job.project_name }} · {{ __(job.fitted_unit || "") }} {{ __("(continued)") }}
							</div>
							<div v-if="!slot(machine, day).starts.length && !slot(machine, day).running.length" class="px-1 py-1 text-xs text-ink-gray-4">
								{{ dragging && day >= today() ? __("Drop to plan it this day") : "" }}
							</div>
						</div>
						<div v-if="machine.elsewhere.length" class="border-t border-outline-gray-2 pt-2">
							<div class="px-1 pb-1 text-xs text-ink-gray-5">{{ __("Also on this machine") }}</div>
							<button
								v-for="job in machine.elsewhere.slice(0, 6)"
								:key="job.name"
								type="button"
								class="flex w-full items-center justify-between gap-2 rounded-4 px-2 py-1 text-left text-xs text-ink-gray-6 hover:bg-surface-gray-2"
								:title="__('Show its week')"
								@click="goTo(job)"
							>
								<span class="truncate">{{ job.unit ? `${__("Unit")} ${job.unit}` : job.project_name }} · {{ __(job.operation) }}</span>
								<span class="shrink-0">{{ short(job.start) }}</span>
							</button>
							<div v-if="machine.elsewhere.length > 6" class="px-2 text-xs text-ink-gray-4">{{ __("and {0} more", [machine.elsewhere.length - 6]) }}</div>
						</div>
					</div>
				</section>
				<p v-if="data && !data.machines.length" class="m-auto text-sm text-ink-gray-5">{{ __("No workstations of this type.") }}</p>
			</div>
		</div>

		<Dialog
			v-model:open="next.open"
			:title="next.job ? __('Plan {0} for {1}', [__(next.job.next.operation), next.job.unit ? `${__('Unit')} ${next.job.unit} · ${__(next.job.fitted_unit || '')}` : next.job.project_name]) : ''"
			:message="next.job ? __('After {0} ({1}), {2}.', [__(next.job.operation), next.job.workstation || __('not on a machine'), short(next.job.end || next.job.start)]) : ''"
			:actions="nextActions"
		>
			<div v-if="next.job" class="flex flex-col gap-3">
				<Select
					v-model="next.machine"
					:label="__('Machine')"
					:options="next.job.next.machines.map((name) => ({ label: name, value: name }))"
					:placeholder="__('Pick a {0}', [__(next.job.next.workstation_type)])"
				/>
				<DatePicker v-model="next.date" :label="__('Day')" />
			</div>
		</Dialog>
	</div>
</template>
