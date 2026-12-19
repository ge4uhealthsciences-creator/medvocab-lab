#!/usr/bin/env python3
"""GE4u daily short-video pipeline (views & reach phase).

Builds 3 vertical videos per day (SLOTS): TikTok 1, Instagram/Facebook Reels 1, YouTube Shorts 1
(owner cut this to 1/platform/day on 6 Nov 2026 to conserve Claude usage; see AUTOPILOT.md).
Half are ~30 s clinical case quizzes taken from the GE4u English Ward game (data/game/cases.json,
refresh with `node scripts/export_game_cases.js`), half are word videos; disciplines rotate daily.

  python3 social-video/ge4u_video.py plan   --date 2026-11-04 --out out/
  python3 social-video/ge4u_video.py render --plan out/plan.json

Rendering needs ffmpeg, Pillow and the sherpa-onnx Kokoro TTS (see setup_tts.sh).
"""
import argparse, datetime as dt, hashlib, json, math, os, shutil, subprocess, sys, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
VN = dt.timezone(dt.timedelta(hours=7))
EPOCH = dt.date(2026, 11, 3)  # day 0 of the video rotation
W, H, FPS = 1080, 1920, 30

ORDER = ["dentistry", "medical", "pharmacy", "nursing", "midwifery", "social-work",
         "pharmaceutical-chemistry", "pharmaceutical-technology", "traditional-medicine",
         "public-health", "psychology", "nutrition"]
LABEL = {
    "dentistry": ("Răng Hàm Mặt", "Dental English", "🦷", "DentalEnglish"),
    "medical": ("Y khoa", "Medical English", "🩺", "MedicalEnglish"),
    "pharmacy": ("Dược học", "Pharmacy English", "💊", "PharmacyEnglish"),
    "nursing": ("Điều dưỡng", "Nursing English", "🩹", "NursingEnglish"),
    "midwifery": ("Hộ sinh", "Midwifery English", "🤰", "MidwiferyEnglish"),
    "social-work": ("Công tác xã hội", "Social Work English", "🤝", "SocialWorkEnglish"),
    "pharmaceutical-chemistry": ("Hóa dược", "Pharma Chemistry English", "⚗️", "PharmaChemistry"),
    "pharmaceutical-technology": ("Bào chế", "Pharma Technology English", "🏭", "PharmaTech"),
    "traditional-medicine": ("Y học cổ truyền", "Traditional Medicine English", "🌿", "TraditionalMedicine"),
    "public-health": ("Y tế công cộng", "Public Health English", "🌍", "PublicHealthEnglish"),
    "psychology": ("Tâm lý học", "Psychology English", "🧠", "PsychologyEnglish"),
    "nutrition": ("Dinh dưỡng", "Nutrition English", "🥗", "NutritionEnglish"),
}
COLOR = {  # background top, background bottom, accent
    "dentistry": ("#0b3a5b", "#06182a", "#5ee0ff"), "medical": ("#5b0b1e", "#22060c", "#ff7a8a"),
    "pharmacy": ("#2b0b5b", "#10062a", "#b98cff"), "nursing": ("#0b5b48", "#062a21", "#5effc5"),
    "midwifery": ("#5b0b4a", "#2a0622", "#ff8ae0"), "social-work": ("#5b3a0b", "#2a1a06", "#ffc35e"),
    "pharmaceutical-chemistry": ("#0b4a5b", "#06222a", "#5effff"), "pharmaceutical-technology": ("#3a3f4a", "#15181e", "#9ecbff"),
    "traditional-medicine": ("#2f5b0b", "#152a06", "#c5ff5e"), "public-health": ("#0b225b", "#060f2a", "#7aa8ff"),
    "psychology": ("#4a0b5b", "#20062a", "#e08aff"), "nutrition": ("#5b4a0b", "#2a2206", "#ffe35e"),
}
PLATFORMS = ["tiktok", "instagram", "youtube"]
FORMAT = {"tiktok": "pronounce", "instagram": "quiz", "youtube": "three_terms"}
# Four slots per platform per day, staggered so platforms never publish at the same minute.
# 12 slots per platform per day (all 12 disciplines on every platform), staggered by platform.
# Hours follow Metricool's best-time-to-post data for Asia/Ho_Chi_Minh (checked 3 Nov 2026):
# TikTok peaks 10h/12h/18h, Instagram 9–12h and 17–18h, YouTube 14–17h. Weak hours (before 8h, after 20h) dropped.
HOURS = {"tiktok": [8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19, 20],
         "instagram": [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19],
         "youtube": [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]}
MINUTE = {"tiktok": 10, "instagram": 30, "youtube": 50}
TIMES = {p: [f"{h:02d}:{MINUTE[p]:02d}" for h in HOURS[p]] for p in MINUTE}
# Native Threads posts: Threads uses only the FIRST hashtag as the post's topic tag, so each post ends with one
# searched topic. Noon post uses the broad Vietnamese learner topic, evening post the discipline topic.
THREADS_TIMES = ["11:45"]  # 1 bài/nền tảng/ngày (chủ sở hữu quyết định 12/11/2026)
THREADS_TOPIC = {"medical": "medstudent", "dentistry": "dentalstudent", "pharmacy": "pharmacy", "nursing": "nursing",
                 "midwifery": "midwifery", "public-health": "publichealth", "psychology": "psychology",
                 "nutrition": "nutrition", "social-work": "socialwork", "traditional-medicine": "traditionalmedicine",
                 "pharmaceutical-chemistry": "chemistry", "pharmaceutical-technology": "pharmacy"}
THREADS_LIMIT = 480
HOOKS = {  # rotated daily; variant id is logged for hook experiments
    "pronounce": [("challenge", "Bạn đọc đúng từ này trong 3 giây không?"),
                  ("mistake", "Nhiều người đọc sai từ này 👀"),
                  ("curiosity", "Từ này trong {vi} nghĩa là gì?")],
    "quiz": [("question", "Chỉ 1 đáp án đúng. Bạn chọn gì?"),
             ("timer", "3 giây. Chọn nhanh!"),
             ("dare", "Sinh viên {vi} có trả lời được không?")],
    "three_terms": [("speed", "3 từ {en} trong 30 giây"),
                    ("list", "3 từ bạn sẽ gặp khi học {vi}"),
                    ("test", "Bạn biết mấy từ trong 3 từ này?")],
}
# Quality over volume (owner approved the marketing plan, 5 Nov 2026): 12 videos a day instead of 36.
# TikTok, YouTube and Meta all reduce reach for mass-produced look-alike videos, so each platform gets a
# few slots, half of them a longer clinical "case" quiz drawn from the English Ward game.
SLOTS = {"tiktok": [("18:10", "rotate")],
         "instagram": [("17:30", "rotate")],
         "youtube": [("14:50", "rotate")]}
