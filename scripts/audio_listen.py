#!/usr/bin/env python3
"""
audio_listen.py — «أذن» محلل الفيديو
يحوّل صوت الفيديو لقياسات وصور يقدر النموذج يقراها:
  1. فصل الكلام عن الموسيقى (اختياري: --separate ويحتاج demucs)
  2. نبرة المتكلم: الطبقة وتلوينها والطاقة كل ثانية
  3. الإيقاع: ضربات الموسيقى ومطابقتها مع أماكن القص
  4. صور طيف الصوت لكل قسم
المتطلبات: ffmpeg + numpy. (demucs اختياري للفصل)

الاستخدام:
  python3 audio_listen.py "<الفيديو>" -o "<مجلد_العمل>"
  python3 audio_listen.py "<الفيديو>" -o "<مجلد_العمل>" --separate
  python3 audio_listen.py "<الفيديو>" -o "<مجلد_العمل>" --cuts "<مجلد_العمل>/metrics.json"
"""
import argparse, json, os, shutil, subprocess, sys
try:
    import numpy as np
except ImportError:
    # numpy غير مركّب بالنظام: جرّب بيئة Whisper المعزولة (تحتوي numpy)
    _venv = os.path.join(os.path.expanduser("~"), ".video-psych-analyzer", "venv", "bin", "python")
    if os.path.exists(_venv) and not os.environ.get("VPA_AUDIO_VENV"):
        os.environ["VPA_AUDIO_VENV"] = "1"
        os.execv(_venv, [_venv] + sys.argv)
    sys.exit("ينقص numpy. ركّبه: python3 -m pip install --user numpy (أو شغّل scripts/setup_whisper.sh فيركّبه ضمن بيئة معزولة).")

SR = 16000
HOP = 160          # 10 ملي ثانية
WIN = 640          # 40 ملي ثانية


def load_audio(path, sr=SR):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
           "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def frames(x, win=WIN, hop=HOP):
    if len(x) < win:
        x = np.pad(x, (0, win - len(x)))
    n = 1 + (len(x) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    return x[idx]


def db(v):
    return 20 * np.log10(np.maximum(v, 1e-6))


def per_second_db(x, sr=SR):
    n = max(1, int(round(len(x) / sr)))
    out = []
    for s in range(n):
        seg = x[s * sr:(s + 1) * sr]
        out.append(round(float(db(np.sqrt(np.mean(seg ** 2)) if len(seg) else 0)), 1))
    return out


def pitch_track(x, sr=SR):
    """طبقة الصوت بالارتباط الذاتي، كل 10 ملي ثانية. 0 = بدون صوت ملحّن."""
    fr = frames(x, win=1024, hop=HOP) * np.hanning(1024)
    rms = np.sqrt(np.mean(fr ** 2, axis=1))
    gate = max(1e-3, np.percentile(rms, 95) * 0.1)
    lo, hi = int(sr / 400), int(sr / 70)       # 70 إلى 400 هيرتز
    spec = np.fft.rfft(fr, n=2048)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:, :hi + 1]
    ac = ac / np.maximum(ac[:, :1], 1e-9)
    lag = lo + np.argmax(ac[:, lo:hi + 1], axis=1)
    strength = ac[np.arange(len(lag)), lag]
    f0 = np.where((strength > 0.45) & (rms > gate), sr / lag, 0.0)
    return f0, rms


def semitones(f):
    return 12 * np.log2(f / 100.0)


def onset_envelope(x):
    fr = frames(x, win=1024, hop=HOP) * np.hanning(1024)
    mag = np.log1p(np.abs(np.fft.rfft(fr)))
    flux = np.maximum(np.diff(mag, axis=0), 0).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux = flux - np.convolve(flux, np.ones(50) / 50, mode="same")
    return np.maximum(flux, 0)


def beats(env, fps=SR / HOP):
    if env.max() <= 0 or len(env) < fps * 4:
        return None, []
    e = env - env.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)   # 70 إلى 180 ضربة بالدقيقة
    lag = lo + int(np.argmax(ac[lo:hi]))
    bpm = 60 * fps / lag
    conf = float(ac[lag] / max(ac[0], 1e-9))
    # اختيار طور الضربات الأقوى
    best, phase = -1, 0
    for p in range(lag):
        s = env[p::lag].sum()
        if s > best:
            best, phase = s, p
    times = [round(i / fps, 2) for i in range(phase, len(env), lag)]
    return {"bpm": round(bpm, 1), "confidence": round(conf, 2)}, times


