// Run: node tests/wholesale_forms_check.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const appRoot = path.resolve(__dirname, "..");
const hooksSource = fs.readFileSync(path.join(appRoot, "hooks.py"), "utf8").split("doctype_js = {")[1];
const formScripts = doctype => {
  const line = hooksSource.split("\n").find(line => line.trim().startsWith('"' + doctype + '": ['));
  assert.ok(line, doctype + " is missing its form scripts");
  return JSON.parse(line.slice(line.indexOf("["), line.lastIndexOf("]") + 1));
};
const registeredScripts = formScripts("Sales Order");
const buttonPath = registeredScripts.find(script => script.startsWith("public/js/wholesale_forms_buttons_"));
const loaderPath = registeredScripts.find(script => script.startsWith("public/js/wholesale_forms_additional_notes_loader_"));
const salesInvoicePrintPath = "public/js/sales_invoice_print_options_v20261005.js";
for (const doctype of ["Sales Order", "Delivery Note", "Pick List", "Stock Entry", "Purchase Receipt", "Stock Reconciliation"]) {
  const scripts = formScripts(doctype);
  const buttonIndex = scripts.indexOf(buttonPath);
  assert.ok(buttonIndex >= 0 && scripts.indexOf(loaderPath) > buttonIndex, doctype + " must include buttons before the tool loader");
}
assert.ok(formScripts("Sales Invoice").includes(salesInvoicePrintPath), "Sales Invoice batch-print entrypoint regressed");
const handlers = {}, requests = [], dialogs = [], opened = [];
const storage = new Map();
const defaultLists = new Map();
const datalists = new Map();
const localStorage = {getItem(key){return storage.has(key) ? storage.get(key) : null;},setItem(key,value){storage.set(key,String(value));}};
const input = () => ({events:{}, on(event, fn){this.events[event]=fn;return this;}, off(event){delete this.events[event];return this;}, focus(){}, setAttribute(key,value){this[key]=value;}, removeAttribute(key){delete this[key];}});
const toolScripts = [];
const document = {
  getElementById(id){return datalists.get(id) || null;},
  querySelector(selector){return selector === "script[data-solua-wholesale-forms]" ? toolScripts[0] : null;},
  createElement(type){return {type,dataset:{},id:"",children:[],value:"",replaceChildren(){this.children=[];},appendChild(child){this.children.push(child);}};},
  head:{appendChild(script){toolScripts.push(script);}},
  body:{appendChild(node){datalists.set(node.id,node);}},
};
class Dialog {
  constructor(options) {
    this.action=options.primary_action;
    this.label=options.primary_action_label;
    this.values = {}; this.fields_dict = {}; this.$wrapper = input();
    this.$wrapper.find = () => this.$wrapper;
    this.$wrapper.css = () => this.$wrapper;
    for (const f of options.fields) {
      this.values[f.fieldname] = f.default ?? "";
      const field = {...f,df:{...f},$input:input(),$wrapper:{html(){},empty(){}}};
      if (f.fieldtype === "Table") field.grid={get data(){return field.df.data || [];},get_selected_children(){return this.data.filter(row=>row.__checked);},refresh(){}};
      this.fields_dict[f.fieldname] = field;
    }
    dialogs.push(this);
  }
  get_value(key){return this.values[key];}
  async set_value(key, value){this.values[key]=value;}
  set_df_property(key, property, value){this.fields_dict[key][property]=value;}
  set_primary_action(label, fn){this.label=label;this.action=()=>{
    // v16 validates required fields even when hidden.
    for(const [key,field] of Object.entries(this.fields_dict)){
      const value=this.values[key];
      if(field.reqd && (value==null || String(value).trim()==="")) return;
    }
    return fn();
  };}
  hide(){this.hidden=true;}
  show(){}
}
const rows = new Map();
const frappe = {
  session:{user:"tester@example.com"},
  ui:{Dialog, form:{on(dt, events){
    handlers[dt] ??= {};
    for (const [event, handler] of Object.entries(events)) {
      const previous = handlers[dt][event];
      handlers[dt][event] = previous ? (...args) => {
        previous(...args);
        return handler(...args);
      } : handler;
    }
  }}},
  utils:{escape_html:String},
  call(options){
    if (options?.method === "solua_home.api.sales.get_customer_store_options") return Promise.resolve({message:[
      {name:"客户A-门店1",title:"客户A门店一",phone:"999"},
      {name:"客户A-门店2",title:"客户A门店二",phone:"998"},
    ]});
    return new Promise((resolve,reject)=>requests.push({resolve,reject}));
  },
  db:{
    get_list(doctype){return Promise.resolve(defaultLists.get(doctype) || []);},
    get_value(doctype, name){
      if (doctype === "Address" && String(name).includes("手工")) return Promise.resolve({message:{value:{phone:null}}});
      return Promise.resolve({message: doctype === "Driver" ? {full_name:"唯一司机",cell_number:"123"} : {value:{phone:"999"}}});
    },
  },
  model:{async set_value(dt,name,key,value){
    await Promise.resolve();
    const row=rows.get(name);row[key]=value;
    if(key==="item_code"){row.warehouse="NATIVE-DEFAULT";row.qty=99;row.rate=999;}
  }},
  show_alert(){},msgprint(){},
};
const browser = {open(url){opened.push(new URL(url, "https://example.invalid"));},localStorage};
const script_scope = {frappe, __:s=>s, Number, String, Promise, URLSearchParams, window:browser, document, setTimeout(){}};
function loadScript(file) {
  const source = fs.readFileSync(path.join(appRoot, file), "utf8");
  vm.runInNewContext(source, script_scope, {filename:file});
  return source;
}
loadScript("public/js/document_table_export_v20260930c.js");
loadScript("public/js/print_button_v20261006.js");
loadScript(salesInvoicePrintPath);
loadScript("public/js/sales_invoice_print_button_v20261008.js");
loadScript("public/js/sales_invoice_default_print_button_v20261009.js");
loadScript(buttonPath);
loadScript(loaderPath);
loadScript(loaderPath);
assert.equal(toolScripts.length, 1, "The loader should request the tool script only once");
const toolUrl = new URL(toolScripts[0].src, "https://example.invalid");
const appAssets = "/assets/solua_home/";
assert.ok(toolUrl.pathname.startsWith(appAssets) && toolUrl.searchParams.get("v"));
const flush = () => new Promise(resolve=>setImmediate(resolve));
function form(dt,status=0,purpose){
 const frm={doctype:dt,doc:{docstatus:status,company:"Solua Home, Lda",items:[],set_warehouse:"W1",from_warehouse:dt==="Stock Entry"?"W0":undefined,to_warehouse:dt==="Stock Entry"?"W2":undefined,purpose:purpose || (dt==="Stock Entry"?"Material Receipt":undefined)},fields_dict:{custom_store_name:{$input:input()}},buttons:[],dirty(){},
  set_value(key,value){this.doc[key]=value;return Promise.resolve(value);},
  add_custom_button(label,fn){this.buttons.push({label,fn});},
  remove_custom_button(label){this.buttons=this.buttons.filter(button=>button.label!==label);},refresh_field(){},
  add_child(){const row={doctype:"Row",name:String(rows.size+1)};rows.set(row.name,row);this.doc.items.push(row);return row;},
  dashboard:{add_comment(){}},is_new(){return true;}};
 handlers[dt].refresh(frm);return frm;
}
const data = {message:{templates:[{variants:[{name:"red",item_code:"red",color_code:"01",image:"/red.png"},{name:"blue",item_code:"blue"}]}]}};
async function query(d,code="A"){
 d.values.barcode=code;d.fields_dict.barcode.$input.events.input();
 const p=d.action();requests.at(-1).resolve(data);await p;
}
let completed = false;
process.once("beforeExit", () => {
  assert.ok(completed || process.exitCode, "An asynchronous form check did not finish");
});
(async()=>{
	const salesOrder = form("Sales Order");
	const dialogCount = dialogs.length;
	const openSalesColor = salesOrder.buttons[0].fn();
	await flush();
	assert.equal(dialogs.length, dialogCount, "The button should wait for its tool script");
	const wholesaleSource = loadScript("public/" + toolUrl.pathname.slice(appAssets.length));
	toolScripts[0].onload();
	await openSalesColor;
	assert.equal(dialogs.length, dialogCount + 1, "The pending click should open the dialog after loading");
	const salesTools = browser.solua_home_sales_order_tools;
	assert.equal(salesTools.is_positive_integer("2"),true);
	assert.equal(salesTools.is_positive_integer("2.5"),false);
	const selection=[{__checked:0},{__checked:1},{__checked:0}];
	salesTools.set_table_selection(selection,true);assert.deepEqual(selection.map(r=>r.__checked),[1,1,1]);
	salesTools.invert_table_selection(selection);assert.deepEqual(selection.map(r=>r.__checked),[0,0,0]);
	for(const dt of ["Purchase Receipt","Stock Reconciliation"]) assert.equal(form(dt,1).buttons.length,0);
	assert.equal(dialogs.at(-1).label, "查询颜色");
	const salesColor = dialogs.at(-1);
	salesColor.values.default_qty=4;
	salesColor.values.barcode="TPL";salesColor.fields_dict.barcode.$input.events.input();
	let salesLookup=salesColor.action();
	requests.at(-1).resolve({message:{has_template:true,variants:[
		{name:"red",item_code:"red",color_code:"01",item_name:"Red",available_qty:7,rate:430,warehouse:"W1"},
		{name:"blue",item_code:"blue",color_code:"02",item_name:"Blue",available_qty:5,rate:430,warehouse:"W1"},
	]}});
	await salesLookup;
	assert.equal(salesColor.fields_dict.variant_items.df.data.length,2);
	assert.deepEqual(salesColor.fields_dict.variant_items.df.data.map(row=>row.qty),[4,4]);
	salesColor.fields_dict.variant_select_all.$input.events["click.solua"]();
	assert.deepEqual(salesColor.fields_dict.variant_items.df.data.map(row=>row.__checked),[1,1]);
	salesColor.fields_dict.variant_invert.$input.events["click.solua"]();
	assert.deepEqual(salesColor.fields_dict.variant_items.df.data.map(row=>row.__checked),[0,0]);
	salesColor.fields_dict.variant_invert.$input.events["click.solua"]();
	salesColor.fields_dict.variant_items.df.data[0].qty=2;
	salesColor.fields_dict.variant_items.df.data[1].qty=3;
	salesColor.fields_dict.variant_items.df.data[0].__checked=1;
	const batchAdd=salesColor.action();
	requests.at(-1).resolve({message:{rows:[
		{item_code:"red",item_name:"Red",description:"Red desc",uom:"条",stock_uom:"条",rate:430,price_list_rate:430,warehouse:"W1",qty:2,custom_item_barcode:"BAR-RED"},
		{item_code:"blue",item_name:"Blue",description:"Blue desc",uom:"条",stock_uom:"条",rate:430,price_list_rate:430,warehouse:"W1",qty:3,custom_item_barcode:"BAR-BLUE",actual_qty:50,projected_qty:50,stock_qty:3},
	]}});
	await batchAdd;
	assert.deepEqual(salesOrder.doc.items.map(row=>row.qty),[2,3]);
	assert.equal(salesOrder.doc.items[1].actual_qty,50);
	assert.equal(salesOrder.doc.items[1].projected_qty,50);
	assert.equal(salesOrder.doc.items[1].stock_qty,3);
	// Stock Entry receipt tools are a separate extension, absent from older sales releases.
	// If its implementation exists, registration and every receipt assertion remain mandatory.
	if (wholesaleSource.includes("const is_stock_entry_form")) {
	assert.ok(handlers["Stock Entry"]?.refresh, "Stock Entry extension present but handler missing");
	const submittedStockEntry = form("Stock Entry",1);
	assert.equal(submittedStockEntry.buttons.length,0);
	assert.equal(form("Stock Entry",0,"Material Transfer").buttons.length,5);
	for (const purpose of ["Material Issue", "Material Transfer", "Material Consumption for Manufacture"]) {
		const outbound = form("Stock Entry",0,purpose);
		assert.equal(outbound.buttons.length,5);
		await outbound.buttons[0].fn(); const d = dialogs.at(-1);
		assert.equal(d.values.warehouse,"W0");
		assert.equal(d.fields_dict.rate,undefined,"Outbound must use native valuation");
		await query(d,"OUT"); d.values.variant="red"; d.values.qty="3"; await d.action();
		assert.equal(outbound.doc.items[0].s_warehouse,"W0");
		assert.equal(outbound.doc.items[0].qty,3);
		assert.equal(outbound.doc.items[0].basic_rate,undefined);
	}
	const stockEntry = form("Stock Entry");
	assert.equal(stockEntry.buttons.length,5);
	await stockEntry.buttons[0].fn();
	const stockDialog = dialogs.at(-1);
	assert.equal(stockDialog.label,"查询颜色");
	await query(stockDialog,"STOCK");
	stockDialog.values.variant="red";stockDialog.values.qty="2";stockDialog.values.rate=12;await stockDialog.action();
	assert.equal(stockEntry.doc.items.length,1);
	assert.equal(stockEntry.doc.items[0].t_warehouse,"W2");
	assert.equal(stockEntry.doc.items[0].basic_rate,12);
	await stockEntry.buttons[2].fn();
	const stockBulk = dialogs.at(-1);
	assert.equal(stockBulk.fields_dict.results.df.fields.some((field) => field.fieldname === "rate"),true);
	requests.at(-1).resolve({message:{items:[]}});await flush();
	stockBulk.fields_dict.search_items.$input.events.click();
	requests.at(-1).resolve({message:{items:[{item_code:"bulk-red",item_name:"Bulk Red",warehouse:"W2"}]}});await flush();
	stockBulk.fields_dict.results.df.data[0].__checked=1;stockBulk.fields_dict.results.df.data[0].rate=9;
	const stockBulkAdd=stockBulk.action();
	requests.at(-1).resolve({message:{rows:[{item_code:"bulk-red",item_name:"Bulk Red",warehouse:"W2",qty:1,rate:9}]}});await stockBulkAdd;
	assert.equal(stockEntry.doc.items[1].t_warehouse,"W2");
	assert.equal(stockEntry.doc.items[1].basic_rate,9);
	} else {
		console.log("Stock Entry receipt extension not installed; sales and bulk quantity checks remain enabled");
	}
	const delivery = form("Delivery Note");
	delivery.doc.customer_address = "CHINA CASH AND CARRY-商店";
	handlers["Delivery Note"].refresh(delivery);
	assert.equal(delivery.doc.custom_store_name, "CHINA CASH AND CARRY-商店");
	defaultLists.set("Driver", [{name:"唯一司机"}]);
	const defaultDelivery = form("Delivery Note");
	defaultDelivery.doc.shipping_address_name = "唯一地址";
	handlers["Delivery Note"].shipping_address_name(defaultDelivery);
	await flush();
	assert.equal(defaultDelivery.doc.vehicle_no, "AOJ415MC");
	assert.equal(defaultDelivery.doc.driver, "唯一司机");
	assert.equal(defaultDelivery.doc.custom_store_phone, "999");
	const manualDelivery = form("Delivery Note");
	manualDelivery.doc.vehicle_no = "手工车辆";
	await flush();
	assert.equal(manualDelivery.doc.vehicle_no, "手工车辆");
	delivery.doc.custom_store_name = "手工门店";
	delivery.doc.customer_address = "另一个地址";
	handlers["Delivery Note"].refresh(delivery);
	assert.equal(delivery.doc.custom_store_name, "手工门店");
	salesOrder.doc.customer_address = "RISING SUN TRADING SU, LDA-Preco Bom Center";
	handlers["Sales Order"].customer_address(salesOrder);
	await flush();
	assert.equal(salesOrder.doc.custom_store_name, "RISING SUN TRADING SU, LDA-Preco Bom Center");
	salesOrder.doc.customer = "客户A";
	handlers["Sales Order"].customer(salesOrder);
	await flush();
	assert.ok(salesOrder.fields_dict.custom_store_name.$input.list.startsWith("solua-store-options-"));
	assert.deepEqual(datalists.get(salesOrder.fields_dict.custom_store_name.$input.list).children.map((option) => option.value), ["客户A-门店1", "客户A-门店2"]);
	salesOrder.doc.custom_store_name = "客户A-门店1";
	handlers["Sales Order"].custom_store_name(salesOrder);
	await flush();
	assert.equal(salesOrder.doc.custom_store_phone, "999");
	assert.equal(salesOrder.doc.shipping_address_name, "客户A-门店1");
	assert.equal(salesOrder.doc.customer_address, "客户A-门店1");
	assert.equal(salesOrder.doc.custom_store_name, "客户A门店一");
	assert.equal(salesOrder.doc.custom_store_address, "客户A-门店1");
	salesOrder.doc.custom_store_name = "手工新门店";
	handlers["Sales Order"].custom_store_name(salesOrder);
	await flush();
	assert.equal(salesOrder.doc.custom_store_phone, "");
	assert.equal(salesOrder.doc.custom_store_address, "");
	assert.equal(salesOrder.doc.customer_address, "客户A-门店1");
	salesOrder.doc.custom_store_name = "客户A-门店2";
	salesOrder.doc.custom_store_phone = "人工电话";
	handlers["Sales Order"].custom_store_name(salesOrder);
	await flush();
	assert.equal(salesOrder.doc.custom_store_phone, "998");
	salesOrder.doc.custom_store_name = "手工门店";
	handlers["Sales Order"].custom_store_name(salesOrder);
	salesOrder.doc.shipping_address_name = "另一个门店";
	handlers["Sales Order"].shipping_address_name(salesOrder);
	await flush();
	assert.equal(salesOrder.doc.custom_store_name, "手工门店");
	const refreshStock = salesOrder.buttons.find((button) => button.label === "刷新库存").fn();
	await flush();
	requests.at(-1).resolve({message:{rows:[
		{item_code:"red",warehouse:"W1",actual_qty:10,projected_qty:10,stock_qty:2},
		{item_code:"blue",warehouse:"W1",actual_qty:50,projected_qty:50,stock_qty:3},
	]}});
	await refreshStock;
	assert.equal(salesOrder.doc.items[0].actual_qty,10);
	assert.equal(salesOrder.doc.items[0].projected_qty,10);
	await salesOrder.buttons[2].fn();
	const bulkPicker = dialogs.at(-1);
	assert.equal(bulkPicker.fields_dict.template.df.get_query().filters.has_variants,1);
	requests.at(-1).resolve({message:{items:[
		{item_code:"rod-red",item_name:"Rod Red",available_qty:9,warehouse:"W1"},
		{item_code:"rod-blue",item_name:"Rod Blue",available_qty:9,warehouse:"W1"},
	]}});
	await flush();
 assert.equal(bulkPicker.get_value("default_qty"),1);
 assert.deepEqual(bulkPicker.fields_dict.results.df.data.map(row=>row.qty),[1,1]);
 bulkPicker.values.default_qty=4;
 bulkPicker.fields_dict.default_qty.$input.events["change.solua"]();
 assert.deepEqual(bulkPicker.fields_dict.results.df.data.map(row=>row.qty),[4,4]);
 bulkPicker.fields_dict.results.df.data.forEach(row=>{row.__checked=1;});
 const bulkAdd=bulkPicker.action();
 requests.at(-1).resolve({message:{rows:[
  {item_code:"rod-red",item_name:"Rod Red",warehouse:"W1",qty:4},
  {item_code:"rod-blue",item_name:"Rod Blue",warehouse:"W1",qty:4},
 ]}});
 await bulkAdd;
 assert.equal(bulkPicker.hidden,undefined);
 assert.equal(bulkPicker.get_value("warehouse"),"W1");
 assert.equal(bulkPicker.get_value("default_qty"),4);
 assert.equal(bulkPicker.fields_dict.results.df.data.length,0);
	const quantityUpdateButton = salesOrder.buttons.find((button) => button.label === "批量修改数量");
	assert.ok(quantityUpdateButton);
	await quantityUpdateButton.fn();
	const quantityDialog = dialogs.at(-1);
	assert.deepEqual(quantityDialog.fields_dict.items.df.data.map((row) => row.current_qty), [2,3,4,4]);
	quantityDialog.fields_dict.select_all.$input.events.click();
	assert.deepEqual(quantityDialog.fields_dict.items.grid.get_selected_children().map((row) => row.item_code), ["red", "blue", "rod-red", "rod-blue"]);
	quantityDialog.values.new_qty = 8;
	const quantityApply = quantityDialog.action();
	await quantityApply;
	assert.equal(salesOrder.doc.items.find((row) => row.item_code === "red").qty, 8);
	assert.equal(salesOrder.doc.items.find((row) => row.item_code === "blue").qty, 8);
	assert.equal(salesColor.values.barcode,"");
	const receipt=form("Purchase Receipt");await receipt.buttons[0].fn();const d=dialogs.at(-1);
 d.values.barcode="missing";let p=d.action();requests.at(-1).resolve({message:{templates:[]}});await p;
 assert.equal(d.label,"查询颜色");
 p=d.action();requests.at(-1).reject(new Error("offline"));await p;assert.equal(d.label,"查询颜色");
 await query(d);assert.equal(d.get_value("variant"),"");assert.equal(d.fields_dict.variant.options[0].value,"");
 d.values.variant="red";d.values.qty="0";d.values.rate=12;await d.action();assert.equal(receipt.doc.items.length,0);
 d.values.qty="1.5";await d.action();assert.equal(receipt.doc.items.length,0);
 d.values.qty="2";const add=d.action();const double=d.action();await Promise.all([add,double]);
 assert.equal(receipt.doc.items.length,1);assert.equal(receipt.doc.items[0].qty,2);
 assert.equal(receipt.doc.items[0].warehouse,"W1");assert.equal(receipt.doc.items[0].rate,12);
 assert.equal(d.values.qty,"");assert.equal(d.values.rate,"");assert.equal(d.values.barcode,"");
 await query(d);d.values.variant="red";d.values.qty="3";d.values.rate=12;d.values.duplicate_mode="append";await d.action();
 assert.equal(receipt.doc.items[0].qty,5);
 await query(d);d.values.variant="red";d.values.qty="1";d.values.rate=12;d.values.duplicate_mode="replace";await d.action();
 assert.equal(receipt.doc.items[0].qty,1);
 await query(d);d.values.variant="red";d.values.qty="1";d.values.rate=12;d.values.warehouse="W2";await d.action();
 assert.equal(receipt.doc.items.length,2);
 d.values.barcode="old";p=d.action();const old=requests.at(-1);
 d.values.barcode="new";d.fields_dict.barcode.$input.events.input();const newer=d.action();const recent=requests.at(-1);
 recent.resolve(data);await newer;old.resolve({message:{templates:[]}});await p;
 assert.equal(d.label,"加入单据");assert.equal(d.fields_dict.variant.options.length,3);
 d.values.barcode="changed";d.fields_dict.barcode.$input.events.input();assert.equal(d.values.variant,"");assert.equal(d.label,"查询颜色");
 const count=form("Stock Reconciliation");await count.buttons[0].fn();const c=dialogs.at(-1);
 await query(c);c.values.variant="red";
 for(const invalid of ["","1.5","-1"]){c.values.qty=invalid;await c.action();assert.equal(count.doc.items.length,0);}
 c.values.qty="0";await c.action();assert.equal(count.doc.items.length,1);assert.equal(count.doc.items[0].qty,0);
 async function assert_print_switches(dt) {
  const labels = {"Sales Order":"客户订单确认单","Delivery Note":"Guia de Remessa","Pick List":"拣货单","Sales Invoice":"打印销售发票"};
  const setup = () => {
   const frm = form(dt,1);
   frm.is_new=()=>false;
   Object.assign(frm.doc, {name:"TEST-1", per_picked:100, custom_print_sku:1});
   frm.is_dirty=()=>true;
   frm.set_value=frm.save=frm.reload_doc=()=>assert.fail("Printing touched the form");
   handlers[dt].refresh(frm);
   return frm;
  };
  const submitted = setup();
  const original = JSON.stringify(submitted.doc);
  const rpcCount = requests.length;
  submitted.buttons.find(button=>button.label==="打印").fn();
  assert.equal(opened.at(-1).pathname, "/api/method/solua_home.api.export.print_preview");
  assert.equal(opened.at(-1).searchParams.has("print_options"), false);
  await submitted.buttons.find(button=>button.label===labels[dt]).fn();
  const printDialog = dialogs.at(-1);
  assert.equal(printDialog.label, "打开打印预览");
  const values = Object.fromEntries(Object.keys(printDialog.values).map(key=>[key, Number(key==="show_images")]));
  await printDialog.action(values);
  const url = opened.at(-1);
  assert.equal(url.pathname, "/api/method/solua_home.api.export.print_preview");
  assert.equal(url.searchParams.get("name"), "TEST-1");
  assert.equal(url.searchParams.get("doctype"), dt);
  assert.deepEqual(JSON.parse(url.searchParams.get("print_options")), values);
  assert.equal(JSON.stringify(submitted.doc), original);
  assert.equal(requests.length, rpcCount);
  assert.equal(printDialog.hidden, true);
  await setup().buttons.find(button=>button.label===labels[dt]).fn();
  assert.deepEqual(dialogs.at(-1).values, values);
 }
 for (const dt of ["Sales Order","Sales Invoice","Delivery Note","Pick List"]) await assert_print_switches(dt);
 assert.equal(storage.size,4);
 const printPage = fs.readFileSync(path.join(appRoot, "printing/print_preview.html"), "utf8");
 const script = printPage.match(/<script>([\s\S]*?)<\/script>/)[1];
 const printEvents = {};
 let printCalls = 0, closeCalls = 0, fontsReady;
 vm.runInNewContext(script, {
  document:{addEventListener(){},querySelectorAll:()=>[],fonts:{ready:new Promise(resolve=>{fontsReady=resolve;})}},
  window:{print(){printCalls++;},close(){closeCalls++;},addEventListener(event, callback){printEvents[event]=callback;}},
 });
 const printing = printEvents.load();
 assert.equal(printCalls, 0);
 fontsReady();
 await printing;
 assert.equal(printCalls, 1);
 assert.equal(closeCalls, 0);
 printEvents.afterprint();
 assert.equal(closeCalls, 1);
 assert.match(printPage, /onclick="window\.print\(\)"/);
 await flush();
 completed = true;
 console.log("PASS: managed loader, retry, stale responses, explicit selection, reset, item+warehouse, append/replace, integer/zero/blank, double click, submitted guards");
})().catch(e=>{console.error(e);process.exitCode=1;});
