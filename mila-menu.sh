#!/bin/bash
# Atalho para o menu de configuração da Mila
# O menu Python gerencia TUDO: Docker, Bot, QR Code, Configs, Status, Logs
set -e

cd "$(dirname "$0")"

# Verifica se Python está disponível
if ! command -v python3 >/dev/null 2>&1; then
    echo "❌ Python3 não encontrado. Instale antes de continuar."
    exit 1
fi

# Usa venv se disponível, senão python3 do sistema
if [ -x "venv/bin/python" ]; then
    exec venv/bin/python mila_menu.py "$@"
else
    exec python3 mila_menu.py "$@"
fi