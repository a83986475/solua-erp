"""Refresh the line-level facts used by the private operating dashboard."""

from collections import defaultdict

import frappe
from frappe.desk.query_report import run as run_report
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate, now, today

from solua_home.api.gross_profit import _price_only_return_names, run as run_gross_profit


DOCTYPE = "Solua Insights Business Row"
FIELDS = (
    "metric", "company", "month", "snapshot_date", "posting_date", "invoice",
    "voucher_type", "reference_no", "customer", "item_code", "style", "color",
    "stock_uom", "net_qty", "currency", "sales_amount", "cost_amount", "gross_profit",
    "due_date", "age_days", "age_bucket", "outstanding", "refreshed_on",
)
AGE_BUCKETS = ("未到期", "1–30 天", "31–60 天", "61–90 天", "91–120 天", "121 天以上")
NUMERIC_FIELDS = {"net_qty", "sales_amount", "cost_amount", "gross_profit", "age_days", "outstanding"}


def _color_rows(company, cutoff):
    lines = frappe.db.sql(
        """SELECT s.name AS invoice, s.posting_date, s.customer, s.is_return, s.update_stock,
                  s.return_against, d.item_code, d.qty, d.stock_qty, d.base_net_amount,
                  d.stock_uom, COALESCE(NULLIF(i.variant_of,''), d.item_code) AS style,
                  COALESCE(NULLIF(c.color,''), '未设颜色') AS color
           FROM `tabSales Invoice` s JOIN `tabSales Invoice Item` d ON d.parent = s.name
           LEFT JOIN `tabItem` i ON i.name = d.item_code
           LEFT JOIN (SELECT parent, MAX(attribute_value) AS color
                      FROM `tabItem Variant Attribute` WHERE attribute = 'Cor' GROUP BY parent) c
             ON c.parent = d.item_code
           WHERE s.docstatus = 1 AND s.company = %s AND s.posting_date <= %s
           ORDER BY s.posting_date, s.name, d.idx""",
        (company, cutoff), as_dict=True,
    )
    original_qty, original_amount = defaultdict(float), defaultdict(float)
    returns, credit_lines = {}, []
    for row in lines:
        if not row.is_return:
            original_qty[row.invoice, row.item_code] += flt(row.qty)
            original_amount[row.invoice, row.item_code] += flt(row.base_net_amount)
        elif row.return_against and not row.update_stock:
            returns[row.invoice] = row.return_against
            credit_lines.append(dict(row, parent=row.invoice))
    price_credits = _price_only_return_names(credit_lines, returns, original_qty, original_amount)
    return [
        dict(metric="Color", company=company, month=get_first_day(row.posting_date),
             posting_date=row.posting_date, invoice=row.invoice, customer=row.customer,
             item_code=row.item_code, style=row.style, color=row.color,
             stock_uom=row.stock_uom, net_qty=row.stock_qty)
        for row in lines if row.item_code and row.stock_qty and row.invoice not in price_credits
    ]


def _gross_profit_rows(company, month, cutoff, default_currency):
    report = run_gross_profit(
        report_name="Gross Profit", ignore_prepared_report=True,
        filters=dict(company=company, from_date=month, to_date=cutoff,
                     group_by="Invoice", include_returned_invoices=1),
    )
    source = report.get("result") or []
    parents = {row["sales_invoice"]: row for row in source
               if isinstance(row, dict) and row.get("indent") == 0}
    rows = []
    for row in source:
        if not isinstance(row, dict) or row.get("indent") != 1:
            continue
        invoice = row["parent_invoice"]
        parent = parents[invoice]
        rows.append(dict(
            metric="Gross Profit", company=company, month=month,
            posting_date=parent.get("posting_date"), invoice=invoice, customer=parent.get("customer"),
            item_code=row.get("item_code"), currency=default_currency,
            sales_amount=row.get("selling_amount"), cost_amount=row.get("buying_amount"),
            gross_profit=row.get("gross_profit"), reference_no=(row.get("description") or "")[:140]
            if not row.get("item_code") else None,
        ))
    total = next((row for row in source if isinstance(row, dict) and row.get("sales_invoice") == "Total"), None)
    if total:
        for field, reference in (("sales_amount", "selling_amount"), ("cost_amount", "buying_amount"),
                                 ("gross_profit", "gross_profit")):
            if abs(sum(flt(row[field]) for row in rows) - flt(total[reference])) > 0.02:
                raise ValueError(f"Gross Profit rows do not reconcile for {company}, {month}, {field}")
    return rows


