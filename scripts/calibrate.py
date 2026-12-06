#!/usr/bin/env python3
"""calibrate.py — سجل معايرة شخصي: يقارن توقع السكيل بأرقام إنستغرام الفعلية ويحسب دقته.

الأوامر:
  add     أضف ريل نُشر (درجة الهوك المتوقعة قبل الأرقام + أرقامه الفعلية)
  report  جدول + ارتباط التوقع بالواقع + خطأ التوقع
  predict توقع تخطّي ريل جديد من درجة هوكه (يحتاج 5 ريلات على الأقل)

مثال:
  python3 calibrate.py add --analysis analysis.json --predicted-hook 85
  python3 calibrate.py add --name "ريل س" --duration 40 --predicted-hook 70 --skip-rate 45 --avg-watch 14 --views 30000 --typical-views 45000
  python3 calibrate.py report
  python3 calibrate.py predict --hook 65

السجل يُحفظ عندك فقط: ~/.video-psych-analyzer/calibration.json (أو --log مسار). لا يُرسل لأي مكان.
مهم: --predicted-hook هي الدرجة اللي توقعتها **قبل** ما ترى أرقام الريل، وإلا ما تنفع للمعايرة.
بدون مكتبات خارجية.
"""
import argparse, json, math, re, sys
from pathlib import Path

_L = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_print = print


def print(*args, **kw):  # الأرقام دائماً 123
    _print(*[str(x).translate(_L) for x in args], **kw)


DEFAULT_LOG = Path.home() / ".video-psych-analyzer" / "calibration.json"


def load(path):
    p = Path(path)
    if not p.exists():
        return {"entries": []}
    try:
        return json.loads(p.read_text())
    except ValueError:
        sys.exit(f"ملف السجل تالف: {p}")


def save(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def parse_count(v):
    """يحوّل '~45K' أو '1.2M' أو '4,780' إلى رقم."""
    if v is None or isinstance(v, (int, float)):
        return v
    s = re.sub(r"[~,\s]", "", str(v)).upper()
    m = re.match(r"^([0-9.]+)([KM]?)$", s)
    if not m:
        return None
    return float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(2)]


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def linfit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    res = [y - (a + b * x) for x, y in zip(xs, ys)]
    sd = math.sqrt(sum(r * r for r in res) / max(n - 2, 1))
    return a, b, sd


def loo_mae(xs, ys):
    errs = []
    for i in range(len(xs)):
        tx, ty = xs[:i] + xs[i + 1:], ys[:i] + ys[i + 1:]
        f = linfit(tx, ty) if len(tx) >= 3 else None
        if f:
            errs.append(abs(ys[i] - (f[0] + f[1] * xs[i])))
    return sum(errs) / len(errs) if errs else None


def cmd_add(a):
    d = load(a.log)
    e = {}
    if a.analysis:
        an = json.loads(Path(a.analysis).read_text())
        ac = an.get("actuals") or {}
        e["name"] = an.get("meta", {}).get("title")
        e["duration_s"] = an.get("meta", {}).get("duration")
        e["time_to_payload_s"] = (an.get("hook") or {}).get("time_to_payload_s")
        e["skip_rate_pct"] = ac.get("skip_rate_pct")
        e["avg_watch_s"] = ac.get("avg_watch_s")
        e["views"] = parse_count(ac.get("views"))
        e["typical_views"] = parse_count(ac.get("typical_views"))
    for k, v in (("name", a.name), ("duration_s", a.duration), ("predicted_hook", a.predicted_hook),
                 ("skip_rate_pct", a.skip_rate), ("avg_watch_s", a.avg_watch), ("views", a.views),
                 ("typical_views", a.typical_views), ("time_to_payload_s", a.time_to_payload)):
        if v is not None:
            e[k] = parse_count(v) if k in ("views", "typical_views") else v
    if e.get("predicted_hook") is None or e.get("skip_rate_pct") is None:
        sys.exit("لازم: --predicted-hook (درجتك قبل الأرقام) و--skip-rate (نسبة التخطّي الفعلية %).")
    if e.get("name"):
        e["name"] = str(e["name"]).translate(_L)
    e["added"] = __import__("datetime").date.today().isoformat()
    d["entries"].append(e)
    save(a.log, d)
    print(f"أضفت «{e.get('name')}». عدد الريلات بالسجل: {len(d['entries'])}")
    if len(d["entries"]) < 5:
        print(f"عينة قليلة: نحتاج 5 على الأقل (باقي {5 - len(d['entries'])}) قبل ما نعتمد على التوقع.")


