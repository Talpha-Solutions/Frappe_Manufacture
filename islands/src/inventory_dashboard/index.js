import { mountVueIsland } from "@framework/ui/island";

import InventoryDashboard from "./InventoryDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: InventoryDashboard });
