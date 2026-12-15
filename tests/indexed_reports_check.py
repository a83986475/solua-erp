"""Offline checks for the indexed parts of gross profit and credit matching."""
import ast
from collections import defaultdict
from pathlib import Path


def flt(value, precision=None):
    number = float(value or 0)
    return number if precision is None else round(number, precision)


def functions(module, names):
    tree = ast.parse((Path(__file__).parents[1] / "api" / f"{module}.py").read_text(encoding="utf8"))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    namespace = {"flt": flt, "defaultdict": defaultdict}
    exec(compile(ast.Module(body=selected, type_ignores=[]), module, "exec"), namespace)
    return namespace


match = functions("return_reconciliation", {"classify_return_lines", "_classify_indexed", "_index_invoices"})[
    "classify_return_lines"
]
line = dict(item_code="A", so_detail="row", sales_order="SO", qty=-3)
invoice = dict(line, invoice="INV", qty=4)
assert match([line], [invoice])["invoice_names"] == ["INV"]
assert match([line], [invoice], [dict(invoice, qty=-2)])["invoice_names"] == []
assert match([line], [invoice, dict(invoice, invoice="INV2")])["line_states"] == ["multiple_invoices"]
assert match([line], [dict(invoice, item_code="B")])["line_states"] == ["unbilled"]
assert match([line], [dict(invoice, so_detail="other")])["line_states"] == ["mismatched_detail"]
assert match([dict(line, original_qty=7)], [invoice])["line_states"] == ["covered"]
assert match([dict(line, original_dn_detail="D")], [dict(invoice, so_detail="other", dn_detail="D")])[
    "invoice_names"
] == ["INV"]

calc = functions("gross_profit", {"_recalculate_invoice_rows"})["_recalculate_invoice_rows"]
rows = [dict(indent=0, sales_invoice="I"), dict(indent=0, sales_invoice="J", selling_amount=9, buying_amount=2),
        dict(indent=1, parent_invoice="J", selling_amount=99),
        dict(indent=1, parent_invoice="I", sales_invoice="A", qty=1, valuation_rate=3, selling_amount=41),
        dict(indent=1, parent_invoice="I", sales_invoice="B", selling_amount=13, buying_amount=4),
        dict(indent=0, sales_invoice="Total")]
calc(rows, {("I", "A"): 1}, set(), {("I", "A"): 10})
assert rows[0]["gross_profit"] == 20 and rows[0]["buying_amount"] == 34
assert rows[1]["selling_amount"] == 9 and rows[-1]["gross_profit"] == 27
print("PASS indexed invoice totals and return states")
