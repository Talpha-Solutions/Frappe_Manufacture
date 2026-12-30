app_name = "fitzgerald_kitchens"
app_title = "fitzgerald_kitchens"
app_publisher = "talpha solutions"
app_description = "kitchen app"
app_email = "prageeth@talphasolutions.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page; its rail is the Dock record in
# dock/fitzgerald_kitchens
add_to_apps_screen = [
	{
		"name": "fitzgerald_kitchens",
		"logo": "/assets/fitzgerald_kitchens/images/fitzgerald-kitchens-logo.svg",
		"title": "Fitzgerald Kitchens",
		"route": "/desk/overview-dashboard",
		"has_permission": "fitzgerald_kitchens.check_app_permission",
		"sequence_id": 3,
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/fitzgerald_kitchens/css/fitzgerald_kitchens.css"
app_include_js = [
	"/assets/fitzgerald_kitchens/js/project_sidebar.js",
	# the phone-friendly "material used" form (My Tasks, the Assembly scan page)
	"/assets/fitzgerald_kitchens/js/material_sheet.js",
]

# include js, css files in header of web template
web_include_css = "/assets/fitzgerald_kitchens/css/portal_sidebar.css"
web_include_js = "/assets/fitzgerald_kitchens/js/portal_tracker_state.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "fitzgerald_kitchens/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
page_js = {"my-tasks": "public/js/task_camera.js"}

# include js in doctype views
doctype_js = {
	"Project": "public/js/project.js",
	"Task": ["public/js/task_camera.js", "public/js/task.js"],
	"Project Template": "public/js/project_template.js",
	"BOM Cost Calculator": "public/js/bom_cost_configurator.bundle.js",
	"Production Plan": "public/js/production_plan.js",
	"Projects Settings": "public/js/projects_settings.js",
}
doctype_list_js = {
	"Development Stage": "fitzgerald_kitchens/doctype/development_stage/development_stage_list.js",
	"BOM Cost Calculator": "fitzgerald_kitchens/doctype/bom_cost_calculator/bom_cost_calculator_list.js",
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk: the dock (-soft) and sidebar header (-duotone) icons of the app's modules
app_include_icons = ["/assets/fitzgerald_kitchens/icons/module-icons.svg"]

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Portal sidebar on all customer/supplier portal routes
# ------------------
update_website_context = [
	"fitzgerald_kitchens.website.portal_context.update_website_context",
]

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
	# the Tender Document print format
	"methods": ["fitzgerald_kitchens.fitzgerald_kitchens.doctype.pre_production_plan.pre_production_plan_print.get_tender_document"],
}

# Installation
# ------------

# before_install = "fitzgerald_kitchens.install.before_install"
before_migrate = "fitzgerald_kitchens.migrate.before_migrate"
after_install = "fitzgerald_kitchens.setup.install.after_install"
after_migrate = [
	"fitzgerald_kitchens.migrate.after_migrate",
	"fitzgerald_kitchens.setup.install.after_install",
]

# Uninstallation
# ------------

# before_uninstall = "fitzgerald_kitchens.uninstall.before_uninstall"
# after_uninstall = "fitzgerald_kitchens.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "fitzgerald_kitchens.utils.before_app_install"
# after_app_install = "fitzgerald_kitchens.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "fitzgerald_kitchens.utils.before_app_uninstall"
# after_app_uninstall = "fitzgerald_kitchens.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "fitzgerald_kitchens.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Project": {
		"before_insert": "fitzgerald_kitchens.setup.project_naming.apply_project_naming_series",
	},
	"Projects Settings": {
		"validate": "fitzgerald_kitchens.setup.projects_settings_fields.validate_projects_settings",
	},
	"Stock Entry": {
		"before_submit": "fitzgerald_kitchens.fitzgerald_kitchens.page.task_scan.despatch_material_request.validate_despatch_stock_entry_before_submit",
	},
	"File": {
		# a Cabinet Vision export attached to a task that needs the unit's drawing becomes the unit's drawing
		"after_insert": "fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion.on_file_upload",
	},
	"Project Template": {
		# each task row's Roles are real roles
		"validate": "fitzgerald_kitchens.setup.task_assignment.validate_template_roles",
	},
	"User": {
		# given a task role (Saw Operator, Fitter...), a user gets its open tasks; taken away, their ToDos for it go
		"on_update": "fitzgerald_kitchens.setup.task_assignment.on_user_update",
		"after_delete": "fitzgerald_kitchens.setup.task_assignment.on_user_update",
	},
	"Task": {
		# early starts / late finishes stretch the project's expected dates instead of being refused
		"before_validate": "fitzgerald_kitchens.fitzgerald_kitchens.custom.task.fit_project_dates",
		# Programming completed releases the unit to production; Cut, Edge, Drill, Assembly complete its Job Cards;
		# an open unit task goes to everyone with one of its Roles (Saw Operator for Cut...)
		# a task made from a Project Template takes its row's Roles
		"before_insert": [
			"fitzgerald_kitchens.setup.task_assignment.set_task_roles",
			# and how it's completed (Complete button or time tracking only; a file, photo or time required)
			"fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion.copy_from_template",
		],
		# a task being completed has what its completion settings ask for
		"validate": "fitzgerald_kitchens.fitzgerald_kitchens.utils.task_completion.check_completion",
		"after_insert": "fitzgerald_kitchens.setup.task_assignment.assign_task",
		"on_update": [
			"fitzgerald_kitchens.manufacturing.kitchen_production.on_task_update",
			"fitzgerald_kitchens.setup.task_assignment.assign_task",
		],
	},
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"fitzgerald_kitchens.tasks.all"
# 	],
# 	"daily": [
# 		"fitzgerald_kitchens.tasks.daily"
# 	],
# 	"hourly": [
# 		"fitzgerald_kitchens.tasks.hourly"
# 	],
# 	"weekly": [
# 		"fitzgerald_kitchens.tasks.weekly"
# 	],
# 	"monthly": [
# 		"fitzgerald_kitchens.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "fitzgerald_kitchens.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
extend_doctype_class = {
	"Production Plan": "fitzgerald_kitchens.custom.production_plan.FKProductionPlan",
	"Project": "fitzgerald_kitchens.custom.project.FKProject",
}

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "fitzgerald_kitchens.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
override_doctype_dashboards = {
	"Project": "fitzgerald_kitchens.setup.project_dashboard.get_project_dashboard",
	"Lead": "fitzgerald_kitchens.setup.tender_dashboards.add_tenders",
	"Customer": "fitzgerald_kitchens.setup.tender_dashboards.add_tenders",
}

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["fitzgerald_kitchens.utils.before_request"]
# after_request = ["fitzgerald_kitchens.utils.after_request"]

# Job Events
# ----------
# before_job = ["fitzgerald_kitchens.utils.before_job"]
# after_job = ["fitzgerald_kitchens.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"fitzgerald_kitchens.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

boot_session = "fitzgerald_kitchens.boot.boot_session"

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Fixtures
# --------
# Imported from fitzgerald_kitchens/fixtures/*.json on bench migrate.
# Re-export after desk edits: bench --site <site> export-fixtures --app fitzgerald_kitchens
from fitzgerald_kitchens.setup.development_stages import STANDARD_STAGE_NAMES
from fitzgerald_kitchens.setup.project_types import STANDARD_PROJECT_TYPE_NAMES

fixtures = [
	{
		"dt": "Project Type",
		"filters": [["name", "in", sorted(STANDARD_PROJECT_TYPE_NAMES)]],
	},
	{
		"dt": "Development Stage",
		"filters": [["name", "in", sorted(STANDARD_STAGE_NAMES)]],
	},
	{
		"dt": "Development Stage Settings",
		"filters": [["name", "=", "Development Stage Settings"]],
	},
	{
		"dt": "Workspace Sidebar",
		"filters": [["name", "in", ["Projects"]]],
	},
	{
		"dt": "Custom Field",
		"filters": [["fieldname", "in", ["custom_file_upload", "custom_uploader_target", "custom_label_scans", "custom_label_scans_target", "custom_section_break_xsobf", "fk_colour", "fk_size", "custom_column_break_0tuuq", "fk_edging_colour", "fk_edging_thickness", "fk_pre_production_plan", "fk_pre_production_manifest", "fk_tender_manifest_price", "fk_unit_name", "fk_block", "fk_core", "fk_floor", "fk_unit", "fk_spec_sheet", "fk_warehouse_role", "fk_spec_groups", "fk_factory_stage", "fk_job_card", "fk_work_order", "fk_bom", "fk_roles", "fk_completion", "fk_required_file", "fk_requires_photo", "fk_requires_time", "fk_completion_section", "fk_completion_cb", "fk_task", "fk_piece", "fk_breaks"]]],
	},
	{
		"dt": "Property Setter",
		"filters": [
			[
				"name",
				"in",
				[
					"Task-dependencies_tab-fieldtype",
					"Task-more_info_tab-fieldtype",
					"Task-main-field_order",
					"Project Template Task-subject-columns",
					"Task-max_attachments",
					"Task-sb_depends_on-fieldtype",
					"Task-sb_more_info-fieldtype",
					"Address-address_type-options",
					"Pre Production Manifest-main-default_print_format",
					"Pre Production Plan-main-default_print_format",
				],
			]
		],
	},
	{
		"dt": "Desktop Icon",
		"filters": [["name", "=", "My Tasks"]],
	},
	{
		"dt": "Role",
		"filters": [["name", "in", ["Tender Manager", "Tender User"]]],
	},
	{
		"dt": "Task Type",
		# the Standard Template's task types; code keys off these names (utils/final_manifest.py, label scans)
		"filters": [
			[
				"name",
				"in",
				[
					"Survey",
					"Drawing",
					"Programming",
					"Cut",
					"Edge",
					"Drill",
					"Assembly",
					"Despatch",
					"Delivery",
					"Fitting",
					"Sign-off",
					"Painted Doors",
				],
			]
		],
	},
	# Pages live under fitzgerald_kitchens/page/* and are synced via
	# ensure_my_tasks_pages() — not fixtures (Page insert requires developer_mode).
]

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

from fitzgerald_kitchens.setup.my_tasks_desk import patch_desktop_icon_external_permission
from fitzgerald_kitchens.setup.project_website_list import (
	patch_project_website_list,
	patch_project_website_tasks,
)

patch_desktop_icon_external_permission()
patch_project_website_list()
patch_project_website_tasks()

# Website Portal Sidebar
# Only list routes here that ERPNext's own `standard_portal_menu_items` doesn't
# already provide (see erpnext/hooks.py) — Frappe's sidebar builder appends both
# lists without deduping by route, so re-declaring a standard route here shows
# it twice in the portal sidebar.
portal_menu_items = [
	{"title": "Projects Photos", "route": "/project_photos", "role": "Customer"},
]
