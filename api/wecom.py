"""Enterprise WeChat group-bot delivery for customer-facing documents."""

import re
from urllib.parse import parse_qs, urlparse

import frappe
from frappe import _

from solua_home.printing.wecom_pdf_font import _pdf_item_header, fit_text_to_print_layout


def _response_json(response, action):
    try:
        payload = response.json()
    except Exception:
        frappe.throw(f"企业微信{action}返回了无效响应")
    if response.status_code >= 400 or payload.get("errcode") not in (0, "0", None):
        frappe.throw(f"企业微信{action}失败：{payload.get('errmsg') or response.status_code}")
    return payload


def _webhook_config():
    webhook_url = (frappe.conf.get("solua_wecom_webhook_url") or "").strip()
    parsed = urlparse(webhook_url)
    if parsed.scheme != "https" or parsed.netloc != "qyapi.weixin.qq.com" or parsed.path != "/cgi-bin/webhook/send":
        frappe.throw("未配置有效的企业微信群机器人 webhook")
    key = parse_qs(parsed.query).get("key", [""])[0]
    if not key:
        frappe.throw("企业微信群机器人 webhook 缺少 key")
    return webhook_url, key


def _send_file(webhook_url, key, filename, content, content_type, *, scale_pdf=True):
    import requests

    if scale_pdf and content_type == "application/pdf":
        from io import BytesIO

        from pypdf import PdfWriter

        writer = PdfWriter(clone_from=BytesIO(content))
        for page in writer.pages:
            # Scale the sheet and its contents together to preserve line breaks and margins.
            page.scale_by(11.4 / 7.8)
        output = BytesIO()
        writer.write(output)
        content = output.getvalue()

    upload = requests.post(
        "https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media",
        params={"key": key, "type": "file"},
        files={"media": (filename, content, content_type)},
        timeout=30,
    )
    upload_payload = _response_json(upload, "文件上传")
    media_id = upload_payload.get("media_id")
    if not media_id:
        frappe.throw("企业微信文件上传未返回 media_id")

    sent = requests.post(
        webhook_url,
        json={"msgtype": "file", "file": {"media_id": media_id}},
        timeout=30,
    )
    _response_json(sent, "消息发送")
    return {"filename": filename}


def _invoice_30_day_digest(today):
    from frappe.utils import add_days

    posting_date = add_days(today, -30)
    invoices = frappe.get_all(
        "Sales Invoice",
        filters={
            "docstatus": 1,
            "is_return": 0,
            "posting_date": posting_date,
            "outstanding_amount": [">", 0],
        },
        fields=["name", "customer", "customer_name"],
        order_by="customer_name asc, name asc",
    )
    if not invoices:
        return None

    lines = [f"{today}｜开票满 30 天仍未结清：{len(invoices)} 张"]
    footer = f"余额请在 ERP 查看（开票日 {posting_date}）。"
    for index, invoice in enumerate(invoices):
        customer = " ".join((invoice.customer_name or invoice.customer).split())
        line = f"{customer}｜{invoice.name}"
        overflow = f"另有 {len(invoices) - index} 张。"
        if len("\n".join([*lines, line, overflow, footer]).encode("utf-8")) > 2000:
            lines.append(overflow)
            break
        lines.append(line)
    return "\n".join([*lines, footer])


def send_invoice_30_day_reminder():
    """Send one internal group digest when submitted invoices first reach day 30."""
    import requests
    from frappe.defaults import set_global_default
    from frappe.utils import nowdate
    from frappe.utils.synchronization import filelock

    today = nowdate()
    key = "solua_wecom_invoice_30_day_sent_on"
    with filelock(key):
        if frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": key}, "defvalue") == today:
            return
        content = _invoice_30_day_digest(today)
        if not content:
            return

        try:
            response = requests.post(
                _webhook_config()[0],
                json={"msgtype": "text", "text": {"content": content}},
                timeout=20,
            )
        except requests.RequestException:
            raise RuntimeError("企业微信群机器人请求失败") from None
        payload = _response_json(response, "发票提醒")
        if payload.get("errcode") not in (0, "0"):
            frappe.throw("企业微信群机器人未确认发送发票提醒")
        set_global_default(key, today)
        frappe.db.commit()


