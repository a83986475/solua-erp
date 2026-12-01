(() => {
    const method = "solua_home.api.auto_pick_list.";
    const group = __("工具");
    const label = (on) => on ? __("自动发微信：开") : __("自动发微信：关");

    async function showSetting(frm) {
        if (frm.is_new() || !(frappe.session.user === "Administrator" || frappe.user.has_role("System Manager"))) return;
        const name = frm.doc.name;
        const { message: enabled } = await frappe.call({ method: method + "get_auto_send", type: "GET" });
        if (frm.doc.name !== name) return;
        frm.remove_custom_button(label(true), group);
        frm.remove_custom_button(label(false), group);
        frm.add_custom_button(label(enabled), async () => {
            const { message } = await frappe.call({
                method: method + "set_auto_send",
                args: { enabled: enabled ? 0 : 1 },
                freeze: true,
            });
            frappe.show_alert({ message: label(message), indicator: "green" });
            await showSetting(frm);
        }, group);
    }

    frappe.ui.form.on("Pick List", { refresh: showSetting });
})();
