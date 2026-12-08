from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
api = (ROOT / "api" / "employee_account.py").read_text(encoding="utf-8")
page = (ROOT / "www" / "employee_account" / "index.html").read_text(encoding="utf-8")
signup_page = (ROOT / "www" / "employee_signup_codes" / "index.html").read_text(encoding="utf-8")
signup_page_py = (ROOT / "www" / "employee_signup_codes" / "index.py").read_text(encoding="utf-8")
page_py = (ROOT / "www" / "employee_account" / "index.py").read_text(encoding="utf-8")
account_py = (ROOT / "www" / "account" / "index.py").read_text(encoding="utf-8")
login_js = (ROOT / "public" / "js" / "login_bilingual.js").read_text(encoding="utf-8")
login_css = (ROOT / "public" / "css" / "login.css").read_text(encoding="utf-8")

assert "def change_employee_password" in api
assert "def bind_employee_email" in api
assert "def register_employee" in api
assert "solua_employee_signup_code" in api
assert "def generate_employee_signup_code" in api
assert "def revoke_employee_signup_code" in api
assert "def get_employee_signup_code_settings" in api
assert "filelock(\"solua_employee_signup_code\"" in api
assert "single_use" in api and "used_at" in api and "expires_at" in api
assert 'str(authorization_code or "").strip().upper()' in api
assert "@rate_limit(limit=50" in api
assert "user.flags.ignore_password_policy = True" in api
assert "/account" in login_js
assert "/stock" in page
assert "Voltar ao início de sessão" not in page
assert "block navbar" in page and "block footer" in page
assert "overflow-y: hidden !important" in login_css
assert "page-header-wrapper" in login_css
assert "footer.web-footer" in login_css and ".footer-info" in login_css and ".page-footer" in login_css
assert "#c29a5b" in login_css and "rgba(67, 116, 83" not in login_css
assert "-webkit-autofill" in login_css and "background: #c29a5b !important" in login_css
assert "align-items: center" in login_css and "height: 210px !important" in login_css
assert "page-content-wrapper" in login_css and "padding-top: 0 !important" in login_css
assert "object-fit: cover !important" in login_css and "object-position: center 24% !important" in login_css
assert "data-csrf" in page
assert "register_employee" in page
assert "serverMessage" in page
assert "account_allowed" in page_py
assert "solua_home.www.employee_account.index" in account_py
assert 'context.template = "www/employee_account/index.html"' in account_py
assert "生成随机授权码" in signup_page
assert "撤销当前授权码" in signup_page
assert 'name="single_use"' in signup_page and '<option value="0">有效期内不限次数' in signup_page
assert "admin_allowed" in signup_page_py

print("employee account contract: ok")
