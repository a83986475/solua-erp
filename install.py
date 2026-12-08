# -*- coding: utf-8 -*-
import json
import re

import frappe

from solua_home.printing.format_retirement import apply_reviewed_retirements, is_retired_format

PICK_LIST_PRINT_FORMAT = "拣货单"
SALES_INVOICE_CASH_PRINT_FORMAT = "Sales Invoice with Item Image（现金折扣版）"
WHATSAPP_MODULE = "WhatsApp Inbox"
WHATSAPP_ROLES = ("WhatsApp Support", "WhatsApp Supervisor")
STOCK_VIEWER_ROLE = "Solua Stock Viewer"

SOLUA_A4_PRINT_FORMATS = (
    "ORDER CONFIRMACAO(PT）",
    "客户订单确认单（中文颜色版）",
    "Guia de Remessa",
    "拣货单",
    "FACTURA A4（8mm边距） v2 v3",
)
SOLUA_A4_LAYOUT_MARKER = "/* SOLUA_PDF_LAYOUT_V1 */"
SOLUA_A4_LAYOUT_CSS = (
    "\n" + SOLUA_A4_LAYOUT_MARKER + "\n"
    "@page{size:A4!important;margin:8mm 8mm 10mm!important;}"
    ".print-format{margin:0!important;padding:0 0 2mm!important;max-width:none!important;"
    "width:100%!important;zoom:1!important;box-sizing:border-box!important;}"
    ".print-format table{page-break-inside:auto!important;}"
    ".print-format thead{display:table-header-group!important;}"
    ".print-format tbody tr,.print-format tbody tr td,.print-format tfoot tr{"
    "break-inside:avoid!important;page-break-inside:avoid!important;}"
    ".print-format .block,.print-format .sign,.print-format .confirm,.print-format .totals{"
    "break-inside:avoid!important;page-break-inside:avoid!important;}"
)


def ensure_solua_stock_entry_types():
    """Reuse or create the two issue classifications used by the Solua Home page."""
    if not frappe.db.exists("DocType", "Stock Entry Type"):
        raise RuntimeError("Stock Entry Type DocType is unavailable")

    definitions = {
        "领用": ("领用", ("领用", "Consumption", "Issue for Use")),
        "损耗": ("损耗", ("损耗", "Wastage", "Waste", "Material Loss")),
    }
    existing = frappe.get_all(
        "Stock Entry Type",
        filters={"purpose": "Material Issue"},
        fields=["name", "purpose"],
        limit_page_length=0,
    )
    by_name = {row.name: row for row in existing}
    resolved = {}
    for key, (preferred, aliases) in definitions.items():
        match = next((by_name[name] for name in aliases if name in by_name), None)
        if match:
            resolved[key] = match.name
            continue
        doc = frappe.get_doc({
            "doctype": "Stock Entry Type",
            "name": preferred,
            "purpose": "Material Issue",
            "is_standard": 0,
        })
        doc.insert(ignore_permissions=True)
        resolved[key] = doc.name
    frappe.db.commit()
    return resolved


def ensure_wholesale_module():
    """Register the one shipped module without running a site migration."""
    if not frappe.db.exists("Module Def", "Solua Wholesale"):
        frappe.get_doc({
            "doctype": "Module Def",
            "module_name": "Solua Wholesale",
            "app_name": "solua_home",
            "custom": 0,
        }).insert(ignore_permissions=True)

    module = frappe.db.get_value(
        "Module Def", "Solua Wholesale", ["name", "app_name"], as_dict=True
    )
    if not module or module.app_name != "solua_home":
        raise RuntimeError("Invalid Module Def Solua Wholesale")
    return module


def ensure_whatsapp_module():
    """Register the app-owned WhatsApp module and support roles idempotently."""
    if not frappe.db.exists("Module Def", WHATSAPP_MODULE):
        frappe.get_doc({
            "doctype": "Module Def",
            "module_name": WHATSAPP_MODULE,
            "app_name": "solua_home",
            "custom": 0,
        }).insert(ignore_permissions=True)
    module = frappe.db.get_value(
        "Module Def", WHATSAPP_MODULE, ["name", "app_name"], as_dict=True
    )
    if not module or module.app_name != "solua_home":
        raise RuntimeError("Invalid WhatsApp Inbox Module Def")
    for role in WHATSAPP_ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({
                "doctype": "Role",
                "role_name": role,
                "desk_access": 0,
                "is_custom": 1,
            }).insert(ignore_permissions=True)
    return module


def refresh_wholesale_module_map():
    """Refresh only Frappe's cached app/module map after modules.txt is shipped."""
    frappe.cache().delete_value("app_modules")
    frappe.setup_module_map(include_all_apps=True)


def install_wholesale_only():
    """Install only the reviewed wholesale page, fields and three print formats."""
    import os
    from frappe.modules.import_file import import_file_by_path
    from frappe.modules import get_module_path

    try:
        refresh_wholesale_module_map()
        page_dir = get_module_path("Solua Wholesale", "page", "solua_home")
        if not os.path.isdir(page_dir):
            raise RuntimeError("Solua Wholesale page package is not importable: " + page_dir)
        ensure_wholesale_module()
        add_wholesale_fields(commit=False)
        base = os.path.dirname(__file__)
        for folder in ("sales_order_wholesale_color", "sales_order_wholesale_color_zh", "sales_invoice_wholesale_color_v2", "delivery_note_guia_remessa"):
            import_file_by_path(os.path.join(base, "print_format", folder, folder + ".json"),
                                force=True, ignore_version=True)
        _lock_customer_sku_print_format()
        import_file_by_path(os.path.join(base, "solua_wholesale", "page", "solua_home", "solua_home.json"),
                            force=True, ignore_version=True)
        page = frappe.get_doc("Page", "solua-home")
        if page.module != "Solua Wholesale":
            raise RuntimeError("Unexpected Page module")
        if not page.name or page.name != "solua-home":
            raise RuntimeError("Unexpected Page name")
        page.load_assets()
        if not page.script or not page.style:
            raise RuntimeError("Solua Page assets missing")
        for method in (
            "solua_home.api.home.get_dashboard_data",
            "solua_home.api.home.record_feature_usage",
            "solua_home.api.home.get_color_variants",
            "solua_home.api.stock.prepare_delivery_snapshot",
            "solua_home.printing.wholesale.prepare_print_snapshot",
            "solua_home.printing.wholesale.get_wholesale_print_data",
            "solua_home.boot.extended_bootinfo",
        ):
            if not callable(frappe.get_attr(method)):
                raise RuntimeError("Invalid hook: " + method)
        for name, expected_module in (
            ("ORDER CONFIRMACAO(PT）", "Solua Wholesale"),
            ("批发销售单（颜色版）新版", "Solua Home 定制"),
            ("Guia de Remessa", "Solua Wholesale"),
        ):
            fmt = frappe.get_doc("Print Format", name)
            if not fmt.html or fmt.raw_printing or fmt.module != expected_module:
                raise RuntimeError("Invalid HTML print format: " + name)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        raise


def after_install():
    """首次安装后执行"""
    add_translations()
    add_custom_fields()
    add_item_attributes()
    add_color_pool()
    add_variant_custom_fields()
    add_color_card_fields()
    add_sales_color_print_fields()
    add_wholesale_fields()
    add_print_settings_fields()
    configure_item_variant_settings()
    add_discount_approval_field()
    add_company_discount_settings()
    add_pos_profile_settings()
    add_payment_entry_discount_field()
    configure_pos_tax()
    ensure_solua_stock_entry_types()
    sync_standard_print_formats()
    sync_cash_discount_print_formats()
    configure_sales_invoice_printing()
    configure_pick_list_printing()
    sync_standard_pages()
    ensure_home_feature_settings()
    add_member_system_fields()
    ensure_whatsapp_module()
    ensure_stock_viewer_role()
    ensure_stock_viewer_item_select_permission()
    sync_employee_stock_query_log()
    sync_whatsapp_doctypes()
    frappe.db.commit()


def after_migrate():
    """每次迁移后执行"""
    after_install()


def ensure_home_feature_settings():
    """Seed the initial homepage choices once; never re-add choices an admin removed."""
    if not frappe.db.exists("DocType", "Solua Home Settings"):
        return
    from solua_home.api.home import DEFAULT_HOME_FEATURE_KEYS

    settings = frappe.get_single("Solua Home Settings")
    if frappe.utils.cint(settings.get("setup_initialized")):
        return
    for feature_key in DEFAULT_HOME_FEATURE_KEYS:
        settings.append("manual_features", {"feature_key": feature_key})
    settings.setup_initialized = 1
    settings.save(ignore_permissions=True)

