"""Optional local acceleration. No database access or cross-request result cache."""
import os
from datetime import time, timedelta

try:
    from solua_home import solua_rust as engine
except (ImportError, OSError):
    try:
        import solua_rust as engine  # separately installed maturin wheel
    except (ImportError, OSError):
        engine = None

if getattr(engine, "API_VERSION", None) != 1:
    engine = None


def available(feature):
    disabled = os.environ.get("SOLUA_DISABLE_RUST", "").split(",")
    return engine is not None and "all" not in disabled and feature not in disabled


def _micros(value):
    if value is None or value == "":
        return -1
    if isinstance(value, timedelta):
        return (value.days * 86400 + value.seconds) * 1000000 + value.microseconds
    if isinstance(value, str):
        value = time.fromisoformat(value)
    return ((value.hour * 60 + value.minute) * 60 + value.second) * 1000000 + value.microsecond


def ledger(rows, start, end, fallback):
    if available("ledger") and start <= end:
        try:
            packed = [
                (r["posting_date"].toordinal(), _micros(r.get("posting_time")), r.get("name") or "",
                 r["item_code"], r.get("warehouse") or "", r.get("actual_qty") or 0.,
                 r.get("qty_after_transaction"), r.get("voucher_type") in ("Delivery Note", "Sales Invoice"))
                for r in rows
            ]
            return engine.ledger(packed, start.toordinal(), end.toordinal())
        except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
            pass
    return fallback(rows, start, end)


def replenishment(codes, openings, movements, shipped, hand, reserved, due, start, end, horizon, minimum):
    if available("replenish"):
        try:
            plans = [
                (openings.get(code), [(day.toordinal(), delta) for day, delta in movements.get(code, ())],
                 shipped.get(code, 0), hand.get(code, 0), reserved.get(code, 0), due.get(code, 0))
                for code in codes
            ]
            results = engine.replenish(plans, start.toordinal(), end.toordinal(), horizon, minimum)
            return dict(zip(codes, results, strict=True))
        except (TypeError, ValueError, AttributeError, OverflowError):
            pass
    return {}


def workbook(table, sheet_name, quantity_columns, wrap_columns):
    if available("xlsx"):
        try:
            from frappe.utils.xlsxutils import get_sanitized_sheet_name
            return engine.xlsx(table, get_sanitized_sheet_name(sheet_name), set(quantity_columns), set(wrap_columns))
        except (ImportError, TypeError, ValueError, OverflowError):
            pass
    return None
