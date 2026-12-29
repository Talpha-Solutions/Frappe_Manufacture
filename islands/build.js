import { buildIslands } from "@framework/ui/vite/island";

await buildIslands({
	app: "fitzgerald_kitchens",
	root: import.meta.dirname,
	entries: {
		"fitzgerald_kitchens.unit_editor": "src/unit_editor/index.js",
		"fitzgerald_kitchens.pre_production_dashboard": "src/pre_production_dashboard/index.js",
		"fitzgerald_kitchens.procurement_dashboard": "src/procurement_dashboard/index.js",
		"fitzgerald_kitchens.planning_dashboard": "src/planning_dashboard/index.js",
		"fitzgerald_kitchens.delivery_dashboard": "src/delivery_dashboard/index.js",
		"fitzgerald_kitchens.manufacturing_dashboard": "src/manufacturing_dashboard/index.js",
		"fitzgerald_kitchens.inventory_dashboard": "src/inventory_dashboard/index.js",
		"fitzgerald_kitchens.overview_dashboard": "src/overview_dashboard/index.js",
		"fitzgerald_kitchens.production_planner": "src/production_planner/index.js",
	},
	production: process.argv.includes("--production"),
	watch: process.argv.includes("--watch"),
});
