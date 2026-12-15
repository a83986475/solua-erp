import frappe
from frappe import _
from frappe.utils import flt, today

from erpnext.accounts.party import get_partywise_advanced_payment_amount
from erpnext.accounts.report.accounts_payable.accounts_payable import execute as accounts_payable
from erpnext.accounts.report.accounts_receivable.accounts_receivable import execute as accounts_receivable
from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

from solua_home.api.gross_profit import run as run_gross_profit


PARTIES = {
    "Customer": ("Sales Order", "Sales Invoice", "Accounts Receivable", accounts_receivable),
    "Supplier": ("Purchase Order", "Purchase Invoice", "Accounts Payable", accounts_payable),
}
ORDER_STATES = {
    "Sales Order": ("To Deliver and Bill", "To Deliver", "To Bill"),
    "Purchase Order": ("To Receive and Bill", "To Receive", "To Bill"),
}
ROW_LIMIT = 10


def ensure_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({
        party_type: [
            dict(
                fieldname="custom_solua_overview_tab",
                label="Overview",
                fieldtype="Tab Break",
                insert_after="payment_terms",
                depends_on="eval:!doc.__islocal",
            ),
            dict(
                fieldname="custom_solua_overview_html",
                label="Overview",
                fieldtype="HTML",
                insert_after="custom_solua_overview_tab",
            ),
        ]
        for party_type in PARTIES
    })


@frappe.whitelist(methods=["GET"])
def get_overview(party_type: str, party: str, company: str | None = None):
    if party_type not in PARTIES:
        frappe.throw(_("Invalid party type."))
    frappe.get_doc(party_type, party).check_permission("read")

    companies = frappe.get_list("Company", pluck="name", order_by="name", limit=0)
    if company and company not in companies:
        frappe.throw(_("Not permitted for this company."), frappe.PermissionError)
    if not companies:
        return {"companies": []}
    if not company:
        default = frappe.defaults.get_user_default("Company")
        company = default if default in companies else companies[0]

    order_type, invoice_type, report_name, run_report = PARTIES[party_type]
    rows = []
    open_orders = None
    for doctype in [order_type, invoice_type, "Payment Entry"] + (
        ["Purchase Receipt"] if party_type == "Supplier" else []
    ):
        if not frappe.has_permission(doctype, "read"):
            continue
        filters = {"company": company, "docstatus": 1}
        if doctype == "Payment Entry":
            filters.update(party_type=party_type, party=party)
        else:
            filters[party_type.lower()] = party
        rows.extend(transaction_rows(doctype, filters))
        if doctype == order_type:
            open_filters = {**filters, "status": ["in", ORDER_STATES[doctype]]}
            open_orders = {
                "count": frappe.get_list(
                    doctype, filters=open_filters, fields=[{"COUNT": "name", "as": "count"}], order_by=""
                )[0]["count"],
                "rows": transaction_rows(doctype, open_filters),
                "doctype": doctype,
                "filters": open_filters,
            }

    rows.sort(key=lambda row: (row["date"], row["creation"], row["name"]), reverse=True)
    balance = None
    if can_run_report(report_name) and frappe.has_permission(invoice_type, "read"):
        balance = account_position(party_type, party, company, run_report)

    credit = None
    if (
        party_type == "Customer"
        and can_run_report("Customer Credit Balance")
        and has_full_read("GL Entry", "Sales Order", "Delivery Note", "Sales Invoice")
    ):
        limit = flt(get_credit_limit(party, company))
        bypass = frappe.db.get_value(
            "Customer Credit Limit",
            {"parenttype": "Customer", "parent": party, "company": company},
            "bypass_credit_limit_check",
        )
        used = flt(get_customer_outstanding(party, company, ignore_outstanding_sales_order=bypass))
        credit = {"limit": limit, "used": used}

    profit = None
    if party_type == "Customer":
        profit = gross_profit_position(party, company)

    statement_months = None
    if party_type == "Customer":
        from solua_home.api.customer_statement import can_export, month_options

        if can_export():
            statement_months = month_options()

    return {
        "company": company,
        "companies": companies,
        "statement_months": statement_months,
        "invoice_total": invoice_total_position(party_type, party, company),
        "currency": frappe.get_cached_value("Company", company, "default_currency"),
        "open_orders": open_orders,
        "transactions": rows[:ROW_LIMIT],
        "balance": balance,
        "balance_label": _("Outstanding Receivables") if party_type == "Customer" else _("Outstanding Payables"),
        "advances_label": _("Unallocated Receipts") if party_type == "Customer" else _("Unallocated Advances"),
        "credit": credit,
        "profit": profit,
    }


