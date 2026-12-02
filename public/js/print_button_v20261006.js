(() => {
	if (typeof frappe === "undefined" || !frappe.ui?.form?.on) return;
	const PRINT_PAGE = "/api/method/solua_home.api.export.print_preview";

	const openPrintPreview = (frm, options, format) => {
		const params = new URLSearchParams({ doctype: frm.doctype, name: frm.doc.name });
		if (format) params.set("format", format);
		if (options) {
			params.set("print_options", JSON.stringify(
				Object.fromEntries(Object.entries(options).map(([field, value]) => [field, value ? 1 : 0]))
			));
		}
		window.open(`${PRINT_PAGE}?${params.toString()}`, "_blank");
		if (options) window.solua_home_print_preferences?.save(frm.doctype, options);
	};
	window.solua_home_open_print_preview = openPrintPreview;

	["Sales Order", "Sales Invoice", "Delivery Note", "Pick List"].forEach((doctype) => {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				if (frm.is_new() || !frm.doc?.name || frm.__solua_native_print_button) return;
				frm.__solua_native_print_button = true;
				frm.add_custom_button(__("打印"), () => openPrintPreview(frm), __("打印"));
			},
		});
	});
})();
