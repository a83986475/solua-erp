const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

let refresh;
let allowed = true;
let enabled = true;
let save;
let calls = 0;
const buttons = new Map();
const frappe = {
    session: { user: "test@example.com" },
    user: { has_role: () => allowed },
    ui: { form: { on(doctype, handlers) {
        assert.equal(doctype, "Pick List");
        refresh = handlers.refresh;
    } } },
    async call(options) {
        calls += 1;
        if (options.method.endsWith(".get_auto_send")) assert.equal(options.type, "GET");
        else {
            save = options.args.enabled;
            enabled = Boolean(save);
        }
        return { message: enabled };
    },
    show_alert() {},
};
const frm = {
    doc: { name: "TEST-PICK" },
    is_new: () => false,
    remove_custom_button(label) { buttons.delete(label); },
    add_custom_button(label, onClick, group) {
        assert.equal(group, "工具");
        buttons.set(label, onClick);
    },
};
const source = fs.readFileSync(path.join(__dirname, "../public/js/pick_list_auto_wechat.js"), "utf8");
vm.runInNewContext(source, { frappe, __: value => value });

(async () => {
    await refresh(frm);
    await refresh(frm);
    assert.deepEqual([...buttons.keys()], ["自动发微信：开"]);
    await buttons.get("自动发微信：开")();
    assert.equal(save, 0);
    assert.deepEqual([...buttons.keys()], ["自动发微信：关"]);
    await buttons.get("自动发微信：关")();
    assert.equal(save, 1);
    assert.deepEqual([...buttons.keys()], ["自动发微信：开"]);
    allowed = false;
    const before = calls;
    await refresh(frm);
    assert.equal(calls, before);
    console.log("PASS: Pick List Tools toggle, repeated refresh, and role guard");
})().catch(error => { console.error(error); process.exitCode = 1; });
