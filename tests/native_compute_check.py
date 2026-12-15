"""Run in an initialized Bench Python session with the extension loaded."""
from copy import deepcopy
from datetime import date, timedelta
from io import BytesIO
from math import ceil
from random import Random
from unittest.mock import patch

import frappe
from openpyxl import load_workbook
from solua_home.api import native_compute as nc, stock_ageing as age, export
from solua_home.solua_wholesale.report.template_stock_tree import template_stock_tree as tree
from solua_home.solua_wholesale.report.colour_replenishment_plan import colour_replenishment_plan as plan


def check():
    rng = Random(104)
    start = date(2026, 1, 1)
    end = start + timedelta(days=364)
    assert nc.available("ledger")
    rows = [dict(posting_date=start + timedelta(days=rng.randrange(-30, 400)),
                 posting_time=timedelta(seconds=rng.randrange(5)), name=str(i), item_code=str(i % 12),
                 warehouse=str(i % 7), actual_qty=rng.uniform(-20, 20),
                 qty_after_transaction=None if i % 3 else rng.random(),
                 voucher_type="Sales Invoice" if i % 2 else "Stock Entry") for i in range(5000)]
    expected = tree._summarize_stock_ledger(rows, start, end)
    assert nc.ledger(rows, start, end, None) == expected
    with patch.object(nc, "engine", None):
        assert nc.ledger(rows, start, end, tree._summarize_stock_ledger) == expected
    for _ in range(500):
        opening = rng.choice([None, 0, -2, 1])
        events = sorted([(start + timedelta(days=rng.randrange(365)), rng.randint(-4, 4))
                         for _ in range(rng.randrange(50))], key=lambda e: e[0])
        days, out = plan._stock_days(opening, events, start, end)
        rate = 55 / days if days else None
        suggested = max(0, ceil(rate * 90 - 7 + 3 - 5 - .000001)) if days >= 14 else None
        result = nc.replenishment([1], {1: opening}, {1: events}, {1: 55}, {1: 7},
                                  {1: 3}, {1: 5}, start, end, 90, 14)
        assert result[1] == (days, out, rate, suggested)
    for _ in range(300):
        queue = [[rng.randint(1, 4), start, rng.uniform(1, 50)] for _ in range(rng.randrange(20))]
        row = frappe._dict(actual_qty=-rng.randint(1, 40), stock_value_difference=-rng.uniform(1, 99),
                           posting_date=end)
        results = []
        for cls in [age.core.FIFOSlots, age.Slots]:
            instance = cls()
            instance.transferred_item_details["key"] = []
            copy = deepcopy(queue)
            instance._consume_fifo_slots(row, copy, "key")
            results.append((copy, instance.transferred_item_details))
        assert results[0] == results[1]
    table = [["货号", "数量", "备注"], ["001", 3.5, "=1+1"], ["中文", 0, "a\nb"], ["+12", -3, ""]]
    raw = nc.workbook(table, "客户/导入", (1,), (2,))
    assert raw
    with patch.object(nc, "engine", None):
        reference = export._xlsx_bytes(table, "客户/导入", (1,), (2,))
    def read(content):
        sheet = load_workbook(BytesIO(content)).active
        return sheet.title, [[(c.value, c.data_type, c.number_format, c.font.bold,
                               c.alignment.wrap_text, c.alignment.vertical) for c in row] for row in sheet.rows]
    assert read(raw) == read(reference), (read(raw), read(reference))
    assert nc.workbook([["<b>HTML</b>"]], "a", (), ()) is None
    print("PASS ledger, fallback, 500 plans, 300 FIFO, XLSX")
