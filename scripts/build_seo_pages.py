#!/usr/bin/env python3
"""Build the 12 static discipline pages (tieng-anh-*.html) from data/seo/*.json.

Free vocabulary comes from public data already in this repo
(social-video-bank, channel samples, dental pack). No paid pack content.
Run: python3 scripts/build_seo_pages.py
"""
from pathlib import Path
from html import escape as e
import json

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://ge4u.trungminhle.com"
ORDER = ["medical", "nursing", "midwifery", "dentistry", "pharmacy", "social-work",
         "pharmaceutical-chemistry", "pharmaceutical-technology", "traditional-medicine",
         "public-health", "psychology", "nutrition"]
MAX_FREE = 12  # a taster only: the starter packs are built from these same public lists

def load(p):
    return json.loads((ROOT / p).read_text(encoding="utf-8"))

def free_terms(cid):
    rows = []
    if cid == "dentistry":
        for t in load("data/dental-english-pack.json")["topics"]:
            for w in t["words"][:2]:  # keep most of the paid starter pack off this page
                rows.append([w["term"], w["ipa"], w["meaning"], w["definition"], w["example"]])
    else:
        rows += load("data/social-video-bank.json")["channels"].get(cid, [])
        for ch in load("data/ge4u-channel-samples.json")["channels"]:
            if ch["id"] == cid:
                rows += ch["terms"]
    seen, out = set(), []
    for r in rows:
        k = r[0].strip().lower()
        if k not in seen:
            seen.add(k); out.append(r)
    return out[:MAX_FREE]

CSS = (":root{--ink:#173047;--muted:#5f7385;--teal:#087e83;--paper:#f4f8fa;--line:#dce6ec;--soft:#e0f5f3}"
 "*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,-apple-system,Segoe UI,sans-serif}"
 "header{background:linear-gradient(135deg,#15334b,#087e83);color:#fff;padding:36px 20px}.wrap,main{max-width:960px;margin:auto}main{padding:20px 20px 50px}"
 "h1{font-size:clamp(1.7rem,4.5vw,2.6rem);line-height:1.15;margin:.4rem 0}h2{font-size:1.3rem;margin:1.6rem 0 .6rem}h3{font-size:1.05rem;margin:.2rem 0}"
 "header p{max-width:760px;color:#e4f6f5}.eyebrow{text-transform:uppercase;letter-spacing:.12em;font-size:.8rem;font-weight:700;opacity:.85}"
 ".nav{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}.btn{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:10px 14px;background:#fff;color:var(--ink);text-decoration:none;font-weight:650}"
 ".btn.primary{background:var(--teal);color:#fff;border-color:var(--teal)}.box{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}"
 "table{width:100%;border-collapse:collapse;background:#fff;font-size:.95rem}th,td{border-bottom:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}th{background:var(--soft)}"
 ".ipa{color:var(--muted);white-space:nowrap}.muted{color:var(--muted)}.term{border:1px solid var(--line);border-radius:12px;padding:12px;background:#fff;margin:10px 0}"
 ".term p{margin:.25rem 0}details{background:#fff;border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:8px 0}summary{cursor:pointer;font-weight:650}"
 ".cta{background:var(--soft);border:1px solid #b9e3df;border-radius:14px;padding:16px;margin:20px 0}.tablewrap{overflow-x:auto}footer{text-align:center;color:var(--muted);padding:24px;font-size:.9rem}"
 ".pron{border:0;background:none;cursor:pointer;font-size:1rem}")

def deep_module(d):
    if "deep_source" in d:
        src = load(d["deep_source"])
        deep = {"title": src["title"], "outcomes": src.get("learning_outcomes", []),
                "terms": src["terms"][:8], "case": src["case"], "quiz": src["quiz"]}
        more = f'<p><a class="btn" href="{e(d["deep_page"])}">Mở bài chuyên sâu đầy đủ ({len(src["terms"])} thuật ngữ)</a></p>'
    else:
        deep, more = d["deep"], ""
    h = [f'<h2 id="chuyen-sau">Học liệu chuyên sâu: {e(deep["title"])}</h2>']
    if deep.get("outcomes"):
        h.append('<div class="box"><strong>Sau bài này bạn có thể</strong><ul>' + "".join(f"<li>{e(o)}</li>" for o in deep["outcomes"]) + "</ul></div>")
    for t in deep["terms"]:
        h.append('<div class="term">'
                 f'<h3>{e(t["term"])} <span class="ipa">{e(t.get("ipa",""))}</span> <button class="pron" data-say="{e(t["term"])}" aria-label="Nghe phát âm">🔊</button></h3>'
                 f'<p><strong>{e(t.get("vi",""))}</strong> · <span class="muted">{e(t.get("word_parts",""))}</span></p>'
                 f'<p>{e(t["definition"])}</p>'
                 f'<p><em>{e(t["example"])}</em></p>'
                 f'<p class="muted">Cụm hay gặp: {e(", ".join(t.get("collocations", [])))}</p>'
                 + (f'<p class="muted">Lưu ý: {e(t["confusion"])}</p>' if t.get("confusion") else "") + "</div>")
    c = deep["case"]
    h.append(f'<h2>Tình huống mẫu: {e(c["title"])}</h2><div class="box"><p>{e(c["scenario"])}</p>'
             f'<details><summary>Xem câu trả lời mẫu</summary><p>{e(c.get("model_response",""))}</p>'
             + (f'<p class="muted">Cụm cần dùng: {e(", ".join(c.get("target_collocations", [])))}</p>' if c.get("target_collocations") else "")
             + "</details></div>")
    h.append("<h2>Trắc nghiệm nhanh</h2>")
    for i, q in enumerate(deep["quiz"], 1):
        opts = "".join(f"<li>{e(o)}</li>" for o in q.get("options", []))
        h.append(f'<details><summary>{i}. {e(q.get("q") or q.get("question",""))}</summary><ol type="A">{opts}</ol>'
                 f'<p><strong>Đáp án: {e(q["answer"])}</strong></p><p class="muted">{e(q.get("explanation",""))}</p></details>')
    h.append(more)
    return "\n".join(h)

