<script setup>
// Pre Production dashboard: what stops each plan being ready for production. Theo's pre-production KPIs
// (production readiness of the units delivering soon, pre-production lead time), spec sheets to sign off, house
// or apartment types to draw, manifest lines still without an Item, final drawings due (soonest delivery
// first) and units not yet set up as projects. Reads fitzgerald_kitchens.api.pre_production_dashboard.get.
import { computed, onMounted, ref } from "vue";
import { Badge, Button, Skeleton } from "frappe-ui";
import { BarChart, ChartCard, NumberCard } from "frappe-ui/charts";

import { __, call, notMeasured, route } from "../desk.js";

const m = window.moment;
const data = ref(null);
const loading = ref(true);
const refreshing = ref(false);

async function load() {
	refreshing.value = true;
	try {
		data.value = await call("fitzgerald_kitchens.api.pre_production_dashboard.get");
	} finally {
		loading.value = false;
		refreshing.value = false;
	}
}

const day = (d) => m(d).format("D MMM YYYY");
const ago = (d) => m(d).fromNow();

const cards = computed(() => {
	const c = data.value?.cards;
	const k = data.value?.kpis;
	if (!c || !k) return [];
	const r = k.readiness;
	// the why behind a readiness short of 100%: units missing a signed spec, their final drawing, or with lines to map
	const short = [
		r.unsigned && __("{0} spec unsigned", [r.unsigned]),
		r.no_drawing && __("{0} no final drawing", [r.no_drawing]),
		r.blocked && __("{0} with lines to map", [r.blocked]),
	].filter(Boolean);
	return [
		r.pct === null
			? { title: __("Production readiness"), ...notMeasured(__("No data")), caption: __("Shows once units go on site within {0} weeks", [r.weeks]) }
			: {
					title: __("Production readiness"),
					value: r.pct,
					format: (v) => `${v}%`,
					caption: __("{0} of {1} units on site within {2} weeks are ready", [r.ready, r.units, r.weeks]) + (short.length ? ` · ${short.join(", ")}` : ""),
			  },
		k.lead_time.days === null
			? { title: __("Pre-production lead time"), ...notMeasured(__("No data")), caption: __("Shows once a unit has gone from survey to programmed") }
			: {
					title: __("Pre-production lead time"),
					value: k.lead_time.days,
					format: (v) => __("{0} days", [window.format_number(v, null, 1)]),
					caption: __("Survey to programmed, average of {0} units, last {1} days", [k.lead_time.units, k.days]),
			  },
		{
			title: __("Specs awaiting sign-off"),
			value: c.specs_unsigned,
			caption: c.specs ? __("{0} of {1} spec sheets not signed", [c.specs_unsigned, c.specs]) : __("No spec sheets yet"),
		},
		{
			title: __("Types without a drawing"),
			value: c.types_undrawn,
			caption: c.types ? __("{0} of {1} house or apartment types", [c.types_undrawn, c.types]) : __("No types yet"),
		},
		{
			title: __("Lines blocking production"),
			value: c.blocking_lines,
			caption: c.forecast_lines
				? __("Plus {0} forecast lines on type manifests", [c.forecast_lines])
				: c.blocking_lines
				? __("On {0} units' final manifests", [c.blocking_manifests])
				: __("Every final manifest line has an Item"),
		},
		{
			title: __("Final drawings due"),
			value: c.awaiting_final,
			caption: c.final_due_soon
				? __("{0} deliver within {1} weeks", [c.final_due_soon, data.value.final_weeks])
				: __("Units still on their type's drawing"),
		},
		{
			title: __("Units without projects"),
			value: c.no_project,
			caption: c.no_project ? __("Create them from the plan's units") : __("Every unit has its projects"),
		},
		{ title: __("Units in plans"), value: c.units, caption: __("Across the plans still in progress") },
	];
});

const status = computed(() => (data.value?.unit_status || []).map((s) => ({ status: __(s.status), units: s.units })));
const hasUnits = computed(() => status.value.some((s) => s.units));