def sync_cash_discount_print_formats():
    """Keep cash discount inside the invoice total block for every custom format."""
    wholesale_specs = {
        "批发销售单（颜色版）": "4 + show_images + show_item_name + show_sku + show_color_code + show_description",
        "批发销售单（颜色版）新版": "4 + show_images + show_item_name + show_sku + show_color_code + show_cor + show_description",
    }
    for name, colspan in wholesale_specs.items():
        if not frappe.db.exists("Print Format", name):
            continue
        doc = frappe.get_doc("Print Format", name)
        html = doc.html or ""
        original = html
        html = html.replace("{{ _('批发销售单') }}", "Factura / 销售单").replace("Venda por atacado / 批发销售单", "Factura / 销售单")
        html = html.replace(
            "现金付款折扣 / Desconto pronto pagamento ({{ cd.rate }}%)",
            "{{ '现金付款折扣参考 / Desconto pronto pagamento de referência' if cd.get('is_estimate') else '现金付款折扣 / Desconto pronto pagamento' }} ({{ cd.rate }}%)",
        ).replace(
            "现金实收 / Valor recebido em numerário",
            "{{ '现金实收参考 / Valor de referência em numerário' if cd.get('is_estimate') else '现金实收 / Valor recebido em numerário' }}",
        )
        if "wholesale-cash-summary" not in html:
            start = html.find("\n{% set cd = p.get('cash_discount') or {} %}")
            end = html.find("\n{% if doc.get('custom_print_color_qr') %}", start)
            if start >= 0 and end >= 0:
                html = html[:start] + html[end:]
            cash_rows = ("{% set cd = p.get('cash_discount') or {} %}{% if cd.get('enabled') %}"
                         "<tr class='wholesale-cash-summary'><td colspan='{{ " + colspan + " }}' style='text-align:right;background:#f5f1e9;border-top:2px solid #d8c49b'>{{ '现金付款折扣参考 / Desconto pronto pagamento de referência' if cd.get('is_estimate') else '现金付款折扣 / Desconto pronto pagamento' }} ({{ cd.rate }}%)</td><td style='text-align:right;background:#f5f1e9;border-top:2px solid #d8c49b'>-{{ format_print_money(cd.amount, currency=doc.currency) }}</td></tr>"
                         "<tr class='wholesale-cash-summary'><td colspan='{{ " + colspan + " }}' style='text-align:right;background:#f5f1e9'>{{ '现金实收参考 / Valor de referência em numerário' if cd.get('is_estimate') else '现金实收 / Valor recebido em numerário' }}</td><td style='text-align:right;background:#f5f1e9'><b>{{ format_print_money(cd.cash_paid, currency=doc.currency) }}</b></td></tr>{% endif %}")
            marker = "</tfoot>"
            if marker in html:
                html = html.replace(marker, cash_rows + marker, 1)
        if "wholesale-title" in html and ".wholesale-cash-summary" not in html:
            html = html.replace("<style>\n", "<style>\n  .wholesale-title { color: #99732c !important; }\n  .wholesale-items th { background: #f5f1e9 !important; }\n", 1)
        if html != original:
            doc.html = html
            doc.save(ignore_permissions=True)

    name = SALES_INVOICE_CASH_PRINT_FORMAT
    if not frappe.db.exists("Print Format", name):
        return
    doc = frappe.get_doc("Print Format", name)
    html = doc.html or ""
    original = html
    html = html.replace('{%- if doc.apply_discount_on == "Net Total" -%}', '{%- if doc.apply_discount_on == "Net Total" and (doc.additional_discount_percentage or 0) -%}')
    html = html.replace('{%- if doc.apply_discount_on == "Grand Total" -%}', '{%- if doc.apply_discount_on == "Grand Total" and (doc.additional_discount_percentage or 0) -%}')
    if "cash-summary" not in html:
        cash_rows = ('\n\t\t\t\t{% set cash_discount = get_wholesale_print_data(doc).get("cash_discount") or {} %}\n\t\t\t\t{% if cash_discount.get("enabled") %}'
                     '<tr class="cash-summary"><td colspan="2" class="text-right text-muted" style="border-top:2px solid #d8c49b;background:#f5f1e9;padding-right:30px !important;">现金付款折扣 ({{ cash_discount.rate }}%):</td><td class="text-right" style="border-top:2px solid #d8c49b;background:#f5f1e9;">-{{ format_print_money(cash_discount.amount, currency=doc.currency) }}</td></tr>'
                     '<tr class="cash-summary"><td colspan="2" class="text-right text-muted" style="background:#f5f1e9;padding-right:30px !important;">现金实收:</td><td class="text-right" style="background:#f5f1e9;"><b>{{ format_print_money(cash_discount.cash_paid, currency=doc.currency) }}</b></td></tr>{% endif %}\n')
        start = html.find('{% set cash_discount = get_wholesale_print_data(doc).get("cash_discount") or {} %}')
        end = html.find('\n\t\t<!-- Terms -->', start)
        close = html.rfind('\n\t\t\t</table>\n\t\t</div>', 0, start if start >= 0 else len(html))
        if close >= 0:
            if start >= 0 and end >= 0:
                html = html[:close] + cash_rows + html[close:start] + html[end:]
            else:
                html = html[:close] + cash_rows + html[close:]
    if html != original:
        doc.html = html
        doc.save(ignore_permissions=True)


def configure_sales_invoice_printing():
    """Use the app-owned invoice format only when the standard format is still active."""
    if not frappe.db.exists("Print Format", SALES_INVOICE_CASH_PRINT_FORMAT):
        return
    current = frappe.get_meta("Sales Invoice").default_print_format
    if current not in (None, "", "Sales Invoice with Item Image", SALES_INVOICE_CASH_PRINT_FORMAT):
        return
    frappe.make_property_setter(
        {
            "doctype": "Sales Invoice",
            "doctype_or_field": "DocType",
            "property": "default_print_format",
            "value": SALES_INVOICE_CASH_PRINT_FORMAT,
            "property_type": "Link",
        },
        validate_fields_for_doctype=False,
    )
    if not frappe.get_meta("POS Profile").has_field("default_print_format"):
        return
    for profile_name in frappe.get_all("POS Profile", filters={"company": "Solua Home, Lda"}, pluck="name"):
        current = frappe.db.get_value("POS Profile", profile_name, "default_print_format")
        if not current or current == "Sales Invoice with Item Image":
            frappe.db.set_value("POS Profile", profile_name, "default_print_format", SALES_INVOICE_CASH_PRINT_FORMAT)


def configure_pick_list_printing():
    """拣货单默认打印格式 + 单据单位下拉只列已维护换算关系的单位

    2026-09-26：现场拣货用「拣货单」（SPU/SKU/数量 + 拣货人/司机双列确认）。
    Stock Settings 的 allow_uom_with_conversion_rate_defined_in_item 打开后，
    单据行的单位下拉只列出该货号 UOM Conversion Detail 里已维护的单位（ERPNext
    保证每个物料至少有一行本位单位），避免选到没有换算关系的单位而被按 1:1 算错数量。
    幂等：默认格式只在未设置时写一次，不覆盖管理员后来的选择。
    """
    from frappe.utils import cint

    if not frappe.db.exists("Print Format", PICK_LIST_PRINT_FORMAT):
        return
    if not frappe.get_meta("Pick List").default_print_format:
        frappe.make_property_setter(
            {
                "doctype": "Pick List",
                "doctype_or_field": "DocType",
                "property": "default_print_format",
                "value": PICK_LIST_PRINT_FORMAT,
                "property_type": "Link",
            },
            validate_fields_for_doctype=False,
        )
    if not cint(frappe.db.get_single_value("Stock Settings", "allow_uom_with_conversion_rate_defined_in_item")):
        frappe.db.set_single_value("Stock Settings", "allow_uom_with_conversion_rate_defined_in_item", 1)


def sync_standard_print_formats():
    """导入 app 自带的标准打印格式（价格标签等）到数据库

    新版 frappe 的 migrate 只同步 app 模块目录下的 print_format，
    app 根目录下的 print_format 需要手动导入（放这里随 migrate 自动执行）。
    """
    import os

    from frappe.modules.import_file import import_file_by_path

    base = os.path.join(os.path.dirname(__file__), "print_format")
    if not os.path.isdir(base):
        return

    for folder in os.listdir(base):
        json_path = os.path.join(base, folder, f"{folder}.json")
        if not os.path.exists(json_path):
            continue
        try:
            with open(json_path, encoding="utf-8") as source:
                if is_retired_format(json.load(source).get("name")):
                    continue
            import_file_by_path(json_path, force=True, ignore_version=True)
            _sync_additional_notes_print_format(folder)
            frappe.db.commit()
        except Exception as e:
            frappe.log_error(f"打印格式导入失败 [{json_path}]: {e}", "solua_home.print_formats")
    _sync_pdf_page_margins()
    apply_reviewed_retirements()


def _sync_pdf_page_margins():
    """Keep one A4 margin and pagination policy for the four formal documents."""
    legacy_pattern = r"/\* SOLUA_PDF_(?:PAGE_MARGIN|PROPORTIONAL_SCALE)_V\d+ \*/.*?(?=/\* SOLUA_PDF_|$)"
    legacy_html_style_pattern = r"/\* SOLUA_PDF_(?:PAGE_MARGIN|PROPORTIONAL_SCALE)_V\d+ \*/.*?(?=/\* SOLUA_PDF_|</style>)"
    for name in SOLUA_A4_PRINT_FORMATS:
        if not frappe.db.exists("Print Format", name):
            continue
        doc = frappe.get_doc("Print Format", name)
        current_css = re.sub(legacy_pattern, "", doc.css or "", flags=re.S).rstrip()
        current_html = re.sub(legacy_html_style_pattern, "", doc.html or "", flags=re.S)
        if SOLUA_A4_LAYOUT_MARKER in current_css:
            current_css = re.sub(
                r"/\* SOLUA_PDF_LAYOUT_V1 \*/.*?(?=/\* SOLUA_PDF_|$)",
                SOLUA_A4_LAYOUT_CSS.strip(),
                current_css,
                flags=re.S,
            ).rstrip()
        else:
            current_css += SOLUA_A4_LAYOUT_CSS
        changed = current_css != (doc.css or "") or current_html != (doc.html or "")
        if changed:
            doc.css = current_css
            doc.html = current_html
            doc.save(ignore_permissions=True)


