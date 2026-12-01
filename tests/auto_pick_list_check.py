"""Offline checks for the submitted-order Pick List workflow and hook wiring."""

import importlib.util
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace as Record
from unittest.mock import Mock


root = Path(__file__).resolve().parents[1]
frappe = Mock()
frappe._ = str
frappe.flags = {}
frappe.whitelist.side_effect = lambda **kwargs: lambda function: function
frappe.throw.side_effect = ValueError
frappe.get_meta.return_value.has_field.return_value = True
stock = Record(get_existing_draft_pick_list=Mock(return_value=None), create_pick_list=Mock())
wecom = Record(_send_document_pdf=Mock())
sys.modules.update({"frappe": frappe, "solua_home.api.stock": stock, "solua_home.api.wecom": wecom})

spec = importlib.util.spec_from_file_location("auto_pick_list", root / "api" / "auto_pick_list.py")
feature = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feature)
hooks = runpy.run_path(str(root / "hooks.py"))
events = hooks["doc_events"]["Sales Order"]
assert "solua_home.api.auto_pick_list.block_change_with_draft" in events["before_update_after_submit"]
assert "solua_home.api.auto_pick_list.create_after_order_change" in events["on_update_after_submit"]
assert "public/js/pick_list_auto_wechat.js" in hooks["doctype_js"]["Pick List"]


def order(items, *, docstatus=1, delivered=0, previous=None):
    return Record(
        name="TEST-SO", status="To Deliver", docstatus=docstatus, per_delivered=delivered,
        items=[Record(item_code=code, qty=qty, rate=rate) for code, qty, rate in items],
        get_doc_before_save=lambda: previous,
    )


items = [("A", 2, 10), ("B", 1, 20)]
before = order(items)
frappe.db.get_value.return_value = None
pick_list = stock.create_pick_list.return_value
pick_list.name = "TEST-PICK"
pick_list.locations = [Record()]

for candidate in (
    order(items[::-1], previous=before),
    order(items, previous=before),
    order([("A", 3, 10)], previous=order(items, docstatus=0)),
    order([("A", 3, 10)], docstatus=0, previous=before),
    order([("A", 3, 10)], delivered=100, previous=before),
):
    feature.create_after_order_change(candidate)
stock.create_pick_list.assert_not_called()

for changed in (items + [("A", 2, 10)], items[:1], [("A", 3, 10), items[1]], [("A", 2, 11), items[1]]):
    feature.create_after_order_change(order(changed, previous=before))
assert stock.create_pick_list.call_count == 4
assert pick_list.insert.call_count == 4
frappe.enqueue.assert_not_called()

frappe.flags["_solua_stock_previous_doc"] = before
feature.create_after_order_change(order(items[:1], previous=before))
assert stock.create_pick_list.call_count == 4
frappe.flags.clear()
feature.create_after_order_change(order(items[:1]), previous=before)
assert stock.create_pick_list.call_count == 5

frappe.db.get_value.return_value = "OLD-DRAFT"
try:
    feature.block_change_with_draft(before)
except ValueError:
    assert "OLD-DRAFT" in frappe.throw.call_args.args[0]
else:
    raise AssertionError("Submitted order with a linked draft was not blocked")
feature.create_after_order_change(order(items[:1], previous=before))
assert stock.create_pick_list.call_count == 5

callback = frappe.db.after_commit.add.call_args.args[0]
frappe.db.get_value.return_value = "0"
callback()
frappe.enqueue.assert_not_called()
frappe.db.get_value.return_value = None  # field default on, as yet unwritten
callback()
frappe.enqueue.assert_called_once()

frappe.db.get_value.side_effect = [None, 2, None, 0, None, 0]
feature.send_created_pick_list_pdf("TEST-PICK")
wecom._send_document_pdf.assert_not_called()
feature.send_created_pick_list_pdf("TEST-PICK")
wecom._send_document_pdf.assert_called_once()
wecom._send_document_pdf.side_effect = RuntimeError("private webhook details")
feature.send_created_pick_list_pdf("TEST-PICK")
assert frappe.log_error.call_args.kwargs["message"] == "RuntimeError"

frappe.db.get_value.side_effect = None
frappe.db.get_value.return_value = None
pick_list.insert.side_effect = ValueError
feature.create_after_order_change(order(items[:1], previous=before))
frappe.db.rollback.assert_called_once_with(save_point="auto_pick_list")
assert frappe.db.after_commit.add.call_count == 5

assert feature.set_auto_send(0) is False
frappe.db.set_single_value.assert_called_once_with(feature.SETTINGS, feature.AUTO_SEND_FIELD, 0)
print("PASS: trigger, draft guard, Update Items snapshot, after-commit sending, and independent switch")
