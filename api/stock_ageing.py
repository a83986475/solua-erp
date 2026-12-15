"""Read-only Stock Ageing. Keep small queues on the native ERPNext path."""
import frappe
from frappe.utils import date_diff, flt
from erpnext.stock.report.stock_ageing import stock_ageing as core
from solua_home.api.native_compute import available, engine


class Slots(core.FIFOSlots):
    def _consume_fifo_slots(self, row, fifo_queue, transfer_key, from_end=False):
        if from_end or len(fifo_queue) < 16 or not available("ageing"):
            return super()._consume_fifo_slots(row, fifo_queue, transfer_key, from_end)
        try:
            count, qty, value = engine.fifo_prefix(
                fifo_queue, abs(row.actual_qty), abs(row.stock_value_difference)
            )
        except (TypeError, ValueError, OverflowError):
            return super()._consume_fifo_slots(row, fifo_queue, transfer_key, from_end)
        if not count:
            return super()._consume_fifo_slots(row, fifo_queue, transfer_key, from_end)
        transferred = self.transferred_item_details[transfer_key]
        transferred.extend(fifo_queue[:count])
        del fifo_queue[:count]
        if qty:
            if fifo_queue:
                head = fifo_queue[0]
                head[0] = flt(head[0]) - qty
                head[2] = flt(head[2]) - value
                day = head[1]
            else:
                day = row.posting_date
                fifo_queue.append([-qty, day, -value])
            transferred.append([qty, day, value])


def _row(filters, item, queue, precision):
    details = item["details"]
    days = [date_diff(filters.to_date, slot[1]) for slot in queue]
    mean, buckets = engine.ageing(
        [(age, core.get_slot_qty(slot)) for age, slot in zip(days, queue)],
        [flt(limit) for limit in filters.ranges],
    )
    values = [0.] * (2 * len(filters.ranges) + 2)
    for index, slot in zip(buckets, queue, strict=True):
        # Keep site-specific rounding and tiny residual handling on every addition.
        qty = 1. if item["has_serial_no"] else flt(slot[0])
        core.add_to_range_bucket(values, index, qty, flt(slot[2]), precision)
    result = [details.name, details.item_name, details.description, details.item_group, details.brand]
    if filters.get("show_warehouse_wise_stock"):
        result.append(details.warehouse)
    return [*result, flt(item.get("total_qty"), precision), flt(mean, 2), *values,
            days[0], days[-1], details.stock_uom]


def execute(filters):
    filters = frappe._dict(filters)
    if not available("ageing") or not hasattr(core, "add_to_range_bucket"):
        return core.execute(filters)
    filters.ranges = core.get_age_ranges(filters.range)
    columns = core.get_columns(filters)
    items = Slots(filters).generate()
    precision = core.get_float_precision()
    data = []
    for item in items.values():
        if not flt(item.get("total_qty"), precision):
            continue
        queue = core.get_report_fifo_queue(item["fifo_queue"], item["details"].has_batch_no)
        if queue:
            if len(queue) < 16:
                data.append(core.get_report_row(filters, item, queue, filters.to_date, precision))
                continue
            try:
                data.append(_row(filters, item, queue, precision))
            except (TypeError, ValueError, OverflowError):
                data.append(core.get_report_row(filters, item, queue, filters.to_date, precision))
    return columns, data, None, core.get_chart_data(data, filters)
