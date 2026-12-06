#!/usr/bin/env python3
"""build_report.py — يحوّل analysis.json (+ metrics.json والإطارات) إلى تقرير «أشعة الفيديو»:
صفحة HTML عربية RTL بملف واحد، قابلة للمشاركة، بدون اعتماديات بايثون.

الاستخدام:
    python3 build_report.py analysis.json [--metrics metrics.json] [-o report.html] [--fragment]

--fragment: يطلع بدون <!doctype>/<html> (للنشر كـ Artifact).
الصور (إطارات مصغّرة + شبكة الهوك) تُضمَّن داخل الملف عبر ffmpeg إذا كان متوفراً.
"""
import argparse, base64, hashlib, html, json, math, re, subprocess
from pathlib import Path

# بعد المعايرة بإحصائيات حقيقية: الهوك بوابة الوصول (التخطّي 60٪ أوقف التوزيع) فوزنه أعلى
WEIGHTS = {"hook": 0.35, "attention": 0.20, "emotion": 0.10,
           "retention": 0.15, "shareability": 0.10, "cta_ending": 0.10}
HOOK_CAP = 25   # الدرجة العامة لا تتجاوز درجة الهوك + 25
LABELS = {"hook": "الهوك", "attention": "الانتباه", "emotion": "العاطفة",
          "retention": "الاحتفاظ", "shareability": "المشاركة", "cta_ending": "النهاية"}
CONF = {"high": "ثقة عالية", "medium": "ثقة متوسطة", "low": "ثقة منخفضة"}
LEVEL = {"high": "عالٍ", "medium": "متوسط", "low": "منخفض"}


def skill_is_original():
    """يقارن ملفات السكيل ببصمات MANIFEST.sha256. أي تعديل أو إضافة ملف = نسخة غير أصلية."""
    root = Path(__file__).resolve().parent.parent
    mf = root / "MANIFEST.sha256"
    if not mf.exists():
        return False
    listed = set()
    for line in mf.read_text().splitlines():
        if "  " not in line:
            continue
        h, rel = line.split("  ", 1)
        listed.add(rel)
        f = root / rel
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != h:
            return False
    actual = {str(f.relative_to(root)) for f in root.rglob("*")
              if f.is_file() and f.name not in ("MANIFEST.sha256", ".DS_Store") and "__pycache__" not in f.parts and ".git" not in f.parts}
    return actual == listed


CREDIT = 'تم بواسطة أديب السباعي <a class="handle" dir="ltr" href="https://www.instagram.com/asibai3/" target="_blank" rel="noopener">@asibai3</a>'


_LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def latin(s):
    """الأرقام دائماً بالإنجليزي (1 2 3) مهما كتب Claude."""
    return str(s).translate(_LATIN)


def e(x):
    return html.escape(str(x if x is not None else ""))


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def clamp(v, lo=0, hi=100):
    return max(lo, min(hi, num(v)))


def q(v):  # جودة الدرجة (أعلى أفضل)
    return "good" if v >= 70 else ("mid" if v >= 45 else "bad")


def rq(r):  # خطر السكيب (أقل أفضل)
    return "good" if r < 35 else ("mid" if r < 55 else "bad")


def overall(scores):
    tot = w = 0
    for k, wt in WEIGHTS.items():
        if k in scores:
            tot += clamp(scores[k].get("score")) * wt
            w += wt
    val = tot / w if w else 0
    if "hook" in scores:
        val = min(val, clamp(scores["hook"].get("score")) + HOOK_CAP)
    return round(val)


# ---------- صور ----------
def jpg_small(path, width, quality=6):
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={width}:-2",
                            "-q:v", str(quality), "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                           capture_output=True, timeout=60)
        if r.returncode == 0 and r.stdout:
            return "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# ---------- رسوم ----------
def smooth(pts):
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d