def _sync_additional_notes_print_format(folder):
    """保持三种批发单据的补充说明开关和输出幂等。"""
    specs = {
        "sales_order_wholesale_color": (
            "ORDER CONFIRMACAO(PT）",
            "{% set show_description = doc.get('custom_print_description') if doc.get('custom_print_description') is not none else 1 %}",
            "{% if doc.get('custom_print_color_qr') %}",
        ),
        "sales_order_wholesale_color_zh": (
            "客户订单确认单（中文颜色版）",
            "{% set show_description = doc.get('custom_print_description') if doc.get('custom_print_description') is not none else 1 %}",
            "{% if doc.get('custom_print_color_qr') %}",
        ),
        "delivery_note_guia_remessa": (
            "Guia de Remessa",
            "{% set show_traceability = 1 if traceability_setting and p.get('has_traceability') else 0 %}",
            "{% if doc.get('custom_print_color_qr') %}",
        ),
        "pick_list_simple": (
            "拣货单",
            "{% set p = get_pick_list_print_data(doc) %}",
            '<div id="footer-html"',
        ),
    }
    spec = specs.get(folder)
    if not spec:
        return
    name, set_marker, output_marker = spec
    doc = frappe.get_doc("Print Format", name) if frappe.db.exists("Print Format", name) else None
    if not doc:
        return
    if folder in ("sales_order_wholesale_color", "sales_order_wholesale_color_zh"):
        # Customer PDFs keep color quantities in the description; remove the separate color column permanently.
        html = doc.html or ""
        for old in (
            "{% set show_color_code = doc.get('custom_print_color_code') if doc.get('custom_print_color_code') is not none else 1 %}",
            "{% set show_cor = doc.get('custom_print_cor') if doc.get('custom_print_cor') is not none else 0 %}",
            "{% set show_color_code = 0 %}",
            "{% set show_cor = 0 %}",
            "{% if show_color_code %}<th class=\"col-color-code\">Cor</th>{% endif %}",
            "{% if show_color_code %}<th class=\"col-color-code\">颜色</th>{% endif %}",
            "{% if show_cor %}<th class=\"col-cor\">Cor / 颜色</th>{% endif %}",
            "{% if show_cor %}<th class=\"col-cor\">颜色</th>{% endif %}",
            "{% if show_color_code %}<td class=\"col-color-code\">{{ (item.color_code or '—') | e }}</td>{% endif %}",
            "{% if show_cor %}<td class=\"col-cor\">{{ (item.color or '—') | e }}</td>{% endif %}",
            " + show_color_code + show_cor",
            ".print-format .items .col-color-code, .print-format .items .col-cor { min-width: 16mm; white-space: nowrap; }",
            ".print-format .items .col-color-code, .print-format .items .col-cor,\n.print-format .wholesale-items .col-color-code, .print-format .wholesale-items .col-cor { min-width: 16mm; white-space: nowrap; }",
            ".print-format table.items .col-color-code,.print-format table.items .col-cor{display:none!important;}",
        ):
            html = html.replace(old, "")
        if html != doc.html:
            doc.html = html
            doc.save(ignore_permissions=True)
        css = doc.css or ""
        for old in (
            ".print-format .items .col-color-code, .print-format .items .col-cor { min-width: 16mm; white-space: nowrap; }",
            ".print-format .items .col-color-code, .print-format .items .col-cor,\n.print-format .wholesale-items .col-color-code, .print-format .wholesale-items .col-cor { min-width: 16mm; white-space: nowrap; }",
            ".print-format table.items .col-color-code,.print-format table.items .col-cor{display:none!important;}",
        ):
            css = css.replace(old, "")
        if css != (doc.css or ""):
            doc.css = css
            doc.save(ignore_permissions=True)
    if folder == "sales_order_wholesale_color":
        fit_marker = "/* SOLUA_PDF_FIT_V6 */"
        fit_css = (
            chr(10) + fit_marker + chr(10)
            + "@page{size:A4!important;}"
            + ".print-format{margin-top:12mm!important;margin-right:0!important;margin-bottom:0!important;margin-left:0!important;padding:0 8mm 8mm!important;max-width:none!important;width:100%!important;box-sizing:border-box!important;}"
            + ".print-format .solua-brand .solua-global-logo{top:0!important;}"
            + ".print-format table.items{table-layout:auto!important;width:100%!important;}"
            + ".print-format table.items th,.print-format table.items td{min-width:0!important;}"
            + ".print-format table.items .col-item{width:24mm!important;}"
            + ".print-format table.items .col-sku{width:27mm!important;}"
            + ".print-format table.items .col-barcode{width:31mm!important;}"
            + ".print-format table.items .col-description{width:50mm!important;}"
            + ".print-format table.items .col-qty{width:17mm!important;}"
            + ".print-format table.items .col-uom{width:10mm!important;}"
            + ".print-format table.items .col-rate,.print-format table.items .col-amount{width:22mm!important;}"
            + ".print-format table.items .col-color-code,.print-format table.items .col-cor{display:none!important;}"
            + ".print-format table.items .col-sku,.print-format table.items .col-barcode{"
            + "overflow:visible!important;text-overflow:clip!important;white-space:nowrap!important;}"
        )
        html = doc.html or ""
        changed = False
        if fit_marker not in (doc.css or ""):
            doc.css = (doc.css or "") + fit_css
            changed = True
        replacements = (
            (
                "{% set show_color_code = doc.get('custom_print_color_code') if doc.get('custom_print_color_code') is not none else 1 %}",
                "{% set show_color_code = 0 %}",
            ),
            (
                "{% set show_cor = doc.get('custom_print_cor') if doc.get('custom_print_cor') is not none else 0 %}",
                "{% set show_cor = 0 %}",
            ),
            (
                "{% if doc.get('custom_print_color_images') and item.image %}",
                "{% if item.image %}",
            ),
            (
                "{% if show_item_name %}<td>{% if doc.get('custom_print_color_images')",
                "{% if show_item_name %}<td class=" + chr(34) + "col-item" + chr(34) + ">{% if item.image %}",
            ),
            (
                "{% if show_item_name %}<td class=" + chr(34) + "col-item" + chr(34) + ">{% if doc.get('custom_print_color_images')",
                "{% if show_item_name %}<td class=" + chr(34) + "col-item" + chr(34) + ">{% if item.image %}",
            ),
            ("<th>Qt/数量</th>", "<th class=" + chr(34) + "col-qty" + chr(34) + ">Qt/数量</th>"),
            (
                '<td class="num">{{ format_print_money(item.rate, currency=doc.currency) }}</td><td class="num">{{ format_print_money(item.amount, currency=doc.currency) }}</td>',
                '<td class="col-rate num">{{ format_print_money(item.rate, currency=doc.currency) }}</td><td class="col-amount num">{{ format_print_money(item.amount, currency=doc.currency) }}</td>',
            ),
        )
        for old, new in replacements:
            updated = html.replace(old, new, 1)
            if updated != html:
                html = updated
                changed = True
        if html != doc.html:
            doc.html = html
        if changed:
            doc.save(ignore_permissions=True)
        variant_codes = (
            "{% if not p.get('customer_merged') and item.order_code and item.item_code and item.order_code != item.item_code %}<br><small>{{ item.item_code | e }}</small>{% endif %}",
            "{% if item.order_code and item.item_code and item.order_code != item.item_code %}<br><small>{{ item.item_code | e }}</small>{% endif %}",
        )
        html = doc.html or ""
        payment_marker = "<div class=\"block\">Plano de pagamento / \u4ed8\u6b3e\u5b89\u6392:"
        payment_start = html.find(payment_marker)
        if payment_start >= 0:
            payment_end = html.find("</div>", payment_start)
            if payment_end >= 0:
                html = html[:payment_start] + html[payment_end + len("</div>"):]
        for variant_code in variant_codes:
            html = html.replace(variant_code, "")
        html = html.replace(
            "{{ (item.order_code or item.item_code) | e }}",
            "{{ (item.order_code if p.get('customer_merged') else item.item_code) | e }}",
        )
        if html != doc.html:
            doc.html = html
            doc.save(ignore_permissions=True)
    if "custom_print_additional_notes" in doc.html:
        return
    show_set = "{% set show_additional_notes = doc.get('custom_print_additional_notes') if doc.get('custom_print_additional_notes') is not none else 1 %}"
    note = "{% if show_additional_notes and doc.get('custom_additional_notes') %}<div class=\"block\">补充说明 / Observações: {{ doc.get('custom_additional_notes') | e }}</div>{% endif %}"
    html = doc.html.replace(set_marker, set_marker + show_set, 1)
    html = html.replace(output_marker, note + output_marker, 1)
    doc.html = html
    doc.save(ignore_permissions=True)


def _lock_customer_sku_print_format():
    """Keep customer SKU output canonical after force-importing print-format JSON."""
    name = "ORDER CONFIRMACAO(PT）"
    try:
        doc = frappe.get_doc("Print Format", name)
    except Exception:
        return
    html = doc.html or ""
    html = html.replace(
        "{{ (item.order_code or item.item_code) | e }}",
        "{{ (item.order_code if p.get('customer_merged') else item.item_code) | e }}",
    )
    for old in (
        "{% if not p.get('customer_merged') and item.order_code and item.item_code and item.order_code != item.item_code %}<br><small>{{ item.item_code | e }}</small>{% endif %}",
        "{% if item.order_code and item.item_code and item.order_code != item.item_code %}<br><small>{{ item.item_code | e }}</small>{% endif %}",
    ):
        html = html.replace(old, "")
    if html != doc.html:
        doc.html = html
        doc.save(ignore_permissions=True)


def sync_standard_pages():
    """Import the standard Solua Home Desk page without changing routing now."""
    import os

    from frappe.modules.import_file import import_file_by_path

    base = os.path.join(os.path.dirname(__file__), "solua_wholesale", "page")
    for folder in os.listdir(base) if os.path.isdir(base) else []:
        json_path = os.path.join(base, folder, f"{folder}.json")
        if not os.path.exists(json_path):
            continue
        try:
            import_file_by_path(json_path, force=True, ignore_version=True)
            frappe.db.commit()
        except Exception as e:
            frappe.log_error(f"页面导入失败 [{json_path}]: {e}", "solua_home.pages")


def sync_whatsapp_doctypes():
    """Import the app-owned inbox DocTypes without exposing them in Desk."""
    import os
    from frappe.modules.import_file import import_file_by_path

    ensure_whatsapp_module()
    frappe.cache().delete_value("app_modules")
    frappe.setup_module_map(include_all_apps=True)
    base = os.path.join(os.path.dirname(__file__), "whatsapp_inbox", "doctype")
    for doctype_name in ("whatsapp_conversation", "whatsapp_message"):
        json_path = os.path.join(base, doctype_name, doctype_name + ".json")
        if not os.path.exists(json_path):
            raise RuntimeError("Missing WhatsApp DocType: " + json_path)
        import_file_by_path(json_path, force=True, ignore_version=True)


def ensure_stock_viewer_role():
    """Create the deskless role used by the read-only employee stock page."""
    if not frappe.db.exists("Role", STOCK_VIEWER_ROLE):
        frappe.get_doc({
            "doctype": "Role",
            "role_name": STOCK_VIEWER_ROLE,
            "desk_access": 0,
            "is_custom": 1,
        }).insert(ignore_permissions=True)
    return STOCK_VIEWER_ROLE


