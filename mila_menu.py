#!/usr/bin/env python3
"""
Mila — menu de configuração do bot.

Uso:
    ./mila-menu.sh          (recomendado)
    python3 mila_menu.py

Menu numérico para configurar APIs/modelos, personalidades, mídia e resetar dados.
Não depende de bibliotecas externas (apenas Python 3.10+).
"""

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
PERSONAS_DIR = ROOT / "personas"
MEDIA_DIR = ROOT / "midia"
BACKUPS_DIR = ROOT / "backups"
LOG_FILE = Path("/tmp/opencode/bot.log")
REPO_URL = "https://github.com/DeuzimarViana/whatsapp-bot-mila"

USE_COLOR = sys.stdout.isatty() and os.getenv("NO_COLOR") is None
RESET = "\033[0m" if USE_COLOR else ""
BOLD = "\033[1m" if USE_COLOR else ""
DIM = "\033[2m" if USE_COLOR else ""
PINK = "\033[95m" if USE_COLOR else ""
CYAN = "\033[96m" if USE_COLOR else ""
GREEN = "\033[92m" if USE_COLOR else ""
YELLOW = "\033[93m" if USE_COLOR else ""
RED = "\033[91m" if USE_COLOR else ""
BLUE = "\033[94m" if USE_COLOR else ""

PROVIDERS = {
    "nvidia": "NVIDIA",
    "groq": "Groq",
    "openai": "OpenAI / compatível",
    "openrouter": "OpenRouter",
}

MEDIA_KINDS = {
    "fotos": "Fotos",
    "videos": "Vídeos",
    "audios": "Áudios",
    "stickers": "Figurinhas",
}


# ---------------------------------------------------------------------------
# Utilidades gerais
# ---------------------------------------------------------------------------

def clear() -> None:
    if sys.stdout.isatty():
        os.system("clear")
    else:
        print("\n" * 2)


def pause(message: str = "Pressione Enter para continuar...") -> None:
    try:
        input(DIM + message + RESET)
    except (EOFError, KeyboardInterrupt):
        print()


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{CYAN}{prompt}{suffix}: {RESET}").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return value or default


def ask_secret(prompt: str, current: str = "") -> str:
    hint = f" (atual: {mask_secret(current)})" if current else ""
    try:
        value = input(f"{CYAN}{prompt}{hint}: {RESET}").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return current
    return value or current


def confirm(prompt: str, default: bool = False) -> bool:
    options = "s/N" if not default else "S/n"
    try:
        value = input(f"{YELLOW}{prompt} [{options}]: {RESET}").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not value:
        return default
    return value in ("s", "sim", "y", "yes")


def mask_secret(value: str) -> str:
    if not value:
        return "(vazia)"
    if len(value) <= 10:
        return value[:2] + "***"
    return f"{value[:6]}...{value[-4:]}"


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "persona"


def human_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def fail(message: str) -> None:
    print(f"{RED}✖ {message}{RESET}")


def ok(message: str) -> None:
    print(f"{GREEN}✔ {message}{RESET}")


def info(message: str) -> None:
    print(f"{CYAN}ℹ {message}{RESET}")


def warn(message: str) -> None:
    print(f"{YELLOW}⚠ {message}{RESET}")


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ---------------------------------------------------------------------------
# .env
# ---------------------------------------------------------------------------

