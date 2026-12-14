#!/bin/bash
set -e

cd "$(dirname "$0")"

# Função para abrir navegador com o QR code
open_qr_code_browser() {
    local url="$1"
    echo "🌐 Abrindo QR Code no navegador: $url"
    
    # Tenta vários comandos para abrir o navegador (Linux)
    if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$url" >/dev/null 2>&1 &
    elif command -v gnome-open >/dev/null 2>&1; then
        gnome-open "$url" >/dev/null 2>&1 &
    elif command -v kde-open >/dev/null 2>&1; then
        kde-open "$url" >/dev/null 2>&1 &
    elif command -v firefox >/dev/null 2>&1; then
        firefox "$url" >/dev/null 2>&1 &
    elif command -v chromium-browser >/dev/null 2>&1; then
        chromium-browser "$url" >/dev/null 2>&1 &
    elif command -v google-chrome >/dev/null 2>&1; then
        google-chrome "$url" >/dev/null 2>&1 &
    else
        echo "⚠️  Não foi possível abrir o navegador automaticamente."
        echo "   Acesse manualmente: $url"
        return 1
    fi
    return 0
}

echo "🚀 Iniciando WhatsApp Bot (Evolution API + LLM)"
echo "================================================="

# Dependências básicas
for cmd in docker curl jq python3; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "❌ Comando '$cmd' não encontrado. Instale antes de continuar."
        exit 1
    fi
done
if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "⚠️  ffmpeg não encontrado — fotos/vídeos/áudios não serão processados."
    echo "   Instale com: sudo apt install ffmpeg"
fi
if ! command -v pdftotext >/dev/null 2>&1; then
    echo "⚠️  pdftotext não encontrado — leitura de PDF desativada."
    echo "   Instale com: sudo apt install poppler-utils"
fi

# Verifica .env
if [ ! -f .env ]; then
    echo "⚠️  Arquivo .env não encontrado. Copiando de .env.example..."
    cp .env.example .env
    echo ""
    echo "📝 EDITE o arquivo .env e configure:"
    echo "   1. LLM_PROVIDER=groq, nvidia, openai ou openrouter"
    echo "   2. A API key correspondente"
    echo "   ou use o menu interativo: ./mila-menu.sh"
    echo "   nano .env"
    echo ""
    echo "👉 Groq key:  https://console.groq.com/keys"
    echo "👉 NVIDIA key: https://build.nvidia.com/explore/discover"
    exit 1
fi

# Carrega variáveis
set -a
source .env
set +a

# Valida provider
LLM_PROVIDER=${LLM_PROVIDER:-groq}
echo "🤖 Provider LLM: $LLM_PROVIDER"

if [ "$LLM_PROVIDER" = "groq" ]; then
    if [ -z "$GROQ_API_KEY" ] || [ "$GROQ_API_KEY" = "sua_groq_api_key_aqui" ]; then
        echo "❌ GROQ_API_KEY não configurada no .env"
        echo "👉 Edite o .env e coloque sua key: https://console.groq.com/keys"
        exit 1
    fi
    echo "📦 Modelo: ${GROQ_MODEL:-llama-3.1-70b-versatile}"
elif [ "$LLM_PROVIDER" = "nvidia" ]; then
    if [ -z "$NVIDIA_API_KEY" ] || [ "$NVIDIA_API_KEY" = "sua_nvidia_api_key_aqui" ]; then
        echo "❌ NVIDIA_API_KEY não configurada no .env"
        echo "👉 Edite o .env e coloque sua key: https://build.nvidia.com/explore/discover"
        exit 1
    fi
    echo "📦 Modelo: ${NVIDIA_MODEL:-nvidia/nemotron-3-ultra-550b-a55b}"
elif [ "$LLM_PROVIDER" = "openai" ]; then
    if [ -z "$OPENAI_API_KEY" ] || [ "$OPENAI_API_KEY" = "sua_openai_api_key_aqui" ]; then
        echo "❌ OPENAI_API_KEY não configurada no .env"
        echo "👉 Edite o .env ou use ./mila-menu.sh (opção 1)"
        exit 1
    fi
    echo "📦 Modelo: ${OPENAI_MODEL:-gpt-4o-mini}"
    echo "🔗 Base URL: ${OPENAI_BASE_URL:-https://api.openai.com/v1}"
