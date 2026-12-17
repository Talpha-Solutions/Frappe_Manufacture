import { mountVueIsland } from "@framework/ui/island";

import PreProductionDashboard from "./PreProductionDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: PreProductionDashboard });
