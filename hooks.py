app_name = "solua_home"
app_title = "Solua Home 定制"
app_publisher = "Solua Home, Lda"
app_description = "Solua Home 生产定制：POS 扫码选色、多规格变体、中文翻译、业务校验"
app_icon = "fa fa-home"
app_color = "#3498db"
app_email = "admin@solua.one"
app_license = "GNU General Public License (v3)"
source_link = "https://github.com/a83986475/solua-erp"
app_logo_url = "/assets/solua_home/logo.png"
app_home = "."

# ------------------- DocType 事件钩子 -------------------
doc_events = {
    # ========== 销售模块 ==========
    "Sales Invoice": {
        "before_validate": ["solua_home.invoice_stock_guard.validate_stock_update", "solua_home.api.sales.before_validate_sales_invoice", "solua_home.cash_discount.before_validate_sales_document"],
        "validate": ["solua_home.api.sales.validate_sales_invoice", "solua_home.cash_discount.validate_sales_document"],
        "on_submit": [
            "solua_home.api.sales.on_invoice_submitted",
            "solua_home.item_metrics.on_stock_voucher_change",
        ],
        "on_cancel": [
            "solua_home.api.sales.on_invoice_cancelled",
            "solua_home.item_metrics.on_stock_voucher_change",
        ],
    },
    "Sales Order": {
        "before_validate": [
            "solua_home.cash_discount.before_validate_sales_document",
            "solua_home.api.wecom.apply_customer_print_preference",
        ],
        "validate": ["solua_home.api.sales.validate_sales_order", "solua_home.cash_discount.validate_sales_document"],
        "before_save": "solua_home.api.sales.sort_sales_order_items_by_rate",
        "before_submit": [
            "solua_home.api.sales.sort_sales_order_items_by_rate",
            "solua_home.api.sales.validate_sales_order_stock",
            "solua_home.printing.wholesale.prepare_print_snapshot",
        ],
        "on_submit": "solua_home.api.wecom.enqueue_sales_order_submit_send",
        "before_update_after_submit": [
            "solua_home.api.auto_pick_list.block_change_with_draft",
            "solua_home.api.sales.sort_sales_order_items_by_rate",
            "solua_home.api.sales.validate_sales_order_stock",
        ],
        "on_update_after_submit": [
            "solua_home.api.auto_pick_list.create_after_order_change",
            "solua_home.api.wecom.enqueue_sales_order_update_send",
        ],
    },
    "Payment Entry": {
        "before_validate": "solua_home.cash_discount.validate_payment_entry",
        "validate": "solua_home.cash_discount.validate_payment_entry",
        "before_submit": "solua_home.cash_discount.validate_payment_entry",
        "before_update_after_submit": "solua_home.cash_discount.validate_payment_entry",
        "on_submit": "solua_home.api.telegram.enqueue_payment_margin_check",
    },
    "Quotation": {
        "validate": "solua_home.api.sales.validate_quotation",
    },
    "Customer": {
        "validate": "solua_home.api.sales.validate_customer",
        "after_insert": "solua_home.api.sales.after_customer_created",
    },

    # ========== 采购模块 ==========
    "Purchase Order": {
        "validate": "solua_home.api.buying.validate_purchase_order",
    },
    "Purchase Invoice": {
        "on_submit": "solua_home.item_metrics.on_stock_voucher_change",
        "on_cancel": "solua_home.item_metrics.on_stock_voucher_change",
        "validate": "solua_home.api.buying.validate_purchase_invoice",
    },
    "Supplier": {
        "validate": "solua_home.api.buying.validate_supplier",
    },

    # ========== 库存模块 ==========
    "Item": {
        "before_validate": "solua_home.api.stock.before_validate_item",
        "validate": "solua_home.api.stock.validate_item",
        "after_insert": "solua_home.api.stock.auto_create_item_price",
        "on_update": "solua_home.item_metrics.on_item_change",
    },
    "Item Price": {
        "after_insert": "solua_home.item_metrics.on_item_price_change",
        "on_update": "solua_home.item_metrics.on_item_price_change",
        "on_trash": "solua_home.item_metrics.on_item_price_change",
    },
    "Stock Entry": {
        "validate": "solua_home.api.stock.validate_transaction_quantities",
        "on_submit": [
            "solua_home.api.stock.on_stock_entry_submitted",
            "solua_home.item_metrics.on_stock_voucher_change",
        ],
        "on_cancel": [
            "solua_home.item_metrics.on_stock_voucher_change",
        ],
    },
    "Stock Reconciliation": {
        "validate": "solua_home.api.stock.validate_stock_reconciliation_quantities",
        "on_submit": "solua_home.item_metrics.on_stock_voucher_change",
        "on_cancel": "solua_home.item_metrics.on_stock_voucher_change",
    },
    "Delivery Note": {
        "validate": [
            "solua_home.api.stock.validate_delivery_note",
            "solua_home.api.stock.prepare_delivery_snapshot",
        ],
        "after_insert": "solua_home.api.stock.sync_delivery_contact_phone",
        "on_update": "solua_home.api.stock.sync_delivery_contact_phone",
        "on_submit": [
            "solua_home.item_metrics.on_stock_voucher_change",
            "solua_home.api.stock.close_sales_order_after_return",
        ],
        "on_cancel": "solua_home.item_metrics.on_stock_voucher_change",
        "before_submit": [
            "solua_home.api.stock.validate_delivery_route",
            "solua_home.api.stock.prepare_delivery_snapshot",
            "solua_home.printing.wholesale.prepare_print_snapshot",
        ],
    },
    "Purchase Receipt": {
        "on_submit": "solua_home.item_metrics.on_stock_voucher_change",
        "on_cancel": "solua_home.item_metrics.on_stock_voucher_change",
        "validate": "solua_home.api.stock.validate_transaction_quantities",
    },
    "POS Invoice": {
        "on_submit": "solua_home.item_metrics.on_stock_voucher_change",
        "on_cancel": "solua_home.item_metrics.on_stock_voucher_change",
    },
    "Material Request": {
        "validate": "solua_home.api.stock.validate_transaction_quantities",
    },
    "Pick List": {
        "before_insert": "solua_home.api.stock.copy_sales_order_pick_notes",
        "validate": [
            "solua_home.api.stock.validate_single_draft_source",
            "solua_home.api.stock.copy_sales_order_pick_notes",
            "solua_home.api.stock.validate_transaction_quantities",
            "solua_home.api.stock.validate_pick_list_result",
        ],
        "before_submit": "solua_home.api.stock.validate_pick_list_before_submit",
    },
    "Packing Slip": {
        "validate": "solua_home.api.stock.validate_transaction_quantities",
    },
    "Request for Quotation": {
        "validate": "solua_home.api.stock.validate_transaction_quantities",
    },
    "Supplier Quotation": {
        "validate": "solua_home.api.stock.validate_transaction_quantities",
    },
    "Product Bundle Definition": {
        "validate": "solua_home.api.stock.validate_product_bundle_definition",
    },
    "Pricing Rule": {
        "validate": "solua_home.api.promotion.validate_promotion_quantities",
    },
    # 允许负库存与 POS「禁止超卖」保持一致（两个字段语义相反）
    "Stock Settings": {
        "on_update": "solua_home.api.stock_settings.sync_from_stock_settings",
    },
    "POS Profile": {
        "on_update": "solua_home.api.stock_settings.sync_from_pos_profile",
    },
    "Print Settings": {
        "validate": "solua_home.printing.wholesale.validate_print_settings",
    },

    # ========== 通用 ==========
    "Address": {
        "validate": "solua_home.api.common.validate_address",
    },
    "Contact": {
        "validate": "solua_home.api.common.validate_contact",
    },
}

