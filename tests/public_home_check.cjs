const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

const read = (path) => readFileSync(join(__dirname, "..", path), "utf8");
const home = read("www/index.html");
const colors = read("www/colors/index.html");
const js = read("public/js/catalog.js");

for (const page of [home, colors]) {
  assert.match(page, /<html lang="pt-MZ">/);
  assert.match(page, /href="\/assets\/solua_home\/css\/catalog-black-gold\.css"/);
  assert.match(page, /href="\/assets\/solua_home\/css\/storefront-logo\.css"/);
  assert.ok(page.includes("/assets/solua_home/images/solua-home-logo-transparent.png"));
  assert.match(page, /src="\/assets\/solua_home\/js\/catalog\.js"/);
  assert.doesNotMatch(page, /(?:href|src)="[^"]*[?&](?:v|version)=/i);
}
assert.match(home, /rel="canonical" href="https:\/\/home\.solua\.one\/"/);
for (const reference of ["SH151138-2MS", "SH151152-3MS", "SH151145-2MD", "SH151169-3MD"]) assert.ok(home.includes(reference));
assert.match(colors, /action="\/colors" method="get"/);
assert.match(colors, /id="q" name="q"/);
assert.match(js, /\/api\/method\/solua_home\.api\.color_card\./);
assert.match(js, /request\("get_public_catalog"/);
assert.match(js, /request\("get_public_color_card"/);
assert.doesNotMatch(js, /standard_rate|price_list_rate|valuation_rate|Item Price/);
console.log("PASS: clean storefront URLs, public colour-card endpoints, and no price fields");
