<p align="center">
  <img src="banner.svg" alt="Mila — Bot de WhatsApp com IA, memória de longo prazo e voz" width="100%">
</p>

# Mila — Bot de WhatsApp com Evolution API + IA

> Repositório: https://github.com/DeuzimarViana/whatsapp-bot-mila

Bot de WhatsApp rodando **localmente** com a persona **Mila**, memória de longo prazo, compreensão de fotos, vídeos, áudios e documentos — e um menu interativo para configurar tudo.

> Testado em Linux Mint com Docker, Evolution API 2.3.8 e NVIDIA API.

---

## ✨ Funcionalidades

- 💬 **Conversa no privado sem gatilho** — qualquer mensagem recebe resposta.
- 👥 **Grupos** — responde apenas com `!mila` ou menção `@Mila` (ou ignora, se configurado).
- 🎭 **Persona Mila** — conversa casual, curta e humana, com limites de segurança.
- 🧩 **Personalidades externas** — crie/ative prompts próprios em `personas/*.txt`.
- 🧠 **Memória de longo prazo** — perfil do contato, resumo das conversas antigas e histórico recente.
- 📷 **Fotos e figurinhas** — descritas por um modelo de visão (NVIDIA VLM ou OpenAI).
- 🎤 **Áudios e mensagens de voz** — transcritos localmente com Whisper (português).
- 🎬 **Vídeos** — quadros extraídos + áudio transcrito para a IA entender o conteúdo.
- 📄 **Documentos** — leitura de PDF, TXT, CSV, JSON e imagens enviadas como arquivo.
- 📤 **Mídia de saída** — a Mila envia fotos, vídeos e áudios locais pelo WhatsApp.
- 👁️ **Visualização única** — desembrulha mídia `viewOnce` antes de processar.
- ✂️ **Respostas divididas** — a persona pode enviar várias mensagens usando `---`.
- ⌨️ **"Digitando..." realista** — o WhatsApp mostra a Mila digitando enquanto a resposta é preparada.
- 🎛️ **Menu de configuração** — APIs, modelos, personas, mídia e reset com banner interativo.
- 🐳 **Tudo local** — Evolution API, Postgres e Redis via Docker Compose.

---

## 📸 Screenshots

### Menu de configuração

Banner, status do bot e opções de APIs, modelos, personas, mídia e reset.

![Menu de configuração](docs/screenshots/menu.png)

### Conversa com a Mila

Respostas curtas e humanas, divididas em várias mensagens com `---`.

![Conversa com a Mila](docs/screenshots/conversa.png)

### Mídia e áudio

A Mila entendendo foto, áudio transcrito pelo Whisper e enviando mídia local.

| Foto / figurinha | Áudio transcrito | Mídia enviada |
| :---: | :---: | :---: |
| ![Foto](docs/screenshots/foto.png) | ![Áudio](docs/screenshots/audio.png) | ![Mídia enviada](docs/screenshots/midia-enviada.png) |

### Painel da Evolution API

Instância `mila` com estado `open` em `http://localhost:8080/manager`.

![Painel da Evolution API](docs/screenshots/evolution-manager.png)

---

## 🏗️ Arquitetura