before_request = [
    "solua_home.api.delete_guard.install",
]

on_session_creation = [
    "solua_home.api.mobile.log_employee_stock_login",
]

on_logout = [
    "solua_home.api.mobile.log_employee_stock_logout",
]

# ------------------- 类重写 -------------------
extend_doctype_class = {
    "Report": "solua_home.override.report.AcceleratedReport",
    "Sales Invoice": "solua_home.override.sales_invoice.CustomSalesInvoice",
    "Sales Order": "solua_home.override.sales_order.CustomSalesOrder",
    "Delivery Note": "solua_home.override.delivery_note.CustomDeliveryNote",
    "Pick List": "solua_home.override.pick_list.CustomPickList",
}

override_whitelisted_methods = {
    "frappe.client.delete": "solua_home.api.delete_guard.delete",
    "frappe.desk.reportview.delete_items": "solua_home.api.delete_guard.delete_items",
    "erpnext.selling.doctype.sales_order.sales_order.update_status": "solua_home.api.order_status.update_status",
    "erpnext.selling.doctype.sales_order.sales_order.close_or_unclose_sales_orders": "solua_home.api.order_status.close_or_unclose_sales_orders",
    "erpnext.controllers.accounts_controller.update_child_qty_rate": "solua_home.api.child_items.update_child_qty_rate",
    "erpnext.selling.doctype.sales_order.mapper.make_delivery_note": "solua_home.api.stock.make_delivery_note",
    "erpnext.selling.doctype.sales_order.mapper.make_sales_invoice": "solua_home.api.unbilled.make_sales_invoice_from_sales_order",
    "erpnext.stock.doctype.delivery_note.mapper.make_sales_invoice": "solua_home.api.unbilled.make_sales_invoice",
    "erpnext.selling.doctype.sales_order.mapper.create_pick_list": "solua_home.api.stock.create_pick_list",
    "erpnext.selling.page.point_of_sale.point_of_sale.get_items": "solua_home.api.pos.get_items",
    "frappe.desk.desktop.get_workspaces": "solua_home.api.workspace.get_workspaces",
    "frappe.desk.query_report.run": "solua_home.api.gross_profit.run",
    "frappe.desk.query_report.export_query": "solua_home.api.gross_profit.export_query",
    # 强制 Page 文档不缓存进 localStorage（否则 pos_custom.js 等 page_js 更新不生效）
    "frappe.desk.desk_page.getpage": "solua_home.override.desk_page.getpage",
    "frappe.utils.print_format.download_multi_pdf": "solua_home.api.export.download_multi_pdf",
    "frappe.utils.print_format.download_multi_pdf_async": "solua_home.api.export.download_multi_pdf_async",
    "frappe.utils.print_format.download_pdf": "solua_home.api.export.download_pdf",
}

