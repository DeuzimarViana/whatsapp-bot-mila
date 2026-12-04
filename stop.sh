#!/bin/bash
set -e

cd "$(dirname "$0")"

if pgrep -f "python bot.py" >/dev/null 2>&1; then
    pkill -f "python bot.py" || true
    echo "🤖 Bot Python parado."
else
    echo "🤖 Bot Python não estava rodando."
fi

docker compose down
echo "🐳 Evolution API, Postgres e Redis parados."