class EnvFile:
    """Lê e edita o .env preservando comentários e a ordem das linhas."""

    def __init__(self, path: Path = ENV_PATH):
        self.path = path
        self.lines: list[str] = []
        if path.exists():
            self.lines = path.read_text(encoding="utf-8").splitlines()

    def get(self, key: str, default: str = "") -> str:
        for line in reversed(self.lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            if name.strip() == key:
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                return value
        return default

    @staticmethod
    def _format(value: str) -> str:
        if value == "":
            return ""
        if re.search(r"[\s#\"']", value):
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return value

    def set(self, key: str, value: str) -> None:
        value = str(value)
        new_line = f"{key}={self._format(value)}"
        for i, line in enumerate(self.lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name = stripped.split("=", 1)[0].strip()
            if name == key:
                self.lines[i] = new_line
                return
        if self.lines and self.lines[-1].strip():
            self.lines.append("")
        self.lines.append(new_line)

    def ensure_from_example(self) -> None:
        if not self.path.exists():
            if ENV_EXAMPLE.exists():
                shutil.copy2(ENV_EXAMPLE, self.path)
                info(f".env criado a partir de {ENV_EXAMPLE.name}")
            else:
                self.path.write_text("", encoding="utf-8")
                warn(".env criado vazio (exemplo não encontrado)")

    def backup(self) -> Path:
        BACKUPS_DIR.mkdir(exist_ok=True)
        dest = BACKUPS_DIR / f"env-{timestamp()}"
        if self.path.exists():
            shutil.copy2(self.path, dest)
        return dest

    def save(self, backup: bool = True) -> None:
        if backup:
            self.backup()
        self.path.write_text("\n".join(self.lines).rstrip() + "\n", encoding="utf-8")
        ok(f".env salvo em {self.path}")


def get_env() -> EnvFile:
    env = EnvFile()
    env.ensure_from_example()
    return env


# ---------------------------------------------------------------------------
# Estado do bot
# ---------------------------------------------------------------------------

def port_open(port: int = 5000) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def bot_running() -> bool:
    if port_open(5000):
        return True
    result = subprocess.run(
        ["pgrep", "-f", "[p]ython bot.py"],
        capture_output=True, text=True,
    )
    return result.returncode == 0


def stop_bot(quiet: bool = False) -> None:
    if not bot_running():
        if not quiet:
            info("O bot não está rodando.")
        return
    subprocess.run(
        ["bash", "-c", "lsof -ti :5000 2>/dev/null | xargs -r kill 2>/dev/null"],
        capture_output=True,
    )
    subprocess.run(
        ["pkill", "-f", "[p]ython bot.py"],
        capture_output=True,
    )
    time.sleep(1.5)
    if bot_running():
        subprocess.run(
            ["bash", "-c", "fuser -k 5000/tcp 2>/dev/null"],
            capture_output=True,
        )
        time.sleep(1)
    if bot_running():
        fail("Não consegui parar o bot. Verifique manualmente.")
    elif not quiet:
        ok("Bot parado.")


def start_bot(wait: bool = False) -> bool:
    if bot_running():
        info("O bot já está rodando.")
        return True
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG_FILE, "ab")
    try:
        subprocess.Popen(
            ["./start.sh"],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        fail(f"Erro ao iniciar o bot: {exc}")
        return False
    finally:
        log.close()

    if wait:
        print(f"{DIM}Iniciando", end="", flush=True)
        for _ in range(30):
            time.sleep(1)
            print(".", end="", flush=True)
            if port_open(5000):
                print(RESET)
                ok("Bot iniciado e webhook respondendo.")
                return True
        print(RESET)
        warn(f"O bot ainda não respondeu. Veja o log: {LOG_FILE}")
        return False

    ok("Bot iniciado em background.")
    info(f"Log: {LOG_FILE}")
    return True


def restart_bot() -> None:
    clear()
    print(f"{BOLD}{PINK}↻ Reiniciar bot{RESET}")
    if not bot_running():
        start_bot(wait=True)
        return
    stop_bot()
    start_bot(wait=True)


# ---------------------------------------------------------------------------
# Banner e status
# ---------------------------------------------------------------------------

BANNER = r"""
███╗   ███╗██╗██╗      █████╗
████╗ ████║██║██║     ██╔══██╗
██╔████╔██║██║██║     ███████║
██║╚██╔╝██║██║██║     ██╔══██║
██║ ╚═╝ ██║██║███████╗██║  ██║
╚═╝     ╚═╝╚═╝╚══════╝╚═╝  ╚═╝
"""


def provider_label(provider: str) -> str:
    return PROVIDERS.get(provider.lower(), provider)


def current_model(env: EnvFile, provider: str) -> str:
    if provider == "nvidia":
        return env.get("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    if provider == "groq":
        return env.get("GROQ_MODEL", "llama-3.1-70b-versatile")
    if provider == "openai":
        return env.get("OPENAI_MODEL", "gpt-4o-mini")
    if provider == "openrouter":
        return env.get("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    return "—"


def provider_connection(env: EnvFile, provider: str) -> tuple[str, str, str]:
    """Retorna (base_url, api_key, model) do provider informado."""
    if provider == "nvidia":
        return (
            env.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
            env.get("NVIDIA_API_KEY", ""),
            env.get("NVIDIA_MODEL", ""),
        )
    if provider == "groq":
        return (
            "https://api.groq.com/openai/v1",
            env.get("GROQ_API_KEY", ""),
            env.get("GROQ_MODEL", ""),
        )
    if provider == "openrouter":
        return (
            env.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
            env.get("OPENROUTER_API_KEY", ""),
            env.get("OPENROUTER_MODEL", ""),
        )
    if provider == "ollama":
        return (
            env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
            "ollama",  # Ollama não usa API key
            env.get("OLLAMA_MODEL", ""),
        )
    return (
        env.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        env.get("OPENAI_API_KEY", ""),
        env.get("OPENAI_MODEL", ""),
    )


def active_persona_name(env: EnvFile) -> str:
    raw = env.get("PERSONA_FILE", "").strip()
    if not raw:
        return "Mila (embutida)"
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    return path.stem if path.exists() else f"{path.stem} (arquivo ausente)"


def memory_stats() -> tuple[int, str]:
    path = ROOT / "memory.json"
    if not path.exists():
        return 0, "—"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        contacts = data.get("contacts", data)
        return len(contacts), human_size(path.stat().st_size)
    except Exception:
        return 0, "ilegível"


def media_stats() -> dict[str, tuple[int, int]]:
    result = {}
    for kind in MEDIA_KINDS:
        folder = MEDIA_DIR / kind
        count = 0
        size = 0
        if folder.exists():
            for path in folder.iterdir():
                if path.is_file() and not path.name.startswith("."):
                    count += 1
                    size += path.stat().st_size
        result[kind] = (count, size)
    return result


def services_status() -> str:
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return "desconhecido"
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        running = 0
        total = 0
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            total += 1
            if item.get("State") == "running" or item.get("Status", "").startswith("Up"):
                running += 1
        return f"{running}/{total} containers"
    except Exception:
        return "desconhecido"


def show_banner(env: EnvFile) -> None:
    provider = env.get("LLM_PROVIDER", "nvidia").lower()
    model = current_model(env, provider)
    persona = active_persona_name(env)
    contacts, mem_size = memory_stats()
    medias = media_stats()
    total_media = sum(c for c, _ in medias.values())
    status = f"{GREEN}online{RESET}" if bot_running() else f"{RED}parado{RESET}"

    print(f"{PINK}{BANNER}{RESET}")
    print(f"{BOLD}{CYAN}        WhatsApp Bot · Evolution API · IA{RESET}")
    print(f"{DIM}        {REPO_URL}{RESET}")
    print(f"{PINK}╭──────────────────────────────────────────────────────────╮{RESET}")
    print(f"{PINK}│{RESET} 🤖 Bot       : {status}")
    print(f"{PINK}│{RESET} 🧠 Provider  : {BOLD}{provider_label(provider)}{RESET} {DIM}({model}){RESET}")
    print(f"{PINK}│{RESET} 🎭 Persona   : {persona}")
    print(f"{PINK}│{RESET} 💬 Memória   : {contacts} contato(s) · {mem_size}")
    print(f"{PINK}│{RESET} 📁 Mídia     : {total_media} arquivo(s) em {MEDIA_DIR.name}/")
    print(f"{PINK}│{RESET} 🐳 Docker    : {services_status()}")
    print(f"{PINK}╰──────────────────────────────────────────────────────────╯{RESET}")


# ---------------------------------------------------------------------------
# Status detalhado
# ---------------------------------------------------------------------------

def show_status() -> None:
    env = get_env()
    provider = env.get("LLM_PROVIDER", "nvidia").lower()
    print(f"\n{BOLD}{PINK}📊 Status atual{RESET}")
    print(f"  Bot..............: {'online' if bot_running() else 'parado'}")
    print(f"  Provider.........: {provider_label(provider)}")
    print(f"  Modelo de texto..: {current_model(env, provider)}")
    if provider == "openrouter" and env.get("OPENROUTER_VISION_MODEL"):
        vision = env.get("OPENROUTER_VISION_MODEL")
    elif env.get("OPENAI_VISION_MODEL"):
        vision = env.get("OPENAI_VISION_MODEL")
    else:
        vision = env.get("NVIDIA_VISION_MODEL", "—")
    print(f"  Modelo de visão..: {vision}")
    print(f"  Whisper..........: {env.get('WHISPER_MODEL', 'small')}")
    print(f"  Precisão (beam)..: {env.get('WHISPER_BEAM_SIZE', '5')}")
    print(f"  Limpeza de áudio.: {env.get('WHISPER_PREPROCESS', 'true')}")
    print(f"  Análise de voz...: {env.get('VOICE_ANALYSIS', 'true')}")
    print(f"  Auto-save fig....: {env.get('AUTO_SAVE_STICKERS', 'true')}")
    print(f"  Censura NSFW.....: {env.get('CENSOR_NSFW', 'false')}")
    print(f"  Aprend. agressivo: {env.get('AGGRESSIVE_LEARNING', 'true')}")
    print(f"  Aprende em grupos: {env.get('LEARN_FROM_GROUPS', 'true')}")
    print(f"  Persona..........: {active_persona_name(env)}")
    print(f"  Trigger..........: {env.get('BOT_TRIGGER', '!mila')}")
    print(f"  Digitando........: {env.get('BOT_TYPING', 'true')}")
    contacts, mem_size = memory_stats()
    print(f"  Memória..........: {contacts} contato(s), {mem_size}")
    for kind, label in MEDIA_KINDS.items():
        count, size = media_stats()[kind]
        print(f"  {label:<17}: {count} arquivo(s), {human_size(size)}")
    print(f"  Pasta de mídia...: {MEDIA_DIR}")
    print(f"  Log..............: {LOG_FILE}")
    print(f"  Repositório......: {REPO_URL}")
    pause()


# ---------------------------------------------------------------------------
# APIs e modelos
# ---------------------------------------------------------------------------

def fetch_llm_models(base_url: str, api_key: str) -> list[str] | None:
    """Lista IDs de modelos via GET {base_url}/models (API compatível com OpenAI)."""
    if not base_url:
        fail("Base URL vazia; não dá pra listar modelos.")
        return None
    url = base_url.rstrip("/") + "/models"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        fail(f"HTTP {exc.code} ao listar modelos: {detail}")
        return None
    except Exception as exc:
        fail(f"Falha ao listar modelos: {exc}")
        return None

    items = data.get("data", data) if isinstance(data, dict) else data
    models: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                mid = item.get("id") or item.get("name")
            else:
                mid = str(item)
            if mid:
                models.append(str(mid))
    return sorted(set(models))


def show_llm_models(base_url: str, api_key: str, filter_text: str = "",
                    limit: int = 80) -> list[str] | None:
    """Busca e imprime os modelos disponíveis, com filtro opcional."""
    models = fetch_llm_models(base_url, api_key)
    if models is None:
        return None
    if filter_text:
        needle = filter_text.lower()
        models = [m for m in models if needle in m.lower()]
    if not models:
        warn("Nenhum modelo encontrado.")
        return []
    print(f"\n{BOLD}{len(models)} modelo(s) disponível(is){RESET}"
          f"{DIM} (mostrando até {limit}){RESET}")
    for mid in models[:limit]:
        print(f"  · {mid}")
    if len(models) > limit:
        print(f"{DIM}  ... e mais {len(models) - limit}. "
              f"Use um filtro para refinar.{RESET}")
    return models


def maybe_list_models(base_url: str, api_key: str) -> None:
    """Oferece listar modelos logo após informar a API."""
    if not api_key:
        return
    if not confirm("Listar os modelos disponíveis agora?", default=True):
        return
    filt = ask("Filtrar por nome (Enter = mostrar todos)", "")
    show_llm_models(base_url, api_key, filt.strip())


def collect_provider_config(env: EnvFile, provider: str) -> dict[str, str]:
    values: dict[str, str] = {"LLM_PROVIDER": provider}

    if provider == "nvidia":
        print(f"\n{BOLD}Configuração NVIDIA{RESET}")
        print(f"{DIM}Chave em https://build.nvidia.com/explore/discover{RESET}\n")
        values["NVIDIA_API_KEY"] = ask_secret(
            "NVIDIA_API_KEY", env.get("NVIDIA_API_KEY", "")
        )
        values["NVIDIA_BASE_URL"] = ask(
            "Base URL", env.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
        )
        maybe_list_models(values["NVIDIA_BASE_URL"], values["NVIDIA_API_KEY"])
        values["NVIDIA_MODEL"] = ask(
            "Modelo de texto", env.get("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
        )
        values["NVIDIA_VISION_MODEL"] = ask(
            "Modelo de visão", env.get("NVIDIA_VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
        )
        test_key = values["NVIDIA_API_KEY"]
        test_url = values["NVIDIA_BASE_URL"]
        test_model = values["NVIDIA_MODEL"]

    elif provider == "groq":
        print(f"\n{BOLD}Configuração Groq{RESET}")
        print(f"{DIM}Chave em https://console.groq.com/keys{RESET}\n")
        values["GROQ_API_KEY"] = ask_secret(
            "GROQ_API_KEY", env.get("GROQ_API_KEY", "")
        )
        maybe_list_models("https://api.groq.com/openai/v1", values["GROQ_API_KEY"])
        values["GROQ_MODEL"] = ask(
            "Modelo de texto", env.get("GROQ_MODEL", "llama-3.1-70b-versatile")
        )
        test_key = values["GROQ_API_KEY"]
        test_url = "https://api.groq.com/openai/v1"
        test_model = values["GROQ_MODEL"]

    elif provider == "openrouter":
        print(f"\n{BOLD}Configuração OpenRouter{RESET}")
        print(f"{DIM}Chave em https://openrouter.ai/keys{RESET}")
        print(f"{DIM}Os IDs têm formato 'provedor/modelo', ex.: openai/gpt-4o-mini{RESET}\n")
        values["OPENROUTER_API_KEY"] = ask_secret(
            "OPENROUTER_API_KEY", env.get("OPENROUTER_API_KEY", "")
        )
        values["OPENROUTER_BASE_URL"] = ask(
            "Base URL", env.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
        )
        maybe_list_models(values["OPENROUTER_BASE_URL"], values["OPENROUTER_API_KEY"])
        values["OPENROUTER_MODEL"] = ask(
            "Modelo de texto", env.get("OPENROUTER_MODEL", "openai/gpt-4o-mini")
        )
        values["OPENROUTER_VISION_MODEL"] = ask(
            "Modelo de visão (opcional, Enter para usar NVIDIA)",
            env.get("OPENROUTER_VISION_MODEL", ""),
        )
        test_key = values["OPENROUTER_API_KEY"]
        test_url = values["OPENROUTER_BASE_URL"]
        test_model = values["OPENROUTER_MODEL"]

    elif provider == "ollama":
        print(f"\n{BOLD}Configuração Ollama (modelos locais){RESET}")
        print(f"{DIM}Requer Ollama rodando: ollama serve{RESET}")
        print(f"{DIM}Modelos sugeridos: llama3.1:8b, qwen2.5:7b, phi3:14b, gemma2:9b{RESET}")
        print(f"{DIM}Visão: llava:7b, llava:13b, moondream{RESET}\n")
        values["OLLAMA_BASE_URL"] = ask(
            "Base URL", env.get("OLLAMA_BASE_URL", "http://localhost:11434")
        )
        # Testa conexão com Ollama
        try:
            urllib.request.urlopen(values["OLLAMA_BASE_URL"].rstrip("/") + "/api/tags", timeout=5)
            ok("Ollama conectado!")
        except Exception:
            warn("Ollama não responde. Inicie com: ollama serve")
        values["OLLAMA_MODEL"] = ask(
            "Modelo de texto", env.get("OLLAMA_MODEL", "llama3.1:8b")
        )
        values["OLLAMA_VISION_MODEL"] = ask(
            "Modelo de visão", env.get("OLLAMA_VISION_MODEL", "llava:7b")
        )
        values["OLLAMA_AUTO_PULL"] = ask(
            "Auto-pull (baixar modelo se não existir)? (s/n)",
            "s" if env.get("OLLAMA_AUTO_PULL", "true").lower() == "true" else "n"
        )
        values["OLLAMA_TIMEOUT"] = ask(
            "Timeout (segundos)", env.get("OLLAMA_TIMEOUT", "300")
        )
        test_key = "ollama"  # dummy
        test_url = values["OLLAMA_BASE_URL"]
        test_model = values["OLLAMA_MODEL"]

    else:
        print(f"\n{BOLD}Configuração OpenAI / API compatível{RESET}")
        print(f"{DIM}Serve para OpenAI, Together, DeepSeek, Ollama etc.{RESET}")
        print(f"{DIM}Para OpenRouter use a opção própria no menu.{RESET}\n")
        values["OPENAI_API_KEY"] = ask_secret(
            "OPENAI_API_KEY", env.get("OPENAI_API_KEY", "")
        )
        values["OPENAI_BASE_URL"] = ask(
            "Base URL", env.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        )
        maybe_list_models(values["OPENAI_BASE_URL"], values["OPENAI_API_KEY"])
        values["OPENAI_MODEL"] = ask(
            "Modelo de texto", env.get("OPENAI_MODEL", "gpt-4o-mini")
        )
        values["OPENAI_VISION_MODEL"] = ask(
            "Modelo de visão (opcional, Enter para usar NVIDIA)",
            env.get("OPENAI_VISION_MODEL", ""),
        )
        test_key = values["OPENAI_API_KEY"]
        test_url = values["OPENAI_BASE_URL"]
        test_model = values["OPENAI_MODEL"]

    if not values.get(f"{provider.upper()}_API_KEY" if provider != "openai" else "OPENAI_API_KEY"):
        warn("A chave está vazia; o bot não vai funcionar com esse provider.")

    if confirm("Testar a conexão agora?", default=True):
        if test_llm_api(test_url, test_key, test_model):
            ok("API respondeu corretamente.")
        else:
            warn("O teste falhou. Confira a chave, URL e modelo.")
            if not confirm("Salvar mesmo assim?", default=False):
                return {}

    return values


def test_llm_api(base_url: str, api_key: str, model: str) -> bool:
    # Ollama usa endpoint /api/chat sem Bearer token
    is_ollama = api_key == "ollama"
    if not api_key and not is_ollama:
        fail("Chave vazia.")
        return False

    if is_ollama:
        url = base_url.rstrip("/") + "/api/chat"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Responda apenas: ok"}],
            "stream": False,
            "options": {"num_predict": 8, "temperature": 0},
        }
        headers = {"Content-Type": "application/json"}
    else:
        url = base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Responda apenas: ok"}],
            "max_tokens": 8,
            "temperature": 0,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode())
        if is_ollama:
            text = data.get("message", {}).get("content", "")
        else:
            text = data["choices"][0]["message"].get("content", "")
        print(f"{DIM}Resposta do modelo: {text.strip()[:100]!r}{RESET}")
        return True
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:400]
        fail(f"HTTP {exc.code}: {detail}")
    except Exception as exc:
        fail(f"Falha no teste: {exc}")
    return False


def configure_provider() -> None:
    env = get_env()
    while True:
        clear()
        current = env.get("LLM_PROVIDER", "nvidia").lower()
        print(f"{BOLD}{PINK}🔑 APIs e provedores{RESET}")
        print(f"Provider atual: {BOLD}{provider_label(current)}{RESET}\n")
        print(f"  {CYAN}1{RESET} · NVIDIA {DIM}(padrão do projeto){RESET}")
        print(f"  {CYAN}2{RESET} · Groq")
        print(f"  {CYAN}3{RESET} · OpenAI / API compatível {DIM}(DeepSeek, Together...){RESET}")
        print(f"  {CYAN}4{RESET} · OpenRouter {DIM}(vários modelos numa API só){RESET}")
        print(f"  {CYAN}5{RESET} · Ollama {DIM}(modelos 100% locais, grátis){RESET}")
        print(f"  {CYAN}6{RESET} · Testar API atual")
        print(f"  {CYAN}7{RESET} · Listar modelos do provider atual")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "6":
            base, key, model = provider_connection(env, current)
            if test_llm_api(base, key, model):
                ok("API atual está funcionando.")
            pause()
            continue
        if choice == "7":
            base, key, _ = provider_connection(env, current)
            if not key:
                warn("Nenhuma API key configurada para o provider atual.")
                pause()
                continue
            filt = ask("Filtrar por nome (Enter = mostrar todos)", "")
            show_llm_models(base, key, filt.strip())
            pause()
            continue
        if choice not in ("1", "2", "3", "4", "5"):
            fail("Opção inválida.")
            pause()
            continue

        provider = {"1": "nvidia", "2": "groq", "3": "openai", "4": "openrouter", "5": "ollama"}[choice]
        values = collect_provider_config(env, provider)
        if not values:
            info("Configuração cancelada.")
            pause()
            continue
        for key, value in values.items():
            env.set(key, value)
        env.save()
        env = get_env()
        ok(f"Provider ativo: {provider_label(provider)}")
        if confirm("Reiniciar o bot para aplicar agora?", default=True):
            restart_bot()
        pause()


def change_models() -> None:
    env = get_env()
    while True:
        clear()
        provider = env.get("LLM_PROVIDER", "nvidia").lower()
        print(f"{BOLD}{PINK}🧠 Modelos{RESET}")
        print(f"Provider: {provider_label(provider)}\n")
        print(f"  {CYAN}1{RESET} · Modelo de texto ({current_model(env, provider)})")
        print(f"  {CYAN}2{RESET} · Modelo de visão NVIDIA ({env.get('NVIDIA_VISION_MODEL', '—')})")
        print(f"  {CYAN}3{RESET} · Modelo de visão OpenAI/OpenRouter "
              f"({env.get('OPENAI_VISION_MODEL') or env.get('OPENROUTER_VISION_MODEL') or '—'})")
        print(f"  {CYAN}4{RESET} · Whisper ({env.get('WHISPER_MODEL', 'small')})")
        print(f"  {CYAN}5{RESET} · Análise de voz (homem/mulher/criança): "
              f"{'ativada' if env.get('VOICE_ANALYSIS', 'true').lower() == 'true' else 'desativada'}")
        print(f"  {CYAN}6{RESET} · Auto-save de figurinhas recebidas: "
              f"{'ativado' if env.get('AUTO_SAVE_STICKERS', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}7{RESET} · Censura NSFW (filtra pornografia em mídias enviadas): "
              f"{'ativada' if env.get('CENSOR_NSFW', 'false').lower() == 'true' else 'desativada'}")
        print(f"  {CYAN}8{RESET} · Aprendizado agressivo (consolida mais rápido): "
              f"{'ativado' if env.get('AGGRESSIVE_LEARNING', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}9{RESET} · Aprende em grupos (dinâmica/participantes): "
              f"{'ativado' if env.get('LEARN_FROM_GROUPS', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}10{RESET} · Listar modelos disponíveis do provider atual")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "1":
            base, key, _ = provider_connection(env, provider)
            maybe_list_models(base, key)
            if provider == "nvidia":
                env.set("NVIDIA_MODEL", ask("Modelo de texto", env.get("NVIDIA_MODEL", "")))
            elif provider == "groq":
                env.set("GROQ_MODEL", ask("Modelo de texto", env.get("GROQ_MODEL", "")))
            elif provider == "openrouter":
                print(f"{DIM}Sugestões com RACIOCÍNIO + VISÃO:{RESET}")
                print(f"  {CYAN}anthropic/claude-3.5-sonnet{RESET}   - raciocínio forte + visão (pago)")
                print(f"  {CYAN}anthropic/claude-3-opus{RESET}        - raciocínio máximo + visão (pago)")
                print(f"  {CYAN}google/gemini-1.5-pro{RESET}         - raciocínio bom + visão (pago)")
                print(f"  {CYAN}openai/gpt-4o{RESET}                  - raciocínio bom + visão (pago)")
                print(f"  {CYAN}meta-llama/llama-3.2-90b-vision-instruct{RESET} - visão forte (gratuito)")
                env.set("OPENROUTER_MODEL", ask("Modelo de texto", env.get("OPENROUTER_MODEL", "")))
            else:
                env.set("OPENAI_MODEL", ask("Modelo de texto", env.get("OPENAI_MODEL", "")))
            env.save()
        elif choice == "2":
            env.set("NVIDIA_VISION_MODEL", ask(
                "Modelo de visão NVIDIA", env.get("NVIDIA_VISION_MODEL", "")
            ))
            env.save()
        elif choice == "3":
            if provider == "openrouter":
                print(f"{DIM}Sugestões de visão com raciocínio:{RESET}")
                print(f"  {CYAN}anthropic/claude-3.5-sonnet{RESET}   - visão + raciocínio forte (pago)")
                print(f"  {CYAN}google/gemini-1.5-flash{RESET}       - visão rápida + raciocínio (pago)")
                print(f"  {CYAN}openai/gpt-4o{RESET}                  - visão + raciocínio (pago)")
                env.set("OPENROUTER_VISION_MODEL", ask(
                    "Modelo de visão OpenRouter (vazio = usar NVIDIA)",
                    env.get("OPENROUTER_VISION_MODEL", ""),
                ))
            else:
                env.set("OPENAI_VISION_MODEL", ask(
                    "Modelo de visão OpenAI/compatível (vazio = usar NVIDIA)",
                    env.get("OPENAI_VISION_MODEL", ""),
                ))
            env.save()
        elif choice == "4":
            print(f"{DIM}Opções: tiny, base, small, medium, large-v3{RESET}")
            print(f"{DIM}small = rápido. medium/large-v3 entendem melhor crianças e ")
            print(f"vozes agudas, mas são mais lentos no CPU.{RESET}")
            env.set("WHISPER_MODEL", ask(
                "Modelo Whisper", env.get("WHISPER_MODEL", "small")
            ))
            beam = ask(
                "Precisão (beam size 1-8, maior = mais preciso e lento)",
                env.get("WHISPER_BEAM_SIZE", "5"),
            )
            try:
                beam = str(max(1, min(8, int(beam))))
            except ValueError:
                beam = "5"
            env.set("WHISPER_BEAM_SIZE", beam)
            limpar = ask(
                "Limpar ruído/volume antes de transcrever? (s/n)",
                "s" if env.get("WHISPER_PREPROCESS", "true").lower() == "true" else "n",
            )
            env.set("WHISPER_PREPROCESS", "true" if limpar.lower().startswith("s") else "false")
            env.save()
        elif choice == "5":
            atual = env.get("VOICE_ANALYSIS", "true").lower() == "true"
            env.set("VOICE_ANALYSIS", "false" if atual else "true")
            env.save()
            ok(f"Análise de voz {'desativada' if atual else 'ativada'}.")
        elif choice == "6":
            atual = env.get("AUTO_SAVE_STICKERS", "true").lower() == "true"
            env.set("AUTO_SAVE_STICKERS", "false" if atual else "true")
            env.save()
            ok(f"Auto-save de figurinhas {'desativado' if atual else 'ativado'}.")
        elif choice == "7":
            atual = env.get("CENSOR_NSFW", "false").lower() == "true"
            env.set("CENSOR_NSFW", "false" if atual else "true")
            env.save()
            ok(f"Censura NSFW {'desativada' if atual else 'ativada'}.")
        elif choice == "8":
            atual = env.get("AGGRESSIVE_LEARNING", "true").lower() == "true"
            env.set("AGGRESSIVE_LEARNING", "false" if atual else "true")
            env.save()
            ok(f"Aprendizado agressivo {'desativado' if atual else 'ativado'}.")
        elif choice == "9":
            atual = env.get("LEARN_FROM_GROUPS", "true").lower() == "true"
            env.set("LEARN_FROM_GROUPS", "false" if atual else "true")
            env.save()
            ok(f"Aprendizado em grupos {'desativado' if atual else 'ativado'}.")
        elif choice == "10":
            base, key, _ = provider_connection(env, provider)
            if not key:
                warn("Nenhuma API key configurada para o provider atual.")
                pause()
                continue
            filt = ask("Filtrar por nome (Enter = mostrar todos)", "")
            show_llm_models(base, key, filt.strip())
        else:
            fail("Opção inválida.")
            pause()
            continue

        env = get_env()
        if choice not in ("9", "10") and confirm("Reiniciar o bot para aplicar agora?", default=True):
            restart_bot()
        pause()


# ---------------------------------------------------------------------------
# Personalidades
# ---------------------------------------------------------------------------

def list_personas() -> list[Path]:
    PERSONAS_DIR.mkdir(exist_ok=True)
    files = []
    for pattern in ("*.txt", "*.md"):
        files.extend(PERSONAS_DIR.glob(pattern))
    return sorted({
        p.resolve() for p in files
        if not p.name.startswith(".") and p.name.lower() not in ("readme.md", "readme.txt")
    })


def persona_template(name: str) -> str:
    return f"""Você é {name}, uma pessoa real conversando pelo WhatsApp.

IDENTIDADE:
- Descreva nome, idade, cidade, trabalho, família e rotina.
- Tenha gostos, manias, sonhos e assuntos que evitam.

ESTILO DE CONVERSA (OBRIGATÓRIO):
- Mensagens curtas, de 1 a 2 frases. Use "---" para separar mensagens.
- Português casual e natural, sem parecer assistente.
- Emojis com moderação.
- Não faça listas, não ofereça ajuda e não termine sempre com pergunta.

LIMITES:
- Nada de conteúdo sexual explícito, ilegal, violento ou com menores.
- Em temas sérios, acolha e incentive procurar ajuda profissional.
- Se perguntarem se é IA, responda com sinceridade e leveza.

CENÁRIO INICIAL:
- Como essa persona costuma tratar um desconhecido que chama no WhatsApp?
"""


def create_persona() -> None:
    clear()
    print(f"{BOLD}{PINK}➕ Nova personalidade{RESET}")
    name = ask("Nome da persona (ex.: Luma, Bia, Assistente)")
    if not name:
        fail("Nome vazio.")
        pause()
        return
    filename = f"{slugify(name)}.txt"
    path = PERSONAS_DIR / filename
    if path.exists():
        fail(f"Já existe: {path.name}")
        pause()
        return

    PERSONAS_DIR.mkdir(exist_ok=True)
    path.write_text(persona_template(name), encoding="utf-8")
    if not edit_persona(path):
        return

    env = get_env()
    if confirm(f"Ativar '{name}' agora?", default=True):
        env.set("PERSONA_FILE", str(path.relative_to(ROOT)))
        env.save()
        ok(f"Persona ativa: {name}")
        if confirm("Reiniciar o bot para aplicar agora?", default=True):
            restart_bot()
    else:
        info(f"Arquivo criado: {path}")
    pause()


def edit_persona(path: Path) -> bool:
    path = path.resolve()
    editor = os.getenv("EDITOR", "")
    if not editor:
        for candidate in ("nano", "vim", "vi"):
            if shutil.which(candidate):
                editor = candidate
                break
    if not editor:
        warn("Nenhum editor encontrado. Cole o prompt e finalize com uma linha FIM.")
        print(f"{DIM}Prompt para {path.name}:{RESET}")
        lines = []
        while True:
            try:
                line = input()
            except (EOFError, KeyboardInterrupt):
                break
            if line.strip() == "FIM":
                break
            lines.append(line)
        if not lines:
            return False
        path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        return True

    try:
        args = shlex.split(editor) + [str(path)]
        result = subprocess.run(args, cwd=ROOT)
        return result.returncode == 0
    except OSError as exc:
        fail(f"Erro ao abrir editor: {exc}")
        return False


def manage_personas() -> None:
    while True:
        clear()
        env = get_env()
        active = env.get("PERSONA_FILE", "").strip()
        active_resolved = ""
        if active:
            p = Path(active)
            active_resolved = str((p if p.is_absolute() else ROOT / p).resolve())
        personas = list_personas()

        print(f"{BOLD}{PINK}🎭 Personalidades{RESET}")
        print(f"Ativa: {BOLD}{active_persona_name(env)}{RESET}\n")
        print(f"  {CYAN}1{RESET} · Mila padrão (prompt embutido)")
        for index, path in enumerate(personas, start=2):
            marker = f" {GREEN}← ativa{RESET}" if str(path) == active_resolved else ""
            print(f"  {CYAN}{index}{RESET} · {path.stem}{marker}")
        create_option = len(personas) + 2
        print(f"\n  {CYAN}{create_option}{RESET} · Criar nova personalidade")
        print(f"  {CYAN}{create_option + 1}{RESET} · Editar uma personalidade")
        print(f"  {CYAN}{create_option + 2}{RESET} · Excluir uma personalidade")
        print(f"  {CYAN}0{RESET} · Voltar")

        choice = ask("Escolha")
        if choice == "0":
            return
        if not choice.isdigit():
            fail("Opção inválida.")
            pause()
            continue
        number = int(choice)

        if number == 1:
            env.set("PERSONA_FILE", "")
            env.save()
            ok("Personalidade Mila (embutida) ativada.")
            if confirm("Reiniciar o bot agora?", default=True):
                restart_bot()
            pause()
        elif 2 <= number <= len(personas) + 1:
            path = personas[number - 2]
            env.set("PERSONA_FILE", str(path.relative_to(ROOT)))
            env.save()
            ok(f"Persona ativa: {path.stem}")
            if confirm("Reiniciar o bot agora?", default=True):
                restart_bot()
            pause()
        elif number == create_option:
            create_persona()
        elif number == create_option + 1:
            if not personas:
                info("Nenhuma persona criada ainda.")
                pause()
                continue
            for index, path in enumerate(personas, start=1):
                print(f"  {CYAN}{index}{RESET} · {path.stem}")
            selected = ask("Número da persona")
            if selected.isdigit() and 1 <= int(selected) <= len(personas):
                if edit_persona(personas[int(selected) - 1]):
                    ok("Arquivo salvo.")
                    if str(personas[int(selected) - 1]) == active_resolved:
                        if confirm("Reiniciar o bot para recarregar a persona?", default=True):
                            restart_bot()
            pause()
        elif number == create_option + 2:
            if not personas:
                info("Nenhuma persona criada ainda.")
                pause()
                continue
            for index, path in enumerate(personas, start=1):
                print(f"  {CYAN}{index}{RESET} · {path.stem}")
            selected = ask("Número da persona para excluir")
            if selected.isdigit() and 1 <= int(selected) <= len(personas):
                path = personas[int(selected) - 1]
                if confirm(f"Excluir '{path.stem}'? Não tem como desfazer", default=False):
                    path.unlink()
                    if str(path) == active_resolved:
                        env.set("PERSONA_FILE", "")
                        env.save()
                        warn("A persona ativa foi removida; Mila padrão voltou.")
                    ok("Persona excluída.")
                    if confirm("Reiniciar o bot agora?", default=True):
                        restart_bot()
            pause()
        else:
            fail("Opção inválida.")
            pause()


# ---------------------------------------------------------------------------
# Mídia
# ---------------------------------------------------------------------------

def media_category_for(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        return "fotos"
    if ext in {".mp4", ".mov", ".mkv", ".webm"}:
        return "videos"
    if ext in {".mp3", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".flac"}:
        return "audios"
    return None


def import_media() -> None:
    clear()
    print(f"{BOLD}{PINK}📥 Importar mídia{RESET}")
    print(f"{DIM}Informe um arquivo ou uma pasta. Tipos aceitos:{RESET}")
    print(f"{DIM}fotos: jpg, jpeg, png, webp, gif{RESET}")
    print(f"{DIM}vídeos: mp4, mov, mkv, webm{RESET}")
    print(f"{DIM}áudios: mp3, ogg, opus, m4a, aac, wav, flac{RESET}\n")
    raw = ask("Caminho do arquivo/pasta")
    if not raw:
        return
    source = Path(raw).expanduser()
    if not source.exists():
        fail(f"Não encontrei: {source}")
        pause()
        return

    files: list[Path] = []
    if source.is_file():
        files = [source]
    else:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                files.append(path)

    imported = 0
    skipped = 0
    for path in files:
        kind = media_category_for(path)
        if not kind:
            skipped += 1
            continue
        size = path.stat().st_size
        if size > 16 * 1024 * 1024:
            warn(f"Ignorado (>16 MB): {path.name} ({human_size(size)})")
            skipped += 1
            continue
        dest_dir = MEDIA_DIR / kind
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / path.name
        counter = 1
        while dest.exists():
            dest = dest_dir / f"{path.stem}-{counter}{path.suffix}"
            counter += 1
        shutil.copy2(path, dest)
        imported += 1
        print(f"  {GREEN}✔{RESET} {kind}/{dest.name}")
    ok(f"{imported} arquivo(s) importado(s), {skipped} ignorado(s).")
    pause()


def list_media() -> None:
    clear()
    print(f"{BOLD}{PINK}📁 Mídia disponível{RESET}")
    print(f"Pasta: {MEDIA_DIR}\n")
    for kind, label in MEDIA_KINDS.items():
        folder = MEDIA_DIR / kind
        folder.mkdir(parents=True, exist_ok=True)
        files = sorted(
            p for p in folder.iterdir()
            if p.is_file() and not p.name.startswith(".")
        )
        total = sum(p.stat().st_size for p in files)
        print(f"{BOLD}{label}{RESET} ({len(files)} · {human_size(total)})")
        if not files:
            print(f"  {DIM}(vazia){RESET}")
        for path in files:
            print(f"  · {path.name} {DIM}({human_size(path.stat().st_size)}){RESET}")
        print()
    print(f"{DIM}Para enviar no WhatsApp: '!foto', '!video', '!audio' ou")
    print(f"'me manda uma foto', 'manda um vídeo', 'me manda um áudio'.{RESET}")
    pause()


def clear_media(interactive: bool = True) -> None:
    clear()
    print(f"{BOLD}{PINK}🧹 Limpar mídias{RESET}")
    counts = media_stats()
    total = sum(c for c, _ in counts.values())
    if total == 0:
        info("Não há mídias para limpar.")
        if interactive:
            pause()
        return
    for kind, label in MEDIA_KINDS.items():
        print(f"  {label}: {counts[kind][0]} arquivo(s)")
    if interactive and not confirm(f"Mover {total} arquivo(s) para backups/?", default=False):
        return
    dest = BACKUPS_DIR / f"midia-{timestamp()}"
    moved = 0
    for kind in MEDIA_KINDS:
        folder = MEDIA_DIR / kind
        if not folder.exists():
            continue
        for path in folder.iterdir():
            if path.is_file() and not path.name.startswith("."):
                target = dest / kind
                target.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), target / path.name)
                moved += 1
    ok(f"{moved} arquivo(s) movido(s) para {dest}")
    if interactive:
        pause()


def reindex_images() -> None:
    clear()
    print(f"{BOLD}{PINK}🔄 Reindexar imagens{RESET}")
    print("Isso recalcula os hashes perceptuais de todas as imagens em midia/")
    print("para o reconhecimento reverso (quando alguém manda uma foto igual).\n")
    if not confirm("Continuar?", default=True):
        return
    try:
        from image_index import scan_media_index
        novos, att = scan_media_index(force=True)
        ok(f"Índice atualizado: {novos} novas, {att} reindexadas")
        from image_index import get_image_index
        stats = get_image_index().stats()
        print(f"Total no índice: {stats['total']}")
        for pasta, qtd in stats['por_pasta'].items():
            print(f"  {pasta}: {qtd}")
    except Exception as e:
        fail(f"Erro ao reindexar: {e}")
    pause()


def manage_media() -> None:
    while True:
        clear()
        counts = media_stats()
        print(f"{BOLD}{PINK}📤 Mídia da Mila{RESET}")
        print(f"Pasta: {MEDIA_DIR}\n")
        for kind, label in MEDIA_KINDS.items():
            print(f"  {label:<7}: {counts[kind][0]} arquivo(s)")
        print()
        print(f"  {CYAN}1{RESET} · Listar arquivos")
        print(f"  {CYAN}2{RESET} · Importar foto/vídeo/áudio")
        print(f"  {CYAN}3{RESET} · Mostrar caminho das pastas")
        print(f"  {CYAN}4{RESET} · Limpar mídias")
        print(f"  {CYAN}5{RESET} · Reindexar imagens (reconhecimento reverso)")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "1":
            list_media()
        elif choice == "2":
            import_media()
        elif choice == "3":
            clear()
            print(f"{BOLD}Pastas de mídia{RESET}\n")
            for kind, label in MEDIA_KINDS.items():
                folder = MEDIA_DIR / kind
                folder.mkdir(parents=True, exist_ok=True)
                print(f"  {label:<7}: {folder}")
            print(f"\n{DIM}Copie seus arquivos para a pasta correspondente ou use a opção 2.{RESET}")
            pause()
        elif choice == "4":
            clear_media()
        elif choice == "5":
            reindex_images()
        else:
            fail("Opção inválida.")
            pause()


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------

def backup_file(path: Path, label: str) -> Path | None:
    if not path.exists():
        return None
    BACKUPS_DIR.mkdir(exist_ok=True)
    dest = BACKUPS_DIR / f"{label}-{timestamp()}{path.suffix}"
    shutil.copy2(path, dest)
    return dest


def reset_memory(interactive: bool = True) -> None:
    path = ROOT / "memory.json"
    if not path.exists():
        info("memory.json ainda não existe.")
        return
    if bot_running():
        warn("O bot está rodando e pode sobrescrever a memória.")
        if interactive and not confirm("Parar o bot agora?", default=True):
            return
        stop_bot(quiet=True)
    backup = backup_file(path, "memory")
    path.write_text(
        json.dumps({"version": 2, "contacts": {}}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    ok(f"Memória de conversas zerada. Backup: {backup}")


def reset_seen(interactive: bool = True) -> None:
    path = ROOT / ".seen_messages.json"
    if not path.exists():
        info(".seen_messages.json ainda não existe.")
        return
    if bot_running():
        warn("O bot está rodando; pare antes de resetar.")
        if interactive and not confirm("Parar o bot agora?", default=True):
            return
        stop_bot(quiet=True)
    backup = backup_file(path, "seen")
    path.write_text("{}\n", encoding="utf-8")
    ok(f"Controle de mensagens zerado. Backup: {backup}")


def reset_env(interactive: bool = True) -> None:
    if not ENV_EXAMPLE.exists():
        fail(".env.example não encontrado.")
        return
    if interactive:
        warn("Isso apaga chaves de API e configurações personalizadas do .env.")
        if not confirm("Continuar?", default=False):
            return
    env = get_env()
    backup = env.backup()
    shutil.copy2(ENV_EXAMPLE, ENV_PATH)
    ok(f".env restaurado do exemplo. Backup: {backup}")


def reset_all() -> None:
    clear()
    print(f"{RED}{BOLD}⚠ RESET TOTAL{RESET}")
    print("Isso vai zerar conversas, mensagens vistas, mídias e o .env.")
    print(f"{DIM}Backups são salvos em {BACKUPS_DIR}{RESET}\n")
    answer = ask("Digite RESETAR para confirmar")
    if answer != "RESETAR":
        info("Cancelado.")
        pause()
        return
    if bot_running():
        stop_bot()
    reset_memory(interactive=False)
    reset_seen(interactive=False)
    clear_media(interactive=False)
    reset_env(interactive=False)
    ok("Reset total concluído.")
    if confirm("Reiniciar o bot agora? (revise o .env antes)", default=False):
        restart_bot()
    pause()


def reset_menu() -> None:
    while True:
        env = get_env()
        contacts, mem_size = memory_stats()
        clear()
        print(f"{BOLD}{PINK}♻ Resetar dados{RESET}\n")
        print(f"  {CYAN}1{RESET} · Zerar conversas ({contacts} contato(s), {mem_size})")
        print(f"  {CYAN}2{RESET} · Zerar controle de mensagens vistas")
        print(f"  {CYAN}3{RESET} · Limpar mídias")
        print(f"  {CYAN}4{RESET} · Restaurar .env do exemplo")
        print(f"  {CYAN}5{RESET} · {RED}Reset total{RESET}")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "1":
            if confirm("Zerar todas as conversas da memória?", default=False):
                reset_memory()
                if confirm("Reiniciar o bot agora?", default=True):
                    restart_bot()
            pause()
        elif choice == "2":
            if confirm("Zerar os IDs de mensagens vistas?", default=False):
                reset_seen()
                if confirm("Reiniciar o bot agora?", default=True):
                    restart_bot()
            pause()
        elif choice == "3":
            clear_media()
        elif choice == "4":
            reset_env()
            if confirm("Reiniciar o bot agora?", default=True):
                restart_bot()
            pause()
        elif choice == "5":
            reset_all()
        else:
            fail("Opção inválida.")
            pause()


def configure_bot() -> None:
    """Configura nome, gatilho e comportamento em grupos."""
    env = get_env()
    while True:
        clear()
        print(f"{BOLD}{PINK}⚙️ Configuração do Bot{RESET}\n")
        print(f"  {CYAN}1{RESET} · Nome do bot: {env.get('BOT_NAME', 'Mila')}")
        print(f"  {CYAN}2{RESET} · Gatilho: {env.get('BOT_TRIGGER', '!mila')}")
        print(f"  {CYAN}3{RESET} · Ignorar grupos: {'SIM' if env.get('BOT_IGNORE_GROUPS', 'false').lower() == 'true' else 'NÃO'}")
        print(f"  {CYAN}4{RESET} · Modo em grupos: {env.get('BOT_GROUP_MODE', 'mention').upper()}")
        print(f"  {CYAN}5{RESET} · Digitando...: {'ATIVADO' if env.get('BOT_TYPING', 'true').lower() == 'true' else 'DESATIVADO'}")
        print(f"  {CYAN}6{RESET} · Número do dono: {env.get('OWNER_NUMBER', 'não configurado')}")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "1":
            env.set("BOT_NAME", ask("Nome do bot", env.get("BOT_NAME", "Mila")))
        elif choice == "2":
            env.set("BOT_TRIGGER", ask("Gatilho (ex: !mila, !bot)", env.get("BOT_TRIGGER", "!mila")))
        elif choice == "3":
            atual = env.get("BOT_IGNORE_GROUPS", "false").lower() == "true"
            env.set("BOT_IGNORE_GROUPS", "false" if atual else "true")
            ok(f"Grupos agora {'ignorados' if not atual else 'ativados'}.")
        elif choice == "4":
            modo_atual = env.get("BOT_GROUP_MODE", "mention")
            print(f"\nModos disponíveis:")
            print(f"  mention = só responde com @menção, {env.get('BOT_TRIGGER', '!mila')} ou resposta ao bot")
            print(f"  all     = responde TUDO no grupo (igual no privado)")
            novo = ask(f"Modo [{modo_atual}]", modo_atual).lower()
            if novo in ("mention", "all"):
                env.set("BOT_GROUP_MODE", novo)
                ok(f"Modo em grupos: {novo}")
            else:
                fail("Modo inválido. Use 'mention' ou 'all'.")
        elif choice == "5":
            atual = env.get("BOT_TYPING", "true").lower() == "true"
            env.set("BOT_TYPING", "false" if atual else "true")
            ok(f"Digitando... {'desativado' if atual else 'ativado'}.")
        elif choice == "6":
            env.set("OWNER_NUMBER", ask("Número do dono (só dígitos, ex: 5511999999999)", env.get("OWNER_NUMBER", "")))
            ok("Número do dono atualizado.")
        else:
            fail("Opção inválida.")
            pause()
            continue

        env.save()
        if confirm("Reiniciar o bot para aplicar agora?", default=True):
            restart_bot()
        pause()


# ---------------------------------------------------------------------------
# Menu principal
# ---------------------------------------------------------------------------

def main_menu() -> None:
    while True:
        env = get_env()
        clear()
        show_banner(env)
        print(f"\n{BOLD}  Menu principal{RESET}\n")
        print(f"  {CYAN}1{RESET} · APIs e provedores")
        print(f"  {CYAN}2{RESET} · Modelos de IA")
        print(f"  {CYAN}3{RESET} · Personalidades")
        print(f"  {CYAN}4{RESET} · Mídia (fotos, vídeos, áudios)")
        print(f"  {CYAN}5{RESET} · Configuração do Bot (grupos, gatilho, nome)")
        print(f"  {CYAN}6{RESET} · Status detalhado")
        print(f"  {CYAN}7{RESET} · Resetar dados")
        print(f"  {CYAN}8{RESET} · Reiniciar bot")
        print(f"  {CYAN}0{RESET} · Sair")

        choice = ask("Escolha")
        if choice == "0":
            clear()
            print(f"{PINK}{BANNER}{RESET}")
            print(f"{GREEN}Até logo! 🌸{RESET}\n")
            return
        if choice == "1":
            configure_provider()
        elif choice == "2":
            change_models()
        elif choice == "3":
            manage_personas()
        elif choice == "4":
            manage_media()
        elif choice == "5":
            configure_bot()
        elif choice == "6":
            clear()
            show_status()
        elif choice == "7":
            reset_menu()
        elif choice == "8":
            restart_bot()
            pause()
        else:
            fail("Opção inválida.")
            pause()


def main() -> None:
    PERSONAS_DIR.mkdir(exist_ok=True)
    for kind in MEDIA_KINDS:
        (MEDIA_DIR / kind).mkdir(parents=True, exist_ok=True)
    try:
        main_menu()
    except KeyboardInterrupt:
        print(f"\n{GREEN}Até logo! 🌸{RESET}")


if __name__ == "__main__":
    main()
