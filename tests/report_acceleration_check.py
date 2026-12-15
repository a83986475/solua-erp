"""Bench-only regression tests for Solua's reviewed standard reports."""
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch
import os

import frappe
from solua_home.api import stock_ageing as age, native_compute as nc, gross_profit
from solua_home.override.report import AcceleratedReport, _REVIEWED, _reviewed, _profit_context


def kernels():
    start = date(2026, 1, 1)
    slots = [[float(i + 1), start + timedelta(days=i), float(i * 2)] for i in range(100)]
    for amount in (1, 100, 5050, 5060):
        row = frappe._dict(actual_qty=-amount, stock_value_difference=-amount * 2, posting_date=start)
        results = []
        for cls in (age.core.FIFOSlots, age.Slots):
            queue = deepcopy(slots)
            obj = cls()
            obj.transferred_item_details[0] = []
            obj._consume_fifo_slots(row, queue, 0)
            results.append((queue, obj.transferred_item_details))
        assert results[0] == results[1]

    filters = frappe._dict(to_date="2026-05-01", ranges=["30", "60", "90"])
    item = dict(details=frappe._dict(name="A"), has_serial_no=0, total_qty=5050)
    assert age._row(filters, item, slots, 3) == age.core.get_report_row(
        filters, item, slots, filters.to_date, 3
    )
    history = nc.engine.periods(["Jan", "Feb", "Mar"], [
        ("A", "W1", "Jan", 3., None), ("A", "W2", "Jan", 5., None),
        ("A", "W1", "Mar", 9., 1.), ("A", "W2", "Mar", -2., None),
    ])
    assert history["A"] == {"Jan": [3., 5.], "Feb": [3., 5.], "Mar": [1., 3.]}
    assert list(nc.engine.balances([[0.] * 8], [
        (0, True, 3., 12., True, True), (0, False, -1., 4., False, True),
        (0, False, 2., -3., True, False),
    ])[0]) == [3., 12., 2., 4., 1., 3., 4., 13.]
    print("PASS long FIFO queues, ageing, period carry, warehouse resets, signed balances")


def compare(company, from_date, to_date):
    kernels()
    for name, (_, digest) in _REVIEWED.items():
        report = frappe.get_doc("Report", name)
        assert isinstance(report, AcceleratedReport) and _reviewed(report.get_module_method("execute"), digest)
    base = dict(company=company, from_date=from_date, to_date=to_date)
    cases = [("Gross Profit", dict(base, group_by=group)) for group in ("Invoice", "Item Code", "Customer")]
    cases.extend(("Stock Analytics", dict(base, range=period, value_quantity=unit))
                 for period in ("Weekly", "Monthly", "Quarterly", "Yearly") for unit in ("Quantity", "Value"))
    for flag in (0, 1):
        cases.append(("Stock Balance", dict(base, show_stock_ageing_data=flag)))
        cases.append(("Stock Ageing", dict(company=company, to_date=to_date, range="30,60,90",
                                            show_warehouse_wise_stock=flag)))
    for name, options in cases:
        results = []
        for disabled in ("all", ""):
            with patch.dict(os.environ, SOLUA_DISABLE_REPORTS=disabled):
                results.append(gross_profit.run(name, filters=deepcopy(options), are_default_filters=False,
                                                ignore_prepared_report=True))
        assert _profit_context.get() is None
        for key in ("result", "columns", "chart", "report_summary", "add_total_row", "skip_total_row"):
            assert results[0].get(key) == results[1].get(key), (name, key)
        print("PASS", name, len(results[1]["result"]))
