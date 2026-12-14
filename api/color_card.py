# -*- coding: utf-8 -*-
"""公开色卡查询与内部商品展示数据。

公开接口只返回明确允许发布的 Item 字段，库存、价格、仓库和内部备注不会进入响应。
"""

from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import get_url


def _has_column(fieldname):
    return frappe.db.has_column("Item", fieldname)


def _item_fields():
    fields = [
        "name", "item_code", "item_name", "image", "stock_uom",
        "variant_of", "has_variants", "disabled",
        "custom_chinese_name", "custom_spu_code", "custom_spec_summary",
        "custom_pos_short_name", "custom_swatch_image",
    ]
    for fieldname in [
        "custom_color_code", "custom_order_code", "custom_color_card_published",
    ]:
        if _has_column(fieldname):
            fields.append(fieldname)
    return fields


def _find_item_codes(query):
    """按款号、对外货号、SPU、完整变体货号或共用条码精确定位物料。"""
    query = (query or "").strip()
    if not query or len(query) > 120:
        return []

    codes = []
    for fieldname in ["name", "item_code"]:
        codes.extend(
            row.name
            for row in frappe.get_all(
                "Item",
                filters={fieldname: query, "disabled": 0},
                fields=["name"],
                limit=10,
            )
        )

    for fieldname in ["custom_order_code", "custom_spu_code"]:
        if not _has_column(fieldname):
            continue
        codes.extend(
            row.name
            for row in frappe.get_all(
                "Item",
                filters={fieldname: query, "disabled": 0},
                fields=["name"],
                limit=10,
            )
        )

    barcode_parent = frappe.db.get_value("Item Barcode", {"barcode": query}, "parent")
    if barcode_parent:
        codes.append(barcode_parent)

    return list(dict.fromkeys(codes))


def _is_published(item_code):
    return bool(
        _has_column("custom_color_card_published")
        and frappe.db.get_value("Item", item_code, "custom_color_card_published")
    )


def _variant_attributes(item_code):
    rows = frappe.get_all(
        "Item Variant Attribute",
        filters={"parent": item_code},
        fields=["attribute", "attribute_value"],
    )
    return {row.attribute: row.attribute_value for row in rows}


def get_item_cor(item_code, item=None):
    """Return the current custom color code; fall back to native Cor for legacy records."""
    if not item_code:
        return ""
    if item is None:
        item = frappe.get_doc("Item", item_code)
    current_color = str(item.get("custom_color_code") or "").strip()
    if current_color:
        return current_color
    color = (_variant_attributes(item_code).get("Cor") or "").strip()
    if color:
        return color
    return ""


def get_item_color_image(item):
    """优先返回变体自己的色卡附件，避免使用被继承的模板主图。"""
    custom_image = item.get("custom_swatch_image") or ""
    if custom_image:
        return custom_image

    item_code = str(item.get("item_code") or item.get("name") or "").strip()
    if item.get("variant_of") and item_code:
        item_image = item.get("image") or ""
        template_image = frappe.db.get_value("Item", item.get("variant_of"), "image") or ""
        if item_image and item_image != template_image:
            return item_image
        image_extensions = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif")
        for file_row in frappe.get_all(
            "File",
            filters={
                "attached_to_doctype": "Item",
                "attached_to_name": item.get("name") or item_code,
                "is_private": 0,
            },
            fields=["file_url", "file_name", "attached_to_field"],
            order_by="creation asc",
            limit_page_length=50,
        ):
            file_name = str(file_row.get("file_name") or file_row.get("file_url") or "")
            is_image = file_name.lower().split("?")[0].endswith(image_extensions)
            if is_image and file_row.get("attached_to_field") == "custom_swatch_image":
                return file_row.get("file_url") or ""
            if is_image and item_code.casefold() in file_name.casefold():
                return file_row.get("file_url") or ""

        return template_image or item_image

    return item.get("image") or ""


def _public_image(path):
    return path if isinstance(path, str) and path.startswith("/files/") and "/" not in path[7:] else ""


