#!/usr/bin/env python3
"""extract.py — يجهّز فيديو للتحليل: إطارات + منحنيات كل ثانية + صوت + (اختياري) نص الكلام.

الاستخدام:
    python3 extract.py فيديو.mp4 -o مجلد_الإخراج [--whisper] [--lang ar]

المتطلبات: ffmpeg + ffprobe فقط. (Whisper اختياري: scripts/setup_whisper.sh)

المخرجات في المجلد:
    metrics.json   كل القياسات (المدة، القطعات، منحنى التغيير والصوت لكل ثانية، السكتات، النص)
    hook/h_1.jpg   أول 3 ثواني بكثافة 4 إطارات/ثانية (شبكة 4x3)
    sheets/        شبكات 4x3؛ أزمنة الخانات مسجلة في metrics.json -> sheets
    end.jpg        آخر لقطة
    frames/        إطارات منفردة (للتفاصيل)
"""
import argparse, json, math, os, re, subprocess, sys
from pathlib import Path


FILLERS = {"يعني", "اه", "آه", "ايه", "إيه", "كذا", "طيب", "امم", "ام", "اممم", "هاه"}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def need(tool):
    if run(["which", tool]).returncode != 0:
        sys.exit(f"ما لقيت {tool}. ركّب ffmpeg أول: brew install ffmpeg (ماك) / apt install ffmpeg (لينكس)")


def probe(video):
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", str(video)])
    if r.returncode != 0:
        sys.exit("الملف ما انفتح كفيديو: " + r.stderr[:200])
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        sys.exit("ما فيه مسار فيديو بالملف")
    num, den = (v.get("r_frame_rate", "30/1").split("/") + ["1"])[:2]
    return {"duration": round(float(d["format"]["duration"]), 2),
            "width": v.get("width"), "height": v.get("height"),
            "fps": round(float(num) / float(den or 1), 2),
            "has_audio": any(s["codec_type"] == "audio" for s in d["streams"])}


def visual_change(video):
    """درجة تغيّر المشهد بين إطارات متباعدة 0.25ث. قفزة كبيرة = قطع، متوسطة = انتقال/حركة."""
    r = run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf",
             "fps=4,scale=160:-2,select='gte(scene,0)',metadata=print:file=-",
             "-an", "-f", "null", "-"])
    pts = re.findall(r"pts_time:([\d.]+)\s*\nlavfi\.scene_score=([\d.]+)", r.stdout)
    return [(float(t), float(s)) for t, s in pts]


def audio_curve(video):
    """مستوى الصوت (RMS dB) لكل ثانية."""
    r = run(["ffmpeg", "-hide_banner", "-i", str(video), "-vn", "-af",
             "aresample=16000,asetnsamples=n=16000:p=0,astats=metadata=1:reset=1,"
             "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
             "-f", "null", "-"])
    pts = re.findall(r"pts_time:([\d.]+)\s*\nlavfi\.astats\.Overall\.RMS_level=(\S+)", r.stdout)
    out = []
    for t, v in pts:
        try:
            db = float(v)
        except ValueError:
            db = -90.0
        out.append((float(t), max(db, -90.0) if math.isfinite(db) else -90.0))
    return out


def loudness_and_silence(video):
    r = run(["ffmpeg", "-hide_banner", "-i", str(video), "-af",
             "ebur128=peak=true,silencedetect=n=-35dB:d=0.5", "-vn", "-f", "null", "-"])
    err = r.stderr
    out = {}
    m = re.findall(r"\bI:\s+(-?[\d.]+) LUFS", err)
    if m: out["loudness_lufs"] = float(m[-1])
    m = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)
    if m: out["true_peak_dbfs"] = float(m[-1])
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    durs = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", err)]
    out["silences"] = [{"start": round(s, 2), "dur": round(d, 2)} for s, d in zip(starts, durs)]
    return out


def transcribe(video, out, lang, model_size="large-v3-turbo"):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        # جرّب البيئة المعزولة اللي يركّبها setup_whisper.sh
        venv_py = Path.home() / ".video-psych-analyzer" / "venv" / "bin" / "python"
        if venv_py.exists() and not os.environ.get("VPA_IN_VENV"):
            os.environ["VPA_IN_VENV"] = "1"
            os.execv(str(venv_py), [str(venv_py)] + sys.argv)
        print("! faster-whisper غير مركّب — أتخطى النص (شغّل scripts/setup_whisper.sh)", file=sys.stderr)
        return None
    wav = out / "audio.wav"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
    model = WhisperModel(model_size, compute_type="int8")
    segs, info = model.transcribe(str(wav), language=lang, word_timestamps=True, vad_filter=True)
    segments, words = [], []
    for s in segs:
        text = s.text.strip()
        # علامة شك: حروف لاتينية داخل نص عربي أو ثقة منخفضة = غالباً تعرّف خاطئ على اللهجة
        lp = float(s.avg_logprob)
        suspect = bool((info.language == "ar" and re.search(r"[A-Za-z]", text)) or lp < -1.0)
        segments.append({"start": round(float(s.start), 2), "end": round(float(s.end), 2), "text": text,
                         "confidence": round(math.exp(lp), 2), "suspect": suspect})
        for w in (s.words or []):
            words.append({"t": round(float(w.start), 2), "w": w.word.strip()})
    wav.unlink(missing_ok=True)
    return {"language": info.language, "segments": segments, "words": words}


