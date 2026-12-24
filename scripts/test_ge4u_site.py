#!/usr/bin/env python3
"""Fast regression checks for the public GE4u learning pages."""
from pathlib import Path
import json
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
required = [
    "ge4u-health-sciences.html",
    "ge4u-case-practice.html",
    "ge4u-case-deep-practice.html",
    "ge4u-channel.html",
    "ge4u-dental-english.html",
    "ge4u-products.html",
    "data/ge4u-product-catalog.json",
    "data/ge4u-channel-samples.json",
    "ge4u-pharmacy-clinical-pharmacokinetics.html",
    "data/ge4u-pharmacy-clinical-pharmacokinetics-01.json",
]
missing = [p for p in required if not (ROOT / p).is_file()]
if missing:
    raise SystemExit("FAIL: missing required files: " + ", ".join(missing))

hub = (ROOT / "ge4u-health-sciences.html").read_text(encoding="utf-8")
deep = (ROOT / "ge4u-case-deep-practice.html").read_text(encoding="utf-8")
case_script_match = re.search(r"<script>(.*?)</script>", deep, re.S)
if not case_script_match:
    raise SystemExit("FAIL: deep practice page has no inline script")
js = case_script_match.group(1)

expected = [
    "dentistry", "medical", "pharmacy", "nursing", "midwifery",
    "social-work", "pharmaceutical-chemistry", "pharmaceutical-technology",
    "traditional-medicine", "public-health", "psychology", "nutrition",
]
found = re.findall(r'^"([^"]+)":\{name:', js, re.M)
if found != expected:
    raise SystemExit(f"FAIL: case IDs differ. Found {found}")
for channel in expected:
    start = js.find(f'"{channel}":{{name:')
    next_start = js.find('\n"', start + 2)
    chunk = js[start: next_start if next_start != -1 else len(js)]
    if len(re.findall(r'\{speaker:', chunk)) != 3:
        raise SystemExit(f"FAIL: {channel} should contain exactly 3 turns")

if "ge4u-case-deep-practice.html" not in hub:
    raise SystemExit("FAIL: hub does not link to deep practice page")
if "window.print()" not in js:
    raise SystemExit("FAIL: print/PDF action not found")
if "function finish()" not in js or "function choose(" not in js:
    raise SystemExit("FAIL: core case interaction functions missing")

try:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:
        f.write(js)
        f.flush()
        subprocess.run(["node", "--check", f.name], check=True, capture_output=True, text=True)
except FileNotFoundError:
    raise SystemExit("FAIL: Node.js unavailable; cannot validate JavaScript syntax")
except subprocess.CalledProcessError as exc:
    raise SystemExit("FAIL: JavaScript syntax error:\n" + exc.stderr)

with (ROOT / "data/ge4u-channel-samples.json").open(encoding="utf-8") as f:
    data = json.load(f)
channels = data.get("channels", [])
if len(channels) != 11:
    raise SystemExit(f"FAIL: expected 11 non-dental channel samples, found {len(channels)}")
if len({c.get("id") for c in channels}) != len(channels):
    raise SystemExit("FAIL: duplicate channel IDs in sample data")

expected_sample_ids = {
    "medical", "pharmacy", "nursing", "midwifery", "social-work",
    "pharmaceutical-chemistry", "pharmaceutical-technology",
    "traditional-medicine", "public-health", "psychology", "nutrition",
}
if {c.get("id") for c in channels} != expected_sample_ids:
    raise SystemExit("FAIL: the 11 non-dental sample channels do not match the expected 12-discipline architecture")