# ------------------- Jinja 打印 helper（价格标签等） -------------------
jinja = {
    "methods": [
        "solua_home.printing.label_helpers.get_barcode_img",
        "solua_home.printing.label_helpers.get_selling_price",
        "solua_home.api.color_card.get_public_color_card_url",
        "solua_home.printing.color_card.get_item_color_info",
        "solua_home.printing.color_card.get_color_card_qr_img",
        "solua_home.printing.wholesale.get_company_print_info",
        "solua_home.printing.wholesale.get_customer_print_info",
        "solua_home.printing.wholesale.get_delivery_order_info",
        "solua_home.printing.wholesale.get_delivery_invoice_names",
        "solua_home.printing.wholesale.get_driver_phone",
        "solua_home.printing.wholesale.get_pick_list_print_data",
        "solua_home.printing.a4_designer.get_a4_print_data",
        "solua_home.printing.wholesale.format_print_money",
        "solua_home.printing.wholesale.format_print_qty",
        "solua_home.printing.wholesale.get_print_total_qty",
        "solua_home.printing.wholesale.get_solua_print_css",
        "solua_home.printing.wholesale.get_wholesale_print_data",
    ],
}

# ------------------- 安装/迁移 -------------------
after_install = "solua_home.install.after_install"
after_migrate = [
    "solua_home.api.order_status.ensure_fields",
    "solua_home.install.after_migrate",
    "solua_home.item_metrics.after_migrate",
    "solua_home.receipt_cost_sync.ensure_field",
    "solua_home.quantity_precision.ensure_quantity_precision",
]

