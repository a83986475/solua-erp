"""Reuse read-only cost inputs across the grouped and invoice views of one report."""
import frappe
from frappe.query_builder.functions import Avg
from frappe.utils import flt
from erpnext.accounts.report.gross_profit.gross_profit import GrossProfitGenerator
from solua_home.override.report import _profit_context


class IndexedProfit(GrossProfitGenerator):
    def process(self):
        scope = _profit_context.get()
        cache = {} if scope is None else scope
        self._costs = cache.setdefault((frappe.local.site, frappe.session.user, self.filters.company), {
            "orders": set(), "rates": {}, "sle": {}, "positions": {},
        })
        self.sle = self._costs["sle"]
        self._pending = sorted({
            row.sales_order for row in self.si_list
            if row.sales_order and row.so_detail and not row.dn_detail and not row.update_stock
        } - self._costs["orders"])
        return super().process()

    def get_buying_amount_from_so_dn(self, sales_order, so_detail, item_code):
        cache = self._costs
        if sales_order not in cache["orders"]:
            orders = self._pending
            self._pending = []
            if sales_order not in orders:
                orders.append(sales_order)
            line = frappe.qb.DocType("Delivery Note Item")
            for start in range(0, len(orders), 500):
                chunk = orders[start:start + 500]
                rows = (frappe.qb.from_(line)
                        .select(line.against_sales_order, line.so_detail, line.item_code, Avg(line.incoming_rate))
                        .where((line.docstatus == 1) & line.against_sales_order.isin(chunk))
                        .groupby(line.against_sales_order, line.so_detail, line.item_code).run())
                for order, detail, code, rate in rows:
                    cache["rates"][order, detail, code] = flt(rate)
                cache["orders"].update(chunk)
        key = sales_order, so_detail, item_code
        if key not in cache["rates"]:
            # Database collation can equate strings that differ as Python keys.
            cache["rates"][key] = super().get_buying_amount_from_so_dn(*key)
        return cache["rates"][key]

    def calculate_buying_amount_from_sle(self, row, my_sle, parenttype, parent, item_row, item_code):
        positions = self._costs["positions"]
        key = id(my_sle)
        if key not in positions:
            index = {}
            for i, entry in enumerate(my_sle):
                index.setdefault((entry.voucher_type, entry.voucher_no, entry.voucher_detail_no), i)
            positions[key] = (my_sle, index)
        i = positions[key][1].get((parenttype, parent, item_row))
        if i is None:
            return 0.0
        # Preserve the exact preceding value, quantity scaling and native zero-value fallback.
        return super().calculate_buying_amount_from_sle(
            row, my_sle[i:i + 2], parenttype, parent, item_row, item_code
        )
