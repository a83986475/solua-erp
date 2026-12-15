"""Render the real mobile page in isolated Chromium with deterministic mock API data."""
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from jinja2 import Template
from playwright.sync_api import sync_playwright
import time

template = Template((Path(__file__).resolve().parents[1]/"www/mobile/index.html").read_text(encoding="utf8").split("\n",1)[1])
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width":375,"height":740})
    page.set_default_timeout(3500)
    errors, queries = [], []
    page.on("pageerror", lambda err: errors.append(str(err)))
    def route(req):
        url = urlparse(req.request.url)
        args = parse_qs(url.query,keep_blank_values=True)
        if url.path=="/mobile":
            view = args["view"][0]
            html = template.render(_=str,frappe={"session":{"user":"sample"}},mobile_admin=view!="stock_employee",
                mobile_stock_employee_allowed=view=="stock_employee",
                mobile_draft_scope=args.get("scope",[""])[0], **{"mobile_"+view:True})
            return req.fulfill(content_type="text/html; charset=utf-8",body=html)
        if url.path.endswith(".js"):
            return req.fulfill(content_type="text/javascript",body="")
        data = {}
        if url.path.endswith(".get_defaults"):
            data = {"company":"Test","warehouse":"W","state":"ok"}
        if url.path.endswith(".search_customers"):
            data = [{"customer":"Demo"}]
        if url.path.endswith(".get_customer_addresses"):
            data = []
        if url.path.endswith(".lookup_employee_stock"):
            data = {"variants":[dict(item_code=f"SKU{i}",available_qty=q) for i,q in enumerate((-1,0,3))]}
        if url.path.endswith(".lookup"):
            queries.append(args)
            data = {"state":"ok","variants":[dict(item_code=f"SH151138-2MS-Bronze-Antigo-{i}",item_group=args["item_group"][0] or "窗帘杆",
                    image="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='230' height='95'/%3E",
                    color="Bronze-Antigo", rate=5200, uom="箱/Caixa", stock_uom="根", pack_size=10, available_qty=i%2)
                    for i in range(125)]}
        if url.path.endswith(".list_sales_orders"):
            data = {"rows":[],"page":1,"page_count":1}
        req.fulfill(json={"message":data})
    page.route("**/*",route)
    def visit(view,scope="a"):
        page.goto(f"https://local.test/mobile?view={view}&scope={scope}",wait_until="networkidle")
        assert not errors,errors
    def layouts():
        for width in (320,375,430,768):
            page.set_viewport_size({"width":width,"height":740})
            for cols,mode in enumerate(("detail","order","three","four"),1):
                page.click(f'[data-mobile-product-view="{mode}"]')
                assert page.eval_on_selector("#mobile-grid","e=>getComputedStyle(e).gridTemplateColumns.split(' ').length")==cols
                if cols>=3:
                    assert page.eval_on_selector_all(".mobile-card, .mobile-card-line, .mobile-item-code, .mobile-card-actions",
                        "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)")
                    assert page.eval_on_selector("#mobile-grid","e=>e.getBoundingClientRect().right<=innerWidth")
    visit("stock")
    page.select_option("#mobile-item-group-filter","窗帘")
    assert not queries
    page.click("#mobile-search button[type=submit]")
    page.wait_for_selector(".mobile-card")
    assert queries[-1]["barcode"]==[""] and queries[-1]["item_group"]==["窗帘"]
    assert page.locator(".mobile-card").count()==24
    assert page.inner_text("#mobile-result-meta")=="125 项"
    assert "装箱数" in page.inner_text("#mobile-grid")
    layouts()
    page.click("#mobile-next")
    assert page.inner_text("#mobile-page-info")=="2 / 6"
    page.check("#mobile-stock-only")
    assert page.inner_text("#mobile-result-meta")=="62 项"
    page.select_option("#mobile-item-group-filter","窗帘杆")
    assert page.is_hidden("#mobile-results") and len(queries)==1
    page.click("#mobile-search button[type=submit]")
    page.wait_for_selector(".mobile-card")
    assert "装箱数" not in page.inner_text("#mobile-grid")
    layouts()
    assert page.eval_on_selector("#mobile-grid img","e=>e.naturalWidth===230 && Math.abs(e.height/e.width-95/230)<0.02")
    visit("stock")
    assert page.get_attribute('[data-mobile-product-view="four"]',"aria-pressed")=="true"
    visit("sales","demo&customer=Demo")
    assert page.get_attribute('[data-mobile-product-view="order"]',"aria-pressed")=="true"
    page.fill("#mobile-query","sh")
    page.click("#mobile-search button[type=submit]")
    page.wait_for_selector(".mobile-card")
    layouts()
    assert "装箱数" in page.inner_text("#mobile-grid")
    page.locator("[data-add-code]").nth(1).click()
    assert page.locator("[data-cart-code]").count() >= 1
    visit("sales")
    page.evaluate("""stamp=>{for(const k of ["solua-mobile-sales-draft-v1","solua-mobile-sales-draft-v2:a"])
        localStorage.setItem(k,JSON.stringify({saved_at:stamp,customer:"A",cart:[{}]}))}""",time.time()*1000)
    visit("sales","b")
    assert page.locator("#mobile-draft-recovery").get_attribute("hidden") is not None
    visit("sales","a")
    assert page.locator("#mobile-draft-recovery").get_attribute("hidden") is None
    assert not errors,errors
    page.evaluate("""stamp=>localStorage.setItem("solua-mobile-delivery-route-v2:a",JSON.stringify({
        saved_at:stamp,origin:"Origin A",stops:[{customer:"A",address:"Maputo",orders:["SO1"]}]}))""",time.time()*1000)
    visit("delivery","b")
    assert page.input_value("#delivery-origin")!="Origin A"
    visit("delivery","a")
    assert page.input_value("#delivery-origin")=="Origin A"
    visit("stock_employee")
    page.fill("#employee-stock-query","SH")
    page.click("#employee-stock-search button")
    page.wait_for_selector("#employee-stock-results .mobile-card")
    assert page.locator("#employee-stock-results .mobile-card").count()==3
    page.check("#employee-stock-only")
    assert page.locator("#employee-stock-results .mobile-card").count()==1
    assert "SKU2" in page.inner_text("#employee-stock-results")
    page.uncheck("#employee-stock-only")
    assert page.locator("#employee-stock-results .mobile-card").count()==3
    page.check("#employee-stock-only")
    visit("stock_employee")
    assert page.is_checked("#employee-stock-only")
    browser.close()
    print("PASS mobile UI: explicit query, 125 items, pages, stock filter, switch, draft separation")