def _public_variant(item, template_order_code=""):
    image = get_item_color_image(item)
    return {
        "item_code": item.item_code,
        "order_code": item.get("custom_order_code") or template_order_code or item.item_code,
        "color_code": get_item_cor(item.name, item),
        "color_name": item.get("custom_color_code") or _variant_attributes(item.name).get("Cor") or item.get("custom_pos_short_name") or "",
        "name": item.get("custom_chinese_name") or item.item_name,
        "item_name": item.item_name,
        "image": _public_image(image),
        "spec_summary": item.get("custom_spec_summary") or "",
        "stock_uom": item.get("stock_uom") or "",
    }


def _build_public_card(template_code):
    if not _is_published(template_code):
        return None

    template = frappe.get_doc("Item", template_code)
    if template.disabled or template.variant_of:
        return None
    info_only = template.item_code == "SH151047"
    fields = _item_fields()
    variants = frappe.get_all(
        "Item",
        filters={
            "variant_of": template_code,
            "disabled": 0,
            "custom_color_card_published": 1,
        },
        fields=fields,
        order_by="item_code asc",
    ) if template.has_variants and not info_only else []

    return {
        "template_code": template.item_code,
        "order_code": template.get("custom_order_code") or template.item_code,
        "spu_code": template.get("custom_spu_code") or "",
        "name": template.get("custom_chinese_name") or template.item_name,
        "item_name": template.item_name,
        "image": "" if info_only else _public_image(template.get("image")),
        "spec_summary": template.get("custom_spec_summary") or "",
        "stock_uom": template.get("stock_uom") or "",
        "variants": [_public_variant(item, template.get("custom_order_code") or template.item_code) for item in variants],
    }


@frappe.whitelist(allow_guest=True)
def get_public_color_card(query=None):
    """公开查询色卡；未发布商品统一返回 not_found。"""
    if not isinstance(query, str):
        return None
    for item_code in _find_item_codes(query):
        item = frappe.db.get_value(
            "Item",
            item_code,
            ["item_code", "variant_of", "has_variants", "disabled"],
            as_dict=True,
        )
        if not item or item.disabled:
            continue
        if item.variant_of and not _is_published(item.item_code):
            continue
        card = _build_public_card(item.variant_of or item.item_code)
        if card:
            return card

    return None


@frappe.whitelist(allow_guest=True)
def get_public_catalog(limit=60, start=0):
    """Return the published, price-free catalog used by the public home page.

    This deliberately reuses the color-card publication gate and card builder;
    guest callers never receive Item Price, stock, cost, warehouse, or notes.
    """
    if not _has_column("custom_color_card_published"):
        return {"items": [], "logo": "/files/solua-logo.jpg", "next_start": None}

    try:
        limit = min(max(int(limit), 1), 100)
    except (TypeError, ValueError):
        limit = 60
    try:
        start = max(int(start), 0)
    except (TypeError, ValueError):
        start = 0

    roots = frappe.get_all(
        "Item",
        filters={
            "variant_of": ["is", "not set"],
            "disabled": 0,
            "custom_color_card_published": 1,
        },
        fields=["item_code"],
        order_by="modified desc, item_code asc",
        limit_start=start,
        limit_page_length=limit + 1,
    )

    cards = []
    for row in roots[:limit]:
        card = _build_public_card(row.item_code)
        if card:
            cards.append(card)

    return {
        "items": cards,
        "logo": "/files/solua-logo.jpg",
        "next_start": start + limit if len(roots) > limit else None,
    }


def get_public_color_card_url(item_or_code):
    """供 Jinja 打印使用的公开色卡地址；未发布时返回空字符串。"""
    item_code = getattr(item_or_code, "name", None) or getattr(item_or_code, "item_code", None)
    item_code = item_code or (item_or_code if isinstance(item_or_code, str) else "")
    if not item_code:
        return ""

    item = frappe.db.get_value(
        "Item", item_code, ["item_code", "variant_of", "disabled", "custom_order_code"], as_dict=True
    )
    if not item or item.disabled or not _is_published(item.item_code):
        return ""
    template_code = item.variant_of or item.item_code
    if item.variant_of and (not _is_published(template_code) or frappe.db.get_value("Item", template_code, "disabled")):
        return ""

    key = frappe.db.get_value("Item", template_code, "custom_order_code") or template_code
    public_site_url = (frappe.conf.get("public_site_url") or "").rstrip("/")
    base_url = public_site_url or get_url("").rstrip("/")
    return f"{base_url}/colors?q={quote(str(key))}"
