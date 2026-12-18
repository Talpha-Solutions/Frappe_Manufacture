import { mountVueIsland } from "@framework/ui/island";

import DeliveryDashboard from "./DeliveryDashboard.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: DeliveryDashboard });
