#!/bin/bash
# Atalho para o menu de configuração da Mila
set -e

cd "$(dirname "$0")"

if [ -x "venv/bin/python" ]; then
    exec venv/bin/python mila_menu.py "$@"
fi

exec python3 mila_menu.py "$@"