def _receivable_rows(company, month, cutoff):
    report = run_report(
        report_name="Solua Accounts Receivable", ignore_prepared_report=True,
        filters=dict(company=company, report_date=cutoff, ageing_based_on="Due Date", range="30,60,90,120"),
    )
    rows = []
    for row in report.get("result") or []:
        if not isinstance(row, dict) or not row.get("voucher_no"):
            continue
        amounts = [flt(row.get(f"range{index}")) for index in range(len(AGE_BUCKETS))]
        if abs(sum(amounts) - flt(row.get("outstanding"))) > 0.02:
            raise ValueError(f"Receivable ageing does not reconcile for {row['voucher_no']}, {cutoff}")
        for bucket, amount in zip(AGE_BUCKETS, amounts, strict=True):
            if amount:
                rows.append(dict(
                    metric="Receivables", company=company, month=month, snapshot_date=cutoff,
                    posting_date=row.get("posting_date"), due_date=row.get("due_date"), age_days=row.get("age"),
                    age_bucket=bucket, outstanding=amount, currency=row.get("currency"), customer=row.get("party"),
                    voucher_type=row["voucher_type"], reference_no=row["voucher_no"],
                    invoice=row["voucher_no"] if row["voucher_type"] == "Sales Invoice" else None,
                ))
    return rows


def refresh():
    """Keep the preceding month ends and the current month synchronized with the source reports."""
    with frappe.cache.lock("solua-insights-business-refresh", timeout=3600, blocking_timeout=1):
        cutoff = getdate(today())
        refreshed_on = now()
        rows = []
        for company in frappe.get_all("Company", fields=["name", "default_currency"]):
            sales_start = frappe.db.get_value(
                "Sales Invoice", {"company": company.name, "docstatus": 1, "posting_date": ("<=", cutoff)},
                "posting_date", order_by="posting_date asc",
            )
            ar_start = frappe.db.get_value(
                "Payment Ledger Entry",
                {"company": company.name, "account_type": "Receivable", "delinked": 0,
                 "posting_date": ("<=", cutoff)}, "posting_date", order_by="posting_date asc",
            )
            if sales_start:
                rows.extend(_color_rows(company.name, cutoff))
            start = min((value for value in (sales_start, ar_start) if value), default=None)
            if not start:
                continue
            month = get_first_day(start)
            while month <= cutoff:
                end = min(get_last_day(month), cutoff)
                if sales_start and sales_start <= end:
                    rows.extend(_gross_profit_rows(company.name, month, end, company.default_currency))
                if ar_start and ar_start <= end:
                    rows.extend(_receivable_rows(company.name, month, end))
                month = getdate(add_months(month, 1))
        for row in rows:
            row["refreshed_on"] = refreshed_on
            for field in NUMERIC_FIELDS:
                row[field] = row.get(field) or 0
        frappe.db.delete(DOCTYPE)
        fields = ("name", "creation", "modified", "owner", "modified_by", "docstatus", *FIELDS)
        frappe.db.bulk_insert(DOCTYPE, fields, (
            (frappe.generate_hash(length=16), refreshed_on, refreshed_on, "Administrator", "Administrator", 0,
             *(row.get(field) for field in FIELDS))
            for row in rows
        ))
        frappe.db.commit()
        return len(rows)