def apply_customer_print_preference(doc, method=None):
    """Copy the customer's default merge choice into a new or reassigned Sales Order."""
    if doc.doctype != "Sales Order" or not doc.get("customer"):
        return
    if not (doc.is_new() or doc.has_value_changed("customer")):
        return
    if not frappe.get_meta("Sales Order").has_field("custom_print_merge_order_code"):
        return
    if not frappe.get_meta("Customer").has_field("custom_print_merge_order_code_default"):
        return
    preference = frappe.db.get_value("Customer", doc.customer, "custom_print_merge_order_code_default")
    doc.custom_print_merge_order_code = 0 if preference == "不合并货号" else 1


def _sales_order_export_values(doc):
    header_fields = {
        "customer", "customer_name", "company", "transaction_date", "delivery_date", "po_no", "po_date",
        "customer_address", "shipping_address_name", "address_display", "shipping_address", "contact_person",
        "contact_display", "contact_mobile", "currency", "grand_total", "net_total", "discount_amount",
        "payment_terms_template", "terms",
    }
    header_fields.update(
        field.fieldname for field in doc.meta.fields
        if field.allow_on_submit and field.fieldtype not in ("Table", "Table MultiSelect")
        and not field.fieldname.startswith("custom_wecom_")
    )
    row_fields = (
        "item_code", "item_name", "description", "qty", "uom", "conversion_factor", "warehouse",
        "delivery_date", "rate", "amount", "additional_notes", "pos_additional_notes", "custom_additional_notes",
    )
    return (
        {field: doc.get(field) for field in header_fields},
        [tuple(row.get(field) for field in row_fields) for row in doc.get("items", [])],
    )


def enqueue_sales_order_update_send(doc, method=None, previous=None):
    # The Update Items override writes notes after the parent save.
    if previous is None:
        if frappe.flags.get("_solua_stock_previous_doc"):
            return
        previous = doc.get_doc_before_save()
    if previous is not None and _sales_order_export_values(doc) == _sales_order_export_values(previous):
        return
    enqueue_sales_order_submit_send(doc, updated=True)


_SALES_ORDER_AUTO_SEND_KEY = "solua_wecom_sales_order_auto_send"


def _sales_order_auto_send_enabled():
    value = frappe.db.get_value(
        "DefaultValue", {"parent": "__default", "defkey": _SALES_ORDER_AUTO_SEND_KEY}, "defvalue"
    )
    return value != "0"


@frappe.whitelist()
def get_sales_order_auto_send():
    frappe.only_for("System Manager")
    return _sales_order_auto_send_enabled()


@frappe.whitelist(methods=["POST"])
def set_sales_order_auto_send(enabled):
    from frappe.defaults import set_global_default

    frappe.only_for("System Manager")
    value = str(enabled)
    if value not in ("0", "1"):
        frappe.throw(_("自动发送设置无效"))
    set_global_default(_SALES_ORDER_AUTO_SEND_KEY, value)
    return value == "1"


def enqueue_sales_order_submit_send(doc, method=None, *, updated=False):
    """Queue both customer files after a Sales Order transaction commits."""
    if doc.doctype != "Sales Order" or int(doc.docstatus or 0) != 1:
        return
    if updated and not _sales_order_auto_send_enabled():
        return
    job_id = f"wecom-sales-order-submit:{doc.name}"
    if updated:
        job_id = f"wecom-sales-order-update:{doc.name}:{doc.modified}"
    frappe.enqueue(
        "solua_home.api.wecom.send_submitted_sales_order_to_wechat",
        queue="short",
        enqueue_after_commit=True,
        job_id=job_id,
        deduplicate=True,
        sales_order=doc.name,
        updated=updated,
    )


def _set_sales_order_wecom_status(name, status, error="", sent_at=None):
    frappe.db.set_value(
        "Sales Order",
        name,
        {
            "custom_wecom_send_status": status,
            "custom_wecom_send_error": error or "",
            "custom_wecom_sent_at": sent_at,
        },
        update_modified=False,
    )
    frappe.db.commit()


def _send_with_retries(sender, doc, filename):
    import time

    last_error = None
    for attempt in range(3):
        try:
            return sender(doc, filename)
        except Exception as error:
            last_error = error
            if attempt < 2:
                time.sleep(2 ** attempt)
    raise last_error