def spectrograms(video, outdir, dur, section=15):
    os.makedirs(os.path.join(outdir, "spectro"), exist_ok=True)
    paths = []
    t = 0.0
    i = 1
    while t < dur:
        d = min(section, dur - t)
        p = os.path.join(outdir, "spectro", f"spec_{i}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-t", str(d), "-i", video,
                        "-lavfi", "showspectrumpic=s=1200x400:mode=combined:legend=1:scale=log:fscale=log",
                        p], check=False)
        if os.path.exists(p):
            paths.append({"file": os.path.relpath(p, outdir), "start_s": round(t, 1), "end_s": round(t + d, 1)})
        t += section
        i += 1
    return paths


def separate(video, outdir):
    if not shutil.which("demucs"):
        return None, "demucs غير مركّب — ركّبه: pip install demucs (يحتاج موافقة المستخدم)"
    wav = os.path.join(outdir, "_mix.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vn", "-ac", "2", "-ar", "44100", wav], check=True)
    sep_dir = os.path.join(outdir, "stems")
    r = subprocess.run(["demucs", "--two-stems=vocals", "-o", sep_dir, wav], capture_output=True, text=True)
    if r.returncode != 0:
        return None, "فشل الفصل: " + r.stderr[-300:]
    base = os.path.join(sep_dir, "htdemucs", "_mix")
    v, m = os.path.join(base, "vocals.wav"), os.path.join(base, "no_vocals.wav")
    if not (os.path.exists(v) and os.path.exists(m)):
        return None, "ملفات الفصل ما طلعت"
    return (v, m), None


