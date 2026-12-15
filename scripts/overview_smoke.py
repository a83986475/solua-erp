"""Read-only production smoke test. Run locally with Python, Playwright, Chrome and the qq SSH alias."""
import subprocess
from playwright.sync_api import sync_playwright
code="""
import frappe
frappe.init(site='erp.solua.one')
frappe.connect()
frappe.set_user('Administrator')
frappe.session.data.csrf_token='offline'
frappe.form_dict=frappe._dict()
from solua_home.www import overview,workspace
from solua_home.api import home
c=frappe._dict()
overview.get_context(c)
from math import isclose
from solua_home.api.business_totals import get_total
sales = get_total("invoices","month",company=c.company)["amount"]
assert isclose(sum(g['total'] for g in c.analysis['ranking']), sales, abs_tol=.01)
assert isclose(c.analysis['series'][0]['amounts'][-1], sales, abs_tol=.01)
assert isclose(c.analysis['series'][1]['amounts'][-1], get_total("paid","month",company=c.company)["amount"], abs_tol=.01)
assert len(c.ageing["buckets"])==4
h=home.get_dashboard_data()
assert h['overdue_count']==c.queues[0]['count']
assert home.get_billing_queue()['delivery_note_count']==c.queues[1]['count']
ctx=frappe._dict()
workspace.get_context(ctx)
from solua_home.www.mobile import index
mobile = frappe._dict()
index.get_context(mobile)
assert mobile.mobile_admin
assert '/desk/solua-home?view=work' in frappe.render_template('www/workspace.html', ctx)
from pathlib import Path
template = Path(frappe.get_app_path('solua_home','www','mobile','index.html')).read_text()
menu = template.split('const installMobileMenu =',1)[1].split('const link =',1)[0]
assert '/overview' in frappe.render_template(menu,mobile)
assert '/overview' not in frappe.render_template(menu,dict(mobile_admin=False))
html=frappe.render_template('www/overview.html',c)
page=frappe.get_doc("Page","solua-home")
page.load_assets()
assert "sh-nav" in page.script and "sh-nav" in page.style
assert "/desk/solua-home?view=analysis" in html
c.embedded=True
embedded=frappe.render_template("www/overview.html",c)
assert 'class="tasks"' not in embedded and 'class="trend"' in embedded
assert "location.replace" not in embedded
staff=next(u for u in frappe.get_all('User',filters={'enabled':1},pluck='name') if u not in ('Administrator','Guest') and 'System Manager' not in frappe.get_roles(u))
frappe.set_user(staff)
try: overview.get_context(frappe._dict())
except frappe.PermissionError:pass
else: raise ValueError('staff access')
frappe.db.rollback()
frappe.destroy()
print("START_HTML"+html)
"""
html=subprocess.check_output(['ssh','qq','cd /home/frappe/frappe-bench/sites && sudo -u frappe /home/frappe/frappe-bench/env/bin/python -'],input=code.encode()).decode().split('START_HTML')[-1]
with sync_playwright() as w:
 b=w.chromium.launch(channel="chrome")
 p=b.new_page()
 p.set_default_timeout(3000)
 p.set_viewport_size(dict(width=390,height=840))
 p.set_content(html)
 assert p.locator('details').count()==5
 assert p.locator('.card').count()==6
 for width in [320,390,1280]:
  p.set_viewport_size(dict(width=width,height=840))
  assert p.locator('.month').count()==6
  assert p.locator('.age').count()==4
  assert p.locator('.plot i').evaluate_all('bars=>bars.some(b=>b.offsetWidth>0 && b.offsetHeight>0)')
  for card in p.locator('button.card,.rank:first-child,.age').all():
   card.click()
   assert p.locator('dialog[open]').count()==1
   assert p.locator('dialog[open]').evaluate('e=>e.scrollWidth<=e.clientWidth')
   p.locator('dialog[open] button').click()
  for s in p.locator('summary').all():
   s.click()
   assert s.locator('..').get_attribute('open') is not None
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
  assert p.locator('a.entry').evaluate_all("els=>els.every(a=>a.getAttribute('href').startsWith('/desk/'))")
  for s in p.locator('summary').all():s.click()
  print(width,'PASS')
 b.close()