# Giờ vàng theo từng thứ (owner 26/11/2026), giờ VN. 0 = Thứ 2 ... 6 = Chủ nhật. Ghi đè giờ trong SLOTS/THREADS_TIMES.
GOLDEN = {0: {"threads": "11:45", "youtube": "12:50", "instagram": "18:30", "tiktok": "20:10"},
          1: {"threads": "09:45", "youtube": "14:50", "instagram": "17:30", "tiktok": "18:10"},
          2: {"threads": "09:15", "youtube": "16:50", "instagram": "12:30", "tiktok": "20:40"},
          3: {"threads": "08:45", "youtube": "17:50", "instagram": "09:30", "tiktok": "19:10"},
          4: {"threads": "10:45", "youtube": "16:00", "instagram": "18:00", "tiktok": "20:10"},
          5: {"threads": "10:45", "youtube": "10:50", "instagram": "19:30", "tiktok": "20:10"},
          6: {"threads": "10:15", "youtube": "16:50", "instagram": "19:30", "tiktok": "09:10"}}
ROTATE_FMT = {"tiktok": "quiz", "instagram": "quiz", "youtube": "three_terms"}  # for disciplines without game cases
CASE_DISC = {"dent": "dentistry", "ob": "midwifery"}  # every other department is shown as Medical English
# Where each discipline's case cycle starts (14 Dec 2026): first the cases not yet posted, then the rest.
CASE_OFFSET = {"dentistry": 3, "midwifery": 6, "medical": 3}
DEPT_VI = {"er": "Cấp cứu", "card": "Tim mạch", "ped": "Nhi", "dent": "Răng Hàm Mặt", "eye": "Mắt", "derm": "Da liễu",
           "ortho": "Chấn thương chỉnh hình", "ent": "Tai Mũi Họng", "im": "Nội", "ob": "Sản", "neuro": "Thần kinh",
           "gi": "Tiêu hoá", "resp": "Hô hấp", "endo": "Nội tiết", "surg": "Ngoại"}
GAME_LINE = "🎮 Chơi trọn ca này trong game GE4u English Ward (chơi thử miễn phí, không cần tài khoản): link ở bio GE4u."
# Combined phase (owner decision, 3 Nov 2026): one video per platform per day carries a soft CTA.
CTA_LINE = "📚 Bộ học liệu {en} đầy đủ (PDF in được, có bài tập + đáp án): link ở bio GE4u."
VOICES = {"tiktok": 1, "instagram": 3, "youtube": 6}  # kokoro v0.19: af_bella, af_sarah, am_michael


# ---------------------------------------------------------------- content
def load_bank():
    bank = {k: [] for k in ORDER}
    seen = set()  # global: a term belongs to one discipline only, so no two disciplines make the same video

    def add(cid, row):
        term = row[0].strip()
        if term.lower() in seen or not all(str(x).strip() for x in row[:5]):
            return
        seen.add(term.lower())
        bank[cid].append({"term": term, "ipa": row[1], "meaning": row[2], "definition": row[3], "example": row[4]})

    for ch in json.loads((DATA / "ge4u-channel-samples.json").read_text(encoding="utf-8"))["channels"]:
        if ch["id"] in bank:
            for t in ch.get("terms", []):
                add(ch["id"], t)
    dental = json.loads((DATA / "dental-english-pack.json").read_text(encoding="utf-8"))
    for topic in dental.get("topics", []):
        for w in topic.get("words", []):
            add("dentistry", [w["term"], w.get("ipa", ""), w["meaning"], w["definition"], w["example"]])
    extra = json.loads((DATA / "social-video-bank.json").read_text(encoding="utf-8"))["channels"]
    for cid, rows in extra.items():
        for r in rows:
            add(cid, r)
    for cid, items in bank.items():
        if len(items) < 6:
            raise ValueError(f"{cid}: need at least 6 terms, have {len(items)}")
    return bank


def pick(seq, n, start):
    return [seq[(start + i) % len(seq)] for i in range(n)]


FMTS = ["pronounce", "quiz", "three_terms"]
FOLLOW = {"tiktok": "Follow", "instagram": "Follow", "youtube": "Subscribe"}
# Discovery tags per platform (3–6 is the useful range; the brand tag stays last).
PLATFORM_TAGS = {"tiktok": "#hoctienganh #sinhvien #LearnOnTikTok #xuhuong",
                 "instagram": "#hoctienganh #sinhvien #Reels",
                 "youtube": "#hoctienganh #Shorts"}


def load_cases():
    return json.loads((DATA / "game" / "cases.json").read_text(encoding="utf-8"))


