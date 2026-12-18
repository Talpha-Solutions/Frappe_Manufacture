import { mountVueIsland } from "@framework/ui/island";

import OverviewDashboard from "./OverviewDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: OverviewDashboard });
