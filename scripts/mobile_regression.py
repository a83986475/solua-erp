"""Offline mobile release checks. Requires Python, Jinja2, Playwright Chromium and Node."""
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
checks = [
    "employee_account_check.py", "employee_stock_audit_check.py", "mobile_employee_stock_check.py",
    "mobile_inventory_group_filter_check.py", "telegram_pdf_check.py",
    "mobile_browser_regression.py", "shared_barcode_check.py",
    "sales_order_tools_check.py", "sales_order_async_item_guard_check.cjs",
    "sales_order_pick_list_flow_check.py", "sales_order_pick_list_flow_check.cjs",
    "pick_list_order_update_check.py", "pick_list_order_update_check.cjs",
    "pick_list_reservation_check.py", "invoice_stock_guard_check.py",
    "wholesale_forms_check.cjs", "wholesale_print_check.py", "document_table_export_check.cjs",
]
failed = []
for filename in checks:
    program = sys.executable if filename.endswith(".py") else "node"
    if subprocess.run([program, str(root / "tests" / filename)], cwd=root).returncode:
        failed.append(filename)
if failed:
    raise SystemExit("Failed: " + ", ".join(failed))
print(f"PASS: {len(checks)} offline checks")