def page(d, names):
    cid, url = d["id"], f'{SITE}/{d["slug"]}.html'
    terms = free_terms(cid)
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in d["faq"]]}
    course_ld = {"@context": "https://schema.org", "@type": "Course", "name": d["en"], "inLanguage": ["en", "vi"],
                 "description": d["meta"], "url": url,
                 "provider": {"@type": "Organization", "name": "GE4u Health Sciences", "sameAs": SITE + "/"}}
    rows = "".join(f'<tr><td><strong>{e(r[0])}</strong> <button class="pron" data-say="{e(r[0])}" aria-label="Nghe phát âm">🔊</button></td>'
                   f'<td class="ipa">{e(r[1])}</td><td>{e(r[2])}</td><td>{e(r[3])}<br><em class="muted">{e(r[4])}</em></td></tr>' for r in terms)
    others = " · ".join(f'<a href="{s}.html">{e(n)}</a>' for i2, s, n in names if i2 != cid)
    faq = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in d["faq"])
    return f'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(d["title"])} | GE4u</title>
<meta name="description" content="{e(d["meta"])}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="article"><meta property="og:site_name" content="GE4u Health Sciences">
<meta property="og:title" content="{e(d["title"])}"><meta property="og:description" content="{e(d["meta"])}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="https://raw.githubusercontent.com/ge4uhealthsciences-creator/medvocab-lab/main/marketing/promo-images/game-english-ward-2026-11.jpg">
<meta property="og:locale" content="vi_VN"><meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json.dumps(course_ld, ensure_ascii=False)}</script>
<script type="application/ld+json">{json.dumps(faq_ld, ensure_ascii=False)}</script>
<style>{CSS}</style></head><body>
<header><div class="wrap"><div class="eyebrow">GE4u · {e(d["en"])}</div><h1>{e(d["title"])}</h1>
<p>{e(d["intro"][0])}</p>
<nav class="nav"><a class="btn primary" href="ge4u-hospital-3d.html?src=seo-{cid}">Chơi game luyện từ miễn phí</a><a class="btn" href="#tu-vung">Từ vựng</a><a class="btn" href="#chuyen-sau">Học liệu chuyên sâu</a><a class="btn" href="ge4u-health-sciences.html">Tất cả ngành</a></nav></div></header>
<main>
<p>{e(d["intro"][1])}</p>
<h2 id="tu-vung">{len(terms)} từ vựng {e(d["keyword"])} cơ bản</h2>
<p class="muted">Bấm 🔊 để nghe phát âm (giọng đọc của trình duyệt).</p>
<div class="tablewrap"><table><thead><tr><th>Thuật ngữ</th><th>IPA</th><th>Nghĩa</th><th>Định nghĩa và ví dụ</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="cta"><strong>Luyện tiếp các từ này trong game</strong><p class="muted">GE4u English Ward là game bệnh viện 3D để luyện từ vựng và tình huống bằng tiếng Anh, chơi thử miễn phí trên trình duyệt.</p><a class="btn primary" href="ge4u-hospital-3d.html?src=seo-{cid}">Vào game</a> <a class="btn" href="ge4u-case-deep-practice.html?channel={cid}">Luyện hội thoại tình huống</a></div>
{deep_module(d)}
<div class="cta"><strong>Bộ học liệu {e(d["vi"])}: 99.000đ</strong><p class="muted">{e(d["faq"][-1][1])}</p><p class="muted">Bản đầy đủ có flashcard, bài tập kéo thả và PDF in được; trang này chỉ là phần học thử.</p><a class="btn primary" href="ge4u-products.html?product={cid}#order">Xem bộ học liệu</a></div>
<h2>Câu hỏi thường gặp</h2>
{faq}
<div class="box muted">Nội dung chỉ dùng để học tiếng Anh chuyên ngành, không thay thế tư vấn chuyên môn, hướng dẫn hay phác đồ của cơ sở y tế.</div>
<p class="muted">Ngành khác: {others}</p>
</main><footer>GE4u · English for Health Sciences · <a href="./">Trang chủ</a> · <a href="privacy.html">Quyền riêng tư</a></footer>
<script>document.querySelectorAll('.pron').forEach(b=>b.addEventListener('click',()=>{{if(!('speechSynthesis' in window))return;const u=new SpeechSynthesisUtterance(b.dataset.say);u.lang='en-GB';u.rate=.9;speechSynthesis.cancel();speechSynthesis.speak(u);}}));</script>
</body></html>
'''

def main():
    data = [load(f"data/seo/{c}.json") for c in ORDER]
    names = [(d["id"], d["slug"], d["vi"]) for d in data]
    for d in data:
        (ROOT / f'{d["slug"]}.html').write_text(page(d, names), encoding="utf-8")
        print("wrote", d["slug"] + ".html", len(free_terms(d["id"])), "free terms")

if __name__ == "__main__":
    main()
