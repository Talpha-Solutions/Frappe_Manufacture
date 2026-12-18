import { mountVueIsland } from "@framework/ui/island";

import ManufacturingDashboard from "./ManufacturingDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: ManufacturingDashboard });