# ------------------- 启动信息 -------------------
extend_bootinfo = "solua_home.boot.extended_bootinfo"

# ------------------- 权限 -------------------
permission_query_conditions = {}
has_permission = {}

# ------------------- 调度任务 -------------------
scheduler_events = {
    "hourly_long": [
        "solua_home.api.insights_business.refresh",
    ],
    "daily": [
        "solua_home.tasks.daily_tasks",
    ],
    "weekly": [
        "solua_home.tasks.weekly_tasks",
    ],
    "cron": {
        "0 2 * * *": [
            "solua_home.tasks.custom_cron_task",
        ],
        "0 9 * * *": [
            "solua_home.api.wecom.send_invoice_30_day_reminder",
        ],
        "*/5 * * * *": [
            "solua_home.api.whatsapp.notify_due_reminders",
        ],
    },
}

# ------------------- UI 扩展 -------------------
global_search_doctypes = {}
website_route_rules = []
standard_navbar_items = []

# 全局 CSS：隐藏表单评论输入框（保留活动时间线）
app_include_css = [
    "/assets/solua_home/css/hide_comments.css",
]

# 网站与登录页品牌样式（不修改 Frappe 核心模板）
web_include_css = "/assets/solua_home/css/login.css?v=login-logo-16"
web_include_js = "/assets/solua_home/js/login_bilingual.js?v=login-bilingual-4"

# 全局 JS：Link 输入框有内容时点击也弹出下拉（全站表单生效）+ 标签打印（Ctrl+L）+ 零售参数/商品打包/打印导入导出
app_include_js = [
    "/assets/solua_home/js/business_form_simplify_v20261003.js?v=11",
    "/assets/solua_home/js/solua_home_global.js?v=related-links-new-tab-20261008b",
    "/assets/solua_home/js/item_quick_entry.js?v=item-price-sync-20260929-v6",
    "/assets/solua_home/js/payment_entry_labels_v20261004.js?v=cash-discount-term-20261027a",
    "/assets/solua_home/js/quantity_validation.js?v=return-qty-20261005a",
    "/assets/solua_home/js/quantity_display_precision_v20261004.js?v=order-qty-integer-20261105",
    "/assets/solua_home/js/query_report_custom_columns_v20261109.js?v=query-report-custom-columns-20261109a",
    "/assets/solua_home/js/report_credit_note_display_v20261113.js?v=credit-note-display-20261113a",
    "/assets/solua_home/js/linked_delete_guard_v20261111.js?v=linked-delete-guard-20261111b",
    "/assets/solua_home/js/label_print.js?v=label-barcode-20261114b",
    "/assets/solua_home/js/promotion_wizard.js?v=no-floaters-20260917",
    "/assets/solua_home/js/retail_settings_panel.js?v=retail-settings-20261005a",
    "/assets/solua_home/js/print_format_import_export.js?v=print-format-import-export-20261005a",
    "/assets/solua_home/js/print_preview_pdfjs.js?v=print-format-review-20261018a",
    "/assets/solua_home/js/print_button_v20261006.js?v=browser-print-20261202",
    "/assets/solua_home/js/query_report_wechat_v20261103.js?v=query-report-wechat-20261103a",
    # Point of Sale 是已打包的标准页面，page_js 不一定会被执行；
    # 全局引入后由 pos_custom.js 自己等待 POS 类加载，确保颜色弹窗可靠生效。
    "/assets/solua_home/js/pos_custom.js?v=pos-custom-20261022a",
]