```text
WhatsApp
   │
   ▼
Evolution API (Docker)  ──webhook──▶  bot.py (Python/aiohttp)
   │                                      │
   │                                      ├── LLM (NVIDIA, Groq, OpenRouter ou OpenAI-compatível)
   │                                      ├── VLM (visão)
   │                                      └── Whisper local (áudio)
   ▼                                      │
Postgres + Redis                          ▼
                              memória (memory.json) + mídia (midia/)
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
- Chave da NVIDIA (ou Groq/OpenRouter/OpenAI-compatível, opcional)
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

# 2. Dê permissão aos scripts
chmod +x start.sh stop.sh mila-menu.sh

# 3. Configure (recomendado: menu interativo)
cp .env.example .env
./mila-menu.sh        # APIs, modelos, persona e mídia

# ou edite direto: nano .env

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

## 🎛️ Menu de configuração

O script `mila-menu.sh` abre um menu numérico com banner e status do bot:

```bash
./mila-menu.sh
```

Opções principais:

| Opção | O que faz |
|---|---|
| **1 · APIs e provedores** | Configura NVIDIA, Groq, OpenRouter ou qualquer API compatível com OpenAI (DeepSeek, Together, Ollama...), testa a conexão, **lista os modelos disponíveis** e troca a chave/modelo. |
| **2 · Modelos de IA** | Altera modelo de texto, visão NVIDIA/OpenAI/OpenRouter, Whisper e lista modelos do provider. |
| **3 · Personalidades** | Ativa a Mila padrão, cria/edita/exclui prompts em `personas/` e reinicia o bot. |
| **4 · Mídia** | Lista, importa e limpa fotos/vídeos/áudios da pasta `midia/`. |
| **5 · Status detalhado** | Mostra provider, modelos, persona, memória, mídia e containers. |
| **6 · Resetar dados** | Zera conversas, mensagens vistas, mídias ou o `.env` — sempre com backup em `backups/`. |
| **7 · Reiniciar bot** | Para e sobe o bot novamente em background. |

O menu altera apenas o `.env` e arquivos locais; nenhuma chave é enviada para fora.
Todo salvamento do `.env` gera um backup em `backups/`.

### Personalidades

Cada arquivo `.txt` ou `.md` em `personas/` é um prompt completo. A opção **3**
cria um template, abre o editor e grava `PERSONA_FILE=personas/arquivo.txt` no `.env`.
Com `PERSONA_FILE` vazio, a Mila embutida no `bot.py` é usada.

---

## ⚙️ Configuração principal (`.env`)

| Variável | Padrão | Descrição |
|---|---|---|
| `EVOLUTION_API_KEY` | — | Chave de autenticação da Evolution API. Use uma forte. |
| `EVOLUTION_SERVER_URL` | `http://localhost:8080` | URL local da Evolution API. |
| `EVOLUTION_INSTANCE_NAME` | `mila` | Nome da instância do WhatsApp. |
| `LLM_PROVIDER` | `nvidia` | `nvidia`, `groq`, `openai` (API compatível) ou `openrouter`. |
| `NVIDIA_API_KEY` | — | Chave `nvapi-...`. |
| `NVIDIA_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b` | Modelo de texto/persona. |
| `NVIDIA_VISION_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Modelo de visão. |
| `GROQ_API_KEY` | vazio | Chave Groq (opcional). |
| `GROQ_MODEL` | `llama-3.1-70b-versatile` | Modelo Groq (opcional). |
| `OPENAI_API_KEY` | vazio | Chave OpenAI ou de API compatível. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | URL da API compatível. |
| `OPENAI_MODEL` | `gpt-4o-mini` | Modelo de texto da API compatível. |
| `OPENAI_VISION_MODEL` | vazio | Modelo de visão opcional; vazio usa NVIDIA. |
| `OPENROUTER_API_KEY` | vazio | Chave do OpenRouter (`sk-or-...`). |
| `OPENROUTER_MODEL` | `nvidia/nemotron-3-ultra-550b-a55b:free` | Modelo de texto (`provedor/modelo`). `:free` = custo 0. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | URL da API do OpenRouter. |
| `OPENROUTER_VISION_MODEL` | `particle-ai/particle-1:free` | Modelo de visão do OpenRouter. |
| `BOT_NAME` | `Mila` | Nome usado em menções. |
| `BOT_TRIGGER` | `!mila` | Gatilho para grupos/comandos. |
| `BOT_IGNORE_GROUPS` | `true` | Ignora grupos por completo. |
| `BOT_GROUP_MODE` | `mention` | Como responder em grupos: `mention` (só @/trigger/reply) ou `all` (tudo). |
| `BOT_GROUP_MAX_MSGS` | `3` | Máx mensagens por resposta no grupo. |
| `GROUP_RECOGNITION` | `true` | Reconhece contatos do privado no grupo (nome, intimidade, tom_ideal). |
| `GROUP_SHARE_PRIVATE_FACTS` | `false` | Compartilha fatos privados no grupo (dono sempre vê tudo). |
| `BOT_TYPING` | `true` | Mostra "digitando..." no WhatsApp. |
| `BOT_TYPING_HOLD` | `20` | Segundos que cada chamada segura o "digitando..." (reafirmado até a resposta ficar pronta). |
| `PERSONA_FILE` | vazio | Prompt de personalidade externo (`personas/*.txt`). |
| `MEDIA_DIR` | `midia` | Pasta com fotos/vídeos/áudios que ela pode enviar. |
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

### APIs compatíveis com OpenAI

Para OpenAI, DeepSeek, Together, Ollama e similares, escolha
`LLM_PROVIDER=openai` e configure `OPENAI_API_KEY`, `OPENAI_BASE_URL` (terminando
em `/v1`) e `OPENAI_MODEL`. A visão pode continuar na NVIDIA ou usar
`OPENAI_VISION_MODEL`. O menu faz isso e testa a conexão automaticamente.

### OpenRouter

O OpenRouter reúne vários modelos (OpenAI, Anthropic, Google, Meta…) numa única API
compatível com OpenAI. Escolha **1 · APIs e provedores → 4 · OpenRouter** no menu,
cole a chave de https://openrouter.ai/keys e escolha o `OPENROUTER_MODEL` (formato
`provedor/modelo`, ex.: `openai/gpt-4o-mini`, `anthropic/claude-3.5-sonnet`).

**Listar modelos disponíveis:** ao informar a chave, o menu já oferece listar os
modelos na hora. Depois, use **1 · APIs e provedores → 6 · Listar modelos** ou
**2 · Modelos → 7 · Listar modelos** (com filtro por nome). Também dá para listar
manualmente:

```bash
curl -s https://openrouter.ai/api/v1/models \
  -H "Authorization: Bearer $OPENROUTER_API_KEY" | jq -r '.data[].id' | sort
```

Para visão, defina `OPENROUTER_VISION_MODEL` (ex.: `particle-ai/particle-1:free`). Se ficar
vazio, o bot usa o modelo de visão da NVIDIA.

> **Modelos `:free` e limites:** modelos com sufixo `:free` custam **0**. Contas com
> menos de US$ 10 em créditos têm limite de ~50 requisições/dia nos modelos free
> (20/min). Se precisar de mais, adicione créditos em
> https://openrouter.ai/settings/credits ou use um modelo pago (ex.: `openai/gpt-4o-mini`)
> ajustando `OPENROUTER_MODEL`. Modelos "reasoning" podem gastar os tokens em
> raciocínio; prefira os que respondem direto (como os usados por padrão).

### Ollama (modelos 100% locais)

O **Ollama** roda modelos open-source (Llama, Qwen, Phi, Gemma, etc.) na sua máquina
sem precisar de API key, internet ou custo por token.

**Requisitos:**
- Ollama instalado e rodando: `ollama serve` (porta padrão 11434)
- Memória RAM suficiente pro modelo (ex.: 8 GB para Llama 3.1 8B, 16 GB para 70B)
- Opcional: GPU para aceleração (CUDA/Metal/ROCm)

**Configuração no `.env`:**
```env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434   # ou IP do servidor Ollama
OLLAMA_MODEL=llama3.1:8b                 # modelo de texto
OLLAMA_VISION_MODEL=llava:7b             # modelo de visão (fotos/figurinhas)
OLLAMA_AUTO_PULL=true                    # baixa auto se não existir
OLLAMA_TIMEOUT=300                       # timeout maior pra modelos grandes
```

**Modelos recomendados (texto):**
| Modelo | Tamanho | RAM mínima | Destaque |
|--------|---------|------------|----------|
| `llama3.1:8b` | 4.7 GB | 8 GB | Equilibrado, bom em PT-BR |
| `llama3.1:70b` | 40 GB | 48 GB | Top quality, raciocínio forte |
| `qwen2.5:7b` | 4.4 GB | 8 GB | Forte em código/PT-BR |
| `qwen2.5:14b` | 8.2 GB | 16 GB | Melhor qualidade |
| `phi3:14b` | 7.9 GB | 16 GB | Microsoft, bom raciocínio |
| `gemma2:9b` | 5.5 GB | 10 GB | Google, eficiente |
| `nemotron3:8b` | 4.7 GB | 8 GB | NVIDIA, otimizado |

**Modelos de visão (fotos/figurinhas):**
| Modelo | Tamanho | RAM mínima |
|--------|---------|------------|
| `llava:7b` | 4.7 GB | 8 GB |
| `llava:13b` | 8 GB | 16 GB |
| `llava:34b` | 20 GB | 32 GB |
| `moondream` | 1.8 GB | 4 GB (rápido, leve) |

**Instalação rápida:**
```bash
# Linux/macOS
curl -fsSL https://ollama.com/install.sh | sh

# Windows
winget install Ollama.Ollama

# Inicia servidor
ollama serve

# Baixa modelos (o bot faz auto com OLLAMA_AUTO_PULL=true)
ollama pull llama3.1:8b
ollama pull llava:7b
```

**Vantagens:**
- ✅ Custo zero (roda no seu hardware)
- ✅ Privacidade total (dados não saem da sua rede)
- ✅ Sem rate limit, sem quota, sem API key
- ✅ Funciona offline
- ✅ Modelos de visão inclusos (llava)

**Limitações:**
- Precisa de hardware decente (RAM/GPU)
- Modelos menores perdem qualidade vs GPT-4o/Claude
- Primeira resposta demora se modelo não carregado (warm-up)

**Dica:** Para produção 24/7, use `OLLAMA_KEEP_ALIVE=24h` no ambiente do Ollama
(evita descarregar modelo entre requisições).

---

### Fallback automático entre providers

### Fallback automático (quando um modelo falha)

O bot tenta de novo com backoff em `429`/`5xx` e troca de modelo/provider quando precisa:

1. **Modelo principal** do provider ativo.
2. **`LLM_FALLBACK_MODELS`** — modelos reserva do **mesmo provider**, separados por vírgula.
   Útil para 402 (sem crédito), 429 e resposta vazia (ex.: modelos "reasoning" que não devolvem texto).
3. **`LLM_FALLBACK_PROVIDERS`** — providers reserva (ex.: `nvidia,groq`), usados na ordem.
   Só entram na cadeia se a chave estiver configurada.

Exemplo (`.env` atual, usando OpenRouter free e NVIDIA como reserva):

```env
LLM_FALLBACK_MODELS=baidu/ernie-5.5-flash-preview:free,particle-ai/particle-1:free
LLM_FALLBACK_ATTEMPTS=1
LLM_FALLBACK_PROVIDERS=nvidia
```

Se tudo falhar, a Mila não manda erro técnico: no privado responde com uma frase natural
("deu um branco aqui kkkk me manda de novo?") e, em grupo, fica em silêncio. Erros como
`402`/`429` **nunca aparecem no chat** (privado ou grupo) — ficam só no log do bot. A frase
do privado é configurável em `LLM_ERROR_REPLY` (deixe vazio para silêncio total), e qualquer
trecho de resposta com aparência de erro técnico é descartado antes do envio.

> Os modelos de fallback são específicos de cada provider — IDs do OpenRouter não
> funcionam na NVIDIA. Por isso `LLM_FALLBACK_MODELS` vale só para o provider principal.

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

## 📤 Mídia que a Mila envia

Coloque arquivos em `midia/`:

```text
midia/
├── fotos/      jpg, jpeg, png, webp, gif
├── videos/     mp4, mov, mkv, webm
├── audios/     mp3, ogg, opus, m4a, aac, wav, flac
└── stickers/   webp, png, jpg, jpeg, gif
```

No WhatsApp, peça de forma natural ou use os comandos:

| Pedido | Exemplo |
|---|---|
| Foto | `!foto` · "me manda uma foto" · "manda uma selfie" |
| Vídeo | `!video` · "manda um vídeo" |
| Áudio | `!audio` · "me manda um áudio" |
| Figurinha | `!fig` · "me manda uma figurinha" · "manda um sticker" |

Em grupos, use o gatilho: `!mila foto`, `!mila video`, `!mila audio`, `!mila fig`.

A Mila escolhe um arquivo aleatório (evitando repetir os últimos), usa a persona para
escrever uma legenda curta e envia. Limite: **16 MB por arquivo**. Áudios são enviados
como mensagem de voz quando possível. **Figurinhas são convertidas automaticamente para WebP** pelo Evolution API.

### Figurinhas recebidas (auto-save)

Toda figurinha que alguém manda para a Mila é salva automaticamente em `midia/stickers/`
(com hash do conteúdo no nome, evitando duplicatas) e já fica disponível para ela reenviar.
Para desativar, use `AUTO_SAVE_STICKERS=false` no `.env` ou o menu **2 · Modelos → 6**.

Para importar do computador sem mexer em pastas, use `./mila-menu.sh` → **4 · Mídia**.
O conteúdo de `midia/` fica fora do Git; apenas a estrutura e o README são versionados.

---

## 🛠️ Comandos úteis

```bash
# Menu de configuração (APIs, modelos, personas, mídia, reset)
./mila-menu.sh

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
├── mila_menu.py         # Menu interativo de configuração
├── mila-menu.sh         # Atalho para o menu
├── docker-compose.yml   # Evolution API + Postgres + Redis
├── requirements.txt     # Dependências Python
├── start.sh             # Sobe containers, instala deps e inicia o bot
├── stop.sh              # Para o bot e os containers
├── .env.example         # Template de configuração (sem segredos)
├── .gitignore           # Protege .env, memory.json, mídia e venv
├── README.md
├── personas/            # Prompts de personalidade (versionados)
├── midia/               # Fotos/vídeos/áudios/figurinhas para enviar
│   ├── fotos/
│   ├── videos/
│   ├── audios/
│   └── stickers/
├── memory.json          # Gerado em runtime (NÃO comitado)
├── .seen_messages.json  # Controle de duplicatas (NÃO comitado)
├── backups/             # Backups do menu (NÃO comitado)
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
| Memória estranha ou antiga | Use `./mila-menu.sh` → 6 → 1 (zera com backup) ou remova `memory.json`. |
| A Mila diz que não tem foto/figurinha | A pasta `midia/fotos` ou `midia/stickers` está vazia ou o formato não é aceito. Importe pelo menu (opção 4). |
| Mídia não envia | Arquivo maior que 16 MB ou formato fora da lista. Veja o log do bot. |
| Figurinha não envia | O Evolution API converte para WebP automaticamente. Verifique se o arquivo é imagem válida. |
| Persona não mudou | Confira `PERSONA_FILE` no `.env` e reinicie o bot (menu → 7). |
| API compatível retorna 404 | A `OPENAI_BASE_URL` deve terminar em `/v1` e o `OPENAI_MODEL` deve ser um ID válido do provedor. |
| Erro `429 Too Many Requests` | Limite de requisições do provedor (a NVIDIA gratuita é baixa). O bot já tenta de novo com backoff; reduza a rajada ajustando `LLM_MIN_INTERVAL` (ex.: `2.0`) e `LLM_MAX_ATTEMPTS`. Se persistir, troque o modelo/plano ou use `LLM_PROVIDER=groq`/`openai`. |
| Áudio vira arquivo em vez de voz | O formato/áudio não foi aceito como PTT; o bot tenta enviar como mídia normal. Prefira `.ogg`/`.opus`. |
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
- `midia/` e `backups/` podem conter arquivos pessoais e estão no `.gitignore`.
- Se uma chave vazar, revogue e gere outra imediatamente.
- Use uma `EVOLUTION_API_KEY` forte; a padrão serve apenas para testes locais.
- Automatizar o WhatsApp pode violar os termos de uso. Use com responsabilidade,
  apenas em números/contas que você controla.
- O projeto é para uso pessoal/educacional; não há garantia de disponibilidade.

---

## 📌 Status

- Evolution API: `2.3.8`
- Modelo de texto: configurável no menu (`NVIDIA`, `Groq`, `OpenRouter` ou OpenAI-compatível)
- Modelo de visão: `nvidia/nemotron-3.5-super-vl-120b-a12b` (ou OpenAI/OpenRouter)
- Transcrição: `faster-whisper` (`small`, CPU, int8)

---

## 📄 Licença

Distribuído sob a licença MIT. Veja o arquivo [LICENSE](LICENSE) para mais detalhes.
