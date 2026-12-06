# مخطط analysis.json

اكتب الملف بهذا الشكل بالضبط (JSON صالح، نصوص بالعربية). `build_report.py` يقرأه ويطلع التقرير.

```json
{
  "meta": {
    "title": "اسم الفيديو",
    "platform": "reels | tiktok | shorts",
    "niche": "النيش أو 'غير محدد (افتراض: ...)'",
    "goal": "هدف صانع المحتوى (وصول/ثقة/مبيعات/متابعين)",
    "duration": 46.5,
    "mode": "full | quick",
    "limitations": ["ما سمعت الصوت", "بدون نص منطوق"]
  },
  "verdict": "جملة وحدة: أقوى ما فيه وأخطر ما فيه",
  "scores": {
    "hook":         {"score": 55, "confidence": "high|medium|low", "note": "..."},
    "attention":    {"score": 70, "confidence": "...", "note": "..."},
    "emotion":      {"score": 60, "confidence": "...", "note": "..."},
    "retention":    {"score": 50, "confidence": "...", "note": "..."},
    "shareability": {"score": 65, "confidence": "...", "note": "..."},
    "cta_ending":   {"score": 30, "confidence": "...", "note": "..."}
  },
  "hook": {
    "time_to_payload_s": 2.4,
    "what_happens": "شنو يصير بأول 3 ثواني بالضبط",
    "strengths": ["..."],
    "weaknesses": ["..."],
    "alternatives": [
      {"style": "سؤال", "text": "نص الهوك المقترح (بلهجة الصانع)", "why": "المبدأ"},
      {"style": "ادعاء/نتيجة", "text": "...", "why": "..."},
      {"style": "قصة/توتر", "text": "...", "why": "..."}
    ]
  },
  "timeline": [
    {
      "start": 0, "end": 8,
      "label": "مقدمة بالوجه",
      "skip_risk": 40, "interest": 65,
      "emotion": "فضول",
      "reason": "السبب مع الدليل (ثانية/قياس/إطار)",
      "psychology": "المبدأ المعني"
    }
  ],
  "watch_more_peaks": [{"t": 28, "why": "لماذا يشاهد/يعيد هنا"}],
  "skip_points": [{"t": 24, "why": "...", "fix": "..."}],
  "fixes": [
    {
      "priority": 1,
      "title": "عنوان قصير",
      "detail": "شنو تغيّر وكيف بالضبط",
      "where": "0–3ث",
      "impact": "high|medium|low",
      "effort": "high|medium|low"
    }
  ],
  "strategy": {
    "summary": "الاتجاه العام للفيديو القادم",
    "next_videos": [{"idea": "...", "hook": "...", "why": "..."}],
    "repeatable_formula": "الصيغة اللي نجحت وتنعاد"
  }
}
```

## audio (اختياري: قياسات الصوت من audio_listen.py)
```json
"audio": {
  "findings": ["أول كلام عند 0.04 ث وطاقة الهوك مثل باقي الفيديو", "لا قفزات صوت مفاجئة"],
  "limits": ["قياسات صوت فقط، ما سمعته", "الموسيقى لم تُفصل (بدون demucs)"]
}
```
يظهر بالتقرير قسم «الصوت (قياسات لا سماع)». كل نتيجة بدليل (ثانية أو رقم).

## rewrite (السكربت المعدّل — بعد التقييم)
```json
"rewrite": {
  "goal": "جملة: شنو حاول السكربت الجديد يحلّه",
  "target_duration_s": 40,
  "changes_summary": ["تغيير ← التعديل رقم N ← السبب"],
  "script": [
    {"t": "0.0–2.0", "voice": "ما يُقال بلهجته", "on_screen": "المكتوب على الشاشة",
     "visual": "المشهد/القطع", "why": "السبب (يرتبط بتعديل أو بدليل)"}
  ],
  "full_voice_text": "النص المنطوق كاملاً متصلاً (للنسخ)",
  "kept_from_original": ["أقوى ما أُبقي من الأصل"],
  "needs_user_check": ["آيات/أرقام/قرارات تحريرية يراجعها الصانع"]
}
```
قواعد: أزمنة `script` متصلة وتنتهي عند `target_duration_s`؛ الآيات حرفية؛ لا أرقام جديدة بدون وضعها في `needs_user_check`.

## actuals (اختياري: إحصائيات حقيقية)
إذا أعطاك المستخدم لقطات Insights (أو دخلت حسابه بإذنه)، أضف `actuals` فيرسم التقرير منحنى الاحتفاظ الفعلي فوق التوقع وقسم «ما حدث فعلاً»:
```json
"actuals": {
  "source": "Instagram Insights", "views": 4780, "typical_views": "~45K",
  "skip_rate_pct": 60.4, "avg_watch_s": 10,
  "retention": [[0,100],[2,50],[3.4,40],[12,21],[26,12],[68.4,4.4]],
  "retention_note": "نقاط مقدَّرة بصرياً من المنحنى",
  "tiles": [{"label":"نسبة التخطّي","value":"60.4%","note":"أعلى من المعتاد","tone":"bad"}],
  "lessons": ["ماذا أخطأ التوقع ولماذا"]
}
```
وعدّل الدرجات لتطابق الواقع، واذكر في `lessons` أين أخطأ التوقع.

## قواعد
- `timeline` يغطي الفيديو كاملاً بدون فجوات: `start` المقطع التالي = `end` السابق، وآخر `end` = المدة.
- `fixes`: 5 كحد أقصى، مرتبة بالأولوية (الأثر العالي والجهد القليل أول).
- `scores`: 0–100 استرشادية. لا تحسب متوسط وهمي؛ الدرجة العامة تُحسب بالتقرير.
- كل `reason`/`note` فيه دليل. لا ادعاءات بدون ثانية أو قياس.
- `skip_points` و`watch_more_peaks` أزمنتها بالثواني وتطابق الـ`timeline`.
