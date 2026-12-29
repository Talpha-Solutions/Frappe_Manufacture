import { mountVueIsland } from "@framework/ui/island";

import ProductionPlanner from "./ProductionPlanner.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: ProductionPlanner });
