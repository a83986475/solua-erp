"""Create a fresh delivery Pick List after a submitted Sales Order changes."""

from decimal import Decimal

import frappe
from frappe import _

SETTINGS = "Solua Home Settings"
AUTO_SEND_FIELD = "auto_send_pick_list_pdf_wechat"


def _item_signature(doc):
    return sorted(
        (row.item_code, Decimal(str(row.qty or 0)), Decimal(str(row.rate or 0)))
        for row in doc.items
    )


def _draft_name(sales_order):
    from solua_home.api.stock import get_existing_draft_pick_list

    if frappe.get_meta("Pick List").has_field("custom_sales_order"):
        name = frappe.db.get_value(
            "Pick List", {"custom_sales_order": sales_order, "docstatus": 0}, "name", for_update=True
        )
        if name:
            return name
    draft = get_existing_draft_pick_list(sales_order)
    return draft.name if draft else None


def block_change_with_draft(doc, method=None):
    if doc.docstatus == 1 and (draft := _draft_name(doc.name)):
        frappe.throw(_("请先取消销售订单 {0} 的草稿拣货单 {1}，再修改订单。").format(doc.name, draft))


def create_after_order_change(doc, method=None, *, previous=None):
    if previous is None:
        # Update Items saves the child rows first. Its wrapper calls this with the original order.
        request_order = frappe.flags.get("_solua_stock_previous_doc")
        if request_order and request_order.name == doc.name:
            return
        previous = doc.get_doc_before_save()
    if (
        doc.docstatus != 1 or not previous or previous.docstatus != 1
        or (doc.per_delivered or 0) >= 100 or doc.status == "Closed"
        or _item_signature(doc) == _item_signature(previous)
        or _draft_name(doc.name)
    ):
        return

    from solua_home.api.stock import create_pick_list

    frappe.db.savepoint("auto_pick_list")
    try:
        target = frappe.new_doc("Pick List")
        target.flags.ignore_permissions = True
        pick_list = create_pick_list(doc.name, target_doc=target)
        if not pick_list.locations:
            return
        pick_list.insert(ignore_permissions=True)
    except Exception:
        frappe.db.rollback(save_point="auto_pick_list")
        frappe.log_error(title=f"auto_pick_list: {doc.name}", message=frappe.get_traceback())
        return

    frappe.db.after_commit.add(lambda: _enqueue_pdf(pick_list.name))


def _auto_send_enabled():
    # get_single_value casts an unset Check field to zero.
    value = frappe.db.get_value(
        "Singles", {"doctype": SETTINGS, "field": AUTO_SEND_FIELD}, "value", order_by=None
    )
    return value is None or str(value) == "1"


@frappe.whitelist(methods=["GET"])
def get_auto_send():
    frappe.only_for("System Manager")
    return _auto_send_enabled()


@frappe.whitelist(methods=["POST"])
def set_auto_send(enabled):
    frappe.only_for("System Manager")
    if str(enabled) not in ("0", "1"):
        frappe.throw(_("自动发送设置无效"))
    frappe.db.set_single_value(SETTINGS, AUTO_SEND_FIELD, int(enabled))
    return str(enabled) == "1"


def _enqueue_pdf(pick_list):
    try:
        if _auto_send_enabled():
            frappe.enqueue(
                send_created_pick_list_pdf, queue="short",
                job_id=f"auto-pick-list-wechat:{pick_list}", deduplicate=True,
                pick_list=pick_list,
            )
    except Exception as error:
        frappe.logger("auto_pick_list").error("Could not queue PDF for %s: %s", pick_list, type(error).__name__)


def send_created_pick_list_pdf(pick_list):
    from solua_home.api.wecom import _send_document_pdf

    try:
        if _auto_send_enabled() and frappe.db.get_value("Pick List", pick_list, "docstatus") in (0, 1):
            return _send_document_pdf(frappe.get_doc("Pick List", pick_list))
    except Exception as error:
        frappe.log_error(title=f"auto_pick_list_wechat: {pick_list}", message=type(error).__name__)