def cmd_report(a):
    ents = load(a.log)["entries"]
    if not ents:
        sys.exit("السجل فاضي. استخدم add أول.")
    print(f"{'الريل':<22}{'هوك متوقع':>10}{'تخطّي فعلي':>12}{'متوسط مشاهدة':>14}{'مشاهدات/معتاد':>15}")
    for e in ents:
        ratio = f"{e['views'] / e['typical_views']:.0%}" if e.get("views") and e.get("typical_views") else "—"
        print(f"{str(e.get('name'))[:20]:<22}{e['predicted_hook']:>10}{e['skip_rate_pct']:>11}%"
              f"{(str(e.get('avg_watch_s')) + ' ث') if e.get('avg_watch_s') is not None else '—':>14}{ratio:>15}")
    n = len(ents)
    print(f"\nالعدد: {n}")
    xs = [e["predicted_hook"] for e in ents]
    ys = [e["skip_rate_pct"] for e in ents]
    r = pearson(xs, ys)
    if r is None:
        print("الارتباط: نحتاج 3 ريلات على الأقل (وبقيم مختلفة).")
        return
    print(f"ارتباط (الهوك المتوقع ↔ التخطّي الفعلي): r = {r:+.2f}")
    if r <= -0.6:
        print("  قراءة: كل ما ارتفع الهوك المتوقع قلّ التخطّي الفعلي. التوقع مفيد (لكن العينة صغيرة؟ انتبه).")
    elif r < -0.3:
        print("  قراءة: ارتباط ضعيف بالاتجاه الصحيح. لا تعتمد عليه وحده.")
    else:
        print("  قراءة: لا يوجد ارتباط مفيد. درجة الهوك الحالية ما تتنبأ بالتخطّي عندك. لا تعتمد عليها.")
    pay = [(e["time_to_payload_s"], e["skip_rate_pct"]) for e in ents if e.get("time_to_payload_s") is not None]
    if len(pay) >= 3:
        rp = pearson([p[0] for p in pay], [p[1] for p in pay])
        if rp is not None:
            print(f"ارتباط (زمن وصول الحمولة ↔ التخطّي): r = {rp:+.2f}  ({len(pay)} ريلات)  "
                  + ("← تأخّر الحمولة يرفع التخطّي." if rp > 0.5 else "← لا نمط واضح."))
    if n >= 5:
        f = linfit(xs, ys)
        mae = loo_mae(xs, ys)
        if f:
            print(f"معادلة التقدير: تخطّي ≈ {f[0]:.1f} + ({f[1]:+.2f} × الهوك)   |   انحراف ±{f[2]:.1f}%")
        if mae is not None:
            print(f"خطأ التوقع (اترك واحداً خارجاً): ±{mae:.1f}% بالمتوسط")
    else:
        print(f"المعادلة والخطأ تظهر عند 5 ريلات (الآن {n}).")


def cmd_predict(a):
    ents = load(a.log)["entries"]
    if len(ents) < 5:
        sys.exit(f"عينة قليلة ({len(ents)}). نحتاج 5 ريلات على الأقل قبل ما أعطيك توقع.")
    f = linfit([e["predicted_hook"] for e in ents], [e["skip_rate_pct"] for e in ents])
    if not f:
        sys.exit("ما أقدر أحسب (كل الدرجات متساوية).")
    est = max(0.0, min(100.0, f[0] + f[1] * a.hook))
    print(f"التخطّي المتوقع لهوك {a.hook}: حوالي {est:.0f}% (±{f[2]:.0f}% تقريباً)")
    print(f"مبني على {len(ents)} ريلات من حسابك. تقدير، مو ضمان.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", default=str(DEFAULT_LOG), help="مسار سجل المعايرة")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add")
    s.add_argument("--analysis"); s.add_argument("--name")
    s.add_argument("--duration", type=float); s.add_argument("--predicted-hook", type=float, dest="predicted_hook")
    s.add_argument("--skip-rate", type=float, dest="skip_rate"); s.add_argument("--avg-watch", type=float, dest="avg_watch")
    s.add_argument("--views"); s.add_argument("--typical-views", dest="typical_views")
    s.add_argument("--time-to-payload", type=float, dest="time_to_payload")
    sub.add_parser("report")
    p = sub.add_parser("predict"); p.add_argument("--hook", type=float, required=True)
    a = ap.parse_args()
    {"add": cmd_add, "report": cmd_report, "predict": cmd_predict}[a.cmd](a)


if __name__ == "__main__":
    main()
