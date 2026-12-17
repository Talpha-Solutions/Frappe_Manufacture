import { mountVueIsland } from "@framework/ui/island";

import ProcurementDashboard from "./ProcurementDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: ProcurementDashboard });
