import { mountVueIsland } from "@framework/ui/island";

import UnitEditor from "./UnitEditor.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: UnitEditor });
