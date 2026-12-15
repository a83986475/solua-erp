import frappe

from solua_home.api.customer_map import can_view_customer_map


no_cache = 1


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=%2Fworkspace"
        raise frappe.Redirect

    if frappe.db.get_value("User", frappe.session.user, "user_type") != "System User":
        frappe.throw("此工作台仅供 ERP 系统用户使用。", frappe.PermissionError)

    context.no_cache = 1
    context.can_view_overview = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
    context.can_view_customer_map = can_view_customer_map()