// "3 / 4": green when all done, orange when some, grey when there's nothing to count
function progress(done, total) {
	if (!total) return { theme: "gray", label: "–" };
	return { theme: done >= total ? "green" : done ? "orange" : "red", label: `${done} / ${total}` };
}
function dueTag(u) {
	if (u.days === null || u.days === undefined) return { theme: "gray", label: __("No delivery date") };
	if (u.days < 0) return { theme: "red", label: __("Delivery passed") };
	if (u.days <= 14) return { theme: "red", label: __("Delivers in {0} days", [u.days]) };
	if (u.days <= 7 * data.value.final_weeks) return { theme: "orange", label: __("Delivers in {0} weeks", [Math.ceil(u.days / 7)]) };
	return { theme: "gray", label: __("Delivers {0}", [day(u.delivery_date)]) };
}

const open = {
	plan: (name) => route("Form", "Pre Production Plan", name),
	plans: () => route("List", "Pre Production Plan"),
	spec: (name) => route("Form", "Spec Sheet", name),
	type: (name) => route("Form", "Unit Type", name),
	unit: (name) => route("Form", "Unit", name),
	manifest: (name) => route("Form", "Pre Production Manifest", name),
	job: (name) => route("Form", "Cabinet Vision Job", name),
	newPlan: () => window.frappe.new_doc("Pre Production Plan"),
};

onMounted(load);
</script>