def ensure_stock_viewer_item_select_permission():
    """Allow ERPNext's stock resolver to select Item names without Item read access."""
    if not frappe.db.exists("Custom DocPerm", {"parent": "Item", "role": STOCK_VIEWER_ROLE, "permlevel": 0}):
        frappe.permissions.add_permission("Item", STOCK_VIEWER_ROLE, 0, "select")


def sync_employee_stock_query_log():
    """Import the read-only backend archives for employee stock audit events."""
    import os
    from frappe.modules.import_file import import_file_by_path

    base = os.path.join(os.path.dirname(__file__), "solua_wholesale", "doctype")
    for doctype_name in ("solua_employee_stock_query_log", "solua_employee_stock_login_log"):
        json_path = os.path.join(base, doctype_name, doctype_name + ".json")
        if not os.path.exists(json_path):
            raise RuntimeError("Missing employee stock audit DocType: " + json_path)
        import_file_by_path(json_path, force=True, ignore_version=True)


def add_translations():
    """导入中文翻译到数据库"""
    translations = {
        "Sales Invoice": "销售发票",
        "Sales Order": "销售订单",
        "Delivery Note": "交货单",
        "Quotation": "报价单",
        "Customer": "客户",
        "Customer Name": "客户名称",
        "Overdue": "逾期",
        "Pending": "待处理",
        "Pending Approval": "待审批",
        "Approved": "已审批",
        "Rejected": "已拒绝",
        "Fully Paid": "已全额付款",
        "Partially Paid": "部分付款",
        "Unpaid": "未付款",
        "Overdue Amount": "逾期金额",
        "Outstanding Amount": "未结金额",
        "Grand Total": "总计",
        "Net Total": "净额",
        "Discount Amount": "折扣金额",
        "Purchase Order": "采购订单",
        "Purchase Invoice": "采购发票",
        "Purchase Receipt": "采购收货",
        "Supplier": "供应商",
        "Supplier Name": "供应商名称",
        "Item": "物料",
        "Item Code": "物料编码",
        "Item Name": "物料名称",
        "Item Group": "物料分组",
        "UOM": "单位",
        "Quantity": "数量",
        "Rate": "单价",
        "Amount": "金额",
        "Warehouse": "仓库",
        "Stock": "库存",
        "Address": "地址",
        "Contact": "联系人",
        "Phone": "电话",
        "Email": "邮箱",
        "Status": "状态",
        "Created By": "创建人",
        "Modified By": "修改人",
        "Created": "创建时间",
        "Modified": "修改时间",
        "Enabled": "已启用",
        "Disabled": "已禁用",
        "Active": "激活",
        "Inactive": "未激活",
        "Yes": "是",
        "No": "否",
        "Save": "保存",
        "Cancel": "取消",
        "Submit": "提交",
        "Amend": "修改",
        "Print": "打印",
        "Download": "下载",
        "Upload": "上传",
        "Search": "搜索",
        "Filter": "筛选",
        "Clear": "清除",
        "Close": "关闭",
        "Open": "打开",
        "New": "新建",
        "Edit": "编辑",
        "Delete": "删除",
        "View": "查看",
        "List": "列表",
        "Report": "报表",
        "Dashboard": "仪表盘",
        "Settings": "设置",
        "Help": "帮助",
        "Error": "错误",
        "Warning": "警告",
        "Success": "成功",
        "Information": "信息",
        "Loading": "加载中",
        "No Data": "无数据",
        "This field is required": "此字段为必填",
        "Operation completed successfully": "操作成功完成",
        "Are you sure?": "确定吗？",
        "Confirm": "确认",
        "Continue": "继续",
        "Back": "返回",
        "Next": "下一步",
        "Finish": "完成",
        "Total": "合计",
        "Subtotal": "小计",
        "Tax": "税",
        "Discount": "折扣",
        "Shipping": "运费",
        "Payment": "付款",
        "Reference": "参考",
        "Description": "描述",
        "Notes": "备注",
        "Terms": "条款",
        "Valid Till": "有效期至",
        "Currency": "货币",
        "Exchange Rate": "汇率",
        "Customer Group": "客户分组",
        "Territory": "销售区域",
        "Sales Partner": "销售伙伴",
        "Campaign": "营销活动",
        "Lead": "潜在客户",
        "Opportunity": "商机",
        "Company": "公司",
        "Chart of Accounts": "会计科目表",
        "Journal Entry": "日记账",
        "Payment Entry": "付款单",
        "Budget": "预算",
        "Asset": "资产",
        "Task": "任务",
        "Project": "项目",
        "Issue": "问题",
        "Support Ticket": "支持工单",
        "Serial No": "序列号",
        "Batch No": "批次号",
        "Barcode": "条码",
        "Image": "图片",
        "Attachment": "附件",
        "Comment": "评论",
        "History": "历史",
        "Version": "版本",
        "Workflow": "工作流",
        "Approval": "审批",
        # Item Variant 相关
        "Has Variants": "启用多规格",
        "Variant Of": "所属模板",
        "Variant Based On": "变体依据",
        "Attributes": "规格属性",
        "Item Attribute": "物料属性",
        "Item Attribute Value": "属性值",
        "Attribute": "属性",
        "Attribute Value": "属性值",
        "Abbreviation": "缩写",
        "Numeric Values": "数值属性",
        "From Range": "起始范围",
        "To Range": "结束范围",
        "Increment": "增量",
        "Template Item": "模板物料",
        "Variant Item": "变体物料",
        "Variant": "变体",
        "Variants": "多规格",
        "Item Variant Settings": "物料变体设置",
        "Copy Fields to Variant": "复制字段到变体",
        "Do Not Update Variants": "不更新变体",
        "Allow Rename Attribute Value": "允许重命名属性值",
        # 自定义字段
        "SPU Code": "SPU编码",
        "Chinese Name": "中文名称",
        "Spec Summary": "规格摘要",
        "POS Short Name": "POS收银简称",
        "Main Image": "主图",
        "Color Swatch": "色卡图",
        "Swatch Image": "色卡图",
        "Color": "颜色",
        "Size": "尺码",
        "Material": "材质",
        # 颜色池（Cor 属性）
        "Branco": "白色",
        "Preto": "黑色",
        "Prata": "银色",
        "Cinza": "灰色",
        "Azul": "蓝色",
        "Vermelho": "红色",
        "Verde": "绿色",
        "Amarelo": "黄色",
        "Bege": "米色",
        "Laranja": "橙色",
        "Rosa": "粉色",
        "Roxo": "紫色",
        "Dourado": "金色",
        "Marrom": "棕色",
        "Turquesa": "青色",
        "Creme": "奶油色",
        # 批量生成变体
        "Bulk Create Variants": "批量生成变体",
        "Select Template Item": "选择模板物料",
        "Select Colors": "选择颜色",
        "Create Variants": "创建变体",
    }

    for source, translated in translations.items():
        try:
            if not frappe.db.exists("Translation", {"source_text": source, "language": "zh"}):
                doc = frappe.get_doc({
                    "doctype": "Translation",
                    "source_text": source,
                    "translated_text": translated,
                    "language": "zh",
                    "contributed": 0,
                })
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"翻译导入失败 [{source}]: {e}", "solua_home.translations")

    frappe.db.commit()


def add_custom_fields():
    """初始化自定义字段"""
    custom_fields = [
        {
            "dt": "Customer",
            "fieldname": "custom_contract_status",
            "label": "合同状态",
            "fieldtype": "Select",
            "options": "\n正常\n即将到期\n已到期\n已续约",
            "insert_after": "customer_name",
        },
    ]

    for field in custom_fields:
        try:
            if not frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}):
                doc = frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                })
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"自定义字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.custom_fields")

    frappe.db.commit()


def add_discount_approval_field():
    """销售发票折扣审批字段：审批密码输入框 + 审批标记（隐藏，仅内部使用）

    2026-08-08 升级为密码审批：管理员在「审批密码」字段输入公司配置的审批密码
    即放行；勾选框 custom_discount_approved 降级为内部标记，由代码校验密码后置位，
    界面上隐藏且只读（收银员无法自助勾选）。
    """
    fields = [
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_discount_approved",
            "label": "折扣超限已审批",
            "fieldtype": "Check",
            "insert_after": "additional_discount_account",
            "description": "内部审批标记：输入正确审批密码后自动置位，请勿手动勾选",
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_approval_password",
            "label": "审批密码",
            "fieldtype": "Password",
            "insert_after": "custom_discount_approved",
            "description": "含折扣单据提交需审批：管理员在此输入审批密码（密码在 设置→公司→Solua Home, Lda 中配置）",
        },
    ]

    for field in fields:
        try:
            if not frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}):
                doc = frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                })
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"折扣审批字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.custom_fields")

    # 审批标记隐藏为内部字段：界面不可见、不可勾选（只由代码置位）
    try:
        frappe.make_property_setter(
            {
                "doctype": "Sales Invoice",
                "doctype_or_field": "DocField",
                "field_name": "custom_discount_approved",
                "property": "hidden",
                "property_type": "Check",
                "value": 1,
            }
        )
        frappe.make_property_setter(
            {
                "doctype": "Sales Invoice",
                "doctype_or_field": "DocField",
                "field_name": "custom_discount_approved",
                "property": "read_only",
                "property_type": "Check",
                "value": 1,
            }
        )
    except Exception as e:
        frappe.log_error(f"折扣审批字段属性设置失败: {e}", "solua_home.custom_fields")

    frappe.db.commit()