for channel in channels:
    if len(channel.get("terms", [])) < 3:
        raise SystemExit(f"FAIL: {channel.get('id')} needs at least 3 terms")
    quiz = channel.get("quiz", [])
    if len(quiz) != 5:
        raise SystemExit(f"FAIL: {channel.get('id')} should have 5 channel-specific quiz items")
    for item in quiz:
        if len(item.get("opts", [])) != 3 or item.get("a") not in item.get("opts", []):
            raise SystemExit(f"FAIL: invalid quiz answer/options for {channel.get('id')}")
        if "reason for using a medicine" in item.get("q", "").lower() and channel.get("id") != "pharmacy":
            raise SystemExit(f"FAIL: generic pharmacy quiz leaked into {channel.get('id')}")

dental_path = ROOT / "data/dental-english-pack.json"
with dental_path.open(encoding="utf-8") as f:
    dental = json.load(f)
if not dental.get("topics") or not dental.get("quiz"):
    raise SystemExit("FAIL: dental source data is missing topics or quiz items")

daily_path = ROOT / "data/daily-lesson.json"
if not daily_path.is_file():
    raise SystemExit("FAIL: daily lesson was not generated")
with daily_path.open(encoding="utf-8") as f:
    daily = json.load(f)
if daily.get("channel_id") not in {"dentistry"} | expected_sample_ids:
    raise SystemExit(f"FAIL: daily lesson has unknown channel_id: {daily.get('channel_id')}")
if len(daily.get("vocabulary", [])) != 3:
    raise SystemExit("FAIL: daily lesson must contain exactly 3 vocabulary items")
if len(daily.get("quiz", {}).get("options", [])) != 3 or daily.get("quiz", {}).get("answer") not in daily.get("quiz", {}).get("options", []):
    raise SystemExit("FAIL: daily lesson quiz is invalid")

print("PASS: required public pages and data files exist")
print("PASS: 12 case scenarios each contain 3 turns")
print("PASS: deep-practice JavaScript syntax and core interactions")
print("PASS: hub links to deep practice and print/PDF action exists")
print("PASS: 11 channel sample datasets and quizzes are valid")
catalog_path = ROOT / "data/ge4u-product-catalog.json"
with catalog_path.open(encoding="utf-8") as f:
    catalog = json.load(f)
products = catalog.get("products", [])
if len(products) != 12:
    raise SystemExit(f"FAIL: expected 12 products, found {len(products)}")
if {p.get("id") for p in products} != (expected_sample_ids | {"dentistry"}):
    raise SystemExit("FAIL: product catalogue IDs do not cover exactly all 12 disciplines")
for product in products:
    for key in ("name", "vi", "subtitle", "sample_url", "practice_url"):
        if not product.get(key):
            raise SystemExit(f"FAIL: product {product.get('id')} missing {key}")

apps_script_path = ROOT / "google-apps-script/Code.gs"
apps_script = apps_script_path.read_text(encoding="utf-8")
for product_id in expected_sample_ids | {"dentistry"}:
    if product_id not in apps_script:
        raise SystemExit(f"FAIL: order endpoint does not recognize product {product_id}")
if 'p.product' not in apps_script or 'PRODUCTS[productId]' not in apps_script:
    raise SystemExit("FAIL: order endpoint does not validate the selected product")

print("PASS: daily lesson is generated from one of all 12 disciplines")
print("PASS: 12-product catalogue and order endpoint product mapping")

module_path = ROOT / "data/ge4u-pharmacy-clinical-pharmacokinetics-01.json"
with module_path.open(encoding="utf-8") as f:
    module = json.load(f)
terms = module.get("terms", [])
quiz = module.get("quiz", [])
if module.get("discipline") != "pharmacy" or len(terms) != 11:
    raise SystemExit(f"FAIL: pharmacy module should contain 11 terms; found {len(terms)}")
if module.get("qa_status", {}).get("specialist_terms") != len(terms):
    raise SystemExit("FAIL: module QA term count does not match terms list")
if len(quiz) != 4:
    raise SystemExit(f"FAIL: pharmacy module should contain 4 quiz items; found {len(quiz)}")
for term in terms:
    for key in ("term", "ipa", "vi", "definition", "example", "confusion"):
        if not term.get(key):
            raise SystemExit(f"FAIL: module term {term.get('term')} missing {key}")