# Custom JS for standard pages
page_js = {
    "print-designer": "public/js/print_designer_zh.js",
    # page_js is read as a filesystem path; a query string makes get_js() miss the file.
    "a4-print-designer": "public/js/a4_print_designer_title_notes_v7.js",
}

# Custom JS for Item form: template page shows per-color and total stock.
doctype_js = {
    "Item": "public/js/item_color_stock.js",
    "Customer": "public/js/party_overview.js",
    "Supplier": "public/js/party_overview.js",
    # 销售单 / 销售订单 / 交货单 / 拣货单：明细表格导出（Excel/CSV）与底部总数量
	"Sales Invoice": ["public/js/sales_invoice_print_options_v20261005.js", "public/js/sales_invoice_print_button_v20261008.js", "public/js/sales_invoice_default_print_button_v20261009.js", "public/js/document_table_export_v20261005b.js", "public/js/sales_invoice_stock_guard_v20261003.js", "public/js/price_difference_details_v20261005.js", "public/js/print_data_refresh_v20261005.js", "public/js/document_wechat_send_v20261019.js"],
    "Sales Order": ["public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js", "public/js/document_table_export_v20261005c.js", "public/js/price_difference_details_v20261005.js", "public/js/print_data_refresh_v20261005.js", "public/js/order_status_v20261009d.js", "public/js/sales_order_closed_invoice_v20261103.js", "public/js/sales_order_available_stock_v20261102.js", "public/js/sales_order_item_query_v20261014.js", "public/js/sales_order_wechat_send_v20261017b.js"],
    "Delivery Note": ["public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js", "public/js/document_table_export_v20260930c.js", "public/js/print_data_refresh_v20261005.js", "public/js/delivery_note_return_action_v20261010.js", "public/js/document_wechat_send_v20261019.js"],
    "Pick List": ["public/js/pick_list_order_reconciliation_v20261009d.js", "public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js", "public/js/document_table_export_v20260930c.js", "public/js/print_data_refresh_v20261005.js", "public/js/pick_list_order_update_v20261016.js", "public/js/document_wechat_send_v20261019.js"],
    "Stock Entry": ["public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js"],

    "Purchase Receipt": ["public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js"],
    "Stock Reconciliation": ["public/js/wholesale_forms_buttons_v20261111.js", "public/js/wholesale_forms_additional_notes_loader_v20261111.js"],
    # 打印格式的「单据类型」下拉只列本项目会用到的单据类型（与 DocType 列表同一份白名单）
    "Print Format": "public/js/doctype_module_filter.js",
}

# Custom JS for doctype list views（Item 列表页的向导按钮）
# 注：不能用 page_js（只对 Page 文档生效），Item 是 DocType，必须用 doctype_list_js
doctype_list_js = {
    "Sales Order": ["public/js/sales_order_list_tools.js", "public/js/order_status_v20261009d.js"],
    "Delivery Note": "public/js/sales_order_list_tools.js",
    "Pick List": [
        "public/js/sales_order_list_tools.js",
        "public/js/pick_list_customer_filter_v20261010.js",
    ],
    "Item": [
        "public/js/item_variant_wizard.js",
        "public/js/item_data_wizard.js",
        "public/js/item_list_metrics_v20261017d.js",
    ],
    # DocType 列表默认只显示会用到的单据类型（白名单，见 public/js/doctype_module_filter.js）
    "DocType": [
        "public/js/doctype_module_filter.js",
    ],
}

# Route Sales Order delivery actions through active Pick Lists.
doctype_js["Sales Order"].append("public/js/sales_order_pick_list_flow_v20261105.js")
doctype_js["Sales Order"].append("public/js/sales_order_async_item_guard_v20261111.js")
doctype_js["Pick List"].append("public/js/pick_list_auto_wechat.js")