def build_case(day, k, platform, slot, time, cases, cid_want=None):
    """A clinical case quiz from the game: the patient's own words, vitals, three diagnoses, the answer and why."""
    if cid_want:
        cases = [x for x in cases if CASE_DISC.get(x["dept"], "medical") == cid_want] or cases
        # A discipline comes round once every 4 days (12 disciplines, 3 rotating platforms 4 apart), so day // 4
        # walks through its whole case list before any case repeats (the old (day * 6 + k) index kept picking
        # the same case: 72 % 3 == 0 for a 3-case department every 12 days).
        c = cases[(day // 4 + CASE_OFFSET.get(cid_want, 3)) % len(cases)]
    else:
        c = cases[(day * 6 + k) % len(cases)]
    cid = CASE_DISC.get(c["dept"], "medical")
    vi, en, emoji, tag = LABEL[cid]
    opts = list(c["options"])
    rot = (day + k) % 3
    opts = opts[rot:] + opts[:rot]
    answer = "ABC"[[o["ok"] for o in opts].index(True)]
    dept = DEPT_VI.get(c["dept"], "")
    sfx = " #Shorts" if platform == "youtube" else ""
    title = f"Bệnh nhân nói: \"{c['says']}\" Bạn chẩn đoán gì?"
    if len(title + sfx) > 100:
        title = f"{c['cc']}: bạn chẩn đoán gì? ({en})"
    item = {"discipline": cid, "discipline_vi": vi, "discipline_en": en, "platform": platform, "format": "case",
            "hook_variant": "case", "hook": f"{c['who']} · {dept}", "slot": slot, "time": time,
            "voice": VOICES[platform], "terms": [], "case": {**c, "options": opts, "answer": answer, "dept_vi": dept},
            "title": (title + sfx)[:100], "cta": True,
            "primary_metric": "average watch time, comments with A/B/C, game trial starts"}
    item["caption"] = (f"🚑 {c['who']} vào khoa {dept}: \"{c['says']}\"\n({c['cc']})\n\n"
                       f"Hỏi bệnh, khám và xét nghiệm xong, chẩn đoán đúng là gì?\n"
                       + "\n".join(f"{'ABC'[i]}) {o['vi']}" for i, o in enumerate(opts)) +
                       f"\n\nComment A, B hoặc C 👇 Đáp án ở cuối video.\n{GAME_LINE}\n\n"
                       f"#{tag} #TiengAnhYKhoa {PLATFORM_TAGS[platform]} #GE4u")
    return item


def build_item(day, cid, platform, slot, bank, fmt=None, time=None):
    vi, en, emoji, tag = LABEL[cid]
    terms = bank[cid]
    n = len(terms)
    # After each full pass through a discipline's terms, every platform moves to the next format,
    # so the same (platform, format, term) video does not come back for about 3 x n days.
    cycle = day // n if day >= 0 else 0
    fmt = fmt or FMTS[(FMTS.index(FORMAT[platform]) + cycle) % 3]
    follow, ptag = FOLLOW[platform], PLATFORM_TAGS[platform]
    salt = int(hashlib.sha1(f"{cid}{platform}".encode()).hexdigest(), 16) % n
    # Each discipline uses 5 consecutive terms per day: TikTok 1, Instagram 1, YouTube 3 — no overlap across platforms.
    step = next(k for k in range(5, 5 + n) if math.gcd(k, n) == 1)  # coprime step: full cycle before any repeat
    base = (day * step) % n
    hook_id, hook = HOOKS[fmt][(day + slot) % len(HOOKS[fmt])]
    hook = hook.format(vi=vi, en=en)
    item = {"discipline": cid, "discipline_vi": vi, "discipline_en": en, "platform": platform,
            "format": fmt, "hook_variant": hook_id, "hook": hook, "slot": slot,
            "time": time or TIMES[platform][slot], "voice": VOICES[platform]}
    if fmt == "pronounce":
        t = terms[base % n]
        item["terms"] = [t]
        item["caption"] = (f"{emoji} {t['term']} {t['ipa']}\n= {t['meaning']}\n\n"
                           f"Nghe 2 lần rồi đọc theo. Bạn đọc đúng ngay lần đầu không? 👇\n"
                           f"{follow} GE4u để học 1 từ {en} mỗi ngày.\n\n"
                           f"#{tag} {ptag} #GE4u")
        item["title"] = f"{t['term']} — {en}" + (" #Shorts" if platform == "youtube" else "")
        item["primary_metric"] = "average watch time, full-video-watched rate"
    elif fmt == "quiz":
        start = (base + 1) % n
        t = terms[start]
        pool = [x for x in terms if x["term"] != t["term"]]
        distractors = pick(pool, 2, (day * 3 + salt) % len(pool))
        opts = [t] + distractors
        rot = (day + slot) % 3
        opts = opts[rot:] + opts[:rot]
        letters = "ABC"
        answer = letters[[o["term"] for o in opts].index(t["term"])]
        item["terms"] = [t]
        item["quiz"] = {"question": t["definition"], "options": [o["term"] for o in opts], "answer": answer}
        item["caption"] = (f"{emoji} {en} quiz: \"{t['definition']}\"\n"
                           f"A) {opts[0]['term']}  B) {opts[1]['term']}  C) {opts[2]['term']}\n\n"
                           f"Comment A, B hoặc C trước khi xem đáp án 👇 Gửi cho bạn học cùng ngành để thử thách!\n\n"
                           f"#{tag} {ptag} #GE4u")
        item["title"] = f"{en} quiz: {t['term'][0].upper()}…?" + (" #Shorts" if platform == "youtube" else "")
        item["primary_metric"] = "non-follower reach, shares"
    else:
        trio = pick(terms, 3, (base + 2) % n)
        item["terms"] = trio
        sfx = " #Shorts" if platform == "youtube" else ""
        full = f"3 {en} words in 30 seconds: {', '.join(x['term'] for x in trio)}{sfx}"
        item["title"] = full if len(full) <= 100 else f"3 {en} words in 30 seconds{sfx}"
        item["caption"] = ("\n".join(f"• {x['term']} {x['ipa']} = {x['meaning']}" for x in trio) +
                           f"\n\nBạn đã biết mấy từ? Comment số 0–3 👇 {follow} GE4u để học {en} miễn phí mỗi ngày.\n\n"
                           f"#{tag} {ptag} #GE4u")
        item["primary_metric"] = "views, average view duration"
    return item


def dedupe_tags(text):
    head, sep, tags = text.rpartition("\n\n")
    if not sep or not tags.startswith("#"):
        return text
    seen, keep = set(), []
    for t in tags.split():
        if t.lower() not in seen:
            seen.add(t.lower()); keep.append(t)
    return head + sep + " ".join(keep)


def _items(day, bank, cases):
    """The day's 12 videos (SLOTS): case quizzes from the game plus word videos, disciplines rotating daily."""
    items, k, w = [], 0, 0
    for pi, platform in enumerate(PLATFORMS):
        for slot, (time, fmt) in enumerate(SLOTS[platform]):
            if fmt == "rotate":
                # Owner (12 Nov 2026): one post a day per platform, rotating through all 12 disciplines.
                # Each platform is 4 disciplines apart, so every discipline reaches every platform every 12 days.
                cid = ORDER[(day + 4 * pi) % 12]
                if cid in CASE_DISC.values() or cid == "medical":
                    it = build_case(day, k, platform, slot, time, cases, cid_want=cid); k += 1
                else:
                    it = build_item(day, cid, platform, slot, bank, fmt=ROTATE_FMT[platform], time=time)
            elif fmt == "case":
                it = build_case(day, k, platform, slot, time, cases); k += 1
            else:
                cid = ORDER[(day * 5 + w + 4 * pi) % 12]; w += 1
                it = build_item(day, cid, platform, slot, bank, fmt=fmt, time=time)
            items.append(it)
    return items


def make_plan(date):
    """12 items a day (see SLOTS); every discipline still comes round every few days."""
    bank, cases = load_bank(), load_cases()
    day = (date - EPOCH).days
    nd = date + dt.timedelta(days=1)
    tomorrow = {}  # the next episode on the same platform, named on today's last card (an open loop to come back for)
    for nt in _items(day + 1, bank, cases):
        topic = (f"Ca trực #{day + 1} · khoa {nt['case']['dept_vi']}" if nt["format"] == "case"
                 else f"Thử thách #{day + 1} · {nt['discipline_vi']}")
        tomorrow[nt["platform"]] = {"time": GOLDEN[nd.weekday()][nt["platform"]], "topic": topic}
    items = []
    for it in _items(day, bank, cases):
        it["caption"] = dedupe_tags(it["caption"])
        it["id"] = f"{date.isoformat()}-{it['platform']}-{it['slot']:02d}-{it['discipline']}"
        it["date"] = date.isoformat()
        it["time"] = GOLDEN[date.weekday()][it["platform"]]
        it["series_n"] = day
        it["series"] = (f"CA TRỰC #{day}" if it["format"] == "case" else f"THỬ THÁCH #{day}" if it["format"] in ("quiz", "pronounce")
                        else f"3 TỪ/NGÀY #{day}")
        it["next"] = tomorrow.get(it["platform"])
        items.append(it)
    items.sort(key=lambda x: (x["time"], x["platform"]))
    return {"date": date.isoformat(), "timezone": "Asia/Ho_Chi_Minh", "phase": "quality: 12 videos, half clinical cases",
            "rotation_day": day, "items": items, "threads": [dict(t, time=GOLDEN[date.weekday()]["threads"]) for t in make_threads(items, day)]}


def _day_items(day, bank):
    return _items(day, bank, load_cases())


GAME_URL = "https://ge4u.trungminhle.com/ge4u-hospital-3d.html"
THREADS_REPLY_AFTER_MIN = 180  # the answer is posted as a reply this long after the question


def _threads_source(items, day):
    """The day's best item for Threads: a clinical case (a story people want to answer) before a quiz, then a word list."""
    for fmt in ("case", "quiz", "three_terms"):
        cands = [i for i in items if i["format"] == fmt]
        if cands:
            return cands[day % len(cands)]
    return items[0]


def _threads_case(it):
    c = it["case"]
    q = (f"Ca trực hôm nay 🚑 {c['who']} vào khoa {c['dept_vi']}:\n\"{c['says']}\"\n({c['cc']})\n\n"
         "Nếu bạn là bác sĩ trực, bạn nghĩ đến gì đầu tiên?\n"
         + "\n".join(f"{'ABC'[k]}) {o['vi']}" for k, o in enumerate(c["options"]))
         + "\n\nTrả lời A, B hay C ở dưới nhé. 3 tiếng nữa mình đăng đáp án + giải thích trong reply ⏳")
    ok = c["options"]["ABC".index(c["answer"])]
    why = [f"• Không phải {o['vi']}: {o['why']}" for o in c["options"] if not o["ok"] and o.get("why")]
    r = (f"✅ Đáp án: {c['answer']}) {ok['vi']}\nBác sĩ nói với bệnh nhân: \"{ok['en']}\"\n" + "\n".join(why)
         + f"\n\n🎮 Tự hỏi bệnh, khám và chẩn đoán ca này bằng tiếng Anh (miễn phí, không cần tài khoản): {GAME_URL}")
    return q, r


def _threads_quiz(it):
    qz, vi = it["quiz"], it["discipline_vi"]
    q = (f"Thử nhanh cho dân {vi} 👀\n\"{qz['question']}\" là từ nào?\n"
         + "\n".join(f"{'ABC'[k]}) {o}" for k, o in enumerate(qz["options"]))
         + "\n\nComment đáp án trước khi xem reply nhé. Đáp án + cách đọc mình để ở reply sau 3 tiếng ⏳")
    t = it["terms"][0]
    r = (f"✅ Đáp án: {qz['answer']}) {t['term']} {t['ipa']} = {t['meaning']}\nVí dụ: {t['example']}\n\n"
         f"Bạn đúng không? Follow GE4u để mỗi ngày có 1 câu {it['discipline_en']} như này.")
    return q, r


def _threads_terms(it):
    q = (f"3 từ {it['discipline_en']} bạn sẽ gặp khi học {it['discipline_vi']} 👇\n"
         + "\n".join(f"{k + 1}. {t['term']} {t['ipa']}" for k, t in enumerate(it["terms"]))
         + "\n\nBạn biết nghĩa mấy từ? Comment số 0–3. Nghĩa + ví dụ mình để ở reply sau 3 tiếng ⏳")
    r = "✅ Nghĩa:\n" + "\n".join(f"{k + 1}. {t['term']} = {t['meaning']}. {t['example']}" for k, t in enumerate(it["terms"]))
    return q, r


def make_threads(items, day):
    """One Threads post a day (owner, 12 Nov 2026), rebuilt for Threads on 16 Dec 2026 after text-only copies of the
    video captions got ~3 views: the post carries the day's video, opens with a conversational hook, asks people to
    answer in the replies, and the answer follows later as a reply of our own (threads-reply), which brings people
    back to the thread. One topic tag, no hashtags in the text."""
    it = _threads_source(items, day)
    q, r = {"case": _threads_case, "quiz": _threads_quiz}.get(it["format"], _threads_terms)(it)
    tag = THREADS_TOPIC[it["discipline"]]
    text = q.strip() + "\n\n#" + tag
    if len(text) > THREADS_LIMIT:  # long patient quotes: drop the Vietnamese gloss line, then shorten the quote
        q = q.replace(f"\n({it['case']['cc']})", "") if it["format"] == "case" else q
        text = q.strip() + "\n\n#" + tag
    if len(text) > THREADS_LIMIT:
        raise ValueError(f"threads post too long ({len(text)}): {it['id']}")
    r = r.replace("#", "")[:THREADS_LIMIT]
    return [{"id": it["id"].replace(it["platform"], "threads", 1), "time": THREADS_TIMES[0], "discipline": it["discipline"],
             "format": it["format"], "topic": tag, "text": text, "file": it["id"] + ".mp4", "reply": r,
             "reply_after_min": THREADS_REPLY_AFTER_MIN}]


# ---------------------------------------------------------------- rendering
FONT_DIRS = ["/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/inter", str(ROOT / "social-video" / "fonts")]


def font(weight, size):
    from PIL import ImageFont
    names = {"black": ["Inter-Black.otf", "Inter-ExtraBold.otf"], "bold": ["Inter-Bold.otf"],
             "semi": ["Inter-SemiBold.otf", "Inter-Medium.otf"], "reg": ["Inter-Regular.otf"],
             "ipa": []}
    for d in FONT_DIRS:
        for nme in names.get(weight, []):
            p = Path(d) / nme
            if p.exists():
                return ImageFont.truetype(str(p), size)
    dj = "DejaVuSans-Bold.ttf" if weight in ("black", "bold", "semi") else "DejaVuSans.ttf"
    for d in ["/usr/share/fonts/truetype/dejavu"]:
        if (Path(d) / dj).exists():
            return ImageFont.truetype(str(Path(d) / dj), size)
    raise FileNotFoundError("No usable font found")


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def clean(text):
    return "".join(ch for ch in text if ord(ch) < 0x2600 and ch != "\ufe0f").strip()


def wrap(draw, text, fnt, maxw):
    text = clean(text)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= maxw:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


THEMES = ("gradient", "night", "monitor", "bokeh")  # rotated daily so the feed never shows the same look twice in a row
HOOK_LINES = {  # (on-screen Vietnamese, spoken English) — rotated by day; no invented statistics
    "case": [("Bạn là bác sĩ trực.\nChẩn đoán trong 5 giây?", "You're the doctor on call. Five seconds. What's your diagnosis?"),
             ("Nghe bệnh nhân nói.\nĐoán bệnh trong 5 giây!", "Listen to the patient. Can you name it in five seconds?"),
             ("Ca này bạn có\nbắt được không?", "Would you catch this one?"),
             ("Có 1 đáp án bẫy.\nĐừng vội chọn!", "One of these answers is a trap. Choose carefully.")],
    "quiz": [("Chỉ 1 từ đúng.\nBạn có 5 giây.", "Only one word is right. You have five seconds."),
             ("Câu này dễ nhầm.\nThử đi!", "This one is easy to mix up. Try it."),
             ("Đừng chọn theo\ncảm giác 👀", "Don't trust your first guess."),
             ("Sinh viên {vi}\nchọn câu nào?", "Which one would you choose?")],
    "three_terms": [("3 từ {en}\nbạn sẽ gặp ở bệnh viện", "Three words you will hear on the ward."),
                    ("Biết cả 3 từ này?\nThử xem!", "Do you know all three?"),
                    ("Thử đọc to\ncả 3 từ này", "Say these three words out loud with me.")],
}


class Canvas:
    def __init__(self, cid, theme="gradient", series=""):
        from PIL import Image, ImageDraw
        top, bot, acc = COLOR[cid]
        a, b = hexrgb(top), hexrgb(bot)
        self.acc = hexrgb(acc)
        self.cid, self.series = cid, series
        if theme == "gradient":
            self.img = Image.linear_gradient("L").resize((W, H))
            self.img = Image.merge("RGB", [self.img.point(lambda f, i=i: int(a[i] + (b[i] - a[i]) * f / 255)) for i in range(3)])
        else:
            base = {"night": (11, 14, 24), "monitor": (6, 18, 14), "bokeh": tuple(int(x * 0.55) for x in b)}[theme]
            self.img = Image.new("RGB", (W, H), base)
        self.d = ImageDraw.Draw(self.img)
        if theme == "night":  # accent bars in two corners
            for k in range(4):
                o = 60 * k
                self.d.polygon([(W - 380 + o, 0), (W - 320 + o, 0), (W + 60 + o, 380), (W + o, 380)], fill=tuple(int(x * 0.35) for x in self.acc))
                self.d.polygon([(-60 + o, H - 380), (o, H - 380), (380 + o, H), (320 + o, H)], fill=tuple(int(x * 0.25) for x in self.acc))
        elif theme == "monitor":  # ICU monitor grid and an ECG trace near the bottom
            g = (14, 40, 30)
            for x in range(0, W, 60):
                self.d.line([(x, 0), (x, H)], fill=g, width=1)
            for y in range(0, H, 60):
                self.d.line([(0, y), (W, y)], fill=g, width=1)
            pts, x, y0 = [], 0, 1560
            while x < W:
                pts += [(x, y0), (x + 40, y0), (x + 55, y0 - 25), (x + 70, y0), (x + 90, y0), (x + 100, y0 + 30),
                        (x + 112, y0 - 140), (x + 124, y0 + 50), (x + 136, y0), (x + 180, y0), (x + 205, y0 - 40), (x + 240, y0)]
                x += 240
            self.d.line(pts, fill=(60, 255, 140), width=5)
        elif theme == "bokeh":  # soft accent circles
            import random
            rnd = random.Random(cid)
            for _ in range(7):
                r = rnd.randint(40, 120); x = rnd.randint(-30, W + 30); y = rnd.choice([rnd.randint(320, 420), rnd.randint(1620, H - 60)])
                col = tuple(int(c * 0.16 + bb * 0.84) for c, bb in zip(self.acc, base))
                self.d.ellipse((x - r, y - r, x + r, y + r), fill=col)

    def header(self):
        """Series badge (episode number) on the left, GE4u on the right: viewers see a numbered series, not a one-off."""
        f = font("black", 46)
        txt = clean(self.series or LABEL[self.cid][1])
        tw = self.d.textlength(txt, font=f)
        self.d.rounded_rectangle((70, 150, 70 + tw + 48, 228), 18, fill=self.acc)
        self.d.text((94, 162), txt, font=f, fill=(10, 10, 20))
        g = font("black", 44)
        gw = self.d.textlength("GE4u", font=g)
        self.d.text((W - 80 - gw, 164), "GE4u", font=g, fill=(255, 255, 255))

    def block(self, text, y, size, weight="black", color=(255, 255, 255), maxw=920, spacing=1.18, center=True):
        f = font(weight, size)
        for para in str(text).split("\n"):
            for line in wrap(self.d, para, f, maxw):
                w = self.d.textlength(line, font=f)
                x = (W - w) / 2 if center else 80
                self.d.text((x + 3, y + 4), line, font=f, fill=(0, 0, 0))  # drop shadow keeps text readable on any theme
                self.d.text((x, y), line, font=f, fill=color)
                y += int(size * spacing)
        return y

    def pill(self, text, y, size=60, fill=None, fg=(10, 10, 20)):
        f = font("bold", size)
        text = clean(text)
        while self.d.textlength(text, font=f) > W - 200 and size > 40:
            size -= 6; f = font("bold", size)
        w = self.d.textlength(text, font=f)
        x = (W - w) / 2
        self.d.rounded_rectangle((x - 40, y - 18, x + w + 40, y + size + 26), 30, fill=fill or self.acc)
        self.d.text((x, y), text, font=f, fill=fg)
        return y + size + 60

    def timer(self, frac, y=1380):
        """A draining bar under the options during the countdown."""
        self.d.rounded_rectangle((140, y, W - 140, y + 26), 13, fill=(60, 60, 75))
        if frac > 0:
            self.d.rounded_rectangle((140, y, 140 + int((W - 280) * frac), y + 26), 13, fill=self.acc)

    def save(self, path):
        self.img.save(path)


def _options(c, opts, reveal=None, shown=3, y=760, size0=60):
    """Answer boxes; `shown` lets them pop in one by one, `reveal` is the correct letter."""
    for i, o in enumerate(opts[:shown]):
        L = "ABC"[i]
        hit = reveal == L
        fill = c.acc if hit else ((55, 55, 70) if reveal else (255, 255, 255))
        fg = (10, 10, 20) if not reveal or hit else (170, 170, 185)
        size = size0
        f = font("bold", size)
        lines = wrap(c.d, f"{L}   {o}", f, W - 300)
        while len(lines) > 2 and size > 40:
            size -= 6; f = font("bold", size); lines = wrap(c.d, f"{L}   {o}", f, W - 300)
        lead = int(size * 1.18)
        hgt = 70 + lead * len(lines)
        c.d.rounded_rectangle((90, y, W - 90, y + hgt), 36, fill=fill)
        if hit:
            c.d.rounded_rectangle((84, y - 6, W - 84, y + hgt + 6), 40, outline=(255, 255, 255), width=6)
        yy = y + 35
        for ln in lines:
            c.d.text((140, yy), ln, font=f, fill=fg); yy += lead
        y += hgt + 28
    return y


def _countdown(sc, draw_base, n=5):
    for k in range(n, 0, -1):
        sc.append(dict(min=0.75, sfx=f"tick:{520 + (n - k) * 90}", motion="in", draw=lambda c, k=k: (
            draw_base(c), c.block(str(k), 1440, 150, color=c.acc), c.timer(k / n, 1660))))


def _ending(sc, item, extra=None):
    """Open loop for tomorrow: the next episode is named, with its time, so people come back."""
    nx = item.get("next") or {}

    def draw(c):
        c.header()
        y = c.block("Bạn chọn đúng không?", 400, 80)
        y = c.block("Comment đáp án của bạn 👇", y + 20, 54, "semi", color=c.acc)
        if nx:
            y = c.block("NGÀY MAI " + nx["time"], y + 140, 64, "bold", color=c.acc)
            y = c.block(nx["topic"], y + 10, 74)
            c.block("Follow để không lỡ tập sau", y + 40, 54, "semi")
        else:
            c.block("Follow GE4u · mỗi ngày 1 tập", y + 140, 64, "bold")
        if extra:
            extra(c)
    sc.append(dict(min=3.0, sfx="whoosh", motion="in", draw=draw))


def scenes_for(item):
    """Scenes: dict(draw, say, voice, min, sfx, motion). The first second shows the content itself (not a title card),
    options pop in, a 5-second countdown with a draining bar builds tension, the answer lands with a sound and a punch-in,
    and the last card names tomorrow's episode. Text stays inside y 300-1700."""
    fmt, t = item["format"], item["terms"]
    day = item.get("series_n", 0)
    if fmt == "case":
        return case_scenes(item)
    vi, en = item["discipline_vi"], item["discipline_en"]
    sc = []
    if fmt == "quiz":
        q = item["quiz"]
        hv, he = HOOK_LINES["quiz"][day % len(HOOK_LINES["quiz"])]
        hv = hv.format(vi=vi, en=en)
        sc.append(dict(min=1.6, say=he, motion="punch", sfx="whoosh", draw=lambda c: (
            c.header(), c.block(f"“{q['question']}”", c.block(hv, 380, 92, color=c.acc) + 80, 76, "bold"))))
        base = lambda c, shown=3: (c.header(), c.block("Từ nào có nghĩa là:", 330, 50, "semi", color=c.acc),
                                   c.block(q["question"], 410, 62, "bold"), _options(c, q["options"], shown=shown, y=740))
        for k in (1, 2, 3):
            sc.append(dict(min=0.45 if k < 3 else 0.9, sfx="pop", say=None if k < 3 else q["question"], draw=lambda c, k=k: base(c, k)))
        _countdown(sc, base)
        sc.append(dict(min=0.8, sfx="riser", motion="in", draw=lambda c: (c.header(), c.block("Đáp án là...", 820, 120, color=c.acc))))
        x = t[0]
        sc.append(dict(min=2.2, sfx="ding", motion="punch", say=f"{x['term']}.", draw=lambda c: (
            c.header(), c.block(f"Đáp án: {q['answer']}", 330, 100, color=c.acc), _options(c, q["options"], q["answer"], y=600))))
        sc.append(dict(min=2.4, motion="in", say=x["example"], draw=lambda c: (
            c.header(), c.pill(x["term"], 420, 110), c.block(x["ipa"], 620, 70, "ipa", color=c.acc),
            c.block("= " + x["meaning"], 760, 90, "bold"), c.block(f"“{x['example']}”", 1000, 62, "semi"))))
        _ending(sc, item)
    elif fmt == "pronounce":
        x = t[0]
        hv = "Nhiều người đọc sai từ này 👀"
        sc.append(dict(min=1.6, say="How do you say this word?", motion="punch", sfx="whoosh", draw=lambda c: (
            c.header(), c.block(hv, 420, 84, color=c.acc), c.pill(x["term"], 760, 120))))
        _countdown(sc, lambda c: (c.header(), c.block("Thử đọc trước...", 440, 64, "semi"), c.pill(x["term"], 620, 120)), n=3)
        sc.append(dict(min=2.0, sfx="ding", motion="punch", say=f"{x['term']}. ... {x['term']}.", draw=lambda c: (
            c.header(), c.block("Nghe và đọc theo", 480, 64, "semi"), c.pill(x["term"], 640, 120),
            c.block(x["ipa"], 900, 84, "ipa", color=c.acc))))
        sc.append(dict(min=2.4, motion="in", say=x["definition"], draw=lambda c: (
            c.header(), c.block(x["term"], 420, 96), c.block(x["ipa"], 560, 64, "ipa", color=c.acc),
            c.block("= " + x["meaning"], 740, 96, "bold", color=c.acc), c.block(x["definition"], 1000, 64, "semi"))))
        _ending(sc, item)
    else:  # three_terms: start on the first word right away
        hv, he = HOOK_LINES["three_terms"][day % len(HOOK_LINES["three_terms"])]
        hv = hv.format(vi=vi, en=en)
        sc.append(dict(min=1.5, say=he, motion="punch", sfx="whoosh", draw=lambda c: (
            c.header(), c.block("  ·  ".join(x["term"] for x in t), c.block(hv, 420, 88, color=c.acc) + 100, 60, "bold"))))
        for i, x in enumerate(t):
            sc.append(dict(min=1.8, sfx="pop", motion="in", say=f"{x['term']}. {x['term']}.", draw=lambda c, i=i, x=x: (
                c.header(), c.block(f"{i + 1}/3", 420, 80, "bold", color=c.acc), c.pill(x["term"], 600, 116),
                c.block(x["ipa"], 860, 80, "ipa", color=c.acc), c.block("= " + x["meaning"], 1020, 92, "bold"))))
            sc.append(dict(min=1.8, motion="out", say=x["definition"], draw=lambda c, i=i, x=x: (
                c.header(), c.block(f"{i + 1}/3 · {x['term']}", 440, 72, "bold", color=c.acc),
                c.block("= " + x["meaning"], 580, 84, "bold"), c.block(x["definition"], 820, 70, "semi"))))
        _ending(sc, item)
    if item.get("cta"):  # soft product CTA rides on the last card instead of replacing it
        last = sc[-1]["draw"]
        sc[-1] = dict(sc[-1], min=3.2, draw=lambda c: (last(c), c.pill("Bộ học liệu " + en + ": link ở bio", 1400, 52)))
    return sc


PATIENT_VOICE = {"m": 6, "f": 3}  # kokoro v0.19: am_michael, af_sarah


def _sex(who):
    w = who.lower()
    return "f" if any(x in w for x in ("ms.", "mrs.", "miss", "bà ", "cô ", "chị ", "bé gái", "girl")) else "m"


def case_scenes(item):
    c = item["case"]
    day = item.get("series_n", 0)
    opts, ans = c["options"], c["answer"]
    good = next(o for o in opts if o["ok"])
    pv = PATIENT_VOICE[_sex(c["who"])]
    hv, he = HOOK_LINES["case"][day % len(HOOK_LINES["case"])]
    vit = c.get("vit") or {}
    vtxt = " · ".join(x for x in [f"Mạch {vit['hr']}" if vit.get("hr") else "", f"HA {vit['bp']}" if vit.get("bp") else "",
                                  f"SpO₂ {vit['sp']}%" if vit.get("sp") else "", f"{vit['t']}°C" if vit.get("t") else ""] if x)
    labels = [o["vi"] for o in opts]
    # 1) the patient speaks in the very first frame: the hook is the case itself
    sc = [dict(min=2.0, say=c["says"], voice=pv, motion="punch", sfx="whoosh", draw=lambda cv: (
              cv.header(), cv.block(hv, 330, 64, "black", color=cv.acc),
              cv.block(f"“{c['says']}”", 560, 70, "bold"),
              cv.block(f"{c['who']} · {c['dept_vi']}", 1300, 50, "semi", color=cv.acc))),
          dict(min=1.8, motion="in", draw=lambda cv: (
              cv.header(), cv.block(c["cc"], 420, 70), cv.block(vtxt, 760, 56, "bold", color=cv.acc) if vtxt else None,
              cv.block("Hỏi bệnh, khám, xét nghiệm xong.\nChẩn đoán của bạn?", 960, 56, "semi")))]
    base = lambda cv, shown=3: (cv.header(), cv.block("Chẩn đoán đúng là gì?", 400, 74), _options(cv, labels, shown=shown, y=620, size0=56))
    for k in (1, 2, 3):
        sc.append(dict(min=0.45 if k < 3 else 0.7, sfx="pop", draw=lambda cv, k=k: base(cv, k)))
    _countdown(sc, base)
    sc.append(dict(min=0.8, sfx="riser", motion="in", draw=lambda cv: (cv.header(), cv.block("Đáp án là...", 820, 120, color=cv.acc))))
    sc.append(dict(min=2.2, sfx="ding", motion="punch", draw=lambda cv: (
        cv.header(), cv.block(f"Đáp án: {ans}", 330, 100, color=cv.acc), _options(cv, labels, ans, y=560, size0=56))))
    whys = [o for o in opts if not o["ok"] and o["why"]]
    if whys:
        sc.append(dict(min=2.6, motion="out", draw=lambda cv: (cv.header(), cv.block("Vì sao không phải:", 380, 62, "bold", color=cv.acc),
                       [cv.block(f"{o['vi']}: {o['why']}", 520 + 330 * i, 50, "semi") for i, o in enumerate(whys[:2])])))
    sc.append(dict(min=2.4, motion="in", say=good["en"], draw=lambda cv: (
        cv.header(), cv.block("Bác sĩ nói với bệnh nhân:", 420, 60, "semi", color=cv.acc),
        cv.block(f"“{good['en']}”", 560, 72, "bold"))))
    _ending(sc, item, extra=lambda cv: cv.pill("Chơi trọn ca: link ở bio", 1400, 56))
    return sc


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {r.stderr[-800:]}")
    return r


def tts(text, sid, out):
    tdir = Path(os.environ.get("GE4U_TTS_DIR") or os.path.expanduser("~/ge4u-tts"))
    binp = next(tdir.glob("sherpa-onnx-*/bin/sherpa-onnx-offline-tts"))
    m = tdir / "kokoro-en-v0_19"
    run([str(binp), f"--kokoro-model={m}/model.onnx", f"--kokoro-voices={m}/voices.bin",
         f"--kokoro-tokens={m}/tokens.txt", f"--kokoro-data-dir={m}/espeak-ng-data", "--num-threads=4",
         f"--sid={sid}", "--kokoro-length-scale=1.08", f"--output-filename={out}", text])
    with wave.open(str(out)) as w:
        return w.getnframes() / w.getframerate()


def sfx_wav(kind, out):
    """Short sound effects made with ffmpeg only (no downloaded or licensed audio)."""
    if kind.startswith("tick"):
        f = int(kind.split(":")[1]) if ":" in kind else 880
        src, af = f"sine=frequency={f}:duration=0.08", "volume=0.35,afade=t=out:st=0.04:d=0.04"
    elif kind == "pop":
        src, af = "sine=frequency=1250:duration=0.06", "volume=0.3,afade=t=out:st=0.02:d=0.04"
    elif kind == "whoosh":
        src, af = "anoisesrc=color=pink:duration=0.4:amplitude=0.5", "bandpass=f=1800:width_type=o:w=2,afade=t=in:d=0.15,afade=t=out:st=0.2:d=0.2,volume=0.5"
    elif kind == "riser":
        src, af = "sine=frequency=300:duration=0.75", "vibrato=f=12:d=0.3,afade=t=in:d=0.6,volume=0.25"
    else:  # ding: two bright partials
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=1318:duration=0.6", "-f", "lavfi", "-i",
             "sine=frequency=1976:duration=0.6", "-filter_complex", "amix=inputs=2,afade=t=out:st=0.1:d=0.5,volume=0.6",
             "-ar", "24000", "-ac", "1", str(out)])
        return
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src, "-af", af, "-ar", "24000", "-ac", "1", str(out)])


