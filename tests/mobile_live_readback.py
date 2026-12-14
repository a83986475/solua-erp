"""Run from Bench sites via env/bin/python -; read only, never log customer data."""
import time
import frappe
frappe.init(site="erp.solua.one")
frappe.connect()
frappe.set_user("Administrator")
from solua_home.api import mobile as m
from solua_home.www.mobile.index import get_context
from pathlib import Path

def get(q, group=""):
    start = time.monotonic()
    rows = m.lookup(q, item_group=group)["variants"]
    print(group, q, len(rows), round(time.monotonic()-start, 3), flush=True)
    assert all(not group or r["item_group"] == group for r in rows)
    return {r["item_code"]: (r["rate"], r["available_sales_qty"], r["color"], r["image"]) for r in rows}

assert not get("")
for group in ("窗帘杆", "地板革", "窗帘"):
    expected = set(frappe.get_all("Item", filters={"disabled":0,"has_variants":0,"item_group":group}, pluck="name", limit_page_length=0))
    rows = get("",group)
    assert rows.keys() == expected
    matches = get("sh",group)
    assert matches.keys() == {code for code in expected if "sh" in code.lower()}
    assert all(rows[k] == v for k,v in matches.items())
    hints = m.search_item_suggestions("sh",item_group=group)["items"]
    assert hints and all(frappe.db.get_value("Item", h["name"],"item_group")==group for h in hints)
    print("available",sum(v[1]>0 for v in rows.values()))
assert list(get("H048")) == ["SH-PVC1.0-H048"]
assert list(get("2000000000107")) == ["SH-PVC1.0-H048"]
assert not get("200000000010")
assert get("SH151060-01")["SH151060-01"][2]=="01"
assert len(get("151060"))==10
assert len(get("2026061151060"))==10
assert not get("H048","窗帘杆")
assert set(m._employee_stock_read_result(m._lookup_employee_stock_item("H048"))["variants"][0]) <= {"item_code","item_name","image","available_qty","uom"}
frappe.session.data.csrf_token = "offline-context-test"
frappe.form_dict=frappe._dict(view="sales")
ctx=frappe._dict()
get_context(ctx)
assert len(ctx.mobile_draft_scope)==64
print("PASS",m.__file__)
frappe.db.rollback()
frappe.destroy()
