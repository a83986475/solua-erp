// Load the shared tools once per page, and retry failed loads when a tool is used.
(function () {
	if (window.solua_home_load_wholesale_forms) return;
	const src = "/assets/solua_home/js/wholesale_forms_stock_entry_v20261017.js?v=read-only-print-20261208a";
	let pending;
	let retry = false;
	const refresh_current = () => {
		const current = typeof cur_frm !== "undefined" ? cur_frm : window.cur_frm;
		if (current && ["Sales Order", "Stock Entry", "Delivery Note", "Pick List", "Purchase Receipt", "Stock Reconciliation"].includes(current.doctype) && typeof current.trigger === "function") {
			current.trigger("refresh");
		}
	};
	const load = () => {
		if (window.solua_home_wholesale_actions) return Promise.resolve();
		if (pending) return pending;
		const script = document.createElement("script");
		script.dataset.soluaWholesaleForms = "1";
		script.src = retry ? `${src}&retry=${Date.now()}` : src;
		pending = new Promise((resolve, reject) => {
			const fail = (message) => {
				retry = true;
				pending = undefined;
				script.remove();
				reject(new Error(__(message)));
			};
			script.onerror = () => fail("工具脚本网络加载失败");
			script.onload = () => {
				if (!window.solua_home_wholesale_actions) {
					fail("工具脚本初始化失败");
					return;
				}
				resolve();
				refresh_current();
				setTimeout(refresh_current, 1000);
			};
		});
		window.solua_home_wholesale_forms_ready = pending;
		document.head.appendChild(script);
		return pending;
	};
	window.solua_home_load_wholesale_forms = load;
	load().catch(() => {});
})();