ZOOM = {  # zoompan expressions per motion style; `on` = output frame, N = frames in the scene
    "in": "1+0.06*on/{N}", "out": "1.06-0.06*on/{N}", "punch": "if(lt(on,7),1.14-0.02*on,1)", None: "1+0.03*on/{N}"}


def render_item(item, outdir, work):
    outdir, work = Path(outdir).resolve(), Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    scenes = scenes_for(item)
    theme = item.get("theme") or THEMES[item.get("series_n", 0) % len(THEMES)]
    parts, audio_parts, total = [], [], 0.0
    for i, s in enumerate(scenes):
        c = Canvas(item["discipline"], theme, item.get("series", ""))
        s["draw"](c)
        png = work / f"s{i}.png"
        c.save(png)
        dur = s["min"]
        wav = None
        if s.get("say"):
            wav = work / f"s{i}.wav"
            dur = max(dur, tts(s["say"], s.get("voice", item["voice"]), wav) + 0.35)
        dur = round(dur * FPS) / FPS
        nfr = int(round(dur * FPS))
        z = ZOOM.get(s.get("motion"), ZOOM[None]).format(N=max(nfr, 1))
        seg = work / f"s{i}.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(png), "-vf",
             f"scale={W * 3 // 2}:{H * 3 // 2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},format=yuv420p",
             "-frames:v", str(nfr), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(seg)])
        parts.append(seg)
        # scene audio: speech (if any) over a short sound effect, padded to the scene length
        aseg = work / f"a{i}.wav"
        ins, labels = [], []
        if s.get("sfx"):
            fx = work / f"fx{i}.wav"; sfx_wav(s["sfx"], fx); ins += ["-i", str(fx)]; labels.append("fx")
        if wav:  # speech always comes last so it can be delayed a little after the sound effect
            ins += ["-i", str(wav)]; labels.append("speech")
        if not ins:
            run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{dur:.3f}", str(aseg)])
        else:
            n = len(labels)
            chain = "".join(f"[{k}:a]aresample=24000{',adelay=150|150' if (wav and k == n - 1) else ''}[x{k}];" for k in range(n))
            mix = "".join(f"[x{k}]" for k in range(n)) + (f"amix=inputs={n}:normalize=0," if n > 1 else "") + f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f}"
            run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", chain + mix, "-ar", "24000", "-ac", "1", str(aseg)])
        audio_parts.append(aseg)
        total += dur
    lst = work / "v.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    alst = work / "a.txt"
    alst.write_text("".join(f"file '{p}'\n" for p in audio_parts))
    silent = work / "video.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)])
    voice = work / "voice.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(alst), "-c", "copy", str(voice)])
    final = outdir / f"{item['id']}.mp4"
    tmp = outdir / f"{item['id']}.tmp.mp4"
    # progress bar across the top keeps motion on screen; placed below the platform UI safe zone
    acc = COLOR[item["discipline"]][2].lstrip("#")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(voice), "-f", "lavfi", "-i",
         f"color=c=0x{acc}:s={W}x12:r={FPS}",
         "-filter_complex", f"[0:v][2:v]overlay=x='-W+W*t/{total:.3f}':y=262:shortest=1[v]",
         "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart",
         "-t", f"{total:.3f}", str(tmp)])
    tmp.rename(final)
    item["file"] = final.name
    item["duration_s"] = round(total, 2)
    shutil.rmtree(work, ignore_errors=True)
    return final



def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("--date"); p.add_argument("--out", default="out")
    r = sub.add_parser("render"); r.add_argument("--plan", required=True); r.add_argument("--only", default="")
    a = ap.parse_args()
    if a.cmd == "plan":
        date = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(VN).date()
        plan = make_plan(date)
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        mix = {}
        for it in plan["items"]:
            mix.setdefault(it["platform"], []).append(it["discipline"])
        print(json.dumps(mix, ensure_ascii=False))
    else:
        planp = Path(a.plan)
        plan = json.loads(planp.read_text(encoding="utf-8"))
        outdir = planp.parent
        for it in plan["items"]:
            if a.only and a.only not in it["id"]:
                continue
            for attempt in (1, 2):
                try:
                    f = render_item(it, outdir, outdir / ".work" / it["id"])
                    break
                except Exception as e:  # one retry per video; a second failure stops the run
                    print(f"render failed ({attempt}/2) for {it['id']}: {e}", file=sys.stderr)
                    shutil.rmtree(outdir / ".work" / it["id"], ignore_errors=True)
                    if attempt == 2:
                        raise
            print(f"rendered {f.name} {it['duration_s']}s")
        planp.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
