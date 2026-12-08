import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
api = (ROOT / "api" / "mobile.py").read_text(encoding="utf-8")
install = (ROOT / "install.py").read_text(encoding="utf-8")
doctype_path = ROOT / "solua_wholesale" / "doctype" / "solua_employee_stock_query_log" / "solua_employee_stock_query_log.json"
doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
fields = {field["fieldname"]: field for field in doctype["fields"]}
roles = {permission["role"] for permission in doctype["permissions"]}

assert "def _log_employee_stock_query(query, result):" in api
assert "def _log_employee_stock_login_event(user, operation):" in api
assert "log_employee_stock_login" in api and "log_employee_stock_logout" in api
assert "@frappe.write_only()" in api
assert '"doctype": "Solua Employee Stock Query Log"' in api
assert "_log_employee_stock_query(barcode, result)" in api
assert "def sync_employee_stock_query_log():" in install
assert "sync_employee_stock_query_log()" in install
assert {"query_time", "user", "query_value", "status", "result_summary", "ip_address", "user_agent"} <= fields.keys()
assert roles == {"System Manager", "Administrator"}

login_doctype = json.loads((ROOT / "solua_wholesale" / "doctype" / "solua_employee_stock_login_log" / "solua_employee_stock_login_log.json").read_text(encoding="utf-8"))
login_fields = {field["fieldname"] for field in login_doctype["fields"]}
assert {"event_time", "user", "operation", "status", "ip_address", "user_agent"} <= login_fields
assert {permission["role"] for permission in login_doctype["permissions"]} == roles

print("employee stock audit contract: ok")