def add_company_discount_settings():
    """公司级折扣审批配置：总开关 / 阈值 / 审批密码（在 设置→公司→Solua Home, Lda 中修改）"""
    fields = [
        {
            "dt": "Company",
            "fieldname": "custom_enable_discount_approval",
            "label": "启用折扣审批",
            "fieldtype": "Check",
            "default": "1",
            "insert_after": "country",
            "description": "开启后，折扣幅度超过阈值的销售发票需输入审批密码才能提交",
        },
        {
            "dt": "Company",
            "fieldname": "custom_discount_approval_threshold",
            "label": "折扣审批阈值（%）",
            "fieldtype": "Percent",
            "default": "0",
            "insert_after": "custom_enable_discount_approval",
            "description": "折扣幅度超过此值需审批；0 = 任何折扣都需审批",
        },
        {
            "dt": "Company",
            "fieldname": "custom_discount_approval_password",
            "label": "折扣审批密码",
            "fieldtype": "Password",
            "insert_after": "custom_discount_approval_threshold",
            "description": "管理员在销售发票「审批密码」字段输入此密码后放行；为空则视为不启用审批",
        },
    ]

    for field in fields:
        try:
            if not frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}):
                doc = frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                })
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"公司折扣审批字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.custom_fields")

    frappe.db.commit()


def add_pos_profile_settings():
    """POS Profile 独立开关：收银后自动开新单（与自动打印分开控制）

    2026-08-16：原实现把「自动开新单」绑在 print_receipt_on_order_complete 上
    （打印开=自动打印+自动开新单）。拆成独立开关后，打印与小票/开新单可分别控制：
    打印开+开新单开=打印完自动开新单；打印开+开新单关=只打印停留摘要页；
    打印关+开新单开=不打印直接自动开新单；打印关+开新单关=原生手动流程。
    """
    field = {
        "dt": "POS Profile",
        "fieldname": "custom_auto_new_order",
        "label": "收银后自动开新单",
        "fieldtype": "Check",
        "default": "1",
        "insert_after": "print_receipt_on_order_complete",
        "description": "收银完成后自动开始新订单（与「打印收据」独立控制）",
    }
    try:
        if not frappe.db.exists("Custom Field", {"dt": "POS Profile", "fieldname": field["fieldname"]}):
            doc = frappe.get_doc({
                "doctype": "Custom Field",
                **field,
                "owner": "Administrator",
            })
            doc.insert(ignore_permissions=True)
    except Exception as e:
        frappe.log_error(f"POS Profile 开关字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.custom_fields")

    # 存量 POS Profile 补默认值（新建字段对已有记录不生效，自动补 1 保持原行为）
    frappe.db.sql(
        "UPDATE `tabPOS Profile` SET custom_auto_new_order = 1 WHERE custom_auto_new_order IS NULL"
    )
    frappe.db.commit()


def add_payment_entry_discount_field():
    """Payment Entry shortcut for the standard same-day cash discount."""
    field = {
        "dt": "Payment Entry",
        "fieldname": "custom_payment_term",
        "label": "付款条件",
        "fieldtype": "Select",
        "options": "\nPRONTO PAGAMENTO",
        "insert_after": "mode_of_payment",
        "description": "选择后按引用发票总额自动填入3%现金折扣；付款单仍需手动提交。",
    }
    existing = frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]})
    if not existing:
        frappe.get_doc({"doctype": "Custom Field", **field, "owner": "Administrator"}).insert(
            ignore_permissions=True
        )
    else:
        frappe.db.set_value(
            "Custom Field",
            existing,
            {key: field[key] for key in ("label", "options", "insert_after", "description")},
        )
    frappe.db.commit()


def configure_pos_tax():
    """POS 增值税配置（模式 A：标签价含税，价内税拆分）

    2026-08-16：POS Profile 原本未挂税模板，POS 发票净额=总额（不含税）。
    模式 A = 零售标准：物料 standard_rate 即顾客实付价（含 IVA），
    模板 IVA - SH 的税额行 marked included_in_print_rate=1，系统自动拆分
    净额/税额（1500 → 1293.10 净 + 206.90 IVA），账上照记税但不多收顾客钱。

    幂等：可重复执行。模板已存在于库中（不负责创建，创建需配套科目表），
    只修正其税行标记、停用重复模板、给 POS Profile 挂模板。
    """
    template_name = "IVA - SH"
    if frappe.db.exists("Sales Taxes and Charges Template", template_name):
        # 模板是 master（is_submittable=0），但导入时 docstatus 异常为 1，
        # 会锁住后续修改（UpdateAfterSubmitError），归 0 恢复可编辑
        ds = frappe.db.get_value("Sales Taxes and Charges Template", template_name, "docstatus")
        if ds == 1:
            frappe.db.set_value("Sales Taxes and Charges Template", template_name, "docstatus", 0)

        tpl = frappe.get_doc("Sales Taxes and Charges Template", template_name)
        changed = False
        for row in tpl.taxes:
            if not row.included_in_print_rate:
                row.included_in_print_rate = 1
                changed = True
        if changed:
            tpl.save(ignore_permissions=True)

    # 停用重复模板（与 IVA - SH 同为 16%，避免误选）
    if frappe.db.exists("Sales Taxes and Charges Template", "Mozambique Tax - SH"):
        ds = frappe.db.get_value("Sales Taxes and Charges Template", "Mozambique Tax - SH", "docstatus")
        if ds == 1:
            frappe.db.set_value("Sales Taxes and Charges Template", "Mozambique Tax - SH", "docstatus", 0)
        frappe.db.set_value("Sales Taxes and Charges Template", "Mozambique Tax - SH", "disabled", 1)

    # POS Profile 挂税模板
    profile = frappe.db.get_value(
        "POS Profile",
        {"company": "Solua Home, Lda"},
        ["name", "taxes_and_charges"],
        as_dict=True,
    )
    if profile and profile.taxes_and_charges != template_name:
        doc = frappe.get_doc("POS Profile", profile.name)
        doc.taxes_and_charges = template_name
        doc.save(ignore_permissions=True)

    frappe.db.commit()


def add_item_attributes():
    """初始化 Item Attribute 框架（不含预填值，由用户自行添加属性值）

    颜色属性统一用 Cor（葡语池，见 add_color_pool），不再创建 Color/Colour。
    """
    attribute_names = ["Size", "Material", "Season", "Gender"]

    for attr_name in attribute_names:
        try:
            if frappe.db.exists("Item Attribute", attr_name):
                continue

            doc = frappe.get_doc({
                "doctype": "Item Attribute",
                "attribute_name": attr_name,
                "numeric_values": 0,
            })
            doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"Item Attribute 创建失败 [{attr_name}]: {e}", "solua_home.attributes")

    frappe.db.commit()


def add_variant_custom_fields():
    """添加多规格体系相关的自定义字段到 Item"""
    fields = [
        {
            "dt": "Item",
            "fieldname": "custom_spu_code",
            "label": "SPU编码",
            "fieldtype": "Data",
            "insert_after": "item_code",
            "description": "商品款号/主款编码，同一款不同规格共享此编码",
        },
        {
            "dt": "Item",
            "fieldname": "custom_chinese_name",
            "label": "中文显示名",
            "fieldtype": "Data",
            "insert_after": "item_name",
            "description": "门店或客户看到的中文商品名",
        },
        {
            "dt": "Item",
            "fieldname": "custom_spec_summary",
            "label": "规格摘要",
            "fieldtype": "Data",
            "insert_after": "custom_chinese_name",
            "description": "例如：红-M-纯棉，自动拼装或手动填写",
        },
        {
            "dt": "Item",
            "fieldname": "custom_pos_short_name",
            "label": "POS收银简称",
            "fieldtype": "Data",
            "insert_after": "custom_spec_summary",
            "description": "收银界面显示的简短名称",
        },
        {
            "dt": "Item",
            "fieldname": "custom_swatch_image",
            "label": "色卡图",
            "fieldtype": "Attach Image",
            "insert_after": "image",
            "description": "同款不同颜色的色卡小图",
        },
        {
            "dt": "Item Attribute Value",
            "fieldname": "swatch_image",
            "label": "色卡图",
            "fieldtype": "Attach Image",
            "insert_after": "abbr",
            "description": "该颜色值的色卡小图（POS 颜色弹窗/设计器显示）",
        },
    ]

    for field in fields:
        try:
            if not frappe.db.exists("Custom Field", {"dt": "Item", "fieldname": field["fieldname"]}):
                doc = frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                })
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"Variant 自定义字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.variant_fields")

    frappe.db.commit()


def add_color_card_fields():
    """为颜色变体补充色卡字段；固定色号保留数据但暂时停用。"""
    fields = [
        {
            "dt": "Item",
            "fieldname": "custom_color_code",
            "label": "固定色号",
            "fieldtype": "Data",
            "insert_after": "custom_pos_short_name",
            "depends_on": "eval:doc.variant_of",
            "hidden": 1,
            "read_only": 1,
            "in_list_view": 0,
            "description": "本款内固定的数字色号，例如 01、02；一旦使用不重新分配",
        },
        {
            "dt": "Item",
            "fieldname": "custom_order_code",
            "label": "对外订货货号",
            "fieldtype": "Data",
            "insert_after": "custom_color_code",
            "description": "客户使用的稳定货号；为空时公开页面回退使用 Item 编码",
        },
        {
            "dt": "Item",
            "fieldname": "custom_color_card_published",
            "label": "发布到公开色卡",
            "fieldtype": "Check",
            "insert_after": "custom_swatch_image",
            "default": "0",
            "description": "模板和具体颜色都勾选后，才会出现在 erp.solua.one/colors",
        },
    ]

    for field in fields:
        try:
            existing = frappe.db.get_value(
                "Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}, "name"
            )
            if existing:
                if field["fieldname"] == "custom_color_code":
                    # Retire the duplicate entry point without clearing historical values.
                    frappe.db.set_value("Custom Field", existing, {
                        "hidden": 1, "read_only": 1, "in_list_view": 0,
                    }, update_modified=False)
            else:
                frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                }).insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(
                f"色卡字段创建失败 [{field.get('fieldname')}]: {e}",
                "solua_home.color_card_fields",
            )

    frappe.db.commit()


