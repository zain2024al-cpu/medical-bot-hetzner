#!/usr/bin/env bash
# يشغّل/يحدّث البوت التجريبي (البطاقة) على الخادم بجانب البوت الأساسي، منفصلاً عنه:
#   مجلد ~/medbot-card، قاعدة بيانات تجريبية، توكن تجريبي، عملية pm2 باسم medbot-card.
# لا يلمس ملفات البوت الأساسي ولا عمليته؛ يستعمل venv الخاص به للقراءة فقط.
# التشغيل (وللتحديث نفس الأمر):
#   cd ~/medical-bot-hetzner && git fetch -q origin feature/miniapp-report-card \
#     && git show FETCH_HEAD:scripts/server_test_bot.sh | bash
set -euo pipefail

main() {
  local prod="$HOME/medical-bot-hetzner" dir="$HOME/medbot-card" up="$HOME/medbot-card-upload"
  local branch="feature/miniapp-report-card" py="$HOME/medical-bot-hetzner/venv/bin/python"
  local log="$HOME/medbot-card/bot.log" i code

  echo "== 1 CODE"
  if [ ! -d "$dir/.git" ]; then
    git clone -q --single-branch --branch "$branch" "$(git -C "$prod" remote get-url origin)" "$dir"
  else
    git -C "$dir" fetch -q origin "$branch" && git -C "$dir" reset -q --hard FETCH_HEAD
  fi
  git -C "$dir" log --oneline -1

  echo "== 2 SETTINGS"
  if [ -f "$up/config.env" ]; then mv "$up/config.env" "$dir/config.env"; fi
  [ -f "$dir/config.env" ] || { echo "STOP: config.env missing"; return 1; }
  chmod 600 "$dir/config.env"
  # قاعدة موجودة لا تُستبدل: فيها ما جُرّب على الخادم
  if [ -f "$up/card_test.db" ] && [ ! -f "$dir/db/card_test.db" ]; then mv "$up/card_test.db" "$dir/db/card_test.db"; fi
  [ -f "$dir/db/card_test.db" ] || { echo "STOP: test database missing"; return 1; }

  echo "== 3 SAFETY"
  "$py" "$dir/scripts/check_test_settings.py" "$dir" "$prod"

  echo "== 4 START"
  pm2 delete medbot-card >/dev/null 2>&1 || true
  : > "$log"
  pm2 start "$dir/app.py" --name medbot-card --cwd "$dir" --interpreter "$py" --interpreter-args "-u" \
    --max-memory-restart 700M --output "$log" --error "$log" >/dev/null
  code=000
  for i in $(seq 1 45); do
    code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:8080/ || true)
    [ "$code" = 200 ] && break
    sleep 1
  done
  sleep 5
  echo "card inside server: $code"
  echo "card public link:   $(curl -s -o /dev/null -m 15 -w '%{http_code}' https://app.zainmedbot.com/ || true)"
  echo "errors: $(grep -c Traceback "$log" || true)   conflicts: $(grep -c 'Conflict' "$log" || true)"
  pm2 status
  echo "== END"
}
main </dev/null
