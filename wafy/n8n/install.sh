#!/usr/bin/env bash
# Import the Wafy test-send workflow into the local n8n container.
# Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in ../../.env. The token goes
# into n8n's credential store only; it is never written to the repo.
set -euo pipefail
cd "$(dirname "$0")"
NAME=${N8N_CONTAINER:-recon-n8n}
PORT=${N8N_PORT:-5678}
set -a; . ../../.env; set +a
: "${TELEGRAM_BOT_TOKEN:?set TELEGRAM_BOT_TOKEN in .env}" "${TELEGRAM_CHAT_ID:?set TELEGRAM_CHAT_ID in .env}"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
python3 - > "$TMP/cred.json" <<'PY'
import json, os
print(json.dumps([{"id": "WafyTelegramCred1", "name": "Wafy test bot", "type": "telegramApi",
                   "data": {"accessToken": os.environ["TELEGRAM_BOT_TOKEN"]}}]))
PY
sed "s/__TELEGRAM_CHAT_ID__/$TELEGRAM_CHAT_ID/" wafy-send-test.workflow.json > "$TMP/wf.json"
docker cp "$TMP/cred.json" "$NAME:/tmp/wcred.json" >/dev/null
docker cp "$TMP/wf.json" "$NAME:/tmp/wwf.json" >/dev/null
docker exec "$NAME" n8n import:credentials --input=/tmp/wcred.json >/dev/null
docker exec "$NAME" n8n import:workflow --input=/tmp/wwf.json >/dev/null
docker exec "$NAME" n8n publish:workflow --id=WafySendTestWf01 >/dev/null
docker exec -u root "$NAME" rm -f /tmp/wcred.json /tmp/wwf.json
docker restart "$NAME" >/dev/null
for _ in $(seq 1 90); do curl -sf "http://localhost:$PORT/healthz/readiness" >/dev/null && break; sleep 1; done
echo "ready: WAFY_SEND_WEBHOOK=http://localhost:$PORT/webhook/wafy/send-test"