def invoice_total_position(party_type, party, company):
    """Return the cumulative submitted invoice total in company currency."""
    if party_type != "Customer" or not frappe.has_permission("Sales Invoice", "read"):
        return None
    row = frappe.get_list(
        "Sales Invoice",
        filters={"customer": party, "company": company, "docstatus": 1},
        fields=[{"SUM": "base_grand_total", "as": "total"}],
        limit=1,
        order_by="",
    )
    return flt((row or [{}])[0].get("total"))


def gross_profit_position(party, company):
    """Return cumulative submitted-invoice gross profit for one customer/company."""
    if not can_run_report("Gross Profit") or not frappe.has_permission("Sales Invoice", "read"):
        return None

    customer = frappe.get_cached_value("Customer", party, ["name", "customer_name"], as_dict=True)
    names = {value for value in (party, (customer or {}).get("name"), (customer or {}).get("customer_name")) if value}
    result = run_gross_profit(
        report_name="Gross Profit",
        filters={
            "company": company,
            "from_date": "1900-01-01",
            "to_date": today(),
            "group_by": "Invoice",
            "include_returned_invoices": 1,
        },
        are_default_filters=False,
        ignore_prepared_report=True,
    )
    matched = [
        row for row in (result.get("result") or [])
        if row.get("indent") == 0 and (row.get("customer") in names or row.get("customer_name") in names)
    ]
    selling = flt(sum(flt(row.get("selling_amount")) for row in matched))
    buying = flt(sum(flt(row.get("buying_amount")) for row in matched))
    gross = flt(selling - buying)
    return {
        "selling_amount": selling,
        "buying_amount": buying,
        "gross_profit": gross,
        "margin": flt(gross / selling * 100, 3) if selling else 0,
    }


def transaction_rows(doctype, filters):
    date_field = "transaction_date" if doctype in ORDER_STATES else "posting_date"
    amount_field = "base_paid_amount" if doctype == "Payment Entry" else "base_grand_total"
    fields = ["name", "creation", "status", f"{date_field} as date", f"{amount_field} as amount"]
    if doctype == "Payment Entry":
        fields.append("payment_type")
    rows = frappe.get_list(
        doctype, filters=filters, fields=fields, limit=ROW_LIMIT,
        order_by=f"{date_field} desc, creation desc, name desc",
    )
    for row in rows:
        row["doctype"] = doctype
    return rows


def can_run_report(name):
    report = frappe.get_cached_doc("Report", name)
    return (
        not report.disabled
        and report.is_permitted()
        and frappe.has_permission(report.ref_doctype, "report")
    )


def has_full_read(*doctypes):
    # Whole-party aggregates must never disclose rows hidden by permission rules.
    return all(
        frappe.has_permission(doctype, "read") and not frappe.build_match_conditions(doctype)
        for doctype in doctypes
    )


def account_position(party_type, party, company, run_report):
    as_of = today()
    rows = run_report({
        "company": company,
        "report_date": as_of,
        "party_type": party_type,
        "party": [party],
        "ageing_based_on": "Due Date",
        "age_as_on": "Report Date",
        "range": "30, 60, 90",
    })[1]
    rows = [row for row in rows if row.get("party") == party and row.get("voucher_no")]
    advances = None
    if has_full_read("Payment Ledger Entry", "Account"):
        advances = flt(
            get_partywise_advanced_payment_amount(
                [party_type], posting_date=as_of, company=company, party=party
            ).get(party)
        )
    owed = [row for row in rows if flt(row.get("outstanding")) > 0]
    return {
        "outstanding": sum(flt(row.get("outstanding")) for row in (rows if party_type == "Customer" else owed)),
        "overdue": sum(flt(row.get("total_due")) for row in owed),
        "advances": advances,
    }