def load_cuts(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
    except Exception:
        return []
    ev = m.get("visual_events") or []
    out = []
    for e in ev:
        t = e.get("t") if isinstance(e, dict) else e
        if t is None and isinstance(e, dict):
            t = e.get("time") or e.get("time_s") or e.get("t_s")
        if isinstance(t, (int, float)):
            out.append(float(t))
    return sorted(out)


def spark(vals, lo=None, hi=None):
    bars = "▁▂▃▄▅▆▇█"
    v = np.array(vals, dtype=float)
    lo = v.min() if lo is None else lo
    hi = v.max() if hi is None else hi
    if hi - lo < 1e-9:
        return bars[0] * len(v)
    return "".join(bars[int((min(max(a, lo), hi) - lo) / (hi - lo) * 7)] for a in v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--separate", action="store_true", help="فصل الكلام عن الموسيقى بـ demucs")
    ap.add_argument("--cuts", help="metrics.json من extract.py لمطابقة القص مع الإيقاع")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    x = load_audio(a.video)
    if len(x) == 0:
        sys.exit("ما في صوت بالفيديو")
    dur = len(x) / SR
    nsec = max(1, int(round(dur)))
    limitations = ["القياسات مؤشرات وليست سماعاً: لا تحكم على جمال الموسيقى أو قوة الإقناع العاطفي."]

    # --- الكلام والموسيقى
    voice_src, music_db, voice_db_s, gap = x, None, None, None
    stems, err = (None, None)
    if a.separate:
        stems, err = separate(a.video, a.out)
        if err:
            limitations.append(err)
    if stems:
        v = load_audio(stems[0]); m = load_audio(stems[1])
        voice_src = v
        voice_db_s = per_second_db(v)
        music_db = per_second_db(m)
        gap = [round(vv - mm, 1) for vv, mm in zip(voice_db_s, music_db)]
    else:
        limitations.append("بدون فصل: النبرة محسوبة من الخليط، والموسيقى العالية قد تشوّش الطبقة.")

    # --- النبرة
    f0, rms = pitch_track(voice_src)
    fps = SR / HOP
    per_sec = []
    for s in range(nsec):
        sl = slice(int(s * fps), int((s + 1) * fps))
        seg = f0[sl]
        voiced = seg[seg > 0]
        e = rms[sl]
        per_sec.append({
            "t": s,
            "mix_db": per_second_db(x)[s] if s < len(per_second_db(x)) else None,
            "voiced_ratio": round(float(len(voiced) / max(len(seg), 1)), 2),
            "pitch_hz": round(float(np.median(voiced)), 1) if len(voiced) >= 5 else None,
            "energy_db": round(float(db(np.mean(e))) if len(e) else -120, 1),
        })
    mixdb = per_second_db(x)
    for i, p in enumerate(per_sec):
        p["mix_db"] = mixdb[i] if i < len(mixdb) else None
        if gap:
            p["voice_db"] = voice_db_s[i] if i < len(voice_db_s) else None
            p["music_db"] = music_db[i] if i < len(music_db) else None
            p["voice_over_music_db"] = gap[i] if i < len(gap) else None

    # رتابة: انحراف الطبقة بنوافذ 5 ثواني (بأنصاف النغمات)
    monotone = []
    for s in range(0, nsec, 5):
        seg = f0[int(s * fps):int((s + 5) * fps)]
        vv = seg[seg > 0]
        if len(vv) < 50:
            continue
        sd = float(np.std(semitones(vv)))
        monotone.append({"start_s": s, "end_s": min(s + 5, round(dur, 1)),
                         "pitch_spread_st": round(sd, 2), "flat": sd < 1.5})

    # هوك الصوت
    e_sec = [p["energy_db"] for p in per_sec]
    hook_e = float(np.mean(e_sec[:3])) if e_sec else 0
    body_e = float(np.mean(e_sec[3:])) if len(e_sec) > 3 else hook_e
    first_voice = next((i / fps for i, v in enumerate(f0) if v > 0), None)

    # قفزات الصوت المفاجئة
    jumps = [{"t": i, "delta_db": round(mixdb[i] - mixdb[i - 1], 1)}
             for i in range(1, len(mixdb)) if abs(mixdb[i] - mixdb[i - 1]) >= 8 and max(mixdb[i], mixdb[i-1]) > -45]

    # --- الإيقاع
    beat_src = load_audio(stems[1]) if stems else x
    tempo, btimes = beats(onset_envelope(beat_src))
    sync = None
    if a.cuts:
        cuts = load_cuts(a.cuts)
        if cuts and btimes and tempo and tempo['confidence'] >= 0.2:
            bt = np.array(btimes)
            d = [float(np.min(np.abs(bt - c))) for c in cuts]
            on = sum(1 for v in d if v <= 0.08)
            sync = {"cuts": len(cuts), "on_beat": on, "ratio": round(on / len(cuts), 2),
                    "off_beat_cuts": [round(c, 2) for c, v in zip(cuts, d) if v > 0.15][:20]}
        elif not cuts:
            limitations.append("ما لقيت أماكن قص بملف metrics.json")

    derived = {
        "duration_s": round(dur, 2),
        "first_voice_s": round(first_voice, 2) if first_voice is not None else None,
        "hook_energy_vs_body_db": round(hook_e - body_e, 1),
        "flat_windows": [w for w in monotone if w["flat"]],
        "sudden_jumps": jumps,
    }
    if gap:
        speech_secs = [p for p in per_sec if p["voiced_ratio"] >= 0.3 and p.get("voice_over_music_db") is not None]
        masked = [p["t"] for p in speech_secs if p["voice_over_music_db"] < 10]
        derived["music_masks_voice_seconds"] = masked
        derived["median_voice_over_music_db"] = round(float(np.median([p["voice_over_music_db"] for p in speech_secs])), 1) if speech_secs else None
        derived["music_present_ratio"] = round(float(np.mean([m > -45 for m in music_db])), 2)

    spec = spectrograms(a.video, a.out, dur)

    result = {"per_second": per_sec, "monotone": monotone, "tempo": tempo,
              "beats": btimes[:400], "cut_beat_sync": sync, "derived": derived,
              "spectrograms": spec, "separated": bool(stems), "limitations": limitations}
    with open(os.path.join(a.out, "audio_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    # --- ملخص
    print(f"المدة: {dur:.1f}ث | أول صوت كلام: {derived['first_voice_s']}ث")
    print("الطاقة/ث   ", spark(e_sec))
    pt = [p["pitch_hz"] or 0 for p in per_sec]
    print("الطبقة/ث   ", spark(pt, lo=min([v for v in pt if v] or [0]), hi=max(pt or [1])))
    if gap:
        print("الكلام-الموسيقى", spark(gap, lo=0, hi=25), f"(الوسيط {derived['median_voice_over_music_db']} ديسبل)")
        if derived["music_masks_voice_seconds"]:
            print("⚠ الموسيقى تغطي الكلام بالثواني:", derived["music_masks_voice_seconds"])
    print(f"طاقة الهوك مقابل الباقي: {derived['hook_energy_vs_body_db']:+} ديسبل")
    if derived["flat_windows"]:
        print("⚠ كلام رتيب:", [f"{w['start_s']}-{w['end_s']}ث" for w in derived["flat_windows"]])
    if tempo:
        weak = " — ضعيف، غالباً ما في إيقاع واضح" if tempo['confidence'] < 0.2 else ""
        print(f"الإيقاع: {tempo['bpm']} ضربة/د (ثقة {tempo['confidence']}){weak}")
    if sync:
        print(f"القص على الإيقاع: {sync['on_beat']}/{sync['cuts']}")
    if jumps:
        print("⚠ قفزات صوت مفاجئة:", [(j['t'], j['delta_db']) for j in jumps])
    print("صور الطيف:", len(spec), "| الملف:", os.path.join(a.out, "audio_metrics.json"))


if __name__ == "__main__":
    main()