for item in quiz:
    if len(item.get("options", [])) != 3 or item.get("answer") not in item.get("options", []) or not item.get("explanation"):
        raise SystemExit("FAIL: invalid pharmacokinetics quiz item")
if not module.get("case", {}).get("clinical_review_required"):
    raise SystemExit("FAIL: clinical case must retain clinical_review_required=true")
module_page = (ROOT / "ge4u-pharmacy-clinical-pharmacokinetics.html").read_text(encoding="utf-8")
if "data/ge4u-pharmacy-clinical-pharmacokinetics-01.json" not in module_page:
    raise SystemExit("FAIL: pharmacy module page does not load module JSON")
if "ge4u-pharmacy-clinical-pharmacokinetics.html" not in (ROOT / "ge4u-channel.html").read_text(encoding="utf-8"):
    raise SystemExit("FAIL: channel page does not link to pharmacy module")
print("PASS: pharmacy deep module schema, 11 terms, 4 quizzes, clinical review flag and UI links")

# Order-flow regression checks: validate contact input and keep the public forms aligned.
apps_script = (ROOT / "google-apps-script/Code.gs").read_text(encoding="utf-8")
dental_page = (ROOT / "ge4u-dental-english.html").read_text(encoding="utf-8")
products_page = (ROOT / "ge4u-products.html").read_text(encoding="utf-8")
if "const looksLikeEmail" not in apps_script or "const looksLikePhone" not in apps_script:
    raise SystemExit("FAIL: order endpoint must validate email or phone formats")
if "trungminhle.lmt@gmail.com" in (ROOT / "ORDER_NOTIFICATION_SETUP.md").read_text(encoding="utf-8"):
    raise SystemExit("FAIL: stale order-notification recipient remains in setup guide")
endpoint_pattern = r'action="(https://script\.google\.com/macros/s/[^"]+/exec)"'
dental_endpoint = re.search(endpoint_pattern, dental_page)
products_endpoint = re.search(endpoint_pattern, products_page)
if not dental_endpoint or not products_endpoint or dental_endpoint.group(1) != products_endpoint.group(1):
    raise SystemExit("FAIL: dental and catalogue order forms must use the same deployed endpoint")
if '.join("\\\\n")' in apps_script:
    raise SystemExit("FAIL: order email body still contains literal backslash-n separators")
print("PASS: order contact validation, notification recipient documentation and matching public form endpoints")

# Extended integration checks: product routes, endpoint configuration and consent controls.
readme_path = ROOT / "README.md"
readme = readme_path.read_text(encoding="utf-8")
setup_doc = (ROOT / "ORDER_NOTIFICATION_SETUP.md").read_text(encoding="utf-8")
catalog_price = catalog.get("pilot_price")
price_match = re.search(r"const PRODUCT_PRICE_VND\s*=\s*(\d+)", apps_script)
if not price_match or int(price_match.group(1)) != catalog_price:
    raise SystemExit("FAIL: Apps Script order price and catalogue pilot_price differ")
recipient_match = re.search(r'const NOTIFICATION_EMAIL\s*=\s*"([^"]+)"', apps_script)
if not recipient_match:
    raise SystemExit("FAIL: order notification recipient is not configured in source")
recipient = recipient_match.group(1)
if recipient not in readme or recipient not in setup_doc:
    raise SystemExit("FAIL: README/setup guide and Apps Script notification recipient differ")
if dental_endpoint.group(1) not in readme:
    raise SystemExit("FAIL: README endpoint reference differs from the public order forms")

for page_name, page in (("dental", dental_page), ("catalogue", products_page)):
    if 'method="POST"' not in page or 'target="_blank"' not in page:
        raise SystemExit(f"FAIL: {page_name} order form must POST to a separate response tab")
    if 'name="consent"' not in page or 'name="website"' not in page:
        raise SystemExit(f"FAIL: {page_name} order form missing consent or honeypot control")