elif [ "$LLM_PROVIDER" = "openrouter" ]; then
    if [ -z "$OPENROUTER_API_KEY" ] || [ "$OPENROUTER_API_KEY" = "sua_openrouter_api_key_aqui" ]; then
        echo "❌ OPENROUTER_API_KEY não configurada no .env"
        echo "👉 Edite o .env ou use ./mila-menu.sh (opção 1 → OpenRouter)"
        exit 1
    fi
    echo "📦 Modelo: ${OPENROUTER_MODEL:-openai/gpt-4o-mini}"
    echo "🔗 Base URL: ${OPENROUTER_BASE_URL:-https://openrouter.ai/api/v1}"
else
    echo "❌ LLM_PROVIDER inválido: $LLM_PROVIDER (use 'groq', 'nvidia', 'openai' ou 'openrouter')"
    exit 1
fi

# Sobe Evolution API
echo "🐳 Subindo Evolution API (Postgres + Redis)..."
docker compose up -d

# Aguarda banco ficar pronto
echo "⏳ Aguardando serviços ficarem prontos..."
sleep 10

# Painel sempre visível (a chave está no .env)
echo ""
echo "🌐 Painel Evolution API: $EVOLUTION_SERVER_URL/manager"
echo "   Login: URL $EVOLUTION_SERVER_URL · API Key do .env"
echo ""

# Verifica se instância existe, senão cria
echo "🔍 Verificando instância '$EVOLUTION_INSTANCE_NAME'..."
INSTANCE_EXISTS=$(curl -s -H "apikey: $EVOLUTION_API_KEY" "$EVOLUTION_SERVER_URL/instance/fetchInstances" | jq -r ".[] | select(.name == \"$EVOLUTION_INSTANCE_NAME\") | .name" 2>/dev/null || echo "")

if [ -z "$INSTANCE_EXISTS" ]; then
    echo "📱 Criando instância '$EVOLUTION_INSTANCE_NAME'..."
    curl -s -X POST "$EVOLUTION_SERVER_URL/instance/create" \
        -H "apikey: $EVOLUTION_API_KEY" \
        -H "Content-Type: application/json" \
        -d "{\"instanceName\": \"$EVOLUTION_INSTANCE_NAME\", \"qrcode\": true, \"integration\": \"WHATSAPP-BAILEYS\"}" | jq .
    echo ""
    echo "📱 Instância criada! Abrindo QR Code no navegador..."
    open_qr_code_browser "$EVOLUTION_SERVER_URL/manager"
    echo ""
    echo "⏳ Aguardando conexão... (pressione Ctrl+C quando conectar e rode novamente)"
    # Fica rodando para mostrar QR code no manager
    docker compose logs -f evolution-api
else
    echo "✅ Instância já existe. Verificando estado..."
    STATE=$(curl -s -H "apikey: $EVOLUTION_API_KEY" "$EVOLUTION_SERVER_URL/instance/connectionState/$EVOLUTION_INSTANCE_NAME" | jq -r '.instance.state' 2>/dev/null || echo "unknown")
    echo "📱 Estado: $STATE"

    if [ "$STATE" != "open" ]; then
        echo "⚠️  WhatsApp não conectado. Abrindo QR Code no navegador..."
        open_qr_code_browser "$EVOLUTION_SERVER_URL/manager"
        echo ""
        echo "⏳ Aguardando conexão... (Ctrl+C para sair e tentar depois)"
        docker compose logs -f evolution-api
    fi
fi

# Instala dependências Python se necessário
if [ ! -d "venv" ]; then
    echo "🐍 Criando virtualenv..."
    python3 -m venv venv
fi

echo "📦 Instalando dependências..."
source venv/bin/activate
pip install -q -r requirements.txt

# Inicia bot
echo "🤖 Iniciando bot Python com $LLM_PROVIDER..."
python bot.py >> /tmp/opencode/bot-python.log 2>&1 &
echo "📝 Logs do Python: tail -f /tmp/opencode/bot-python.log"
echo "📝 Logs do Evolution: docker compose logs -f evolution-api"