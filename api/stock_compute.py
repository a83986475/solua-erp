"""Native aggregation only. ERPNext still owns filters, permissions and report layout."""
from itertools import batched

import frappe
from frappe.utils import flt, getdate
from erpnext.stock.report.stock_analytics import stock_analytics as trends
from erpnext.stock.report.stock_balance import stock_balance as balance
from solua_home.api.native_compute import engine
from solua_home.override.report import _bind


def analytics(filters):
    # Keep translations and fiscal boundaries in Frappe. Resolve each date once.
    labels = {}

    def label(day, filters):
        if day not in labels:
            labels[day] = trends.get_period(day, filters)
        return labels[day]

    def periodic(entries, filters):
        expected = [label(end, filters) for _, end in trends.get_period_date_ranges(filters)]
        quantity = filters.value_quantity == "Quantity"
        try:
            packed = [(d.item_code, d.warehouse, label(d.posting_date, filters),
                       d.actual_qty if quantity else d.stock_value_difference,
                       d.qty_after_transaction if quantity and d.voucher_type == "Stock Reconciliation"
                       and not d.batch_no else None) for d in entries]
            result = engine.periods(expected, packed)
        except (ValueError, OverflowError, TypeError):
            return trends.get_periodic_data(entries, filters)
        # Python sum preserves the interpreter's compensated floating-point addition.
        return {code: {period: dict(enumerate(values)) for period, values in history.items()}
                for code, history in result.items()}

    get_data = _bind(trends.get_data, get_periodic_data=periodic, get_period=label)
    return _bind(trends.execute, get_data=get_data)(filters)


_FIELDS = ("opening_qty", "opening_val", "in_qty", "in_val", "out_qty", "out_val", "bal_qty", "bal_val")


class Balance(balance.StockBalanceReport):
    def prepare_item_warehouse_map_for_current_period(self):
        if self.filters.get("show_stock_ageing_data") or self.inventory_dimensions:
            return super().prepare_item_warehouse_map_for_current_period()
        self.opening_vouchers = self.get_opening_vouchers()
        self.prepare_stock_reco_voucher_wise_count()
        frappe.get_cached_doc("System Settings")
        with frappe.db.unbuffered_cursor():
            self.sle_entries = self.sle_query.run(as_dict=True, as_iterator=True)
            for chunk in batched(self.sle_entries, 4096):
                self._consume(chunk)
        self.item_warehouse_map = balance.filter_items_with_no_transactions(
            self.item_warehouse_map, self.float_precision, self.inventory_dimensions
        )

    def _consume(self, chunk):
        pending = []
        for entry in chunk:
            key = self.get_group_by_key(entry)
            if key not in self.item_warehouse_map:
                self.initialize_data(key, entry)
            if entry.voucher_type == "Stock Reconciliation" or entry.posting_date > self.to_date:
                self._flush(pending)
                pending.clear()
                self.prepare_item_warehouse_map(entry, key)
            else:
                pending.append((entry, key))
        self._flush(pending)

    def _flush(self, pending):
        if not pending:
            return
        ids = {}
        deltas = []
        last_rate = {}
        for entry, key in pending:
            index = ids.setdefault(key, len(ids))
            opening = entry.posting_date < self.from_date or entry.voucher_no in self.opening_vouchers.get(
                entry.voucher_type, ()
            )
            qty = flt(entry.actual_qty)
            value = flt(entry.stock_value_difference)
            # Tiny negative amounts can round to zero and belong in the inbound bucket.
            q_in = qty >= 0 or (qty > -1 and flt(qty, self.float_precision) >= 0)
            v_in = value >= 0 or (value > -1 and flt(value, self.float_precision) >= 0)
            deltas.append((index, opening, qty, value, q_in, v_in))
            last_rate[key] = entry.valuation_rate
        states = [[self.item_warehouse_map[key][field] for field in _FIELDS] for key in ids]
        try:
            totals = engine.balances(states, deltas)
        except (TypeError, ValueError, OverflowError):
            for entry, key in pending:
                self.prepare_item_warehouse_map(entry, key)
            return
        for key, state in zip(ids, totals, strict=True):
            row = self.item_warehouse_map[key]
            row.update(dict(zip(_FIELDS, state, strict=True)))
            row.val_rate = last_rate[key]
