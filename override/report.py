"""Dispatch only reviewed standard reports inside Frappe's existing Report pipeline."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from types import FunctionType
import os

import frappe

# Changes to upstream accounting or stock rules require a fresh comparison.
_REVIEWED = {
    "Gross Profit": ("profit", "7dfd41b50bb3cfa0b6b18255f3a5afdab3ef5b9b9dc826893dfda6e2e32c1e71"),
    "Stock Analytics": ("analytics", "fe1461af36773e12e98c8c7e41f6b7c1e1475e913a3f1dd323717c6f9a02f17e"),
    "Stock Balance": ("balance", "12fdc982ea02844b9777eb0062dbe995d41a69d33fc6a9f4dc9d1df4c6403c37"),
    "Stock Ageing": ("ageing", "46073ee2a6cdbc64568b53b68e6527b6a1035d2204b651a1aa0a2af4aa1be40a"),
}

_profit_context = ContextVar("solua_report_costs", default=None)


@contextmanager
def profit_scope():
    token = _profit_context.set({})
    try:
        yield
    finally:
        _profit_context.reset(token)


@lru_cache(maxsize=8)
def _reviewed(function, digest):
    try:
        return sha256(Path(function.__code__.co_filename).read_bytes()).hexdigest() == digest
    except (AttributeError, OSError):
        return False


def _bind(function, **dependencies):
    # Use a private globals table. Never replace a function in a shared ERPNext module.
    return FunctionType(function.__code__, {**function.__globals__, **dependencies},
                        function.__name__, function.__defaults__, function.__closure__)


class AcceleratedReport:
    def execute_module(self, filters):
        if self.name not in _REVIEWED or self.is_standard != "Yes" or self.report_type != "Script Report":
            return super().execute_module(filters)
        feature, digest = _REVIEWED[self.name]
        disabled = os.environ.get("SOLUA_DISABLE_REPORTS", "").split(",")
        if feature in disabled or "all" in disabled:
            return super().execute_module(filters)
        execute = self.get_module_method("execute")
        args = frappe._dict(filters)
        if not _reviewed(execute, digest):
            return execute(args)
        if feature == "profit":
            from solua_home.api.profit_compute import IndexedProfit
            return _bind(execute, GrossProfitGenerator=IndexedProfit)(args)

        from solua_home.api.native_compute import available, engine
        if not available(feature):
            return execute(args)
        if feature == "analytics" and hasattr(engine, "periods"):
            from solua_home.api.stock_compute import analytics
            return analytics(args)
        if feature == "balance" and hasattr(engine, "balances"):
            from solua_home.api.stock_compute import Balance
            return Balance(args).run()
        if feature == "ageing":
            from solua_home.api.stock_ageing import execute as ageing
            return ageing(args)
        return execute(args)
