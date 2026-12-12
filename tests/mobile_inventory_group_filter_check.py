from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sales = (ROOT / "api" / "sales.py").read_text(encoding="utf-8")
page = (ROOT / "www" / "mobile" / "index.html").read_text(encoding="utf-8")

assert '"item_group": master.get("item_group") or ""' in sales
assert '{% if mobile_stock %}<label class="mobile-group-filter">商品分组' in page
for group in ("窗帘", "窗帘杆", "地革"):
    value = "地板革" if group == "地革" else group
    assert f'<option value="{value}">{group}</option>' in page
assert 'groupFilterStorageKey = "solua-mobile-stock-item-group-v1"' in page
assert 'row.item_group === state.productGroup' in page
assert 'mobile-item-group-filter' in page

print("mobile inventory group filter contract: ok")