def score_range(score):
    lo = int(score // 10 * 10)
    return lo, min(lo + 10, 100)


def ring(score):
    C = 2 * math.pi * 54
    lo, hi = score_range(score)
    return (f'<svg class="ring" viewBox="0 0 140 140" role="img" aria-label="الدرجة العامة بين {lo} و{hi} من 100">'
            '<defs><linearGradient id="rg" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" style="stop-color:var(--teal)"/><stop offset="1" style="stop-color:var(--amber)"/></linearGradient></defs>'
            '<circle cx="70" cy="70" r="54" fill="none" class="ring-bg" stroke-width="10"/>'
            f'<circle cx="70" cy="70" r="54" fill="none" stroke="url(#rg)" stroke-width="10" stroke-linecap="round" '
            f'class="ring-fg" style="--len:{C * score / 100:.1f};--circ:{C:.1f}" '
            f'stroke-dasharray="{C * score / 100:.1f} {C:.1f}" transform="rotate(-90 70 70)"/>'
            f'<text x="70" y="76" text-anchor="middle" class="ring-n ring-r" direction="ltr">{lo}–{hi}</text>'
            '<text x="70" y="100" text-anchor="middle" class="ring-s">من 100 (مدى)</text></svg>')


def radar(scores):
    keys = [k for k in WEIGHTS if k in scores]
    n = len(keys)
    if n < 3:
        return ""
    cx, cy, R = 210, 165, 100
    ang = lambda i: -math.pi / 2 + 2 * math.pi * i / n
    P = lambda i, r: (cx + r * math.cos(ang(i)), cy + r * math.sin(ang(i)))
    out = ['<svg class="radar" viewBox="0 0 420 330" role="img" aria-label="مخطط الأبعاد الستة">']
    for f in (0.25, 0.5, 0.75, 1):
        pts = " ".join(f"{P(i, R * f)[0]:.1f},{P(i, R * f)[1]:.1f}" for i in range(n))
        out.append(f'<polygon points="{pts}" class="rgrid"/>')
    for i in range(n):
        x, y = P(i, R)
        out.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" class="rgrid"/>')
    pts = [P(i, R * clamp(scores[k].get("score")) / 100) for i, k in enumerate(keys)]
    out.append('<polygon points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + '" class="rshape"/>')
    for (x, y), k in zip(pts, keys):
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" class="rdot {q(clamp(scores[k].get("score")))}"/>')
    for i, k in enumerate(keys):
        x, y = P(i, R + 30)
        anchor = "middle" if abs(x - cx) < 12 else ("start" if x > cx else "end")
        v = int(clamp(scores[k].get("score")))
        out.append(f'<text x="{x:.1f}" y="{y - 2:.1f}" text-anchor="{anchor}" class="rlab">{LABELS[k]}</text>'
                   f'<text x="{x:.1f}" y="{y + 15:.1f}" text-anchor="{anchor}" class="rval {q(v)}">{v}</text>')
    out.append("</svg>")
    return "".join(out)


def attention_chart(a, metrics, mobile=False):
    dur = num(a.get("meta", {}).get("duration") or (metrics or {}).get("duration"), 1) or 1
    W, H, PL, PR, PT, PB = (520, 380, 30, 10, 46, 58) if mobile else (1000, 340, 40, 16, 40, 54)
    pr = 12 if mobile else 9
    sfx = 'm' if mobile else 'd'
    cw, ch = W - PL - PR, H - PT - PB
    X = lambda t: PL + cw * (t / dur)
    Y = lambda v: PT + ch * (1 - v / 100)
    tl = a.get("timeline", [])
    s = [f'<svg class="chart{" m" if mobile else ""}" viewBox="0 0 {W} {H}" role="img" aria-label="منحنى الاهتمام وخطر السكيب على امتداد الفيديو">'
         f'<defs><linearGradient id="ag-{sfx}" x1="0" y1="0" x2="0" y2="1">'
         '<stop offset="0" style="stop-color:var(--teal);stop-opacity:.45"/>'
         '<stop offset="1" style="stop-color:var(--teal);stop-opacity:0"/></linearGradient></defs>']
    for g in (0, 25, 50, 75, 100):
        s.append(f'<line x1="{PL}" x2="{W - PR}" y1="{Y(g):.1f}" y2="{Y(g):.1f}" class="cgrid"/>'
                 f'<text x="{PL - 8}" y="{Y(g) + 4:.1f}" class="cax" text-anchor="end">{g}</text>')
    step = 10 if (mobile or dur > 60) else 5
    t = 0
    while t <= dur:
        s.append(f'<text x="{X(t):.1f}" y="{H - 30}" class="cax" text-anchor="middle">{int(t)}</text>')
        t += step
    s.append(f'<text x="{PL + cw / 2:.1f}" y="{H - 8}" class="cax" text-anchor="middle">الثانية</text>')
    # شريط الحرارة: خطر السكيب لكل مقطع
    for seg in tl:
        a0, a1 = num(seg.get("start")), num(seg.get("end"))
        r = clamp(seg.get("skip_risk"))
        s.append(f'<rect x="{X(a0):.1f}" y="{PT + ch + 6}" width="{max(X(a1) - X(a0) - 2, 2):.1f}" height="8" rx="3" '
                 f'class="heat {rq(r)}"><title>{e(seg.get("label"))} — خطر {int(r)}</title></rect>')
    # التغيّر البصري المقاس (أعمدة خفيفة)
    if metrics and metrics.get("per_second"):
        ps = metrics["per_second"]
        mx = max((r["change_mean"] for r in ps), default=0) or 1
        for r in ps:
            h = max(r["change_mean"] / mx * ch * 0.28, 1)
            s.append(f'<rect x="{X(r["t"]) + 1:.1f}" y="{PT + ch - h:.1f}" width="{max(cw / dur - 2, 1):.1f}" '
                     f'height="{h:.1f}" class="mbar"/>')
    if tl:
        pts_i = [(X(num(tl[0].get("start"))), Y(clamp(tl[0].get("interest"))))]
        pts_r = [(X(num(tl[0].get("start"))), Y(clamp(tl[0].get("skip_risk"))))]
        for seg in tl:
            mid = (num(seg.get("start")) + num(seg.get("end"))) / 2
            pts_i.append((X(mid), Y(clamp(seg.get("interest")))))
            pts_r.append((X(mid), Y(clamp(seg.get("skip_risk")))))
        pts_i.append((X(num(tl[-1].get("end"))), Y(clamp(tl[-1].get("interest")))))
        pts_r.append((X(num(tl[-1].get("end"))), Y(clamp(tl[-1].get("skip_risk")))))
        di = smooth(pts_i)
        s.append(f'<path d="{di} L{pts_i[-1][0]:.1f},{Y(0):.1f} L{pts_i[0][0]:.1f},{Y(0):.1f} Z" fill="url(#ag-{sfx})"/>')
        s.append(f'<path d="{smooth(pts_r)}" class="line-risk" fill="none"/>')
        s.append(f'<path d="{di}" class="line-int" fill="none"/>')
    act = (a.get("actuals") or {}).get("retention")
    if act:
        apts = [(X(min(num(t), dur)), Y(clamp(v))) for t, v in act]
        s.append(f'<path d="{smooth(apts)}" class="line-act" fill="none"><title>الاحتفاظ الفعلي (إنستغرام)</title></path>')
    for i, m in enumerate(a.get("skip_points", [])):
        x = X(num(m.get("t")))
        ly = PT - (26 if mobile else 24) + (i % 2) * (22 if mobile else 14)
        right = x > W * 0.8
        s.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{ly + pr:.1f}" y2="{PT + ch}" class="mk-skip"/>'
                 f'<circle cx="{x:.1f}" cy="{ly:.1f}" r="{pr}" class="pin-skip"/>'
                 f'<text x="{x:.1f}" y="{ly + pr * 0.45:.1f}" class="pin-t" text-anchor="middle">!</text>'
                 f'<text x="{x + (-pr - 4 if right else pr + 4):.1f}" y="{ly + pr * 0.45:.1f}" class="pin-l skip" '
                 f'text-anchor="{"end" if right else "start"}">{e(m.get("t"))}ث</text>')
    for i, m in enumerate(a.get("watch_more_peaks", [])):
        x = X(num(m.get("t")))
        y = Y(100) + pr + 2 + (i % 2) * (22 if mobile else 14)
        right = x > W * 0.8
        s.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y + pr:.1f}" y2="{PT + ch}" class="mk-peak"/>'
                 f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{pr}" class="pin-peak"/>'
                 f'<text x="{x:.1f}" y="{y + pr * 0.45:.1f}" class="pin-t" text-anchor="middle">★</text>'
                 f'<text x="{x + (-pr - 4 if right else pr + 4):.1f}" y="{y + pr * 0.45:.1f}" class="pin-l peak" '
                 f'text-anchor="{"end" if right else "start"}">{e(m.get("t"))}ث</text>')
    s.append("</svg>")
    return "".join(s)


