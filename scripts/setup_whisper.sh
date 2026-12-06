#!/usr/bin/env bash
# اختياري: يركّب faster-whisper في بيئة معزولة (~/.video-psych-analyzer/venv) — ما يلمس بايثون النظام.
# تنزيل مرة وحدة (~800 ميغا للنموذج large-v3-turbo (أو small ~500 ميغا بتمرير: MODEL=small))، وبعدها يشتغل محلياً بدون إنترنت.
set -e
DIR="$HOME/.video-psych-analyzer"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/python" -m pip install --quiet --upgrade pip faster-whisper "av>=14,<17"
"$DIR/venv/bin/python" - <<'EOF'
from faster_whisper import WhisperModel
WhisperModel(__import__("os").environ.get("MODEL", "large-v3-turbo"), compute_type="int8")  # ينزّل النموذج الآن
print("جاهز. استخدم: extract.py فيديو.mp4 --whisper")
EOF
