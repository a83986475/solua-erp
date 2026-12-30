"""Sales Order 新增行毛利补算。

已提交订单用 Update Items 新增行时，ERPNext 原生逻辑只写数量/单价/金额，
不走 SellingController.validate() 里的 set_gross_profit()，
新行的 valuation_rate / stock_uom_rate / gross_profit 停在 0。
本模块包装 Update Items 接口并加 on_update 安全网，只补
valuation_rate 为 0 的行，不碰已有行的毛利快照。
"""

import frappe
from frappe.utils import flt


def _valuation_rate(item_code, warehouse):
    """成本价：仓库有货时用 Bin 估值；库存为 0 时 Bin 估值会被污染
    （例 SH151091 库存 0 时 Bin 估值 260、真实成本 180.8；
    SH151114-15 Bin 估值 400=售价、真实成本 293.8），
    此时改用 Item 主数据上的 valuation_rate。"""
    bin_row = frappe.db.get_value(
        "Bin",
        {"item_code": item_code, "warehouse": warehouse},
        ["actual_qty", "valuation_rate"],
        as_dict=True,
    )
    if bin_row and flt(bin_row.actual_qty) > 0 and flt(bin_row.valuation_rate) > 0:
        return flt(bin_row.valuation_rate)
    item_rate = flt(frappe.db.get_value("Item", item_code, "valuation_rate"))
    if item_rate > 0:
        return item_rate
    return flt(bin_row.valuation_rate) if bin_row else 0.0


def fix_new_item_gross_profit(doc):
    """只补 valuation_rate 为 0 的行（Update Items 新增行的特征）。
    已有行不碰，避免用今天的成本覆盖建单时的毛利快照。"""
    for item in doc.items:
        if flt(item.valuation_rate) != 0:
            continue
        valuation_rate = _valuation_rate(item.item_code, item.warehouse)
        stock_uom_rate = flt(item.base_rate) / (flt(item.conversion_factor) or 1)
        gross_profit = flt(
            (stock_uom_rate - valuation_rate) * flt(item.stock_qty), 2
        )
        frappe.db.set_value(
            "Sales Order Item",
            item.name,
            {
                "valuation_rate": valuation_rate,
                "stock_uom_rate": stock_uom_rate,
                "gross_profit": gross_profit,
            },
            update_modified=False,
        )


def update_child_qty_rate(
    parent_doctype, trans_items, parent_doctype_name, child_docname="items",
    *args, **kwargs,
):
    """包装 ERPNext 原生 Update Items：先执行原生逻辑，再补算新行毛利。"""
    from erpnext.controllers.accounts_controller import (
        update_child_qty_rate as _original,
    )

    result = _original(
        parent_doctype, trans_items, parent_doctype_name, child_docname,
        *args, **kwargs,
    )
    if parent_doctype == "Sales Order":
        doc = frappe.get_doc("Sales Order", parent_doctype_name)
        fix_new_item_gross_profit(doc)
    return result


def on_sales_order_update(doc, method):
    """安全网：其他路径保存订单时，若出现 valuation_rate=0 的行也补算。
    只补 0 行，正常保存（发货/开票状态更新）不会改动已有毛利。"""
    if doc.docstatus == 1:
        fix_new_item_gross_profit(doc)
