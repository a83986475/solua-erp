"""Read customer delivery pins using the current ERP user's access."""
import re
import unicodedata
from urllib.parse import urlsplit

import frappe
from werkzeug.wrappers import Response

from solua_home.api.mobile_locations import FIELDS, GOOGLE_MAP_HOSTS, QQ_MAP_HOSTS


def can_view_customer_map():
    user = frappe.session.user
    return user == "Administrator" or (
        user != "Guest" and frappe.db.get_value("User", user, "user_type") == "System User"
        and "System Manager" in frappe.get_roles(user)
    )


def require_map_access():
    if not can_view_customer_map():
        raise frappe.PermissionError


def _pin(value):
    try:
        lat, lng = map(float, (value or "").split(","))
    except (AttributeError, ValueError):
        return None
    return [lat, lng] if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def _map_link(value):
    value = (value or "").strip()
    if any(ord(char) < 32 or char == "\\" for char in value):
        return ""
    try:
        url = urlsplit(value)
        if (url.scheme == "https" and url.hostname in GOOGLE_MAP_HOSTS | QQ_MAP_HOSTS
                and not url.username and not url.password and url.port in (None, 443)):
            return value
    except ValueError:
        pass
    return ""


def _region_key(value):
    text = unicodedata.normalize("NFKD", value or "").casefold()
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _location_region(address, customer):
    aliases = {
        "cidade de maputo": "Maputo",
        "maputo cidade": "Maputo",
        "cidade de matola": "Matola",
        "cidade da matola": "Matola",
        "xai xai": "Xai-Xai",
    }
    for value in (address.get("city"), address.get("state"), customer.get("territory")):
        key = _region_key(value)
        if key not in ("", "mozambique", "mocambique", "all territories"):
            return aliases.get(key, " ".join(value.split()).title())
    return ""


def _location_area(address, city):
    aliases = {
        "aeroporto": "Aeroporto", "fplm": "FPLM", "jorge dimitrov": "George Dimitrov",
        "george dimitrov": "George Dimitrov", "kumbeza": "Kumbeza", "cumbeza": "Kumbeza",
        "machava sede": "Machava", "hulene shopping": "Hulene",
    }
    lines = ", ".join(filter(None, (address.get("address_line1"), address.get("address_line2"))))
    marked = re.search(r"\b(?:bairro\s+(?:(?:da|de|do)\s+)?|b\s*\.\s*)([^,;\n]+)", lines, re.I)
    if marked:
        area = re.split(r"\s+(?:n\s*(?:[º°.]|\d)|n[º°.]|quarteir[aã]o\b|casa\b|parcela\b|talh[aã]o\b)",
                        marked[1], maxsplit=1, flags=re.I)[0]
    else:
        known = {
            "Maputo": {"zimpeto", "xiquelene", "hulene shopping", "kamubukuane"},
            "Matola": {"machava", "machava sede", "infulene"},
            "Marracuene": {"vila de marracuene"},
        }
        area = next((part for part in re.split(r"[,;\n]", lines) if _region_key(part) in known.get(city, ())),
                    address.get("county") or "")
    key = _region_key(area)
    if key in ("", "mozambique", "mocambique", _region_key(city)):
        return ""
    return aliases.get(key, " ".join(area.split()).title())


def _visible_locations():
    if not all(frappe.has_permission(doctype, "read") for doctype in ("Address", "Customer")):
        return []
    locations = []
    page_size = 200
    offset = 0
    while True:
        addresses = frappe.get_list(
            "Address", filters={"disabled": 0},
            or_filters=[[field, "is", "set"] for field in FIELDS],
            fields=["name", "address_title", "address_line1", "address_line2", "city", "state", "county", *FIELDS],
            order_by="name asc", start=offset, page_length=page_size,
        )
        if not addresses:
            break
        by_address = {row["name"]: row for row in addresses}
        # Read only links for addresses already filtered by the user's Address permissions.
        links = frappe.get_all(
            "Dynamic Link",
            filters={"parenttype": "Address", "parentfield": "links", "link_doctype": "Customer",
                     "parent": ["in", list(by_address)]},
            fields=["parent", "link_name"], limit_page_length=0,
        )
        names = sorted({link["link_name"] for link in links if link["link_name"]})
        customers = frappe.get_list(
            "Customer", filters={"name": ["in", names], "disabled": 0},
            fields=["name", "customer_name", "territory"], limit_page_length=0,
        ) if names else []
        by_customer = {row["name"]: row for row in customers}
        pairs = sorted({(link["parent"], link["link_name"]) for link in links if link["link_name"] in by_customer})
        for address_id, customer_id in pairs:
            address = by_address[address_id]
            customer = by_customer[customer_id]
            point = _pin(address.get(FIELDS[1]))
            url = _map_link(address.get(FIELDS[0]))
            if point is None and not url:
                continue
            city = _location_region(address, customer)
            locations.append({
                "name": customer.get("customer_name") or customer_id,
                "label": address.get("address_title") or "",
                "address": ", ".join(filter(None, (address.get("address_line1"), address.get("address_line2")))),
                "city": address.get("city") or "",
                "region": city,
                "area": _location_area(address, city),
                "point": point,
                "map_url": url,
            })
        if len(addresses) < page_size:
            break
        offset += len(addresses)
    return locations


@frappe.whitelist(allow_guest=False, methods=["GET"])
def locations():
    require_map_access()
    return Response(frappe.as_json({"message": _visible_locations()}), content_type="application/json",
                    headers={"Cache-Control": "private, no-store"})
