from urllib.parse import quote, urlencode

import frappe
from frappe.utils import flt, getdate, now_datetime

from solua_home.api import business_totals, gross_profit, home
from solua_home.api.mobile import _require_admin

no_cache = 1


def _money(value):
    return f"{value:,.2f}".removesuffix(".00") if value is not None else "—"


def _row(kind, name, label, note, value):
    route = kind.lower().replace(" ", "-")
    return dict(url=f"/desk/{route}/{quote(name, safe='')}", name=name,
                label=label or name, note=note, value=value)


def _profit(company, start, end):
    filters = dict(company=company, from_date=start, to_date=end, group_by="Invoice")
    url = "/desk/query-report/Gross%20Profit?" + urlencode(filters)
    try:
        report = gross_profit.run("Gross Profit", filters, ignore_prepared_report=True)
        rows = report.get("result")
        if rows:
            total = rows[-1]
            if total.get("sales_invoice") in ("Total", frappe._("Total")) and total.get("gross_profit") is not None:
                rate = total.get("gross_profit_%")
                return _money(total["gross_profit"]), (f"毛利率 {rate:.2f}%" if rate is not None else "查看报表"), url
        elif rows == []:
            return "—", "本月暂无数据", url
    except frappe.PermissionError:
        return "—", "无报表权限", None
    except Exception:
        frappe.log_error(title="Solua overview gross profit")
    return "—", "查看毛利报表", url


def _queues(company, today, warehouse):
    queues = []

    def add(title, rows, hint, count=None):
        queues.append(dict(title=title, rows=rows, hint=hint, count=len(rows) if count is None else count))

    if home._can_read("Sales Invoice"):
        overdue = []
        for kind, filters in home._invoice_specs(company):
            for r in home._list(kind, {**filters, "outstanding_amount": [">", 0], "due_date": ["<", today]},
                                ["name", "customer", "due_date", "outstanding_amount", "conversion_rate"]):
                if r.due_date:
                    days = (getdate(today) - getdate(r.due_date)).days
                    overdue.append((days, kind, r, flt(r.outstanding_amount) * flt(r.conversion_rate or 1)))
        overdue.sort(key=lambda x: -x[0])
        add("逾期发票", [_row(k, r.name, r.customer, f"逾期 {d} 天", _money(v)) for d, k, r, v in overdue],
            f"{len({r.customer for _, _, r, _ in overdue})} 位客户 · 未收 {_money(sum(x[3] for x in overdue))}")

    billing = home.get_billing_queue(company)
    if billing["state"] != "no_permission":
        add("交货待开票", [
            _row("Delivery Note", j["name"], c["customer"], f"已等 {j['waiting_days']} 天" +
                 (" · 已有发票草稿" if j["draft_invoices"] else ""), _money(j["amount"]))
            for c in billing["customers"] for j in c["jobs"]],
            f"{billing['count']} 位客户 · 待开 {_money(sum(c['amount'] for c in billing['customers']))}")

    if home._can_read("Sales Order"):
        orders = home._list("Sales Order", {"company": company, "docstatus": 1, "per_delivered": ["<", 100],
                            "status": ["not in", ["Closed", "Completed", "Cancelled", "On Hold"]]},
                            ["name", "customer", "delivery_date", "per_delivered"], order_by="delivery_date asc, name asc")
        add("待送货订单", [_row("Sales Order", r.name, r.customer, str(r.delivery_date or "未定交期"),
                              f"已送 {flt(r.per_delivered):g}%") for r in orders], "按交期排列 · 含部分交货")
    if home._can_read("Pick List"):
        picks = home._list("Pick List", {"company": company, "purpose": "Delivery", "docstatus": 0},
                           ["name", "customer", "creation"], order_by="creation asc")
        add("拣货单草稿", [_row("Pick List", r.name, r.customer, str(r.creation)[:10], "草稿") for r in picks],
            "仅送货用途 · 按创建时间排列")


    stock = home._low_stock(warehouse)
    if stock["state"] != "no_permission":
        hint = {"unconfigured": "未设置补货线", "incomplete": "库存数据不完整"}.get(stock["state"], "优先显示缺口最大的 5 项")
        add("低库存", [_row("Item", r["name"], r["item_name"], f"补货线 {r['reorder_level']:g}",
                         f"{r['actual_qty']:g} {r['stock_uom']}") for r in stock["items"]],
            f"{warehouse} · {hint}", stock["count"] if stock["count"] is not None else "—")
    return queues


def get_context(context):
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=%2Foverview"
        raise frappe.Redirect
    _require_admin()
    company = home._resolve_company()
    if not company:
        frappe.throw("没有可访问的公司", frappe.PermissionError)
    context.no_cache = 1
    context.company = company.name
    context.currency = company.default_currency
    start, today = business_totals.date_range("month")
    context.stamp = now_datetime().strftime("%Y-%m-%d %H:%M")
    context.cards = []
    for period, prefix in (("today", "今日"), ("month", "本月")):
        for key, label in (("orders", "经营订单额"), ("invoices", "净开票"), ("paid", "客户收款")):
            if period == "month" and key == "orders":
                continue
            result = business_totals.get_total(key, period, company=company.name)
            if result["state"] == "no_permission":
                continue
            rows = [_row(r["doctype"], r["name"], r.get("customer"), r.get("date"), _money(r["amount"]))
                    for r in reversed(result["items"])]
            context.cards.append(dict(title=prefix + label, value=_money(result["amount"]), rows=rows))
    context.profit = _profit(company.name, start, today)
    context.queues = _queues(company.name, today, home._resolve_warehouse(company))
