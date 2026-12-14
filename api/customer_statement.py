import base64
import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from mimetypes import guess_type
from pathlib import Path
import re
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import add_months, getdate, today
from werkzeug.wrappers import Response

from solua_home.api.party_overview import can_run_report, has_full_read


TITLE = "对账单"
COLUMNS = ("日期", "单据类型", "单据编号", "应收增加", "应收减少", "余额")
VOUCHERS = {
    "Sales Invoice": "销售发票",
    "Payment Entry": "付款单",
    "Journal Entry": "会计凭证",
    "POS Invoice": "零售发票",
    "Sales Invoice Return": "销售退回",
}
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def can_export():
    # A partial ledger would produce an incorrect opening and closing balance.
    return can_run_report("General Ledger") and has_full_read("GL Entry")


def month_options():
    current = today()
    return {"default": str(add_months(current, -1))[:7], "max": current[:7]}


def month_period(month, as_of):
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month) or month < "1900-01":
        raise ValueError("Invalid month")
    start = date.fromisoformat(f"{month}-01")
    if start > as_of:
        raise ValueError("Future month")
    return start, min(date(start.year, start.month, calendar.monthrange(start.year, start.month)[1]), as_of)


def statement_period(month, start_month, end_month, as_of):
    if start_month is None and end_month is None:
        start_month = end_month = month
    if not start_month or not end_month:
        raise ValueError("Both months are required")
    start, _ = month_period(start_month, as_of)
    _, end = month_period(end_month, as_of)
    if start > end:
        raise ValueError("Months are out of order")
    return start, end



def _safe_filename(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(value or "")).strip()
    return re.sub(r"\s+", " ", value) or "客户"


def statement_filename(customer, end, file_type):
    return f"{_safe_filename(customer)} 对账单 {getdate(end).isoformat()}.{file_type}"


def build_statement(customer, company, month=None, start_month=None, end_month=None):
    if not can_export():
        frappe.throw(_("You do not have permission to export this customer statement."), frappe.PermissionError)
    party = frappe.get_doc("Customer", customer)
    party.check_permission("read")
    if not frappe.get_list("Company", filters={"name": company}, pluck="name", limit=1):
        frappe.throw(_("Not permitted for this company."), frappe.PermissionError)
    try:
        start, end = statement_period(month, start_month, end_month, getdate(today()))
    except ValueError:
        frappe.throw(_("Select a valid range of months ending no later than this month."))

    company_doc = frappe.get_cached_doc("Company", company)
    statement = ledger_statement(party.name, company, start, end)
    statement.update(
        customer=party.customer_name or party.name,
        company=company_doc.company_name or company,
        currency=company_doc.default_currency,
        tax_id=company_doc.tax_id or "",
        start=start,
        end=end,
    )
    return statement

@frappe.whitelist(methods=["POST"])
def download(
    customer: str, company: str, month: str | None = None, file_type: str | None = None,
    start_month: str | None = None, end_month: str | None = None,
):
    if file_type not in CONTENT_TYPES:
        frappe.throw(_("Invalid file type"))
    statement = build_statement(customer, company, month, start_month, end_month)
    content = as_pdf(statement, frappe.get_cached_value("Company", company, "company_logo")) if file_type == "pdf" else as_xlsx(statement)
    first, last = statement["start"].isoformat()[:7], statement["end"].isoformat()[:7]
    period = first if first == last else f"{first}_{last}"
    filename = quote(statement_filename(statement["customer"], statement["end"], file_type))
    fallback = f"customer-statement-{period}.{file_type}"
    return Response(content, mimetype=CONTENT_TYPES[file_type], headers={
        "Content-Disposition": f"attachment; filename={fallback}; filename*=UTF-8''{filename}",
        "Cache-Control": "private, no-store",
    })


def ledger_statement(customer, company, start, end):
    entries = frappe.db.sql(
        """
        SELECT IF(posting_date < %(start)s, NULL, posting_date) AS entry_date,
               IF(posting_date < %(start)s, NULL, voucher_type) AS entry_type,
               IF(posting_date < %(start)s, NULL, voucher_no) AS voucher,
               SUM(CAST(debit AS DECIMAL(21,8))) AS debit,
               SUM(CAST(credit AS DECIMAL(21,8))) AS credit
          FROM `tabGL Entry`
         WHERE company = %(company)s AND party_type = 'Customer' AND party = %(customer)s
           AND is_cancelled = 0 AND posting_date <= %(end)s
         GROUP BY entry_date, entry_type, voucher
         ORDER BY entry_date, MIN(creation), entry_type, voucher
        """,
        {"customer": customer, "company": company, "start": start, "end": end},
        as_dict=True,
    )
    return roll_forward(entries)


