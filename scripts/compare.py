#!/usr/bin/env python3
"""compare.py — يقارن نسختين (أو أكثر) من الفيديو بقياساتهم قبل الحكم النهائي.

الاستخدام:
    python3 compare.py مجلد_أ/metrics.json مجلد_ب/metrics.json [--names "نسخة أ" "نسخة ب"] [-o compare.json]

يطبع جدولاً ويحفظ compare.json. القياسات وحدها ما تحسم النتيجة؛
Claude يضيف عليها حكم الهوك والعاطفة بعد مشاهدة الإطارات (انظر SKILL.md → وضع المقارنة).
"""
import argparse, json, sys
from pathlib import Path

# (مفتاح، تسمية، الأفضل: "high" أعلى أفضل / "low" أقل أفضل / "mid" لا حكم تلقائي، وحدة)
ROWS = [
    ("duration", "المدة", "mid", "ث"),
    ("derived.first_event_at", "أول حدث بصري", "low", "ث"),
    ("derived.hook_visual_change_avg", "تغيّر بصري بأول 3ث", "high", ""),
    ("derived.leading_silence_s", "سكتة بالبداية", "low", "ث"),
    ("events_per_10s", "أحداث بصرية/10ث", "high", ""),
    ("derived.longest_still_run_s", "أطول ركود بصري", "low", "ث"),
    ("derived.still_seconds_pct", "ثواني بلا تغيير", "low", "%"),
    ("derived.ending_after_last_event_s", "زمن النهاية بعد آخر حدث", "low", "ث"),
    ("audio.loudness_lufs", "مستوى الصوت", "mid", "LUFS"),
    ("audio.true_peak_dbfs", "ذروة الصوت", "low", "dBFS"),
    ("speech.words_per_sec", "سرعة الكلام", "mid", "كلمة/ث"),
]


def get(m, path):
    cur = m
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("metrics", nargs="+")
    ap.add_argument("--names", nargs="+")
    ap.add_argument("-o", "--out", default="compare.json")
    a = ap.parse_args()
    if len(a.metrics) < 2:
        sys.exit("أحتاج ملفين metrics.json على الأقل")
    ms = [json.loads(Path(p).read_text()) for p in a.metrics]
    names = a.names or [m.get("file", f"v{i+1}") for i, m in enumerate(ms)]
    if len(names) != len(ms):
        sys.exit("عدد --names لازم يطابق عدد الملفات")

    rows, wins = [], [0] * len(ms)
    for key, label, better, unit in ROWS:
        vals = [get(m, key) for m in ms]
        winner = None
        nums = [v for v in vals if isinstance(v, (int, float))]
        if better != "mid" and len(nums) == len(ms) and len(set(nums)) > 1:
            best = max(nums) if better == "high" else min(nums)
            idx = [i for i, v in enumerate(vals) if v == best]
            if len(idx) == 1:
                winner = idx[0]; wins[winner] += 1
        rows.append({"metric": label, "key": key, "unit": unit, "values": vals, "winner": winner})

    w = max(len(n) for n in names + ["المقياس"]) + 2
    print("المقياس".ljust(28) + "".join(n[:w].ljust(w) for n in names))
    for r in rows:
        cells = []
        for i, v in enumerate(r["values"]):
            s = "—" if v is None else f"{v}{r['unit']}"
            cells.append((s + (" ✓" if r["winner"] == i else "")).ljust(w))
        print(r["metric"].ljust(28) + "".join(cells))
    print("\nانتصارات القياسات:", {n: c for n, c in zip(names, wins)})
    print("تنبيه: هذا مقارنة قياسات فقط — الحكم النهائي يحتاج مراجعة الهوك والعاطفة بالإطارات.")
    Path(a.out).write_text(json.dumps({"names": names, "rows": rows, "metric_wins": wins},
                                      ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