def send_submitted_sales_order_to_wechat(sales_order, updated=False):
    """Send a PDF and XLSX from the same saved order version."""
    from frappe.utils.synchronization import filelock
    from solua_home.api.export import _sales_order_customer_pdf_filename

    with filelock(f"wecom-sales-order:{sales_order}", timeout=120):
        if updated and not _sales_order_auto_send_enabled():
            return {"status": "skipped", "reason": "auto send disabled"}
        doc = frappe.get_doc("Sales Order", sales_order)
        if not updated and doc.get("custom_wecom_send_status") == "已发送":
            return {"status": "already sent"}
        if int(doc.docstatus or 0) != 1:
            return {"status": "skipped", "reason": "not submitted"}
        doc.check_permission("read")
        stem = _sales_order_customer_pdf_filename(doc, for_wecom=True)[:-4]
        if updated:
            from solua_home.printing.wholesale import _collect

            # Refresh the print snapshot in memory, including notes that were cleared.
            doc.custom_wholesale_snapshot = frappe.as_json(_collect(doc, use_snapshot=False))
        return _send_sales_order_files(doc, stem)


def _send_sales_order_files(doc, stem):
    sales_order = doc.name
    _set_sales_order_wecom_status(sales_order, "发送中")
    results, errors = _deliver_sales_order_files(doc, stem, retry=True)

    if errors:
        status = "部分成功" if results else "失败"
        message = "; ".join(errors)[:2000]
        _set_sales_order_wecom_status(sales_order, status, message)
        frappe.log_error(message, f"Sales Order WeCom send failed: {sales_order}")
        return {"status": status, "results": results, "errors": errors}

    _set_sales_order_wecom_status(sales_order, "已发送", sent_at=frappe.utils.now_datetime())
    return {"status": "sent", "results": results}


def _deliver_sales_order_files(doc, stem, *, retry=False):
    results = {}
    errors = []
    for label, sender in (("PDF", _send_sales_order_pdf), ("XLSX", _send_sales_order_xlsx)):
        filename = f"{stem}.{label.lower()}"
        try:
            results[label] = _send_with_retries(sender, doc, filename) if retry else sender(doc, filename)
        except Exception as error:
            if not retry:
                # Transport exceptions can contain the private webhook URL.
                error = type(error).__name__
            errors.append(f"{label}: {error}")
    return results, errors


@frappe.whitelist(methods=["POST"])
def send_sales_order_customer_files_to_wechat(name):
    from solua_home.api.export import _sales_order_customer_pdf_filename, get_export_document

    doc = get_export_document("Sales Order", name)
    results, errors = _deliver_sales_order_files(doc, _sales_order_customer_pdf_filename(doc, for_wecom=True)[:-4])
    if errors:
        frappe.log_error(", ".join(errors), f"Manual Sales Order WeCom send failed: {doc.name}")
    return {"results": results, "failed": [label for label in ("PDF", "XLSX") if label not in results]}


@frappe.whitelist()
def send_sales_order_customer_pdf_to_wechat(name):
    from solua_home.api.export import _sales_order_customer_pdf_filename, get_export_document

    doc = get_export_document("Sales Order", name)
    return _send_sales_order_pdf(doc, _sales_order_customer_pdf_filename(doc, for_wecom=True))


def _without_latin_accents(filename):
    from unicodedata import combining, name, normalize

    characters = []
    for character in filename:
        if name(character, "").startswith("LATIN "):
            character = "".join(part for part in normalize("NFD", character) if not combining(part))
        characters.append(character)
    return "".join(characters)


def _send_sales_order_pdf(doc, filename):
    webhook_url, key = _webhook_config()

    from solua_home.api.a4_designer import _active_print_format
    from solua_home.api.export import _render_document_pdf
    print_format = _active_print_format("Sales Order")
    if not print_format:
        frappe.throw("销售订单没有可用的打印格式")
    merge_customer = bool(int(doc.get("custom_print_merge_order_code") or 0))
    pdf = _render_document_pdf(doc, print_format, merge_customer=merge_customer)
    return _send_file(webhook_url, key, _without_latin_accents(filename), pdf, "application/pdf")


@frappe.whitelist()
def send_sales_order_customer_xlsx_to_wechat(name):
    from solua_home.api.export import _sales_order_customer_pdf_filename, get_export_document

    doc = get_export_document("Sales Order", name)
    return _send_sales_order_xlsx(doc, f"{_sales_order_customer_pdf_filename(doc, for_wecom=True)[:-4]}.xlsx")


def _send_sales_order_xlsx(doc, filename):
    webhook_url, key = _webhook_config()
    from solua_home.api.export import _customer_sales_order_table, _xlsx_bytes
    merge_customer = bool(int(doc.get("custom_print_merge_order_code") or 0))
    xlsx = _xlsx_bytes(_customer_sales_order_table(doc, merge_customer=merge_customer), "客户表格", wrap_columns=(3,))
    return _send_file(
        webhook_url,
        key,
        _without_latin_accents(filename),
        xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )



