import { mountVueIsland } from "@framework/ui/island";

import PlanningDashboard from "./PlanningDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: PlanningDashboard });
