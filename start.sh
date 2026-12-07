#!/bin/bash
set -e

cd "$(dirname "$0")"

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
elif [ "$LLM_PROVIDER" = "ollama" ]; then
    # Ollama não precisa de API key, só verifica se o servidor responde
    OLLAMA_URL="${OLLAMA_BASE_URL:-http://localhost:11434}"
    echo "🔍 Verificando Ollama em $OLLAMA_URL..."
    if ! curl -s -f "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
        echo "❌ Ollama não responde em $OLLAMA_URL"
        echo "   Inicie com: ollama serve"
        echo "   Ou configure OLLAMA_BASE_URL no .env se estiver em outro host"
        exit 1
    fi
    echo "✅ Ollama conectado"
    echo "📦 Modelo texto: ${OLLAMA_MODEL:-llama3.1:8b}"
    echo "👁️ Modelo visão: ${OLLAMA_VISION_MODEL:-llava:7b}"
    # Auto-pull opcional
    if [ "${OLLAMA_AUTO_PULL:-true}" = "true" ]; then
        echo "📥 Verificando/baixando modelos..."
        for model in "${OLLAMA_MODEL:-llama3.1:8b}" "${OLLAMA_VISION_MODEL:-llava:7b}"; do
            if ! curl -s "$OLLAMA_URL/api/tags" | jq -e ".models[] | select(.name == \"$model\")" >/dev/null; then
                echo "   Baixando $model..."
                curl -s -X POST "$OLLAMA_URL/api/pull" -H "Content-Type: application/json" -d "{\"name\": \"$model\", \"stream\": false}" >/dev/null
                echo "   ✅ $model pronto"
            else
                echo "   ✅ $model já existe"
            fi
        done
    fi
else
    echo "❌ LLM_PROVIDER inválido: $LLM_PROVIDER (use 'groq', 'nvidia', 'openai', 'openrouter' ou 'ollama')"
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
    echo "📱 Instância criada! Conecte o WhatsApp:"
    echo "   1. Acesse: $EVOLUTION_SERVER_URL/manager"
    echo "   2. Clique na instância '$EVOLUTION_INSTANCE_NAME'"
    echo "   3. Escaneie o QR Code com seu WhatsApp"
    echo ""
    echo "⏳ Aguardando conexão... (pressione Ctrl+C quando conectar e rode novamente)"
    # Fica rodando para mostrar QR code no manager
    docker compose logs -f evolution-api
else
    echo "✅ Instância já existe. Verificando estado..."
    STATE=$(curl -s -H "apikey: $EVOLUTION_API_KEY" "$EVOLUTION_SERVER_URL/instance/connectionState/$EVOLUTION_INSTANCE_NAME" | jq -r '.instance.state' 2>/dev/null || echo "unknown")
    echo "📱 Estado: $STATE"

    if [ "$STATE" != "open" ]; then
        echo "⚠️  WhatsApp não conectado. Conecte via painel:"
        echo "   $EVOLUTION_SERVER_URL/manager"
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