def add_sales_color_print_fields():
    """给批发销售发票提供图片和二维码两个独立打印开关。"""
    fields = [
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_color_images",
            "label": "批发单显示颜色图片",
            "fieldtype": "Check",
            "insert_after": "is_pos",
            "default": "0",
            "allow_on_submit": 1,
            "description": "批发销售单打印格式开启时，显示每个颜色的实拍图",
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_color_qr",
            "label": "批发单显示色卡二维码",
            "fieldtype": "Check",
            "insert_after": "custom_print_color_images",
            "default": "0",
            "allow_on_submit": 1,
            "description": "批发销售单打印格式开启时，显示对应款式的公开色卡二维码",
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_item_name",
            "label": "销售单显示商品名称",
            "fieldtype": "Check",
            "insert_after": "custom_print_color_qr",
            "default": "1",
            "allow_on_submit": 1,
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_sku",
            "label": "销售单显示 SKU/货号",
            "fieldtype": "Check",
            "insert_after": "custom_print_item_name",
            "default": "1",
            "allow_on_submit": 1,
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_merge_order_code",
            "label": "客户打印合并同款货号",
            "fieldtype": "Check",
            "insert_after": "custom_print_sku",
            "default": "0",
            "allow_on_submit": 1,
            "hidden": 1,
            "read_only": 1,
            "description": "只影响客户打印；销售发票内部数据仍保留每个颜色变体的独立行",
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_color_code",
            "label": "销售单显示颜色",
            "fieldtype": "Check",
            "insert_after": "custom_print_merge_order_code",
            "default": "1",
            "allow_on_submit": 1,
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_cor",
            "label": "销售单显示 Cor/颜色",
            "fieldtype": "Check",
            "insert_after": "custom_print_color_code",
            "default": "0",
            "allow_on_submit": 1,
            "hidden": 1,
            "read_only": 1,
        },
        {
            "dt": "Sales Invoice",
            "fieldname": "custom_print_description",
            "label": "销售单显示商品描述",
            "fieldtype": "Check",
            "insert_after": "custom_print_cor",
            "default": "1",
            "allow_on_submit": 1,
        },
    ]

    for field in fields:
        try:
            existing = frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]})
            if not existing:
                frappe.get_doc({
                    "doctype": "Custom Field",
                    **field,
                    "owner": "Administrator",
                }).insert(ignore_permissions=True)
            elif field["fieldname"] in {"custom_print_merge_order_code", "custom_print_color_code", "custom_print_cor"}:
                updates = {key: field[key] for key in ("label", "hidden", "read_only") if key in field}
                if updates:
                    frappe.db.set_value("Custom Field", existing, updates)
        except Exception as e:
            frappe.log_error(
                f"销售单打印开关创建失败 [{field.get('fieldname')}]: {e}",
                "solua_home.color_card_fields",
            )

    frappe.db.commit()