@frappe.whitelist(methods=["POST"])
def send_customer_statement_to_wechat(
    customer, company, month=None, start_month=None, end_month=None
):
    """Send the customer statement PDF and Excel to the configured WeCom group."""
    from solua_home.api.customer_statement import (
        as_pdf,
        as_xlsx,
        build_statement,
        statement_filename,
    )

    statement = build_statement(customer, company, month, start_month, end_month)
    webhook_url, key = _webhook_config()
    logo_url = frappe.get_cached_value("Company", company, "company_logo")
    files = [
        ("PDF", statement_filename(statement["customer"], statement["end"], "pdf"),
         as_pdf(statement, logo_url), "application/pdf"),
        ("XLSX", statement_filename(statement["customer"], statement["end"], "xlsx"),
         as_xlsx(statement), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ]
    results, failed = {}, []
    for label, filename, content, content_type in files:
        try:
            results[label] = _send_file(
                webhook_url, key, filename, content, content_type, scale_pdf=False
            )
        except Exception as error:
            failed.append(label)
            frappe.log_error(
                f"{label}: {type(error).__name__}",
                f"Customer statement WeCom send failed: {customer}",
            )
    if failed and not results:
        frappe.throw("对账单发送失败，请稍后重试")
    return {"results": results, "failed": failed}

@frappe.whitelist()
def send_document_pdf_to_wechat(doctype, name):
    """Send a Delivery Note, Pick List, or Sales Invoice PDF to the group bot."""
    if doctype not in ("Delivery Note", "Pick List", "Sales Invoice"):
        frappe.throw("只支持发送交货单、拣货单和销售发票")
    from solua_home.api.export import get_export_document

    return _send_document_pdf(get_export_document(doctype, name))


def _send_document_pdf(doc):
    webhook_url, key = _webhook_config()

    from solua_home.api.a4_designer import _active_print_format

    doctype = doc.doctype
    print_format = _active_print_format(doctype)
    if not print_format:
        frappe.throw(f"{doctype}没有可用的打印格式")
    if doctype == "Pick List":
        pdf = _render_wechat_pick_list_pdf(doc, print_format)
    else:
        pdf = _render_wechat_delivery_or_invoice_pdf(doc, print_format)
    pdf = fit_text_to_print_layout(pdf, doctype)
    return _send_file(webhook_url, key, f"{doc.name}.pdf", pdf, "application/pdf", scale_pdf=False)


def _render_wechat_pick_list_pdf(doc, print_format):
    from io import BytesIO

    import pdfplumber
    from frappe.utils.pdf import get_pdf
    from solua_home.api.export import _render_document_html, _solua_pdf_options

    html = _render_document_html(doc, print_format)
    options = _solua_pdf_options(doc.doctype, print_format)
    original = get_pdf(html, dict(options), smart_shrinking=True)
    browser_font = re.search(r"--solua-font-size\s*:\s*(\d+)pt\s*;", html)
    if not browser_font:
        return original

    with pdfplumber.open(BytesIO(original)) as pdf:
        columns = _pdf_item_header(pdf.pages[0], 5)
        if not columns:
            return original
        original_words = {word["text"] for page in pdf.pages for word in page.extract_words()}

    # Keep the widths calculated for this document before enlarging its item text.
    width = columns[-1]["x1"] - columns[0]["x0"]
    css = ".print-format table.items{table-layout:fixed!important}"
    for index, column in enumerate(columns, start=1):
        css += (
            f".print-format table.items thead th:nth-child({index})"
            f"{{width:{100 * column['width'] / width:.6f}%!important;"
            "min-width:0!important;box-sizing:border-box!important}"
        )
    font_size = int(browser_font.group(1)) / 0.8
    css += (
        ".print-format table.items tbody td:nth-child(3),"
        f".print-format table.items tbody td:nth-child(5){{font-size:{font_size:g}pt!important}}"
    )
    enlarged = get_pdf(html.replace("</head>", f"<style>{css}</style></head>", 1), options, smart_shrinking=True)

    with pdfplumber.open(BytesIO(enlarged)) as pdf:
        resized_columns = _pdf_item_header(pdf.pages[0], 5)
        if len(resized_columns) != len(columns) or any(
            abs(old["x1"] - new["x1"]) > 1 for old, new in zip(columns, resized_columns)
        ):
            return original
        enlarged_words = {word["text"] for page in pdf.pages for word in page.extract_words()}
        item_codes = {row.item_code for row in doc.get("locations", [])}
        if (original_words & item_codes) - enlarged_words:
            return original
        if any(char["x1"] > page.width or char["x0"] < 0 for page in pdf.pages for char in page.chars):
            return original
    return enlarged


def _pdf_numbered_words(pdf):
    from collections import Counter

    # The page number changes when a larger row moves to the next sheet.
    return Counter(
        word["text"]
        for page in pdf.pages
        for word in page.extract_words()
        if word["bottom"] < page.height - 28 and any(char.isdigit() for char in word["text"])
    )


def _render_wechat_delivery_or_invoice_pdf(doc, print_format):
    from io import BytesIO
    from statistics import mode

    import pdfplumber
    from bs4 import BeautifulSoup
    from frappe.utils.pdf import get_pdf
    from solua_home.api.export import _render_document_html, _solua_pdf_options

    delivery = doc.doctype == "Delivery Note"
    html = _render_document_html(doc, print_format, merge_customer=delivery)
    options = _solua_pdf_options(doc.doctype, print_format)
    original = get_pdf(html, dict(options), smart_shrinking=True)
    table = BeautifulSoup(html, "html.parser").select_one("table.items")
    heading = table.select_one("thead tr:last-child") if table else None
    if heading is None:
        return original
    column_count = len(heading.find_all("th", recursive=False))
    with pdfplumber.open(BytesIO(original)) as pdf:
        columns = _pdf_item_header(pdf.pages[0], column_count)
        if not columns:
            return original
        original_words = _pdf_numbered_words(pdf)
        right_margin = min(page.width - char["x1"] for page in pdf.pages for char in page.chars)
        if delivery:
            # The legacy 13px (9.75pt) cell font is shrunk differently for wider delivery notes.
            browser_size = {8: 10.5, 9: 9, 10: 8}.get(column_count)
            sizes = [round(char["size"], 2) for char in pdf.pages[0].chars if char["top"] > columns[0]["bottom"]]
            if not browser_size or not sizes:
                return original
            font_size = browser_size * 9.75 / mode(sizes)
            selector = ".print-format table.items tbody td.num"
        else:
            browser_font = re.search(r"\.print-format\s+\.items\s+td\s*\{\s*font-size\s*:\s*(\d+(?:\.\d+)?)pt", html)
            if not browser_font:
                return original
            indices = [index for index, col in enumerate(table.select("colgroup col"), 1)
                       if col.get("data-col") in ("sku", "qty", "rate", "amount")]
            if not indices:
                return original
            font_size = float(browser_font.group(1)) / 0.8
            selector = ",".join(f".print-format table.items tbody td:nth-child({index})" for index in indices)

    css = f"{selector}{{font-size:{font_size:.3f}pt!important}}"
    enlarged = get_pdf(html.replace("</head>", f"<style>{css}</style></head>", 1), options, smart_shrinking=True)
    with pdfplumber.open(BytesIO(enlarged)) as pdf:
        resized_columns = _pdf_item_header(pdf.pages[0], column_count)
        if len(resized_columns) != len(columns) or any(
            abs(old[edge] - new[edge]) > 1 for old, new in zip(columns, resized_columns) for edge in ("x0", "x1")
        ):
            return original
        if original_words - _pdf_numbered_words(pdf):
            return original
        if any(
            char["x1"] > page.width - max(0, right_margin - 1) or char["x0"] < 0
            for page in pdf.pages for char in page.chars
        ):
            return original
    return enlarged


@frappe.whitelist()
def send_document_xlsx_to_wechat(doctype, name):
    """Send the standard item table for a Delivery Note, Pick List, or invoice."""
    if doctype not in ("Delivery Note", "Pick List", "Sales Invoice"):
        frappe.throw("只支持发送交货单、拣货单和销售发票")
    webhook_url, key = _webhook_config()

    from solua_home.api.export import _selected_columns, _xlsx_bytes, build_table, get_export_document

    doc = get_export_document(doctype, name)
    selected = _selected_columns(doctype, None)
    wrap_columns = (selected.index("description"),) if "description" in selected else ()
    xlsx = _xlsx_bytes(build_table(doc, selected), "单据表格", wrap_columns=wrap_columns)
    return _send_file(
        webhook_url,
        key,
        f"{name}.xlsx",
        xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _template_stock_tree_table(filters):
    """Convert the current Template Stock Tree report result to an XLSX table."""
    from solua_home.solua_wholesale.report.template_stock_tree.template_stock_tree import execute
    from frappe.utils import flt

    columns, rows = execute(filters)
    fields = [column["fieldname"] for column in columns]
    numeric_fields = {
        column["fieldname"] for column in columns if column.get("fieldtype") == "Float"
    }
    table = [
        [_("公司"), filters.get("company") or ""],
        [_("仓库"), filters.get("warehouse") or _("全部有权限仓库")],
        [_("开始日期"), filters.get("from_date") or ""],
        [_("截止日期"), filters.get("to_date") or ""],
        [],
        [column.get("label") or field for column, field in zip(columns, fields)],
    ]
    for row in rows:
        values = []
        for field in fields:
            value = row.get(field)
            if field == "item_name" and value:
                value = f"{'  ' * int(row.get('indent') or 0)}{value}"
            elif field in numeric_fields:
                value = flt(value or 0)
                if float(value).is_integer():
                    value = int(value)
            values.append("" if value is None else value)
        table.append(values)
    return table


@frappe.whitelist()
def send_template_stock_tree_xlsx_to_wechat(filters=None):
    """Send the current, permission-filtered Template Stock Tree as an XLSX file."""
    if not any(role in frappe.get_roles() for role in ("Stock User", "Stock Manager", "System Manager")):
        frappe.throw("没有库存树报表权限", frappe.PermissionError)

    webhook_url, key = _webhook_config()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    if not isinstance(filters, dict):
        frappe.throw("库存树报表筛选条件无效")

    from solua_home.api.export import _xlsx_bytes
    from frappe.utils import nowdate

    table = _template_stock_tree_table(frappe._dict(filters))
    filename = f"库存树_{nowdate().replace('-', '')}.xlsx"
    xlsx = _xlsx_bytes(table, "库存树报表")
    return _send_file(
        webhook_url,
        key,
        filename,
        xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


QUERY_REPORT_WECHAT_ALLOWLIST = {
    "Stock Balance",
    "Stock Ledger",
    "Sales Order Analysis",
    "Sales Register",
    "Item-wise Sales Register",
    "Accounts Receivable",
    "Accounts Receivable Summary",
    "General Ledger",
    "Item-wise Sales History",
    "Profitability Analysis",
    "Solua Business Totals",
    "Solua Delivery Summary",
}


def _query_report_xlsx_table(report_name, filters):
    from frappe.desk.query_report import generate_report_result, get_report_doc
    from frappe.utils import flt, strip_html

    report = get_report_doc(report_name)
    result = generate_report_result(report, filters=filters, is_tree=bool(report.get("tree")))
    columns = result.get("columns") or []
    rows = result.get("result") or []
    fields = [column.get("fieldname") for column in columns]
    numeric_fields = {
        column.get("fieldname")
        for column in columns
        if column.get("fieldtype") in ("Int", "Float", "Currency", "Percent")
    }
    text_fields = [field for field in fields if field and field not in numeric_fields]
    table = [[_("报表"), report_name]]
    for key, value in filters.items():
        if value not in (None, ""):
            table.append([str(key), str(value)])
    table.extend([[], [column.get("label") or field for column, field in zip(columns, fields)]])
    for row in rows:
        if not isinstance(row, dict):
            row = dict(zip(fields, row))
        values = []
        for field in fields:
            value = row.get(field)
            if field == text_fields[0] and value and row.get("indent"):
                value = f"{'  ' * int(row.get('indent') or 0)}{value}"
            if isinstance(value, str) and "<" in value:
                value = strip_html(value)
            if field in numeric_fields:
                value = flt(value or 0)
                if float(value).is_integer():
                    value = int(value)
            values.append("" if value is None else value)
        table.append(values)
    return table


@frappe.whitelist()
def send_query_report_xlsx_to_wechat(report_name, filters=None):
    """Send an allowed report's current filtered result as an XLSX file."""
    if report_name not in QUERY_REPORT_WECHAT_ALLOWLIST:
        frappe.throw("该报表暂不支持发送到微信")
    webhook_url, key = _webhook_config()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    if not isinstance(filters, dict):
        frappe.throw("报表筛选条件无效")

    from frappe.utils import nowdate
    from solua_home.api.export import _xlsx_bytes

    table = _query_report_xlsx_table(report_name, frappe._dict(filters))
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", report_name).strip(" .")
    filename = f"{stem}_{nowdate().replace('-', '')}.xlsx"
    xlsx = _xlsx_bytes(table, "报表")
    return _send_file(
        webhook_url,
        key,
        filename,
        xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
