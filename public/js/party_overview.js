(() => {
    const tab = "custom_solua_overview_tab";
    const html = "custom_solua_overview_html";

    function load(frm, company) {
        if (frm.is_new() || frm.get_active_tab()?.df?.fieldname !== tab) return;
        const wrapper = frm.get_field(html)?.$wrapper;
        if (!wrapper) return;

        const party = frm.doc.name;
        const previous = frm.solua_party_overview_request;
        if (previous?.party === party) {
            company ??= previous.company;
            if (previous.pending && previous.company === company) return;
        }
        const request = { party, company, pending: true };
        frm.solua_party_overview_request = request;
        const isCurrent = () => frm.doc.name === party && frm.solua_party_overview_request === request;
        const panel = $("<div>").attr("aria-live", "polite").appendTo(wrapper.empty());
        panel.text(__("Loading overview…"));

        return frappe.call({
            method: "solua_home.api.party_overview.get_overview",
            type: "GET",
            args: { party_type: frm.doctype, party, company },
            callback({ message }) {
                if (!isCurrent()) return;
                request.company = message.company;
                render(panel, message, party, (value) => load(frm, value));
            },
            error() {
                if (isCurrent()) panel.text(__("Could not load the overview. Reopen this tab to try again."));
            },
            always() {
                request.pending = false;
            },
        });
    }

    function render(panel, data, party, changeCompany) {
        panel.empty();
        if (!data.companies.length) {
            panel.text(__("No accessible companies."));
            return;
        }

        const companyLabel = $('<label class="d-block mb-3">').text(__("Company"));
        const company = $('<select class="form-control input-with-feedback mt-1">')
            .css("max-width", "24rem")
            .appendTo(companyLabel.appendTo(panel));
        for (const name of data.companies) {
            $("<option>").val(name).text(name).appendTo(company);
        }
        company.val(data.company).on("change", () => changeCompany(company.val()));

        const money = (value) => value == null ? "—" : format_currency(value, data.currency);
        const summary = $('<div class="row mb-3">').appendTo(panel);
        function card(label, value) {
            const body = $('<div class="border rounded p-3 h-100">').appendTo(
                $('<div class="col-6 col-lg-3 mb-2">').appendTo(summary)
            );
            $('<div class="text-muted small">').text(label).appendTo(body);
            $("<strong>").text(value).appendTo(body);
        }

        if (data.open_orders) card(__("Open Orders"), data.open_orders.count);
        if (data.balance) {
            card(data.balance_label, money(data.balance.outstanding));
            card(__("Overdue"), money(data.balance.overdue));
            if (data.balance.advances != null) {
                card(data.advances_label, money(data.balance.advances));
            }
        }
        if (data.credit) {
            const { limit, used } = data.credit;
            const value = limit > 0
                ? `${money(used)} / ${money(limit)} (${format_number(used / limit * 100, null, 1)}%)`
                : __("No credit limit set");
            card(__("Credit Limit Used"), value);
        }
        if (data.profit) {
            card(__("Gross Profit"), money(data.profit.gross_profit));
            card(__("Gross Margin"), `${format_number(data.profit.margin, null, 1)}%`);
        }
        if (data.invoice_total != null) card(__("客户总发票金额"), money(data.invoice_total));

        if (data.statement_months) statementExports(panel, data, party);

        if (data.open_orders) {
            const { rows, count, doctype, filters } = data.open_orders;
            const section = transactionTable(panel, __("Open Orders"), rows, money);
            if (count > rows.length) {
                $('<button type="button" class="btn btn-default btn-xs">')
                    .text(__("View All"))
                    .on("click", () => frappe.set_route("List", doctype, filters))
                    .appendTo(section);
            }
        }
        transactionTable(panel, __("Recent Transactions"), data.transactions, money);
    }

    function statementExports(panel, data, party) {
        const section = $('<section class="border rounded p-3 mb-3">').appendTo(panel);
        $("<h5>").text(__("对账单")).appendTo(section);
        const controls = $('<div class="d-flex flex-wrap align-items-end">').appendTo(section);
        function monthInput(label) {
            return $('<input type="month" class="form-control input-with-feedback mt-1" required>')
                .attr({ min: "1900-01", max: data.statement_months.max, pattern: "[0-9]{4}-[0-9]{2}", placeholder: "YYYY-MM" })
                .val(data.statement_months.default)
                .appendTo($('<label class="mb-2 mr-2">').text(label).appendTo(controls));
        }
        const startMonth = monthInput(__("Statement Start Month"));
        const endMonth = monthInput(__("Statement End Month"));
        function readRange() {
            const start = startMonth.val();
            const end = endMonth.val();
            endMonth[0].setCustomValidity(start && end && start > end
                ? __("The end month cannot be before the start month.")
                : "");
            if (!startMonth[0].reportValidity() || !endMonth[0].reportValidity()) return null;
            return { start, end, period: start === end ? start : start + "_" + end };
        }
        async function download(fileType, button) {
            const range = readRange();
            if (!range) return;
            button.disabled = true;
            try {
                const response = await fetch("/api/method/solua_home.api.customer_statement.download", {
                    method: "POST",
                    headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
                    body: new URLSearchParams({
                        customer: party, company: data.company, start_month: range.start, end_month: range.end, file_type: fileType,
                    }),
                });
                const attachment = response.headers.get("Content-Disposition");
                if (!response.ok || !attachment?.startsWith("attachment;")) throw new Error("Statement download failed");
                const encoded = attachment.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
                const filename = encoded ? decodeURIComponent(encoded) : null;
                const url = URL.createObjectURL(await response.blob());
                const link = document.createElement("a");
                link.href = url;
                link.download = filename || "对账单-" + range.period + "." + fileType;
                document.body.append(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
            } catch {
                frappe.msgprint(__("Unable to download the customer statement."));
            } finally {
                button.disabled = false;
            }
        }
        for (const [fileType, buttonLabel] of [["pdf", __("Export Chinese PDF")], ["xlsx", __("Export Chinese Excel")]]) {
            $('<button type="button" class="btn btn-default mb-2 mr-2">')
                .text(buttonLabel)
                .on("click", function () { download(fileType, this); })
                .appendTo(controls);
        }
        $('<button type="button" class="btn btn-default mb-2 mr-2">')
            .text(__("发送到微信"))
            .on("click", function () {
                const range = readRange();
                if (!range) return;
                const button = this;
                button.disabled = true;
                frappe.call({
                    method: "solua_home.api.wecom.send_customer_statement_to_wechat",
                    args: {
                        customer: party, company: data.company,
                        start_month: range.start, end_month: range.end,
                    },
                    freeze: true,
                    freeze_message: __("正在发送到微信…"),
                }).then((response) => {
                    const failed = response.message?.failed || [];
                    if (failed.length) {
                        frappe.msgprint(__("对账单已发送部分文件，失败：{0}", [failed.join("、")]));
                    } else {
                        frappe.show_alert({ message: __("对账单 PDF 和 Excel 已发送到微信"), indicator: "green" });
                    }
                }).catch((error) => {
                    frappe.msgprint({
                        title: __("发送失败"),
                        indicator: "red",
                        message: error?.message || __("企业微信发送失败"),
                    });
                }).finally(() => { button.disabled = false; });
            })
            .appendTo(controls);
    }

    function transactionTable(panel, title, rows, money) {
        const section = $('<section class="mt-3">').appendTo(panel);
        $("<h5>").text(title).appendTo(section);
        if (!rows.length) {
            $('<p class="text-muted">').text(__("No records found")).appendTo(section);
            return;
        }
        const scroll = $('<div class="table-responsive">').appendTo(section);
        const table = $('<table class="table table-sm">').attr("aria-label", title).appendTo(scroll);
        const header = $("<tr>").appendTo($("<thead>").appendTo(table));
        for (const label of [__("Document"), __("Date"), __("Status"), __("Amount")]) {
            $('<th scope="col">').text(label).appendTo(header);
        }
        const body = $("<tbody>").appendTo(table);
        for (const row of rows) {
            const tr = $("<tr>").appendTo(body);
            const link = $("<a>").attr("href", frappe.utils.get_form_link(row.doctype, row.name));
            link.text(`${__(row.doctype)} · ${row.name}`).appendTo($("<td>").appendTo(tr));
            $("<td>").text(frappe.datetime.str_to_user(row.date)).appendTo(tr);
            $("<td>").text(__(row.payment_type || row.status || "")).appendTo(tr);
            $('<td class="text-nowrap">').text(money(row.amount)).appendTo(tr);
        }
        return section;
    }

    for (const doctype of ["Customer", "Supplier"]) {
        frappe.ui.form.on(doctype, { refresh: (frm) => load(frm), on_tab_change: (frm) => load(frm) });
    }
})();