<template>
	<div class="flex h-full flex-col overflow-y-auto bg-surface-base text-ink-gray-8">
		<!-- toolbar -->
		<div class="sticky top-0 z-20 flex flex-wrap items-center gap-3 border-b border-outline-gray-1 bg-surface-base px-4 py-3 sm:px-6">
			<span class="text-sm text-ink-gray-5">{{ __("Plans still in progress: a plan is done when every unit is delivered") }}</span>
			<div class="ml-auto flex gap-2">
				<Button icon="lucide-refresh-cw" :tooltip="__('Refresh')" :loading="refreshing" @click="load" />
				<Button icon-left="lucide-clipboard-list" :label="__('All plans')" @click="open.plans" />
				<Button variant="solid" icon-left="lucide-plus" :label="__('New plan')" @click="open.newPlan" />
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

			<!-- plan readiness; units by status -->
			<div class="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Plan readiness')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Plan readiness") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("What each plan still needs before its units go to production") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.plans.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-clipboard-list size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No plans in progress") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Start one with New plan.") }}</p>
					</div>
					<div v-else class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="text-left text-xs text-ink-gray-5">
									<th class="px-4 py-2 font-normal">{{ __("Plan") }}</th>
									<th class="px-2 py-2 text-right font-normal">{{ __("Units") }}</th>
									<th class="px-2 py-2 font-normal">{{ __("Specs signed") }}</th>
									<th class="px-2 py-2 font-normal">{{ __("Types drawn") }}</th>
									<th class="px-2 py-2 text-right font-normal" :title="__('Blocking production / forecast')">{{ __("Lines open") }}</th>
									<th class="px-2 py-2 font-normal">{{ __("Final drawings") }}</th>
									<th class="px-4 py-2 font-normal">{{ __("Projects") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-outline-gray-1">
								<tr v-for="p in data.plans" :key="p.name" class="cursor-pointer hover:bg-surface-gray-1" @click="open.plan(p.name)">
									<td class="max-w-0 px-4 py-2.5">
										<span class="block truncate text-base-medium text-ink-gray-9">{{ p.title }}</span>
										<span class="block truncate text-xs text-ink-gray-5">{{ p.name }}<template v-if="p.party"> · {{ p.party }}</template></span>
									</td>
									<td class="px-2 py-2.5 text-right tabular-nums text-ink-gray-7">{{ p.units }}</td>
									<td class="px-2 py-2.5"><Badge v-bind="progress(p.specs_signed, p.specs)" /></td>
									<td class="px-2 py-2.5"><Badge v-bind="progress(p.types_drawn, p.types)" /></td>
									<td class="px-2 py-2.5 text-right tabular-nums text-ink-gray-5">
										<span :class="p.blocking_lines ? 'text-ink-red-4' : ''">{{ p.blocking_lines || "–" }}</span> /
										<span :class="p.forecast_lines ? 'text-ink-amber-4' : ''">{{ p.forecast_lines || "–" }}</span>
									</td>
									<td class="px-2 py-2.5"><Badge v-bind="progress(p.final_drawings, p.units)" /></td>
									<td class="px-4 py-2.5"><Badge v-bind="progress(p.projects, p.units)" /></td>
								</tr>
							</tbody>
						</table>
					</div>
				</section>

				<Skeleton v-if="loading" class="h-80 rounded-7" />
				<ChartCard v-else class="h-80">
					<BarChart
						v-if="hasUnits"
						:title="__('Units by status')"
						:subtitle="__('Units in the plans still in progress')"
						:data="status"
						x="status"
						y="units"
						:x-axis="{ type: 'category' }"
					/>
					<div v-else class="flex h-full flex-col items-center justify-center gap-2 text-center">
						<span class="lucide-house size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-base-medium text-ink-gray-7">{{ __("No units yet") }}</p>
						<p class="text-sm text-ink-gray-5">{{ __("Units come from the schedule of accommodation.") }}</p>
					</div>
				</ChartCard>
			</div>

			<!-- the to-do lists: sign off, draw, resolve lines, final drawings -->
			<div class="grid items-start gap-4 lg:grid-cols-2">
				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Specs to sign off')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Specs to sign off") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Spec sheets the client hasn't signed yet, oldest first") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.specs_to_sign.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-file-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Every spec sheet is signed off") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="s in data.specs_to_sign" :key="s.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="open.spec(s.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ s.spec_name || s.name }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ s.name }} · {{ __("revision {0}", [s.revision || 1]) }}</span>
								</span>
								<span class="text-right text-sm text-ink-gray-5">{{ __("changed {0}", [ago(s.since)]) }}</span>
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Types to draw')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Types to draw") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("House or apartment types with no Cabinet Vision drawing imported") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.types_to_draw.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-pencil-ruler size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Every type has its drawing") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="t in data.types_to_draw" :key="t.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="open.type(t.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ t.type }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ t.plan }}</span>
								</span>
								<Badge :theme="t.spec_sheet ? 'gray' : 'orange'" :label="t.spec_sheet ? __('Spec set') : __('No spec sheet')" />
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Lines to resolve')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Lines to resolve") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Manifest lines still without an Item: map them on the Cabinet Vision job") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.lines.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-circle-check size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Every manifest line has an Item") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="l in data.lines" :key="l.manifest">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="l.job ? open.job(l.job) : open.manifest(l.manifest)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9"
										>{{ l.manifest }} · {{ l.blocking ? __("unit's final manifest") : __("type forecast") }} · {{ __(l.project_type || "") }}</span
									>
									<span class="block truncate text-sm text-ink-gray-5">{{ l.examples.join(", ") }}</span>
								</span>
								<Badge
									:theme="l.blocking ? 'red' : 'orange'"
									:label="(l.blocking ? __('Blocking') : __('Forecast')) + ' · ' + (l.lines === 1 ? __('1 line') : __('{0} lines', [l.lines]))"
								/>
							</button>
						</li>
					</ul>
				</section>

				<section class="rounded-7 border border-outline-gray-2 bg-surface-base" :aria-label="__('Final drawings due')">
					<div class="border-b border-outline-gray-1 p-4">
						<h3 class="text-base-semibold text-ink-gray-9">{{ __("Final drawings due") }}</h3>
						<p class="text-sm text-ink-gray-5">{{ __("Units still on their type's drawing, soonest delivery first") }}</p>
					</div>
					<div v-if="loading" class="flex flex-col gap-3 p-4">
						<Skeleton v-for="i in 3" :key="i" class="h-10 rounded-4" />
					</div>
					<div v-else-if="!data.final_due.length" class="flex flex-col items-center gap-2 py-10 text-center">
						<span class="lucide-ruler size-8 text-ink-gray-4" aria-hidden="true" />
						<p class="text-sm text-ink-gray-5">{{ __("Every unit has its final drawing") }}</p>
					</div>
					<ul v-else class="divide-y divide-outline-gray-1">
						<li v-for="u in data.final_due" :key="u.name">
							<button
								type="button"
								class="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left hover:bg-surface-gray-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
								@click="open.unit(u.name)"
							>
								<span class="min-w-0">
									<span class="block truncate text-base-medium text-ink-gray-9">{{ __("Unit {0}", [u.number || u.name]) }} · {{ u.type }}</span>
									<span class="block truncate text-sm text-ink-gray-5">{{ u.plan }}</span>
								</span>
								<Badge v-bind="dueTag(u)" />
							</button>
						</li>
					</ul>
				</section>
			</div>
		</div>
	</div>
</template>