def per_second(duration, change, audio, words):
    n = int(math.ceil(duration))
    rows = [{"t": i, "change_mean": 0.0, "change_max": 0.0, "audio_db": -90.0, "words": 0}
            for i in range(n)]
    buckets = [[] for _ in range(n)]
    for t, s in change:
        i = min(int(t), n - 1); buckets[i].append(s)
    for i, b in enumerate(buckets):
        if b:
            rows[i]["change_mean"] = round(sum(b) / len(b), 3)
            rows[i]["change_max"] = round(max(b), 3)
    for t, db in audio:
        i = min(int(t), n - 1); rows[i]["audio_db"] = round(db, 1)
    for w in words or []:
        i = min(int(w["t"]), n - 1); rows[i]["words"] += 1
    return rows


def peaks(change, hard=0.30, soft=0.12, gap=0.75):
    """hard = قطع واضح، soft = انتقال/تغيّر مشهد أنعم. نمنع التكرار خلال gap ثانية."""
    events, last = [], -9
    for t, s in change:
        if t < 0.3 or s < soft or t - last < gap:
            continue
        events.append({"t": round(t, 2), "score": round(s, 2), "kind": "hard_cut" if s >= hard else "soft_change"})
        last = t
    return events


def derived(m, still=0.02):
    """مؤشرات مشتقة جاهزة للمقارنة والتحليل: الهوك، الركود، النهاية."""
    ps, dur = m["per_second"], m["duration"]
    d = {}
    hook = [r for r in ps if r["t"] < 3]
    d["hook_visual_change_avg"] = round(sum(r["change_mean"] for r in hook) / max(len(hook), 1), 3)
    d["hook_audio_db_avg"] = round(sum(r["audio_db"] for r in hook) / max(len(hook), 1), 1) if hook else None
    d["first_event_at"] = m["visual_events"][0]["t"] if m["visual_events"] else None
    sil = (m.get("audio") or {}).get("silences") or []
    d["leading_silence_s"] = sil[0]["dur"] if sil and sil[0]["start"] < 0.2 else 0.0
    # أطول فترة ركود بصري (ثواني متتالية تحت العتبة)
    best, cur, start, best_start = 0, 0, 0, 0
    for r in ps:
        if r["change_mean"] < still:
            if cur == 0: start = r["t"]
            cur += 1
            if cur > best: best, best_start = cur, start
        else:
            cur = 0
    d["longest_still_run_s"] = best
    d["longest_still_run_at"] = best_start if best else None
    d["still_seconds_pct"] = round(sum(r["change_mean"] < still for r in ps) / max(len(ps), 1) * 100)
    tail = [r for r in ps if r["t"] >= dur - 4]
    d["ending_visual_change_avg"] = round(sum(r["change_mean"] for r in tail) / max(len(tail), 1), 3)
    # نتجاهل أحداث آخر ثانية (غالباً أثر نهاية الملف مو تغيير حقيقي)
    real = [e for e in m["visual_events"] if e["t"] <= dur - 1.0]
    d["ending_after_last_event_s"] = round(dur - real[-1]["t"], 1) if real else dur
    return d


def sparkline(vals, lo=None, hi=None):
    bars = "▁▂▃▄▅▆▇█"
    if not vals: return ""
    lo = min(vals) if lo is None else lo
    hi = max(vals) if hi is None else hi
    span = (hi - lo) or 1
    return "".join(bars[max(0, min(7, int((v - lo) / span * 7.99)))] for v in vals)