def roll_forward(entries):
    def money(value):
        return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    opening = debit_total = credit_total = balance = Decimal("0.00")
    rows = []
    for entry in entries:
        if entry.entry_date is None:
            opening = balance = money((entry.debit or 0) - (entry.credit or 0))
            continue
        debit, credit = money(entry.debit), money(entry.credit)
        debit_total += debit
        credit_total += credit
        balance += debit - credit
        rows.append((entry.entry_date, VOUCHERS.get(entry.entry_type, entry.entry_type), entry.voucher,
                     debit, credit, balance))
    return {"opening": opening, "debit": debit_total, "credit": credit_total, "closing": balance, "rows": rows}


def as_pdf(statement, logo_url):
    from frappe.utils.file_manager import get_file
    from frappe.utils.pdf import get_pdf

    logo = ""
    if logo_url and logo_url.startswith(("/files/", "/private/files/")):
        try:
            name, content = get_file(logo_url)
        except OSError:
            frappe.throw(_("The company logo could not be read."))
        mime = guess_type(name)[0]
        if mime in ("image/png", "image/jpeg", "image/webp") and isinstance(content, bytes):
            logo = f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    html = frappe.render_template(template, dict(statement, title=TITLE, columns=COLUMNS, logo=logo), is_path=False)
    return get_pdf(html, options={
        "page-size": "A4", "margin-left": "8mm", "margin-right": "8mm",
        "margin-top": "8mm", "margin-bottom": "10mm", "encoding": "UTF-8",
    })


def as_xlsx(statement):
    import xlsxwriter

    output = BytesIO()
    with xlsxwriter.Workbook(output, {
        "in_memory": True, "strings_to_formulas": False, "strings_to_urls": False,
    }) as book:
        sheet = book.add_worksheet("对账单")
        sheet.hide_gridlines(2)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(0.25, 0.25, 0.25, 0.25)
        for column, width in enumerate((15, 16, 26, 17, 17, 17)):
            sheet.set_column(column, column, width)

        def style(**options):
            return book.add_format({"font_name": "Microsoft YaHei", "font_size": 10, "font_color": "#25313a", **options})

        title = style(font_size=16, bold=True, font_color="#99732c")
        text = style()
        band = style(bold=True, bg_color="#f5f1e9")
        header = style(bold=True, bg_color="#f5f1e9", align="center", bottom=1, bottom_color="#d8c49b")
        day = style(num_format="yyyy-mm-dd")
        amount = style(num_format="#,##0.00;[Red](#,##0.00)")
        total_amount = style(num_format="#,##0.00;[Red](#,##0.00)", bold=True, bg_color="#f5f1e9")
        sheet.merge_range("A1:F1", TITLE, title)
        sheet.set_row(0, 26)
        sheet.write("A3", "客户", text)
        sheet.merge_range("B3:C3", statement["customer"], text)
        sheet.write("D3", "公司", text)
        sheet.merge_range("E3:F3", statement["company"], text)
        sheet.write("A4", "对账期间", text)
        sheet.merge_range("B4:C4", f"{statement['start']} 至 {statement['end']}", text)
        sheet.write_row("D4", ("币种", statement["currency"]), text)
        sheet.write("A6", "期初余额", band)
        sheet.write_number("B6", statement["opening"], total_amount)
        sheet.write("A7", "本期应收增加", band)
        sheet.write("D6", "期末余额", band)
        sheet.write("D7", "本期应收减少", band)
        sheet.write_row("A9", COLUMNS, header)

        first = 10
        for index, row in enumerate(statement["rows"], start=first):
            when, kind, reference, debit, credit, balance = row
            sheet.write_datetime(index - 1, 0, when, day)
            sheet.write_row(index - 1, 1, (kind, reference), text)
            sheet.write_row(index - 1, 3, (debit, credit), amount)
            prior = "$B$6" if index == first else f"F{index - 1}"
            sheet.write_formula(f"F{index}", f"=ROUND({prior}+D{index}-E{index},2)", amount, float(balance))

        last = first + len(statement["rows"]) - 1
        if last < first:
            sheet.merge_range(f"A{first}:F{first}", "本期无往来记录", text)
        total = max(first, last) + 1
        sheet.write(f"C{total}", "本期合计", band)
        for col, key, summary in (("D", "debit", "B7"), ("E", "credit", "F7")):
            cell = f"{col}{total}"
            formula = f"=SUM({col}{first}:{col}{last})" if last >= first else "=0"
            sheet.write_formula(cell, formula, total_amount, float(statement[key]))
            sheet.write_formula(summary, f"={cell}", total_amount, float(statement[key]))
        sheet.write_formula(f"F{total}", f"=F{last}" if last >= first else "=B6", total_amount, float(statement["closing"]))
        sheet.write_formula("F6", f"=F{total}", total_amount, float(statement["closing"]))
        sheet.repeat_rows(8)
        sheet.print_area(0, 0, total - 1, 5)
    return output.getvalue()
