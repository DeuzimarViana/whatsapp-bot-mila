# Mila — Bot de WhatsApp com Evolution API + IA

> Repositório: https://github.com/DeuzimarViana/whatsapp-bot-mila

Bot de WhatsApp rodando **localmente** com a persona **Mila**, memória de longo prazo e compreensão de fotos, vídeos, áudios e documentos.

> Testado em Linux Mint com Docker, Evolution API 2.3.8 e NVIDIA API.

---

## ✨ Funcionalidades

- 💬 **Conversa no privado sem gatilho** — qualquer mensagem recebe resposta.
- 👥 **Grupos** — responde apenas com `!mila` ou menção `@Mila` (ou ignora, se configurado).
- 🎭 **Persona Mila** — conversa casual, curta e humana, com limites de segurança.
- 🧠 **Memória de longo prazo** — perfil do contato, resumo das conversas antigas e histórico recente.
- 📷 **Fotos e figurinhas** — descritas por um modelo de visão (NVIDIA VLM).
- 🎤 **Áudios e mensagens de voz** — transcritos localmente com Whisper (português).
- 🎬 **Vídeos** — quadros extraídos + áudio transcrito para a IA entender o conteúdo.
- 📄 **Documentos** — leitura de PDF, TXT, CSV, JSON e imagens enviadas como arquivo.
- 👁️ **Visualização única** — desembrulha mídia `viewOnce` antes de processar.
- ✂️ **Respostas divididas** — a persona pode enviar várias mensagens usando `---`.
- ⌨️ **"Digitando..." realista** — o WhatsApp mostra a Mila digitando enquanto a resposta é preparada.
- 🐳 **Tudo local** — Evolution API, Postgres e Redis via Docker Compose.

---

## 🏗️ Arquitetura

```text
WhatsApp
   │
   ▼
Evolution API (Docker)  ──webhook──▶  bot.py (Python/aiohttp)
   │                                      │
   │                                      ├── NVIDIA LLM (texto/persona)
   │                                      ├── NVIDIA VLM (visão)
   │                                      └── Whisper local (áudio)
   ▼                                      │
Postgres + Redis                          ▼
                                   memória em memory.json
```

O bot descobre automaticamente o gateway da rede Docker para registrar o webhook
(`WEBHOOK_URL` vazio). Se a descoberta falhar, defina a URL manualmente no `.env`.

---

## 📋 Requisitos

- Linux (testado em Linux Mint)
- Docker + Docker Compose
- Python 3.10+
- `ffmpeg` / `ffprobe`
- `pdftotext` (pacote `poppler-utils`)
- `jq` e `curl`
- Chave da NVIDIA (ou Groq, opcional)
- ~2 GB livres em disco (o modelo Whisper `small` é baixado na primeira vez)

Instalação dos utilitários no Ubuntu/Mint:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin python3 python3-venv \
  ffmpeg poppler-utils jq curl
```

---

## 🚀 Início rápido

```bash
# 1. Clone o repositório
git clone https://github.com/DeuzimarViana/whatsapp-bot-mila.git whatsapp-bot
cd whatsapp-bot

# 2. Configure
cp .env.example .env
nano .env   # preencha NVIDIA_API_KEY e EVOLUTION_API_KEY

# 3. Dê permissão aos scripts
chmod +x start.sh stop.sh

