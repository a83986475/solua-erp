from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
api = (ROOT / "api" / "mobile.py").read_text(encoding="utf-8")
page = (ROOT / "www" / "mobile" / "index.html").read_text(encoding="utf-8")


assert 'def _require_stock_viewer()' in api
assert 'def lookup_employee_stock(barcode):' in api
assert 'def _lookup_employee_stock_item(barcode):' in api
assert '"箱/Caixa": "Caixa"' in api and '"卷": "Rolo"' in api and '"窗帘"' in api
assert '"uom": row.get("stock_uom") or row.get("uom") or ""' in api
employee_api = api.split('def lookup_employee_stock(barcode):', 1)[1].split('@frappe.whitelist()', 1)[0]
assert 'warehouse' not in employee_api.split('"""', 2)[-1]
assert 'rate' not in employee_api.split('"""', 2)[-1]

index_py = (ROOT / "www" / "mobile" / "index.py").read_text(encoding="utf-8")
assert 'view == "stock-employee"' in index_py
assert 'frappe.has_permission("Sales Order", ptype="create")' in index_py
assert 'redirect-to=/stock' in page
stock_py = (ROOT / "www" / "stock" / "index.py").read_text(encoding="utf-8")
stock_template = (ROOT / "www" / "stock" / "index.html").read_text(encoding="utf-8")
assert 'context.mobile_stock_employee = True' in stock_py
assert "{% block footer %}{% endblock %}" in stock_template
assert "{% block page_footer %}{% endblock %}" in stock_template
assert 'lookup_employee_stock' in page
assert 'BarcodeDetector' in page and 'ZXingBrowser' in page
assert 'Terminar sessão' in page
install = (ROOT / "install.py").read_text(encoding="utf-8")
assert 'def ensure_stock_viewer_item_select_permission()' in install

print("mobile employee stock contract: ok")