def add_wholesale_fields(commit=True):
    """Add only the small snapshots needed for wholesale order/delivery prints."""
    fields = [
        {"dt": "Customer", "fieldname": "custom_print_merge_order_code_default", "label": "客户订单货号显示", "fieldtype": "Select", "options": "合并货号\n不合并货号", "default": "合并货号", "insert_after": "customer_group", "description": "新销售订单默认是否合并同款对外货号；订单保存后保留当时设置。"},
        {"dt": "Sales Order", "fieldname": "custom_price_difference_detail_html", "label": "差价明细（打印数据）", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "description": "差价明细打印快照，不参与会计计算。"},
        {"dt": "Sales Order", "fieldname": "custom_price_difference_detail_json", "label": "差价明细（结构化打印数据）", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "description": "差价明细结构化打印快照，不参与会计计算。"},
        {"dt": "Sales Invoice", "fieldname": "custom_price_difference_detail", "label": "差价明细", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "description": "差价摘要，不参与会计计算。"},
        {"dt": "Sales Invoice", "fieldname": "custom_price_difference_detail_html", "label": "差价明细（打印数据）", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "description": "差价明细打印快照，不参与会计计算。"},
        {"dt": "Sales Invoice", "fieldname": "custom_price_difference_detail_json", "label": "差价明细（结构化打印数据）", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "description": "差价明细结构化打印快照，不参与会计计算。"},
    ] + [
        {"dt": dt, "fieldname": "custom_wholesale_snapshot", "label": "Wholesale print snapshot",
         "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "no_copy": 1}
        for dt in ("Sales Order", "Delivery Note")
    ] + [
        {"dt": "Sales Order", "fieldname": "custom_store_name", "label": "客户门店名称", "fieldtype": "Data", "insert_after": "customer_name"},
        {"dt": "Sales Invoice", "fieldname": "custom_store_name", "label": "门店名称", "fieldtype": "Data", "read_only": 1, "no_copy": 1, "print_hide": 1, "insert_after": "customer_name"},
        {"dt": "Sales Order", "fieldname": "custom_store_phone", "label": "客户门店电话", "fieldtype": "Data", "insert_after": "custom_store_name"},
        {"dt": "Sales Order", "fieldname": "custom_store_address", "label": "客户门店地址记录", "fieldtype": "Link", "options": "Address", "hidden": 1, "read_only": 1, "no_copy": 1, "insert_after": "custom_store_phone"},
        {"dt": "Sales Order", "fieldname": "custom_customer_order_no", "label": "客户订单号", "fieldtype": "Data", "insert_after": "po_no"},
        {"dt": "Sales Order", "fieldname": "custom_payment_method", "label": "付款方式", "fieldtype": "Select", "options": "\n先款\n货到付款（COD）\n赊账\n定金+尾款", "insert_after": "payment_terms_template"},
        {"dt": "Sales Order", "fieldname": "custom_deposit_amount", "label": "定金金额", "fieldtype": "Currency", "insert_after": "custom_payment_method", "depends_on": "eval:doc.custom_payment_method=='定金+尾款'"},
        {"dt": "Sales Order", "fieldname": "custom_balance_due_date", "label": "尾款到期日", "fieldtype": "Date", "insert_after": "custom_deposit_amount", "depends_on": "eval:doc.custom_payment_method=='定金+尾款'"},
        {"dt": "Sales Order", "fieldname": "custom_invoice_plan", "label": "开票安排", "fieldtype": "Small Text", "insert_after": "terms"},
        {"dt": "Sales Order", "fieldname": "custom_additional_notes", "label": "补充说明", "fieldtype": "Small Text", "insert_after": "custom_invoice_plan"},
        {"dt": "Sales Order", "fieldname": "custom_print_color_images", "label": "订单显示颜色图片", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "insert_after": "letter_head"},
        {"dt": "Sales Order", "fieldname": "custom_print_color_qr", "label": "订单显示色卡二维码", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "insert_after": "custom_print_color_images"},
        {"dt": "Sales Order", "fieldname": "custom_print_item_name", "label": "订单显示商品名称", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_color_qr"},
        {"dt": "Sales Order", "fieldname": "custom_print_sku", "label": "订单显示 SKU/货号", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_item_name"},
        {"dt": "Sales Order", "fieldname": "custom_print_merge_order_code", "label": "客户打印合并同款货号", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "hidden": 1, "read_only": 1, "insert_after": "custom_print_sku", "description": "只影响客户打印；销售订单内部仍保留每个颜色变体的独立行"},
        {"dt": "Sales Order", "fieldname": "custom_print_color_code", "label": "订单显示颜色", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_merge_order_code"},
        {"dt": "Sales Order", "fieldname": "custom_print_cor", "label": "订单显示 Cor/颜色", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "hidden": 1, "read_only": 1, "insert_after": "custom_print_color_code"},
        {"dt": "Sales Order", "fieldname": "custom_print_description", "label": "订单显示商品描述", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_cor"},
        {"dt": "Sales Order", "fieldname": "custom_print_additional_notes", "label": "订单显示补充说明", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_description"},
        {"dt": "Sales Order", "fieldname": "custom_wecom_send_status", "label": "微信发送状态", "fieldtype": "Select", "options": "待发送\n发送中\n已发送\n部分成功\n失败", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
        {"dt": "Sales Order", "fieldname": "custom_wecom_send_error", "label": "微信发送错误", "fieldtype": "Small Text", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
        {"dt": "Sales Order", "fieldname": "custom_wecom_sent_at", "label": "微信发送时间", "fieldtype": "Datetime", "hidden": 1, "read_only": 1, "allow_on_submit": 1, "no_copy": 1},
        {"dt": "Sales Order Item", "fieldname": "custom_item_barcode", "label": "真实商品条码", "fieldtype": "Data", "read_only": 1, "in_list_view": 1, "no_copy": 1, "insert_after": "item_code", "description": "变体无独立条码时继承模板真实条码；绝不使用物料编码代替"},
        {"dt": "Sales Invoice", "fieldname": "custom_sales_invoice_custom_tab", "label": "提交前检查", "fieldtype": "Tab Break", "insert_after": "connections_tab"},
        {"dt": "Sales Invoice", "fieldname": "custom_sales_invoice_approval_summary", "label": "提交前检查", "fieldtype": "HTML", "insert_after": "custom_sales_invoice_custom_tab"},
        {"dt": "Sales Invoice", "fieldname": "custom_approver", "label": "审批人", "fieldtype": "Link", "options": "User", "hidden": 0, "read_only": 0, "insert_after": "custom_sales_invoice_approval_summary"},
        {"dt": "Sales Invoice", "fieldname": "custom_approval_date", "label": "审批日期", "fieldtype": "Date", "hidden": 0, "read_only": 0, "insert_after": "custom_approver"},
        {"dt": "Sales Invoice", "fieldname": "custom_sales_invoice_payment_terms_section", "label": "付款条件", "fieldtype": "Section Break", "insert_after": "due_date"},
        {"dt": "Sales Invoice", "fieldname": "custom_sales_invoice_payment_terms_notice", "label": "付款条件（现金付款可享3%折扣）", "fieldtype": "HTML", "insert_after": "custom_sales_invoice_payment_terms_section"},
        {"dt": "Delivery Note", "fieldname": "custom_delivery_missing_summary", "label": "提交资料", "fieldtype": "HTML", "insert_after": "address_and_contact_tab"},
        {"dt": "Delivery Note", "fieldname": "custom_store_name", "label": "客户门店名称", "fieldtype": "Data", "insert_after": "contact_info"},
        {"dt": "Delivery Note", "fieldname": "custom_store_phone", "label": "客户门店电话", "fieldtype": "Data", "insert_after": "custom_store_name"},
        {"dt": "Delivery Note", "fieldname": "custom_customer_order_no", "label": "客户订单号", "fieldtype": "Data", "insert_after": "shipping_address"},
        {"dt": "Delivery Note", "fieldname": "custom_departure_time", "label": "实际起运时间（可选）", "fieldtype": "Datetime", "insert_after": "custom_driver_phone"},
        {"dt": "Delivery Note", "fieldname": "custom_source_warehouse_address", "label": "发货仓库地址（可选）", "fieldtype": "Small Text", "insert_after": "custom_departure_time", "description": "公司与仓库目前同址：AV. DO TRABALHO, n.º 231, Cidade de Maputo；如以后分仓请在单据上维护当次地址"},
        {"dt": "Delivery Note", "fieldname": "custom_driver_phone", "label": "司机电话", "fieldtype": "Data", "fetch_from": "driver.cell_number", "read_only": 1, "insert_after": "driver_name"},
        {"dt": "Delivery Note", "fieldname": "custom_delivery_billing_section", "label": "开票资料", "fieldtype": "Section Break", "insert_after": "custom_source_warehouse_address"},
        {"dt": "Delivery Note", "fieldname": "custom_delivery_billing_info", "label": "关联销售订单与开票状态", "fieldtype": "HTML", "insert_after": "custom_delivery_billing_section"},
        {"dt": "Delivery Note", "fieldname": "custom_invoice_plan", "label": "开票安排（可选）", "fieldtype": "Small Text", "insert_after": "per_billed"},
        {"dt": "Delivery Note", "fieldname": "custom_additional_notes", "label": "补充说明", "fieldtype": "Small Text", "insert_after": "custom_invoice_plan"},
        {"dt": "Delivery Note", "fieldname": "custom_delivery_signoff_section", "label": "签收资料", "fieldtype": "Section Break", "insert_after": "custom_invoice_plan"},
        {"dt": "Delivery Note", "fieldname": "custom_box_count", "label": "箱数", "fieldtype": "Int", "insert_after": "custom_delivery_signoff_section", "description": "适用时填写；不适用留空"},
        {"dt": "Delivery Note", "fieldname": "custom_pallet_count", "label": "托盘数", "fieldtype": "Int", "insert_after": "custom_box_count", "description": "适用时填写；不适用留空"},
        {"dt": "Delivery Note", "fieldname": "custom_delivery_notes", "label": "差异/退货备注", "fieldtype": "Small Text", "insert_after": "custom_pallet_count"},
        {"dt": "Delivery Note", "fieldname": "custom_signature_name", "label": "签收姓名", "fieldtype": "Data", "insert_after": "custom_delivery_notes"},
        {"dt": "Delivery Note", "fieldname": "custom_signature_date", "label": "签收日期", "fieldtype": "Date", "insert_after": "custom_signature_name"},
        {"dt": "Delivery Note", "fieldname": "custom_print_color_images", "label": "送货单显示颜色图片", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "insert_after": "letter_head"},
        {"dt": "Delivery Note", "fieldname": "custom_print_color_qr", "label": "送货单显示色卡二维码", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "insert_after": "custom_print_color_images"},
        {"dt": "Delivery Note", "fieldname": "custom_print_item_name", "label": "送货单显示商品名称", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_color_qr"},
        {"dt": "Delivery Note", "fieldname": "custom_print_sku", "label": "送货单显示 SKU/货号", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_item_name"},
        {"dt": "Delivery Note", "fieldname": "custom_print_color_code", "label": "送货单显示颜色", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_sku"},
        {"dt": "Delivery Note", "fieldname": "custom_print_cor", "label": "送货单显示 Cor/颜色", "fieldtype": "Check", "default": "0", "allow_on_submit": 1, "hidden": 1, "read_only": 1, "insert_after": "custom_print_color_code"},
        {"dt": "Delivery Note", "fieldname": "custom_print_description", "label": "送货单显示商品描述", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_cor"},
        {"dt": "Delivery Note", "fieldname": "custom_print_ordered_before", "label": "送货单显示订购/此前已交付", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_description"},
        {"dt": "Delivery Note", "fieldname": "custom_print_current_remaining", "label": "送货单显示本次/剩余", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_ordered_before"},
        {"dt": "Delivery Note", "fieldname": "custom_print_quantity", "label": "送货单显示数量列", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_current_remaining", "description": "独立控制 Guia de Remessa 商品明细中的数量列；不依赖本次/剩余开关"},
        {"dt": "Delivery Note", "fieldname": "custom_print_rate", "label": "送货单显示单价", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_quantity", "description": "独立控制 Guia de Remessa 商品明细中的单价列"},
        {"dt": "Delivery Note", "fieldname": "custom_print_amount", "label": "送货单显示金额", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_rate", "description": "独立控制 Guia de Remessa 商品明细中的金额列"},
        {"dt": "Delivery Note", "fieldname": "custom_print_traceability", "label": "送货单显示追溯信息", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_amount", "description": "显示 batch_no、serial_no、serial_and_batch_bundle；无数据时自动隐藏"},
        {"dt": "Delivery Note", "fieldname": "custom_print_additional_notes", "label": "送货单显示补充说明", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_print_traceability"},
        {"dt": "Delivery Note Item", "fieldname": "custom_ordered_qty", "label": "订购数量", "fieldtype": "Float", "read_only": 1, "insert_after": "qty"},
        {"dt": "Delivery Note Item", "fieldname": "custom_delivered_before_qty", "label": "此前累计送货", "fieldtype": "Float", "read_only": 1, "insert_after": "custom_ordered_qty"},
        {"dt": "Delivery Note Item", "fieldname": "custom_remaining_qty", "label": "本次后剩余", "fieldtype": "Float", "read_only": 1, "insert_after": "custom_delivered_before_qty"},
        {"dt": "Pick List", "fieldname": "custom_sales_order", "label": "销售订单", "fieldtype": "Link", "options": "Sales Order", "read_only": 1, "in_list_view": 1, "insert_after": "customer", "description": "记录本拣货单的销售订单来源，即使库存不足导致拣货行未生成。"},
        {"dt": "Pick List", "fieldname": "custom_sales_order_comparison_data", "label": "销售订单对比快照", "fieldtype": "Long Text", "hidden": 1, "read_only": 1, "no_copy": 1, "insert_after": "custom_sales_order"},
        {"dt": "Pick List", "fieldname": "custom_pick_result", "label": "拣货结果", "fieldtype": "Select", "options": "待拣货\n已拣齐\n部分拣货\n缺货待补", "default": "待拣货", "insert_after": "purpose", "in_list_view": 1, "description": "打印后按实际拣货结果填写；部分拣货或缺货待补不会自动补齐数量。"},
        {"dt": "Pick List", "fieldname": "custom_shortage_note", "label": "缺货说明", "fieldtype": "Small Text", "insert_after": "custom_pick_result", "description": "选择缺货待补时必填，记录缺货物料/数量及后续处理。"},
        {"dt": "Pick List", "fieldname": "custom_additional_notes", "label": "补充说明", "fieldtype": "Small Text", "insert_after": "custom_shortage_note"},
        {"dt": "Pick List", "fieldname": "custom_print_additional_notes", "label": "拣货单显示补充说明", "fieldtype": "Check", "default": "1", "allow_on_submit": 1, "insert_after": "custom_additional_notes"},
        {"dt": "Pick List", "fieldname": "custom_order_comparison_tab", "label": "订单对比区", "fieldtype": "Tab Break", "insert_after": "locations"},
        {"dt": "Pick List", "fieldname": "custom_sales_order_comparison", "label": "订单对比明细", "fieldtype": "HTML", "insert_after": "custom_order_comparison_tab"},
        {"dt": "Pick List Item", "fieldname": "custom_additional_notes", "label": "补充说明", "fieldtype": "Small Text", "read_only": 1, "in_list_view": 1, "insert_after": "description"},
    ]
    for field in fields:
        existing = frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]})
        if not existing:
            frappe.get_doc({"doctype": "Custom Field", **field, "owner": "Administrator"}).insert(ignore_permissions=True)
        elif field["dt"] == "Delivery Note":
            updates = {key: field[key] for key in ("insert_after", "label", "fetch_from", "read_only", "hidden") if key in field}
            if updates:
                frappe.db.set_value("Custom Field", existing, updates)
        elif field["dt"] in {"Pick List", "Pick List Item"}:
            updates = {key: field[key] for key in ("insert_after", "label", "options", "default", "read_only", "hidden", "no_copy", "in_list_view", "description") if key in field}
            if updates:
                frappe.db.set_value("Custom Field", existing, updates)
        elif field["dt"] == "Sales Order" and field["fieldname"] in {"custom_print_merge_order_code", "custom_print_color_code", "custom_print_cor"}:
            updates = {key: field[key] for key in ("label", "hidden", "read_only") if key in field}
            if updates:
                frappe.db.set_value("Custom Field", existing, updates)
        elif field["dt"] == "Customer" and field["fieldname"] == "custom_print_merge_order_code_default":
            updates = {key: field[key] for key in ("label", "options", "default", "insert_after", "description") if key in field}
            if updates:
                frappe.db.set_value("Custom Field", existing, updates)
        elif field["dt"] == "Sales Invoice" and field["fieldname"] in {
            "custom_sales_invoice_custom_tab", "custom_sales_invoice_approval_summary",
            "custom_approver", "custom_approval_date", "custom_sales_invoice_payment_terms_section",
            "custom_sales_invoice_payment_terms_notice",
        }:
            updates = {key: field[key] for key in ("label", "insert_after", "hidden", "read_only") if key in field}
            if updates:
                frappe.db.set_value("Custom Field", existing, updates)

    duplicate_notes = frappe.db.exists("Custom Field", {"dt": "Sales Order Item", "fieldname": "custom_additional_notes"})
    if duplicate_notes:
        frappe.delete_doc("Custom Field", duplicate_notes, force=True)

    for field_name, prop, value, prop_type in (
        ("address_and_contact_tab", "label", "送货与开票", "Data"),
        ("contact_info", "label", "客户门店", "Data"),
        ("contact_info", "insert_after", "custom_delivery_missing_summary", "Data"),
        ("shipping_address_section", "insert_after", "custom_store_phone", "Data"),
        ("transporter_info", "label", "运输资料", "Data"),
        ("transporter_info", "insert_after", "custom_customer_order_no", "Data"),
        ("shipping_address_name", "insert_after", "shipping_address_section", "Data"),
        ("vehicle_no", "fieldtype", "Link", "Data"),
        ("vehicle_no", "options", "Vehicle", "Data"),
        ("vehicle_no", "insert_after", "transporter", "Data"),
        ("driver", "insert_after", "vehicle_no", "Data"),
        ("driver_name", "insert_after", "driver", "Data"),
        ("per_billed", "insert_after", "custom_delivery_billing_info", "Data"),
    ):
        frappe.make_property_setter({
            "doctype": "Delivery Note", "doctype_or_field": "DocField", "fieldname": field_name,
            "property": prop, "property_type": prop_type, "value": value,
        })

    frappe.clear_cache(doctype="Delivery Note")
    order = [field.fieldname for field in frappe.get_meta("Delivery Note").fields]
    delivery_fields = [
        "transporter_info", "transporter", "vehicle_no", "driver", "driver_name",
        "custom_driver_phone", "custom_departure_time", "custom_source_warehouse_address",
        "lr_no", "delivery_trip", "col_break34", "transporter_name", "lr_date",
        "custom_delivery_billing_section", "custom_delivery_billing_info", "per_billed",
        "custom_invoice_plan", "custom_delivery_signoff_section", "custom_box_count",
        "custom_pallet_count", "custom_delivery_notes", "custom_signature_name", "custom_signature_date",
    ]
    present = [name for name in delivery_fields if name in order]
    for name in present:
        order.remove(name)
    if "company_contact_person" in order:
        position = order.index("company_contact_person") + 1
        order[position:position] = present
        frappe.make_property_setter({
            "doctype": "Delivery Note", "doctype_or_field": "DocType",
            "property": "field_order", "value": json.dumps(order),
        })
    if commit:
        frappe.db.commit()


def add_print_settings_fields():
    """Add the global controls used by Solua Print Formats."""
    fields = [
        {
            "dt": "Print Settings",
            "fieldname": "custom_solua_print_font_size",
            "label": "Solua 打印基础字号（pt）",
            "fieldtype": "Int",
            "default": "10",
            "description": "Solua 自定义打印格式的基础字号，允许 8–14 pt",
            "insert_after": "print_uom_after_quantity",
        },
        {
            "dt": "Print Settings",
            "fieldname": "custom_solua_print_density",
            "label": "Solua 打印密度",
            "fieldtype": "Select",
            "options": "紧凑\n标准",
            "default": "紧凑",
            "description": "紧凑减少行间距；标准增加可读空间",
            "insert_after": "custom_solua_print_font_size",
        },
        {
            "dt": "Print Settings",
            "fieldname": "custom_solua_print_item_borders",
            "label": "Solua 商品信息边框",
            "fieldtype": "Check",
            "default": "1",
            "description": "控制商品明细表是否显示单元格边框",
            "insert_after": "custom_solua_print_density",
        },
    ]
    for field in fields:
        if not frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}):
            frappe.get_doc({"doctype": "Custom Field", **field, "owner": "Administrator"}).insert(ignore_permissions=True)
    frappe.db.commit()


# 窗帘颜色池（Cor 属性）：全部常用颜色 + 唯一缩写
# 变体编码 = 模板编码-缩写（如 CR-001-PR = Preto 黑）；缩写必须全局唯一
CURTAIN_COLOR_POOL = [
    ("Branco", "BR"),      # 白
    ("Preto", "PR"),       # 黑
    ("Prata", "PT"),       # 银（PT 避免与 Preto 的 PR 冲突）
    ("Cinza", "CZ"),       # 灰
    ("Azul", "AZ"),        # 蓝
    ("Vermelho", "VM"),    # 红
    ("Verde", "VD"),       # 绿
    ("Amarelo", "AM"),     # 黄
    ("Bege", "BG"),        # 米
    ("Laranja", "LJ"),     # 橙
    ("Rosa", "RS"),        # 粉
    ("Roxo", "RX"),        # 紫
    ("Dourado", "DR"),     # 金
    ("Marrom", "MR"),      # 棕
    ("Turquesa", "TQ"),    # 青
    ("Creme", "CM"),       # 奶油
]


def add_color_pool():
    """初始化/更新窗帘颜色池（Cor 属性 16 色，缩写唯一）

    - 属性不存在则创建；已存在则按 CURTAIN_COLOR_POOL 重建颜色值
    - 幂等：可重复执行，不会重复插入
    """
    if not frappe.db.exists("Item Attribute", "Cor"):
        doc = frappe.get_doc({
            "doctype": "Item Attribute",
            "attribute_name": "Cor",
            "numeric_values": 0,
        })
        doc.insert(ignore_permissions=True)

    attr = frappe.get_doc("Item Attribute", "Cor")
    # 校验缩写唯一性
    abbrs = [a for _, a in CURTAIN_COLOR_POOL]
    dupes = {x for x in abbrs if abbrs.count(x) > 1}
    if dupes:
        frappe.log_error(f"颜色池缩写重复: {dupes}", "solua_home.color_pool")
        raise ValueError(f"Color pool abbreviations conflict: {dupes}")

    existing = {v.attribute_value for v in attr.item_attribute_values}
    changed = False

    # 生产环境可能已经用数字色号（例如 09）创建了变体。
    # 只补充缺失的颜色池值，不删除或重写任何已有值，避免触发
    # ERPNext 对已被 Item 使用的 Item Attribute Value 的保护校验。
    for value, abbr in CURTAIN_COLOR_POOL:
        if value in existing:
            continue
        attr.append("item_attribute_values", {"attribute_value": value, "abbr": abbr})
        changed = True

    if changed:
        attr.save(ignore_permissions=True)
        frappe.db.commit()
    return len(CURTAIN_COLOR_POOL)


def clear_prefilled_attributes():
    """清除服务器上已预填的属性值（改为空框架）"""
    import frappe

    for attr_name in ["Size", "Material", "Season", "Gender"]:
        try:
            if not frappe.db.exists("Item Attribute", attr_name):
                continue

            attr = frappe.get_doc("Item Attribute", attr_name)
            if attr.item_attribute_values:
                attr.item_attribute_values = []
                attr.save(ignore_permissions=True)
                print(f"  ✓ {attr_name}: values cleared")
            else:
                print(f"  - {attr_name}: already empty")
        except Exception as e:
            print(f"  ✗ {attr_name}: error - {e}")

    frappe.db.commit()
    print("Done: all attribute values cleared")

def configure_item_variant_settings():
    """配置 Item Variant Settings（复制字段到变体）"""
    try:
        settings = frappe.get_single("Item Variant Settings")

        fields_to_copy = [
            "item_name",
            "description",
            "image",
            "stock_uom",
            "brand",
            "item_group",
            "custom_chinese_name",
            "custom_spu_code",
            "custom_swatch_image",
        ]

        existing_fields = {row.field_name for row in settings.fields}
        changed = False

        for field_name in fields_to_copy:
            if field_name not in existing_fields:
                settings.append("fields", {"field_name": field_name})
                changed = True

        if changed:
            settings.save(ignore_permissions=True)
    except Exception as e:
        frappe.log_error(f"Item Variant Settings 配置失败: {e}", "solua_home.variant_settings")

    frappe.db.commit()


def add_member_system_fields():
    """会员系统自定义字段 + 会员方案初始化"""
    customer_fields = [
        {
            "dt": "Customer",
            "fieldname": "custom_member_card_no",
            "label": "会员卡号",
            "fieldtype": "Data",
            "insert_after": "customer_name",
            "unique": 1,
            "description": "唯一会员卡号，用于 POS 扫码识别",
        },
        {
            "dt": "Customer",
            "fieldname": "custom_stored_value",
            "label": "储值余额",
            "fieldtype": "Currency",
            "insert_after": "custom_member_card_no",
            "default": "0",
            "description": "会员储值卡余额",
        },
        {
            "dt": "Customer",
            "fieldname": "custom_member_since",
            "label": "入会日期",
            "fieldtype": "Date",
            "insert_after": "custom_stored_value",
        },
        {
            "dt": "Customer",
            "fieldname": "custom_total_points",
            "label": "累计积分",
            "fieldtype": "Int",
            "insert_after": "custom_member_since",
            "read_only": 1,
        },
    ]
    for field in customer_fields:
        try:
            if not frappe.db.exists("Custom Field", {"dt": field["dt"], "fieldname": field["fieldname"]}):
                doc = frappe.get_doc({"doctype": "Custom Field", **field, "owner": "Administrator"})
                doc.insert(ignore_permissions=True)
        except Exception as e:
            frappe.log_error(f"会员字段创建失败 [{field.get('fieldname')}]: {e}", "solua_home.member_fields")

    # Sales Invoice 充值标记
    inv_field = {
        "dt": "Sales Invoice",
        "fieldname": "custom_is_topup",
        "label": "储值充值",
        "fieldtype": "Check",
        "insert_after": "is_pos",
    }
    try:
        if not frappe.db.exists("Custom Field", {"dt": inv_field["dt"], "fieldname": inv_field["fieldname"]}):
            doc = frappe.get_doc({"doctype": "Custom Field", **inv_field, "owner": "Administrator"})
            doc.insert(ignore_permissions=True)
    except Exception as e:
        frappe.log_error(f"充值标记字段创建失败: {e}", "solua_home.member_fields")

    # 初始化默认会员方案
    try:
        from solua_home.api.member import ensure_loyalty_program
        ensure_loyalty_program()
    except Exception as e:
        frappe.log_error(f"会员方案初始化失败: {e}", "solua_home.member_fields")

    frappe.db.commit()