# 4. Suba tudo
./start.sh
```

Na primeira execução:

1. O script sobe Evolution API, Postgres e Redis.
2. Cria a instância `mila` (se ainda não existir).
3. Abra o painel: **http://localhost:8080/manager**
4. Clique na instância → **escaneie o QR Code** com o WhatsApp.
5. Quando o estado estiver `open`, rode `./start.sh` novamente (se o script ficou aguardando logs).

> O bot Python roda em foreground. Para parar: `Ctrl+C` ou `./stop.sh`.

---

## ⚙️ Configuração principal (`.env`)

| Variável | Padrão | Descrição |
|---|---|---|
| `EVOLUTION_API_KEY` | — | Chave de autenticação da Evolution API. Use uma forte. |
| `EVOLUTION_SERVER_URL` | `http://localhost:8080` | URL local da Evolution API. |
| `EVOLUTION_INSTANCE_NAME` | `mila` | Nome da instância do WhatsApp. |
| `LLM_PROVIDER` | `nvidia` | `nvidia` ou `groq`. |
| `NVIDIA_API_KEY` | — | Chave `nvapi-...`. |
| `NVIDIA_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | Modelo de texto/persona. |
| `NVIDIA_VISION_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Modelo de visão. |
| `BOT_NAME` | `Mila` | Nome usado em menções. |
| `BOT_TRIGGER` | `!mila` | Gatilho para grupos/comandos. |
| `BOT_IGNORE_GROUPS` | `true` | Ignora grupos por completo. |
| `BOT_TYPING` | `true` | Mostra "digitando..." no WhatsApp. |
| `BOT_TYPING_REFRESH` | `6` | Segundos entre cada renovação do "digitando...". |
| `WEBHOOK_PORT` | `5000` | Porta local do webhook. |
| `WEBHOOK_URL` | vazio | Força uma URL de webhook específica. |
| `MEMORY_FILE` | `memory.json` | Arquivo da memória. |
| `MEMORY_RECENT` | `40` | Mensagens recentes enviadas ao modelo. |
| `MEMORY_KEEP_RECENT` | `20` | Mensagens mantidas após consolidação. |
| `MEMORY_CONSOLIDATE_EVERY` | `12` | Trocas até consolidar perfil + resumo. |
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`... |
| `WHISPER_LANGUAGE` | `pt` | Idioma da transcrição. |
| `POSTGRES_PASSWORD` | `postgres` | Senha do Postgres (veja observação abaixo). |

> **Postgres:** se você alterar `POSTGRES_PASSWORD` depois que o volume já foi criado,
> será necessário recriar o volume: `docker compose down -v` (isso apaga o histórico da Evolution API).

### Modelos NVIDIA

Os IDs mudam com o tempo. Para listar os disponíveis:

```bash
curl -s https://integrate.api.nvidia.com/v1/models \
  -H "Authorization: Bearer $NVIDIA_API_KEY" | jq -r '.data[].id' | sort
```

Use um modelo de texto para `NVIDIA_MODEL` e um modelo de visão (com `vl` no nome)
para `NVIDIA_VISION_MODEL`.

---

## 🧠 Como funciona a memória

Cada contato tem um registro em `memory.json`:

```json
{
  "version": 2,
  "contacts": {
    "5583...": {
      "profile": {
        "nome": "...",
        "idade": "...",
        "cidade": "...",
        "trabalho": "...",
        "relacionamento": "...",
        "familia": "...",
        "gostos": [],
        "nao_gosta": [],
        "planos": [],
        "fatos_importantes": [],
        "tom_ideal": "..."
      },
      "summary": "resumo das conversas antigas...",
      "messages": [],
      "stats": { "total_messages": 0, "consolidations": 0 },
      "pending": 0
    }
  }
}
```

- **Histórico recente**: últimas `MEMORY_RECENT` mensagens entram no contexto.
- **Perfil + resumo**: injetados no prompt do sistema em todas as respostas.
- **Consolidação**: a cada `MEMORY_CONSOLIDATE_EVERY` trocas, uma chamada em background
  resume as mensagens antigas e atualiza o perfil, sem atrasar a resposta.
- **Persistência**: tudo é salvo de forma atômica em `memory.json` e sobrevive a reinícios.
- **Privacidade**: `memory.json` está no `.gitignore` e **não deve ser comitado**.

Para começar do zero com um contato (ou todos), pare o bot e apague `memory.json`.

---

## 🎞️ Como funciona a mídia

1. A mensagem chega pelo webhook com `message_id`.
2. O bot baixa o arquivo via `POST /chat/getBase64FromMediaMessage/{instância}`.
3. Dependendo do tipo:
   - **Imagem/figurinha** → convertida para JPEG e enviada ao modelo de visão.
   - **Áudio** → transcrito pelo Whisper local (`faster-whisper`).
   - **Vídeo** → `ffmpeg` extrai até 3 quadros + faixa de áudio; quadros vão para a visão e o áudio para o Whisper.
   - **Documento** → PDF via `pdftotext`; texto puro via decode UTF-8; imagens via visão.
4. O resultado vira texto no formato `[O usuário enviou ...]` e é enviado ao LLM principal.
5. A resposta segue a persona e é salva na memória.

O primeiro áudio após iniciar o bot pode demorar alguns segundos, pois o modelo Whisper
é carregado na memória na primeira transcrição.

---

## 🛠️ Comandos úteis

```bash
# Iniciar bot + containers
./start.sh

# Parar bot + containers
./stop.sh