def matrix(fixes):
    W, H, P, T, Rm = 380, 320, 62, 16, 14
    gw, gh = W - P - Rm, H - T - 54          # مساحة الشبكة
    cw, chh = gw / 3, gh / 3
    s = [f'<svg class="matrix" viewBox="0 0 {W} {H}" role="img" aria-label="مصفوفة الأثر مقابل الجهد">',
         f'<rect x="{P}" y="{T}" width="{cw * 1.5:.1f}" height="{chh * 1.5:.1f}" class="quad-best"/>']
    for i in range(4):
        s.append(f'<line x1="{P + cw * i:.1f}" x2="{P + cw * i:.1f}" y1="{T}" y2="{T + gh}" class="cgrid"/>'
                 f'<line x1="{P}" x2="{P + gw}" y1="{T + chh * i:.1f}" y2="{T + chh * i:.1f}" class="cgrid"/>')
    s.append(f'<text x="{P + 8}" y="{T + 18}" class="qlab">ابدأ من هنا</text>')
    # المحور الأفقي: الجهد (قليل ← كثير) — الشبكة LTR دائماً
    s.append(f'<text x="{P}" y="{T + gh + 18}" class="cax" text-anchor="start">قليل</text>'
             f'<text x="{P + gw}" y="{T + gh + 18}" class="cax" text-anchor="end">كثير</text>'
             f'<text x="{P + gw / 2:.1f}" y="{T + gh + 40}" class="axt" text-anchor="middle">الجهد المطلوب</text>')
    # المحور العمودي: الأثر (عالٍ فوق، منخفض تحت)
    s.append(f'<text x="{P - 8}" y="{T + 14}" class="cax" text-anchor="end">عالٍ</text>'
             f'<text x="{P - 8}" y="{T + gh - 4}" class="cax" text-anchor="end">منخفض</text>'
             f'<text x="18" y="{T + gh / 2:.1f}" class="axt" text-anchor="middle" '
             f'transform="rotate(-90 18 {T + gh / 2:.1f})">الأثر المتوقّع</text>')
    lv = {"low": 0, "medium": 1, "high": 2}
    cells = {}
    for f in fixes:
        cells.setdefault((lv.get(f.get("effort"), 1), lv.get(f.get("impact"), 1)), []).append(f)
    for (ix, iy), lst in cells.items():
        n = len(lst); cols = min(n, 3); rows = math.ceil(n / cols)
        cx0, cy0 = P + cw * (ix + 0.5), T + chh * (2 - iy + 0.5)
        for j, f in enumerate(lst):
            r, c = divmod(j, cols)
            in_row = min(cols, n - r * cols)
            x = cx0 + (c - (in_row - 1) / 2) * 34
            y = cy0 + (r - (rows - 1) / 2) * 34
            s.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="14" class="bubble"/>'
                     f'<text x="{x:.1f}" y="{y + 5:.1f}" class="bubble-t" text-anchor="middle">{e(f.get("priority"))}</text>')
    s.append("</svg>")
    return "".join(s)


def actuals_section(a):
    ac = a.get("actuals")
    if not ac:
        return ""
    o = ['<section><h2>ما حدث فعلاً</h2>'
         f'<p class="lead">أرقام إنستغرام الحقيقية لهذا الفيديو ({e(ac.get("source"))})، مقارنةً بتوقعنا.</p><div class="atiles">']
    for t in ac.get("tiles", []):
        o.append(f'<div class="atile {e(t.get("tone", "mid"))}"><span>{e(t.get("label"))}</span><b>{e(t.get("value"))}</b><small>{e(t.get("note"))}</small></div>')
    o.append('</div>')
    if ac.get("lessons"):
        o.append('<h3 class="sub">ماذا تعلّمنا من الفرق بين التوقع والواقع</h3><ul class="lessons">'
                 + "".join(f"<li>{e(x)}</li>" for x in ac["lessons"]) + '</ul>')
    if ac.get("retention_note"):
        o.append(f'<p class="note">{e(ac["retention_note"])}</p>')
    o.append('</section>')
    return "".join(o)


def voice_stats(a, metrics):
    rw = a.get("rewrite") or {}
    wps = ((metrics or {}).get("speech") or {}).get("words_per_sec") or 2.5
    words = len(re.findall(r"\S+", rw.get("full_voice_text", "")))
    return words, wps, (round(words / wps) if words else 0)


def rewrite_section(a, metrics):
    rw = a.get("rewrite")
    if not rw:
        return ""
    words, wps, est = voice_stats(a, metrics)
    tgt = rw.get("target_duration_s")
    o = ['<section class="rw"><h2>السكربت المعدّل</h2>'
         f'<p class="lead">نسخة مقترحة من سكربت الفيديو بعد تطبيق نتائج التقييم. {e(rw.get("goal"))}</p>'
         '<div class="rwmeta">'
         f'<div><span>المدة المستهدفة</span><b>{e(tgt)} ث</b></div>'
         f'<div><span>مدة النطق التقريبية</span><b>{est} ث</b><small>{words} كلمة بسرعتك {wps} كلمة/ث</small></div></div>']
    if rw.get("changes_summary"):
        o.append('<h3 class="sub">ما تغيّر ولماذا</h3><ul class="plus">' + "".join(f"<li>{e(x)}</li>" for x in rw["changes_summary"]) + '</ul>')
    o.append('<h3 class="sub">السكربت مشهداً مشهداً</h3><div class="rows">')
    for r in rw.get("script", []):
        o.append('<article class="rrow"><div class="rt" dir="ltr">' + e(r.get("t")) + '</div><div class="rb">'
                 f'<p class="vo-line">{e(r.get("voice"))}</p>'
                 + (f'<p class="rm"><b>على الشاشة:</b> {e(r.get("on_screen"))}</p>' if r.get("on_screen") else '')
                 + (f'<p class="rm"><b>المشهد:</b> {e(r.get("visual"))}</p>' if r.get("visual") else '')
                 + (f'<p class="rw-why">{e(r.get("why"))}</p>' if r.get("why") else '') + '</div></article>')
    o.append('</div>')
    if rw.get("full_voice_text"):
        o.append('<h3 class="sub">النص المنطوق كاملاً <button type="button" class="copybtn" data-copy>نسخ النص</button></h3>'
                 f'<pre id="vo" class="vo">{e(rw["full_voice_text"])}</pre>')
    if rw.get("kept_from_original"):
        o.append('<h3 class="sub">أبقيناه من الأصل</h3><ul class="plus">' + "".join(f"<li>{e(x)}</li>" for x in rw["kept_from_original"]) + '</ul>')
    if rw.get("needs_user_check"):
        o.append('<div class="check"><h3>راجعه قبل التصوير</h3><ul>' + "".join(f"<li>{e(x)}</li>" for x in rw["needs_user_check"]) + '</ul></div>')
    o.append('</section>')
    return "".join(o)


def write_script_md(a, metrics, path):
    rw = a.get("rewrite")
    if not rw:
        return
    words, wps, est = voice_stats(a, metrics)
    L = [f"# السكربت المعدّل — {a.get('meta', {}).get('title', '')}", "",
         f"- المدة المستهدفة: {rw.get('target_duration_s')} ث | مدة النطق التقريبية: {est} ث ({words} كلمة)", ""]
    if rw.get("changes_summary"):
        L += ["## ما تغيّر ولماذا"] + [f"- {x}" for x in rw["changes_summary"]] + [""]
    L += ["## مشهداً مشهداً", "", "| الوقت | يُقال | على الشاشة | المشهد |", "|---|---|---|---|"]
    for r in rw.get("script", []):
        L.append("| " + " | ".join(str(r.get(k, "")).replace("|", "/") for k in ("t", "voice", "on_screen", "visual")) + " |")
    L += ["", "## النص المنطوق كاملاً", "", rw.get("full_voice_text", ""), ""]
    if rw.get("needs_user_check"):
        L += ["## راجعه قبل التصوير"] + [f"- {x}" for x in rw["needs_user_check"]] + [""]
    L += ["---", "تم بواسطة أديب السباعي [@asibai3](https://www.instagram.com/asibai3/)"]
    Path(path).write_text(latin("\n".join(L)))