def make_frames(video, out, duration):
    every = 1 if duration <= 30 else (2 if duration <= 90 else 3)
    fd = out / "frames"; fd.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf",
         f"fps=1/{every},scale=540:-2", "-q:v", "3", str(fd / "f_%03d.jpg")])
    hd = out / "hook"; hd.mkdir(exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-t", "3", "-i", str(video), "-vf",
         "fps=4,scale=360:-2,tile=4x3", "-frames:v", "1", "-q:v", "3", str(hd / "h_1.jpg")])
    run(["ffmpeg", "-y", "-v", "error", "-ss", str(max(duration - 0.6, 0)), "-i", str(video),
         "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "3", str(out / "end.jpg")])
    sd = out / "sheets"; sd.mkdir(exist_ok=True)
    n = len(list(fd.glob("f_*.jpg")))
    per, sheets = 12, []
    for k, i in enumerate(range(0, n, per), start=1):
        start = i * every
        f = sd / f"sheet_{k}.jpg"
        run(["ffmpeg", "-y", "-v", "error", "-ss", str(start), "-t", str(per * every), "-i", str(video),
             "-vf", f"fps=1/{every},scale=360:-2,tile=4x3", "-frames:v", "1", "-q:v", "3", str(f)])
        cells = [start + j * every for j in range(min(per, n - i))]
        sheets.append({"file": f"sheets/{f.name}", "cells_seconds": cells,
                       "layout": "4 أعمدة × 3 صفوف، من اليسار لليمين ثم لأسفل"})
    return every, sheets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video"); ap.add_argument("-o", "--out")
    ap.add_argument("--whisper", action="store_true", help="نص الكلام (يحتاج faster-whisper)")
    ap.add_argument("--lang", default=None, help="رمز اللغة، مثلاً ar. افتراضي: كشف تلقائي")
    ap.add_argument("--model", default="large-v3-turbo",
                    help="نموذج Whisper: large-v3-turbo (~800MB، افتراضي، أدق باللهجات) | small (~500MB، أخف وأغلط بالعامية)")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")
    video = Path(a.video).expanduser()
    if not video.exists():
        sys.exit(f"ما لقيت الملف: {video}")
    out = Path(a.out) if a.out else Path(video.stem + "_analysis")
    out.mkdir(parents=True, exist_ok=True)

    info = probe(video)
    change = visual_change(video)
    events = peaks(change)
    m = {"file": video.name, **info, "visual_events": events,
         "hard_cuts": sum(e["kind"] == "hard_cut" for e in events),
         "soft_changes": sum(e["kind"] == "soft_change" for e in events)}
    m["events_per_10s"] = round(len(events) / info["duration"] * 10, 1)
    audio, words = [], []
    if info["has_audio"]:
        audio = audio_curve(video)
        m["audio"] = loudness_and_silence(video)
        if a.whisper:
            m["transcript"] = transcribe(video, out, a.lang, a.model)
            if m["transcript"]:
                words = m["transcript"]["words"]
                ws = [w["t"] for w in words]
                if len(ws) > 1:
                    fillers = [w["t"] for w in words if w["w"].strip(".,،؟!") in FILLERS]
                    sus = [s for s in m["transcript"]["segments"] if s["suspect"]]
                    m["speech"] = {"words": len(ws),
                                   "first_word_at": ws[0],
                                   "words_in_first_3s": sum(t < 3 for t in ws),
                                   "words_per_sec": round(len(ws) / max(ws[-1] - ws[0], 1), 2),
                                   "fillers": {"count": len(fillers), "at": fillers[:20]},
                                   "suspect_segments": len(sus),
                                   "pauses_over_0_7s": [{"after": round(x, 2), "gap": round(y - x, 2)}
                                                        for x, y in zip(ws, ws[1:]) if y - x > 0.7]}
        else:
            m["transcript"] = None
    m["per_second"] = per_second(info["duration"], change, audio, words)
    m["derived"] = derived(m)
    every, sheets = make_frames(video, out, info["duration"])
    m["frames_every_seconds"] = every
    m["sheets"] = sheets
    (out / "metrics.json").write_text(json.dumps(m, ensure_ascii=False, indent=2))

    ps = m["per_second"]
    print(f"تم → {out}/metrics.json")
    print(f"المدة {info['duration']}ث | {info['width']}x{info['height']} | {info['fps']}fps")
    print(f"أحداث بصرية: {m['hard_cuts']} قطع واضح + {m['soft_changes']} تغيّر ناعم ({m['events_per_10s']}/10ث)")
    print("التغيّر البصري/ث :", sparkline([r["change_mean"] for r in ps]))
    if audio:
        print("مستوى الصوت/ث    :", sparkline([r["audio_db"] for r in ps], -60, -10))
        au = m["audio"]
        print(f"الصوت: {au.get('loudness_lufs')} LUFS | ذروة {au.get('true_peak_dbfs')} dBFS | سكتات: {au['silences']}")
    dv = m["derived"]
    print(f"أطول ركود بصري: {dv['longest_still_run_s']}ث عند {dv['longest_still_run_at']} | "
          f"ثواني بلا تغيير: {dv['still_seconds_pct']}% | أول حدث عند: {dv['first_event_at']}ث")
    if m.get("speech"):
        print(f"الكلام: {m['speech']['words_per_sec']} كلمة/ث")
    elif info["has_audio"]:
        print("النص: غير متوفر (اختياري: --whisper)")


if __name__ == "__main__":
    main()
