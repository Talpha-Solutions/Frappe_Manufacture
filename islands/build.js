import { buildIslands } from "@framework/ui/vite/island";

await buildIslands({
	app: "fitzgerald_kitchens",
	root: import.meta.dirname,
	entries: {
		"fitzgerald_kitchens.unit_editor": "src/unit_editor/index.js",
	},
	production: process.argv.includes("--production"),
	watch: process.argv.includes("--watch"),
});