for product in products:
    for route_key in ("sample_url", "practice_url"):
        route = product.get(route_key, "").split("?", 1)[0].split("#", 1)[0]
        if not route or not (ROOT / route).is_file():
            raise SystemExit(f"FAIL: product {product.get('id')} has broken {route_key}: {route}")

if "GE4U_ORDERS_SHEET_ID" not in apps_script or "ORDER_SAVE_FAILED" not in apps_script:
    raise SystemExit("FAIL: order endpoint must explicitly check sheet configuration and log save failures")
if "This is not a payment confirmation" not in apps_script and "KHÔNG phải xác nhận thanh toán" not in apps_script:
    raise SystemExit("FAIL: order notification must state that a request is not proof of payment")

print("PASS: catalogue routes, price parity, notification recipient, endpoint references and consent controls")


# Purchase UX regression checks: every discipline must have a purchase CTA and share
# the same validated order form; the UI must label the pilot price as unconfirmed.
products_ui = (ROOT / "ge4u-products.html").read_text(encoding="utf-8")
for marker in ("Chọn mua bộ này", "Gửi yêu cầu mua", "name=\"product\"", "name=\"consent\"", "name=\"website\""):
    if marker not in products_ui:
        raise SystemExit(f"FAIL: catalogue purchase flow missing {marker}")
if "data.pilot_price" not in products_ui or "Giá thử nghiệm, chưa phải giá bán được xác nhận" not in products_ui:
    raise SystemExit("FAIL: catalogue purchase cards must show the configured pilot price with a clear disclaimer")
if "function chooseProduct" not in products_ui or "select.value=id" not in products_ui:
    raise SystemExit("FAIL: selecting a product card must preselect that product in the order form")
if products_ui.count("p.products") > 0:
    raise SystemExit("FAIL: purchase UI contains an unexpected products variable")
print("PASS: all-discipline purchase CTA, product preselection, consent/honeypot and pilot-price disclaimer")


# Discipline SEO pages: 12 static pages built from data/seo/*.json.
seo_ids = expected
sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
hub_now = (ROOT / "ge4u-health-sciences.html").read_text(encoding="utf-8")
seen_slugs = set()
for sid in seo_ids:
    seo = json.loads((ROOT / "data" / "seo" / f"{sid}.json").read_text(encoding="utf-8"))
    slug = seo["slug"]
    if seo["id"] != sid or not slug.startswith("tieng-anh-") or slug in seen_slugs:
        raise SystemExit(f"FAIL: bad SEO id/slug for {sid}")
    seen_slugs.add(slug)
    page_path = ROOT / f"{slug}.html"
    if not page_path.is_file():
        raise SystemExit(f"FAIL: missing built page {slug}.html (run scripts/build_seo_pages.py)")
    seo_page = page_path.read_text(encoding="utf-8")
    for marker in (f'rel="canonical" href="https://ge4u.trungminhle.com/{slug}.html"',
                   f"ge4u-hospital-3d.html?src=seo-{sid}", f"ge4u-products.html?product={sid}#order",
                   'id="chuyen-sau"', '"@type": "FAQPage"', "không thay thế tư vấn chuyên môn"):
        if marker not in seo_page:
            raise SystemExit(f"FAIL: {slug}.html missing {marker}")
    for ld in re.findall(r'<script type="application/ld\+json">(.*?)</script>', seo_page, re.S):
        json.loads(ld)
    if f"/{slug}.html" not in sitemap or f'href="{slug}.html"' not in hub_now:
        raise SystemExit(f"FAIL: {slug}.html not in sitemap or hub")
if len(seen_slugs) != 12:
    raise SystemExit("FAIL: expected 12 discipline pages")
print("PASS: 12 discipline pages with canonical, game/product CTAs, deep module, FAQ schema, sitemap and hub links")