# Ver logs da Evolution API
docker compose logs -f evolution-api

# Ver logs do bot (se estiver rodando em background)
tail -f /tmp/opencode/bot.log

# Saúde do webhook
curl http://localhost:5000/health

# Testar webhook manualmente
curl -X POST http://localhost:5000/webhook \
  -H "Content-Type: application/json" \
  -d '{"event":"messages.upsert","data":{"key":{"remoteJid":"5511999999999@s.whatsapp.net","fromMe":false,"id":"teste1"},"message":{"conversation":"oi"}}}'

# Reiniciar só o bot (sem Docker)
lsof -ti :5000 | xargs kill -9
source venv/bin/activate && python bot.py

# Ver estado da instância
curl -s -H "apikey: $EVOLUTION_API_KEY" \
  http://localhost:8080/instance/connectionState/mila | jq
```

---

## 📁 Estrutura do projeto

```text
whatsapp-bot/
├── bot.py               # Bot: webhook, persona, memória, mídia e LLM
├── docker-compose.yml   # Evolution API + Postgres + Redis
├── requirements.txt     # Dependências Python
├── start.sh             # Sobe containers, instala deps e inicia o bot
├── stop.sh              # Para o bot e os containers
├── .env.example         # Template de configuração (sem segredos)
├── .gitignore           # Protege .env, memory.json e venv
├── README.md
├── memory.json          # Gerado em runtime (NÃO comitado)
├── .seen_messages.json  # Controle de duplicatas (NÃO comitado)
└── venv/                # Criado automaticamente (NÃO comitado)
```

---

## 🐛 Solução de problemas

| Problema | Causa / solução |
|---|---|
| `Erro NVIDIA API: 404` | Modelo inexistente. Liste `/v1/models` e use o ID exato. |
| Bot não recebe webhook | Firewall bloqueando o container. Libere a porta para a rede Docker: `sudo ufw allow from 172.16.0.0/12 to any port 5000 proto tcp`. |
| Webhook registra mas não chega | Teste de dentro do container: `docker compose exec evolution-api node -e "fetch('http://172.18.0.1:5000/health').then(r=>console.log(r.status)).catch(e=>console.log(e.message))"`. Ajuste `WEBHOOK_URL` se o gateway for outro. |
| Porta 5000 em uso | `lsof -ti :5000 \| xargs kill -9` e rode de novo. |
| WhatsApp desconectado | Abra `http://localhost:8080/manager`, escaneie o QR e confira o estado `open`. |
| Áudio demora / erro no Whisper | O modelo é baixado na primeira execução. Verifique rede e espaço em disco. Para mais velocidade, use `WHISPER_MODEL=base`. |
| Vídeo muito grande | O download e o `ffmpeg` podem demorar. Prefira vídeos curtos; o bot usa até 3 quadros. |
| Memória estranha ou antiga | Pare o bot e remova `memory.json` para recomeçar. |
| `GROQ_API_KEY` vazia | Use `LLM_PROVIDER=nvidia` ou configure uma chave Groq válida. |
| Container `db` unhealthy | Veja `docker compose logs db`; se mudou a senha, recrie o volume com `docker compose down -v`. |

### Verificação rápida do webhook

```bash
# No host
curl -s http://localhost:5000/health

# De dentro do container (deve retornar 200)
docker compose exec evolution-api node -e \
  "fetch('http://172.18.0.1:5000/health').then(r=>console.log(r.status)).catch(e=>console.log(e.message))"
```

Se o segundo falhar, o problema é rede/firewall, não o bot.

---

## 🔒 Segurança e privacidade

- `.env` contém chaves de API e **nunca** deve ser comitado.
- `memory.json` contém conversas reais e também está no `.gitignore`.
- Se uma chave vazar, revogue e gere outra imediatamente.
- Use uma `EVOLUTION_API_KEY` forte; a padrão serve apenas para testes locais.
- Automatizar o WhatsApp pode violar os termos de uso. Use com responsabilidade,
  apenas em números/contas que você controla.
- O projeto é para uso pessoal/educacional; não há garantia de disponibilidade.

---

## 📌 Status

- Evolution API: `2.3.8`
- Modelo de texto: `nvidia/nemotron-3-ultra-550b-a55b`
- Modelo de visão: `nvidia/nemotron-3.5-super-vl-120b-a12b`
- Transcrição: `faster-whisper` (`small`, CPU, int8)
