(() => {
	if (typeof frappe === "undefined" || !frappe.ui?.form?.on) return;

	frappe.ui.form.on("Sales Invoice", {
		refresh(frm) {
			if (frm.is_new() || !frm.doc?.name) return;
			frm.remove_custom_button?.(__("批发销售单"), __("打印"));
			frm.add_custom_button(__("批发销售单"), () => {
				const saved = window.solua_home_print_preferences?.read(frm.doctype) || {};
				const default_value = (fieldname, fallback) => Object.prototype.hasOwnProperty.call(saved, fieldname) ? saved[fieldname] : fallback;
				const dialog = new frappe.ui.Dialog({
					title: __("批发销售单打印选项"),
					fields: [
						{ fieldname: "show_item_name", label: __("显示商品名称"), fieldtype: "Check", default: default_value("show_item_name", frm.doc.custom_print_item_name == null ? 1 : frm.doc.custom_print_item_name) },
						{ fieldname: "show_sku", label: __("显示 SKU/货号"), fieldtype: "Check", default: default_value("show_sku", frm.doc.custom_print_sku == null ? 1 : frm.doc.custom_print_sku) },
						{ fieldname: "show_color", label: __("显示颜色"), fieldtype: "Check", default: default_value("show_color", (frm.doc.custom_print_color_code || frm.doc.custom_print_cor) ? 1 : 0) },
						{ fieldname: "merge_order_code", label: __("合并同款对外货号"), fieldtype: "Check", default: default_value("merge_order_code", frm.doc.custom_print_merge_order_code ? 1 : 0) },
						{ fieldname: "show_description", label: __("显示商品描述"), fieldtype: "Check", default: default_value("show_description", frm.doc.custom_print_description == null ? 1 : frm.doc.custom_print_description) },
						{ fieldname: "show_images", label: __("显示颜色图片"), fieldtype: "Check", default: default_value("show_images", frm.doc.custom_print_color_images ? 1 : 0) },
						{ fieldname: "show_qr", label: __("显示色卡二维码"), fieldtype: "Check", default: default_value("show_qr", frm.doc.custom_print_color_qr ? 1 : 0) },
					],
					primary_action_label: __("打开打印预览"),
					primary_action(values) {
						window.solua_home_open_print_preview(frm, values, "批发销售单（颜色版）");
						dialog.hide();
					},
				});
				dialog.show();
			}, __("打印"));
		},
	});
})();
