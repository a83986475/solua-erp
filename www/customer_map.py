import frappe

from solua_home.api.customer_map import require_map_access


no_cache = 1
sitemap = 0


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=%2Fcustomer-map"
        raise frappe.Redirect
    require_map_access()
    context.no_cache = 1