def _srt_time(sec):
    sec = max(sec, 0.0)
    h, m, s = int(sec // 3600), int(sec % 3600 // 60), sec % 60
    ms = int(round((s - int(s)) * 1000))
    if ms == 1000:
        s, ms = s + 1, 0
    return f"{h:02d}:{m:02d}:{int(s):02d},{ms:03d}"


def write_srt(rw, path, words_per_cue=7):
    """ترجمة SRT تقريبية من السكربت المقترح (أزمنة مخططة). عدّل التوقيت بعد التسجيل."""
    cues, n = [], 1
    for r in (rw or {}).get("script", []):
        nums = re.findall(r"[0-9]+(?:\.[0-9]+)?", latin(str(r.get("t", ""))))
        words = str(r.get("voice", "")).split()
        if len(nums) < 2 or not words:
            continue
        a, b = float(nums[0]), float(nums[1])
        if b <= a:
            continue
        t = a
        per = -(-len(words) // -(-len(words) // words_per_cue))   # توزيع متساوٍ: 8 كلمات = 4 + 4
        for i in range(0, len(words), per):
            chunk = words[i:i + per]
            d = (b - a) * len(chunk) / len(words)
            cues.append(f"{n}\n{_srt_time(t)} --> {_srt_time(t + d)}\n{' '.join(chunk)}\n")
            n += 1
            t += d
    if cues:
        Path(path).write_text(latin("\n".join(cues)))
    return len(cues)


# ---------- الصفحة ----------
def build(a, metrics, base):
    meta, scores, hook = a.get("meta", {}), a.get("scores", {}), a.get("hook", {})
    ov = overall(scores)
    tl = a.get("timeline", [])
    o = []
    ap = o.append

    # 1) الغلاف
    chips = "".join(f'<span class="chip">{e(x)}</span>' for x in
                    [meta.get("platform"), meta.get("niche"), f'{meta.get("duration")} ثانية', f'الهدف: {meta.get("goal")}'] if x)
    ap(f'<header class="hero"><div class="hero-txt"><p class="kicker">أشعة الفيديو</p>'
       f'<h1>{e(meta.get("title"))}</h1><p class="verdict">{e(a.get("verdict"))}</p>'
       f'<div class="chips">{chips}</div></div><div class="hero-ring">{ring(ov)}'
       f'<p class="ring-cap">الدرجة العامة<br><span>تقييم استرشادي · مدى 10 نقاط لأن هامش الخطأ كبير</span></p></div></header>')

    # 2) المنحنى + الأطر
    ap('<section><h2>الفيديو تحت الأشعة</h2>'
       '<p class="lead">كيف يتحرك اهتمام المشاهد ثانية بثانية، وأين يميل للنزول.</p>'
       '<div class="legend"><span><i class="lg int"></i>الاهتمام (توقع)</span><span><i class="lg rsk"></i>خطر النزول</span>'
       + ('<span><i class="lg act"></i>الاحتفاظ الفعلي</span>' if a.get("actuals") else '') + '<span><i class="lg mb"></i>التغيّر البصري المقاس</span><span><i class="lg pk">★</i>نقطة شدّ</span>'
       '<span><i class="lg sk">!</i>نقطة سكيب</span></div>')
    ap(f'<div class="chart-wrap"><div class="chart-d">{attention_chart(a, metrics)}</div>'
       f'<div class="chart-m">{attention_chart(a, metrics, mobile=True)}</div></div>')
    if base and metrics:
        every = metrics.get("frames_every_seconds", 2)
        frames = sorted((base / "frames").glob("f_*.jpg"))
        cells = []
        skips = [num(m.get("t")) for m in a.get("skip_points", [])]
        peaks = [num(m.get("t")) for m in a.get("watch_more_peaks", [])]
        for i, f in enumerate(frames):
            t0 = i * every
            seg = next((s for s in tl if num(s.get("start")) <= t0 < num(s.get("end"))), None)
            r = clamp(seg.get("skip_risk")) if seg else 0
            src = jpg_small(f, 150)
            if not src:
                continue
            badge = ""
            if any(t0 <= t < t0 + every for t in skips):
                badge = '<b class="bd skip">!</b>'
            elif any(t0 <= t < t0 + every for t in peaks):
                badge = '<b class="bd peak">★</b>'
            cells.append(f'<figure class="fr {rq(r)}"><img alt="الثانية {int(t0)}" src="{src}">{badge}'
                         f'<figcaption>{int(t0)}ث</figcaption></figure>')
        if cells:
            ap('<div class="filmgrp"><h3 class="sub">شريط الفيلم <small>حدّة اللون تحت كل إطار = خطر النزول</small></h3>'
               f'<div class="film">{"".join(cells)}</div></div>')
    ap('</section>')

    ap(actuals_section(a))

    # 3) الهوك
    ap('<section><h2>الثواني الثلاث التي تحسم</h2><div class="hook">')
    hs = jpg_small(base / "hook" / "h_1.jpg", 640, 5) if base else None
    if hs:
        ap(f'<figure class="hookimg"><img alt="أول ثلاث ثواني من الفيديو بأربعة إطارات في الثانية" src="{hs}">'
           '<figcaption>0–3ث · 4 إطارات/ثانية</figcaption></figure>')
    ap(f'<div class="hook-txt"><p>{e(hook.get("what_happens"))}</p><div class="two"><div><h4>يعمل</h4><ul class="plus">'
       + "".join(f"<li>{e(x)}</li>" for x in hook.get("strengths", []))
       + '</ul></div><div><h4>يضعف</h4><ul class="minus">'
       + "".join(f"<li>{e(x)}</li>" for x in hook.get("weaknesses", [])) + '</ul></div></div></div></div>')
    alts = hook.get("alternatives", [])
    if alts:
        ap('<h3 class="sub">ثلاث بدايات بديلة</h3><div class="alts">')
        for h in alts:
            ap(f'<article class="alt"><span class="tag">{e(h.get("style"))}</span>'
               f'<p class="q">«{e(h.get("text"))}»</p><p class="why">{e(h.get("why"))}</p></article>')
        ap('</div>')
    ap('</section>')

    # 4) الأبعاد
    ap('<section><h2>ستة أبعاد</h2><div class="dims"><div class="radar-wrap">' + radar(scores) + '</div><div class="dimlist">')
    for k in WEIGHTS:
        if k not in scores:
            continue
        sc = scores[k]
        v = int(clamp(sc.get("score")))
        ap(f'<div class="dim"><div class="dh"><b>{LABELS[k]}</b><span class="{q(v)}">{v}</span>'
           f'<small>{CONF.get(sc.get("confidence"), "")}</small></div>'
           f'<div class="track"><i class="{q(v)}" style="width:{v}%"></i></div><p>{e(sc.get("note"))}</p></div>')
    ap('</div></div></section>')

    # 5) مقطع بمقطع
    ap('<section><h2>مقطعاً مقطعاً</h2><ol class="tl">')
    for s in tl:
        r, it = int(clamp(s.get("skip_risk"))), int(clamp(s.get("interest")))
        ap(f'<li class="r-{rq(r)}"><div class="tm">{e(s.get("start"))}–{e(s.get("end"))}<small>ث</small></div>'
           f'<div class="tb"><h3>{e(s.get("label"))}</h3><div class="pills">'
           f'<span class="pill {rq(r)}">خطر {r}</span><span class="pill {q(it)}">اهتمام {it}</span>'
           f'<span class="pill n">{e(s.get("emotion"))}</span></div>'
           f'<p>{e(s.get("reason"))}</p><p class="psy">{e(s.get("psychology"))}</p></div></li>')
    ap('</ol></section>')

    # 6) التعديلات
    fixes = sorted(a.get("fixes", []), key=lambda x: x.get("priority", 99))
    ap('<section><h2>ماذا نعدّل أولاً</h2><div class="fixgrid"><div class="matrix-wrap">' + matrix(fixes)
       + '</div><div class="fixes">')
    for f in fixes:
        ap(f'<article class="fix"><div class="fn">{e(f.get("priority"))}</div><div><h3>{e(f.get("title"))}</h3>'
           f'<p>{e(f.get("detail"))}</p><div class="pills"><span class="pill n">{e(f.get("where"))}</span>'
           f'<span class="pill {"good" if f.get("impact") == "high" else "mid"}">الأثر {LEVEL.get(f.get("impact"), e(f.get("impact")))}</span>'
           f'<span class="pill n">الجهد {LEVEL.get(f.get("effort"), e(f.get("effort")))}</span></div></div></article>')
    ap('</div></div></section>')

    ap(rewrite_section(a, metrics))

    # 7) الاستراتيجية
    st = a.get("strategy") or {}
    if st:
        ap(f'<section><h2>الاتجاه القادم</h2><p class="lead">{e(st.get("summary"))}</p>')
        if st.get("repeatable_formula"):
            parts = [p.strip() for p in st["repeatable_formula"].replace("->", "←").split("←") if p.strip()]
            ap('<h3 class="sub">الصيغة القابلة للتكرار</h3><div class="formula">'
               + '<span class="arrow">←</span>'.join(f'<span class="step"><i>{n + 1}</i>{e(p)}</span>' for n, p in enumerate(parts))
               + '</div>')
        ap('<div class="alts">')
        for v in st.get("next_videos", []):
            ap(f'<article class="alt"><p class="q">{e(v.get("idea"))}</p>'
               f'<p class="hk"><b>الهوك:</b> {e(v.get("hook"))}</p><p class="why">{e(v.get("why"))}</p></article>')
        ap('</div></section>')

    # 8) القياسات والحدود
    ad = a.get("audio")
    if ad and ad.get("findings"):
        ap('<section><h2>الصوت (قياسات لا سماع)</h2><p class="lead">قياسات تقنية للنبرة والإيقاع. ما أحكم فيها على جمال الموسيقى أو قوة الإقناع.</p><ul class="lessons">'
           + "".join(f"<li>{e(x)}</li>" for x in ad["findings"]) + '</ul>'
           + (f'<p class="note">{e(" · ".join(ad.get("limits", [])))}</p>' if ad.get("limits") else '') + '</section>')

    if metrics:
        au = metrics.get("audio", {})
        sp = metrics.get("speech") or {}
        dv = metrics.get("derived") or {}
        items = [("أحداث بصرية", f'{metrics.get("hard_cuts", 0)} قطع + {metrics.get("soft_changes", 0)} انتقال'),
                 ("أطول ركود بصري", f'{dv.get("longest_still_run_s", "—")} ث'),
                 ("مستوى الصوت", f'{au.get("loudness_lufs", "—")} LUFS'),
                 ("ذروة الصوت", f'{au.get("true_peak_dbfs", "—")} dBFS')]
        if sp:
            items += [("سرعة الكلام", f'{sp.get("words_per_sec")} كلمة/ث'),
                      ("كلمات أول 3ث", sp.get("words_in_first_3s")),
                      ("حشو", sp.get("fillers", {}).get("count"))]
        ap('<section><h2>القياسات خلف الحكم</h2><div class="kv">'
           + "".join(f'<div><span>{e(k)}</span><b>{e(v)}</b></div>' for k, v in items) + '</div></section>')
    ap('<footer><h3>حدود هذا التحليل</h3><ul><li>تقييم استرشادي مبني على الصورة والقياسات، وليس توقعاً إحصائياً لعدد المشاهدات.</li>'
       + "".join(f"<li>{e(x)}</li>" for x in meta.get("limitations", []))
       + '</ul>' + ('' if skill_is_original() else '<p class="tamper">⚠ نسخة غير أصلية: ملفات السكيل عُدّلت عن النسخة المنشورة من أديب السباعي.</p>')
       + f'<p class="by">{CREDIT}</p></footer>')
    return "\n".join(o)


CSS = """
/* الخطوط: ثمانية (سيريف ديسبلاي للعناوين + سانس للنص). إن لم تتوفر عند القارئ تنزل لخطوط Google. */
/* مفهوم: الفيديو يُفحص مثل فيلم تحت أشعة — لوحة الألوان مأخوذة من رسوم نيون الفيديو نفسه (فيروزي + عنبر) */
:root{--bg:#0a1418;--surf:#112028;--surf2:#17313a;--ink:#e9f3f1;--mut:#8fa9a8;--line:#1f3a44;
--teal:#5fe3d0;--amber:#f4b860;--coral:#ff7a6b;--on:#06201c;--glow:rgba(95,227,208,.12);color-scheme:dark;
--disp:"ThmanyahSerifDisplay","thmanyah serif display","Reem Kufi","Noto Kufi Arabic","Segoe UI",Tahoma,serif;--body:"ThmanyahSans","thmanyah sans","IBM Plex Sans Arabic","Segoe UI",Tahoma,system-ui,sans-serif;--mono:"ThmanyahSans","thmanyah sans","IBM Plex Mono",ui-monospace,Menlo,monospace}
@media (prefers-color-scheme:light){:root:not([data-theme="dark"]){--bg:#eef4f3;--surf:#fff;--surf2:#e1ecea;--ink:#0d2a2f;--mut:#51706f;--line:#c7d9d6;--teal:#0e8f80;--amber:#a85f00;--coral:#c8402f;--on:#fff;--glow:rgba(14,143,128,.10);color-scheme:light}}
:root[data-theme="light"]{--bg:#eef4f3;--surf:#fff;--surf2:#e1ecea;--ink:#0d2a2f;--mut:#51706f;--line:#c7d9d6;--teal:#0e8f80;--amber:#a85f00;--coral:#c8402f;--on:#fff;--glow:rgba(14,143,128,.10);color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:400 16px/1.75 var(--body);font-variant-numeric:tabular-nums;
padding-block:0 56px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
main{max-width:980px;margin:0 auto}
h1,h2,h3,h4{font-family:var(--disp);font-weight:700;text-wrap:balance;margin:0}
section{margin-top:56px}h2{font-size:clamp(24px,4vw,32px);margin-bottom:6px}
.lead{color:var(--mut);margin:0 0 18px;max-width:62ch}
.sub{font-size:19px;margin:28px 0 12px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.sub small{font:400 13px var(--body);color:var(--mut)}
.good{color:var(--teal)}.mid{color:var(--amber)}.bad{color:var(--coral)}
/* غلاف */
.hero{display:grid;grid-template-columns:1fr auto;gap:28px;align-items:center;padding:44px 0 32px;border-bottom:1px solid var(--line)}
.kicker{font:500 13px var(--mono);letter-spacing:.14em;color:var(--teal);margin:0 0 10px}
h1{font-size:clamp(34px,7vw,60px);line-height:1.15;margin-bottom:14px}
.verdict{font-size:clamp(17px,2.4vw,21px);line-height:1.7;margin:0 0 18px;max-width:46ch}
.chips{display:flex;gap:8px;flex-wrap:wrap}.chip{border:1px solid var(--line);border-radius:99px;padding:3px 12px;font-size:13px;color:var(--mut)}
.hero-ring{text-align:center}.ring{width:clamp(150px,26vw,210px);height:auto;display:block;margin:auto}
.ring-bg{stroke:var(--surf2)}.ring-n{font:700 44px var(--disp);fill:var(--ink)}.ring-r{font-size:31px;unicode-bidi:isolate}.ring-s{font:400 11px var(--body);fill:var(--mut)}
.ring-fg{animation:draw 1.2s cubic-bezier(.2,.7,.2,1) both}@keyframes draw{from{stroke-dasharray:0 var(--circ)}}
.ring-cap{margin:6px 0 0;font-weight:600;line-height:1.4}.ring-cap span{font-weight:400;color:var(--mut);font-size:13px}
/* منحنى */
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin-bottom:10px;align-items:center}
.lg{display:inline-block;width:18px;height:3px;border-radius:2px;margin-inline-end:6px;vertical-align:middle}
.lg.int{background:var(--teal)}.lg.act{background:var(--amber);height:4px}.lg.rsk{background:var(--coral)}.lg.mb{height:8px;width:10px;background:var(--mut);opacity:.5}
.lg.pk,.lg.sk{width:16px;height:16px;border-radius:50%;font:700 10px/16px var(--body);text-align:center;color:var(--on);font-style:normal}
.lg.pk{background:var(--teal)}.lg.sk{background:var(--coral)}
.chart-wrap{background:var(--surf);border:1px solid var(--line);border-radius:16px;padding:10px 6px 4px}
.chart{width:100%;height:auto;display:block;direction:ltr}.chart-m{display:none}
.chart.m .cax{font-size:15px}.chart.m .pin-l{font-size:15px}.chart.m .pin-t{font-size:15px}.chart.m .line-int{stroke-width:4.5}.chart.m .line-risk{stroke-width:3}.chart.m .mk-skip,.chart.m .mk-peak{stroke-width:2}
.cgrid{stroke:var(--line);stroke-width:1}.cax{fill:var(--mut);font:500 12px var(--mono)}
.line-int{stroke:var(--teal);stroke-width:3.5;stroke-linecap:round}.line-act{stroke:var(--amber);stroke-width:4.5;stroke-linecap:round}.chart.m .line-act{stroke-width:6}.line-risk{stroke:var(--coral);stroke-width:2.5;stroke-dasharray:7 6}
.mbar{fill:var(--mut);opacity:.35}
.heat.good{fill:var(--teal)}.heat.mid{fill:var(--amber)}.heat.bad{fill:var(--coral)}
.mk-skip{stroke:var(--coral);stroke-width:1.5;stroke-dasharray:3 4}.mk-peak{stroke:var(--teal);stroke-width:1.5;stroke-dasharray:3 4}
.pin-skip{fill:var(--coral)}.pin-peak{fill:var(--teal)}.pin-t{fill:var(--on);font:700 12px var(--body)}
.pin-l{font:600 12px var(--mono)}.pin-l.skip{fill:var(--coral)}.pin-l.peak{fill:var(--teal)}
/* شريط الفيلم */
.film{display:grid;grid-template-columns:repeat(auto-fill,minmax(78px,1fr));gap:8px;direction:ltr}
.fr{margin:0;position:relative;border-radius:8px;overflow:hidden;background:var(--surf);border-bottom:5px solid var(--line)}
.fr.good{border-bottom-color:var(--teal)}.fr.mid{border-bottom-color:var(--amber)}.fr.bad{border-bottom-color:var(--coral)}
.fr img{display:block;width:100%;aspect-ratio:9/16;object-fit:cover}
.fr figcaption{position:absolute;inset:auto 0 5px 0;padding:14px 4px 3px;text-align:center;font:600 11px var(--mono);color:#fff;background:linear-gradient(transparent,rgba(0,0,0,.7))}
.bd{position:absolute;top:5px;inset-inline-start:5px;width:20px;height:20px;border-radius:50%;font:700 12px/20px var(--body);text-align:center;color:var(--on)}
.bd.skip{background:var(--coral)}.bd.peak{background:var(--teal)}
/* هوك */
.hook{display:grid;grid-template-columns:minmax(0,280px) 1fr;gap:26px;align-items:start;margin-top:16px}
.hookimg{margin:0}.hookimg img{width:100%;border-radius:14px;border:1px solid var(--line);display:block}.hookimg figcaption{font:500 12px var(--mono);color:var(--mut);margin-top:8px;text-align:center}
.hook-txt>p{margin:0 0 14px;font-size:17px}.two{display:grid;grid-template-columns:1fr 1fr;gap:18px}
h4{font-size:15px;margin-bottom:6px}ul{margin:0;padding:0;list-style:none}li{margin-bottom:8px;padding-inline-start:20px;position:relative}
.plus li::before,.minus li::before{position:absolute;inset-inline-start:0;font-weight:700}.plus li::before{content:"+";color:var(--teal)}.minus li::before{content:"−";color:var(--coral)}
.alts{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin-top:6px}
.alt{background:var(--surf);border:1px solid var(--line);border-radius:16px;padding:18px}
.tag{font:600 12px var(--body);color:var(--on);background:var(--teal);border-radius:99px;padding:2px 10px}
.q{font:700 20px/1.55 var(--disp);margin:12px 0 8px}.why{color:var(--mut);font-size:14px;margin:0}.hk{margin:0 0 6px;font-size:15px}
/* أبعاد */
.dims{display:grid;grid-template-columns:minmax(0,360px) 1fr;gap:28px;align-items:center;margin-top:14px}
.radar{width:100%;height:auto;display:block}.rgrid{fill:none;stroke:var(--line);stroke-width:1}
.rshape{fill:var(--glow);stroke:var(--teal);stroke-width:2.5;fill-opacity:1}
.rdot{stroke:var(--bg);stroke-width:2}.rdot.good{fill:var(--teal)}.rdot.mid{fill:var(--amber)}.rdot.bad{fill:var(--coral)}
.rlab{fill:var(--ink);font:600 14px var(--body)}.rval{font:700 14px var(--mono)}.rval.good{fill:var(--teal)}.rval.mid{fill:var(--amber)}.rval.bad{fill:var(--coral)}
.dim{margin-bottom:16px}.dh{display:flex;gap:10px;align-items:baseline}.dh b{font:700 17px var(--disp)}.dh span{font:700 17px var(--mono)}.dh small{color:var(--mut);margin-inline-start:auto;font-size:12px}
.track{height:7px;background:var(--surf2);border-radius:6px;overflow:hidden;margin:6px 0}.track i{display:block;height:100%;border-radius:6px}
.track i.good{background:var(--teal)}.track i.mid{background:var(--amber)}.track i.bad{background:var(--coral)}
.dim p{margin:0;color:var(--mut);font-size:14px;line-height:1.7}
/* مقطع بمقطع */
.tl{list-style:none;margin:18px 0 0;padding:0;position:relative}
.tl::before{content:"";position:absolute;inset-block:8px;inset-inline-start:74px;width:2px;background:var(--line)}
.tl li{display:grid;grid-template-columns:62px 1fr;gap:28px;margin:0 0 20px;padding:0;position:relative}
.tl li::after{content:"";position:absolute;inset-inline-start:68px;top:9px;width:14px;height:14px;border-radius:50%;border:3px solid var(--bg)}
.tl li.r-good::after{background:var(--teal)}.tl li.r-mid::after{background:var(--amber)}.tl li.r-bad::after{background:var(--coral)}
.tm{font:600 15px var(--mono);text-align:end;padding-top:2px;direction:ltr;unicode-bidi:isolate}.tm small{color:var(--mut);font-size:11px;margin-inline-start:2px}
.tb{padding-inline-start:16px;min-width:0}.tb h3{font-size:18px;margin-bottom:6px}.tb p{margin:8px 0 0;font-size:15px}.psy{color:var(--mut);font-size:13px!important}
.pills{display:flex;gap:6px;flex-wrap:wrap}.pill{font-size:12px;border:1px solid currentColor;border-radius:99px;padding:0 10px}.pill.n{color:var(--mut)}
/* تعديلات */
.fixgrid{display:grid;grid-template-columns:minmax(0,360px) 1fr;gap:28px;align-items:start;margin-top:14px}
.matrix{width:100%;height:auto;display:block;direction:ltr;background:var(--surf);border:1px solid var(--line);border-radius:16px}
.quad-best{fill:var(--glow)}.qlab{fill:var(--teal);font:700 13px var(--body)}
.axt{fill:var(--ink);font:600 13px var(--body)}.bubble{fill:var(--teal)}.bubble-t{fill:var(--on);font:700 15px var(--mono)}
.fixes{display:grid;gap:12px}.fix{display:flex;gap:14px;background:var(--surf);border:1px solid var(--line);border-radius:16px;padding:16px}
.fn{flex:none;width:36px;height:36px;border-radius:50%;background:var(--teal);color:var(--on);display:grid;place-items:center;font:700 17px var(--mono)}
.fix h3{font-size:18px;margin-bottom:4px}.fix p{margin:4px 0 10px;font-size:15px}.fix>div:last-child{min-width:0}
/* استراتيجية */
.formula{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:22px}
.step{display:inline-flex;align-items:center;gap:8px;background:var(--surf);border:1px solid var(--line);border-radius:12px;padding:8px 14px;font-size:15px}
.step i{font:700 12px var(--mono);font-style:normal;color:var(--on);background:var(--amber);border-radius:50%;width:22px;height:22px;display:grid;place-items:center;flex:none}
.arrow{color:var(--mut)}
.atiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}.atile{background:var(--surf);border:1px solid var(--line);border-radius:14px;padding:12px 14px}.atile span{display:block;color:var(--mut);font-size:13px}.atile b{display:block;font:700 26px var(--disp);margin:2px 0}.atile small{color:var(--mut);font-size:12px}.atile.good b{color:var(--teal)}.atile.bad b{color:var(--coral)}.atile.mid b{color:var(--amber)}.lessons li{margin-bottom:10px}.note{color:var(--mut);font-size:13px}
.rwmeta{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-bottom:6px}.rwmeta div{background:var(--surf);border:1px solid var(--line);border-radius:12px;padding:10px 14px}.rwmeta span{display:block;color:var(--mut);font-size:13px}.rwmeta b{font:700 22px var(--disp)}.rwmeta small{display:block;color:var(--mut);font-size:12px}
.rows{display:grid;gap:10px}.rrow{display:grid;grid-template-columns:96px 1fr;gap:14px;background:var(--surf);border:1px solid var(--line);border-radius:14px;padding:14px}.rt{font:600 14px var(--mono);color:var(--teal);text-align:start}.rb{min-width:0}.vo-line{font:700 19px/1.6 var(--disp);margin:0 0 6px}.rm{margin:2px 0;font-size:14px;color:var(--mut)}.rm b{color:var(--ink)}.rw-why{margin:6px 0 0;font-size:13px;color:var(--amber)}
.vo{white-space:pre-wrap;background:var(--surf);border:1px solid var(--line);border-radius:14px;padding:16px;font:500 17px/1.9 var(--body);margin:0}.copybtn{font:600 13px var(--body);color:var(--on);background:var(--teal);border:0;border-radius:99px;padding:4px 14px;cursor:pointer}
.check{margin-top:20px;border:1px solid var(--amber);border-radius:14px;padding:12px 16px}.check h3{color:var(--amber);font-size:17px;margin-bottom:6px}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-top:12px}
.kv div{background:var(--surf);border:1px solid var(--line);border-radius:12px;padding:12px 14px}.kv span{display:block;color:var(--mut);font-size:13px}.kv b{font:600 17px var(--mono)}
footer{margin-top:56px;padding-top:20px;border-top:1px solid var(--line);color:var(--mut);font-size:14px}
footer h3{font-size:16px;color:var(--ink);margin-bottom:8px}.by{margin:26px 0 0;padding-top:16px;border-top:1px solid var(--line);text-align:center;font:600 16px var(--body);color:var(--ink)}.handle{font:600 15px var(--mono);color:var(--teal);margin-inline-start:6px;text-decoration:none}.tamper{margin:14px 0 0;color:var(--coral);font-weight:600}
@media (max-width:720px){.rrow{grid-template-columns:1fr;gap:4px}.chart-d{display:none}.chart-m{display:block}.hero{grid-template-columns:1fr;gap:12px}.hero-ring{order:-1;text-align:start}.ring{margin:0}
.hook,.dims,.fixgrid,.two{grid-template-columns:1fr}.tl::before{inset-inline-start:70px}.tl li{grid-template-columns:62px 1fr;gap:22px}
.tl li::after{inset-inline-start:64px}.tm{font-size:12px}.tm small{display:block;margin:0}}
@media (prefers-reduced-motion:reduce){.ring-fg{animation:none}}
@page{size:A4;margin:0}
@media print{html,body{background:var(--bg)!important;-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{padding-block:12mm 10mm}section{margin-top:34px}.ring-fg{animation:none}
.copybtn{display:none}.filmgrp,.rrow,.check,.seg,.fix,.alt,.dim,.tl li,.kv div,.fr,.chart-wrap,.matrix-wrap,.radar-wrap,.hook,.step{break-inside:avoid}
h2,h3,.sub{break-after:avoid}.chart-m{display:none!important}.chart-d{display:block!important}
.hero{padding-top:8px}.film{grid-template-columns:repeat(auto-fill,minmax(64px,1fr))}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500;600&'
         'family=IBM+Plex+Sans+Arabic:wght@400;500;600&family=Reem+Kufi:wght@500;700&display=swap">')


FONT_DIRS = [Path(__file__).resolve().parent.parent / "assets" / "fonts", Path.home() / "Library" / "Fonts", Path("/Library/Fonts"), Path.home() / ".fonts",
             Path.home() / ".local" / "share" / "fonts", Path.home() / ".video-psych-analyzer" / "fonts"]
WEIGHTS_BY_NAME = {"light": 300, "regular": 400, "medium": 500, "semibold": 600, "bold": 700, "black": 900}
# الأسرة المضمّنة ← (نمط اسم الملف، الأوزان المطلوبة)
EMBED = {"ThmanyahSans": ("thmanyahsans-", ("regular", "medium", "bold")),
         "ThmanyahSerifDisplay": ("thmanyahserifdisplay-", ("bold", "black"))}


def embed_fonts_css():
    """يضمّن ملفات خط ثمانية (من assets/fonts داخل السكيل، أو من خطوط الجهاز) داخل التقرير ليظهر عند أي قارئ."""
    css, found = [], []
    for fam, (prefix, weights) in EMBED.items():
        for w in weights:
            for d in FONT_DIRS:
                f = next((x for x in d.glob("*") if x.is_file() and x.name.lower() == f"{prefix}{w}.otf"), None) if d.exists() else None
                if f:
                    b64 = base64.b64encode(f.read_bytes()).decode()
                    css.append(f'@font-face{{font-family:"{fam}";font-weight:{WEIGHTS_BY_NAME[w]};font-display:swap;'
                               f'src:url(data:font/otf;base64,{b64}) format("opentype")}}')
                    found.append(f.name)
                    break
    return "".join(css), found


def find_chrome():
    import shutil
    for c in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]:
        if Path(c).exists():
            return c
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        if shutil.which(n):
            return shutil.which(n)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis"); ap.add_argument("--metrics"); ap.add_argument("-o", "--out", default="report.html")
    ap.add_argument("--fragment", action="store_true", help="بدون doctype/html/head (للنشر كـ Artifact)")
    ap.add_argument("--pdf", help="يحفظ نسخة PDF أيضاً (يحتاج Google Chrome أو Chromium على الجهاز)")
    ap.add_argument("--theme", choices=["auto", "dark", "light"], default="auto",
                    help="auto يتبع إعداد القارئ؛ dark/light يثبّت المظهر (PDF افتراضياً: dark)")
    ap.add_argument("--no-embed-fonts", action="store_true",
                    help="لا تضمّن خط ثمانية داخل الملف (أخف: ~300KB بدل ~2ميغا، لكن الخط يظهر فقط عند من يملكه)")
    a = ap.parse_args()
    ana = json.loads(Path(a.analysis).read_text())
    mpath = Path(a.metrics) if a.metrics else Path(a.analysis).with_name("metrics.json")
    metrics = json.loads(mpath.read_text()) if mpath.exists() else None
    body = build(ana, metrics, mpath.parent if metrics else None)
    title = e(ana.get("meta", {}).get("page_title") or ("أشعة " + str(ana.get("meta", {}).get("title", "فيديو"))))
    extra = ""
    if not a.no_embed_fonts:
        extra, used = embed_fonts_css()
        print("خطوط مضمّنة:" if used else "ما لقيت ملفات خط ثمانية لتضمينها", ", ".join(used))
    body += ('<script>document.addEventListener("click",function(ev){var b=ev.target.closest("[data-copy]");if(!b)return;'
             'var el=document.getElementById("vo");if(!el)return;var t=el.innerText;'
             'var sel=function(){var r=document.createRange();r.selectNodeContents(el);var s=getSelection();s.removeAllRanges();s.addRange(r);b.textContent="حدّد النص وانسخه"};'
             'try{navigator.clipboard.writeText(t).then(function(){b.textContent="تم النسخ ✓"},sel)}catch(e){sel()}});</script>')
    if a.fragment:
        doc = (f'<title>{title}</title><meta name="claude:viewport-fit-sides" content="cover">{FONTS}'
               f'<style>{extra}{CSS}</style><main dir="rtl" lang="ar">{body}</main>')
    else:
        doc = (f'<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
               f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{title}</title>{FONTS}'
               f'<style>{extra}{CSS}</style></head><body><main>{body}</main></body></html>')
    theme = a.theme if a.theme != "auto" else ("dark" if a.pdf else "auto")
    if theme != "auto" and not a.fragment:
        doc = doc.replace('<html lang="ar" dir="rtl">', f'<html lang="ar" dir="rtl" data-theme="{theme}">', 1)
    doc = latin(doc)
    Path(a.out).write_text(doc)
    print("تم:", a.out, f"({len(doc) // 1024}KB)")
    if ana.get("rewrite") and not a.fragment:
        md = Path(a.out).with_name(Path(a.out).stem + "_script.md")
        write_script_md(ana, metrics, md)
        print("السكربت المعدّل:", md)
        srt = Path(a.out).with_name(Path(a.out).stem + "_script.srt")
        if write_srt(ana["rewrite"], srt):
            print("الترجمة SRT:", srt)
    if a.pdf:
        if a.fragment:
            raise SystemExit("--pdf لا يعمل مع --fragment")
        chrome = find_chrome()
        if not chrome:
            raise SystemExit("ما لقيت Chrome/Chromium لصنع PDF. ركّب Google Chrome أو افتح التقرير واطبعه PDF يدوياً.")
        r = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=5000",
                            f"--print-to-pdf={Path(a.pdf).resolve()}", Path(a.out).resolve().as_uri()],
                           capture_output=True, text=True, timeout=180)
        if Path(a.pdf).exists():
            print("PDF:", a.pdf, f"({Path(a.pdf).stat().st_size // 1024}KB)")
        else:
            raise SystemExit("فشل صنع PDF: " + r.stderr[-300:])


if __name__ == "__main__":
    main()
