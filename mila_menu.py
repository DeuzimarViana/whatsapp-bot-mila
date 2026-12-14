#!/usr/bin/env python3
"""
Mila — Gerenciador completo do Bot WhatsApp (Evolution API + LLM).

Uso:
    ./mila-menu.sh          (recomendado)
    python3 mila_menu.py

Menu único para: Docker, Bot, QR Code, Configurações, Status, Logs, Reset.
Não depende de scripts externos (start.sh, stop.sh).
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

# Try to import qrcode for terminal display
try:
    import qrcode
    QRCODE_AVAILABLE = True
except ImportError:
    QRCODE_AVAILABLE = False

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

COMPOSE_FILE = ROOT / "docker-compose.yml"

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
        return "(vazio)"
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


def run_cmd(cmd: list[str] | str, cwd: Path = None, capture: bool = True, timeout: int = 60) -> subprocess.CompletedProcess:
    """Executa comando e retorna resultado."""
    if isinstance(cmd, str):
        shell = True
    else:
        shell = False
    try:
        return subprocess.run(
            cmd, cwd=cwd or ROOT, capture_output=capture, text=True, timeout=timeout, shell=shell
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, -1, "", "Timeout")
    except Exception as e:
        return subprocess.CompletedProcess(cmd, -1, "", str(e))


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
# Docker / Evolution API
# ---------------------------------------------------------------------------

def docker_compose_up(detach: bool = True) -> bool:
    """Sobe containers Docker."""
    cmd = ["docker", "compose", "up"]
    if detach:
        cmd.append("-d")
    result = run_cmd(cmd, timeout=120)
    return result.returncode == 0


def docker_compose_down(volumes: bool = False) -> bool:
    """Para containers Docker."""
    cmd = ["docker", "compose", "down"]
    if volumes:
        cmd.append("-v")
    result = run_cmd(cmd, timeout=60)
    return result.returncode == 0


def docker_compose_restart(service: str = "") -> bool:
    """Reinicia containers."""
    cmd = ["docker", "compose", "restart"]
    if service:
        cmd.append(service)
    result = run_cmd(cmd, timeout=60)
    return result.returncode == 0


def docker_compose_logs(service: str = "evolution-api", follow: bool = False, tail: int = 50) -> str:
    """Obtém logs dos containers."""
    cmd = ["docker", "compose", "logs"]
    if follow:
        cmd.append("-f")
    if tail:
        cmd.extend(["--tail", str(tail)])
    if service:
        cmd.append(service)
    result = run_cmd(cmd, timeout=30)
    return result.stdout if result.returncode == 0 else result.stderr


def docker_compose_ps() -> list[dict]:
    """Lista status dos containers."""
    result = run_cmd(["docker", "compose", "ps", "--format", "json"], timeout=10)
    if result.returncode != 0:
        return []
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    containers = []
    for line in lines:
        try:
            containers.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return containers


def containers_healthy() -> bool:
    """Verifica se todos containers estão healthy/running."""
    containers = docker_compose_ps()
    if not containers:
        return False
    for c in containers:
        state = c.get("State", "") or c.get("Status", "")
        if "running" not in state.lower() and "healthy" not in state.lower():
            return False
    return True


def wait_for_services(max_wait: int = 60) -> bool:
    """Aguarda containers ficarem prontos."""
    print(f"{DIM}Aguardando serviços...{RESET}", end="", flush=True)
    for _ in range(max_wait):
        if containers_healthy():
            print(f"\r{GREEN}Serviços prontos!{RESET}")
            return True
        print(".", end="", flush=True)
        time.sleep(1)
    print(f"\r{YELLOW}Timeout aguardando serviços.{RESET}")
    return False


# ---------------------------------------------------------------------------
# Evolution API Client
# ---------------------------------------------------------------------------

def evo_api_request(method: str, endpoint: str, data: dict = None, timeout: int = 30) -> tuple[bool, dict]:
    """Faz requisição na Evolution API."""
    env = get_env()
    api_key = env.get("EVOLUTION_API_KEY", "troque-por-uma-chave-forte")
    server_url = env.get("EVOLUTION_SERVER_URL", "http://localhost:8080").rstrip("/")
    instance = env.get("EVOLUTION_INSTANCE_NAME", "mila")
    
    url = f"{server_url}{endpoint}"
    headers = {"apikey": api_key, "Content-Type": "application/json"}
    
    try:
        req_data = json.dumps(data).encode() if data else None
        request = urllib.request.Request(url, data=req_data, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            resp_data = json.loads(response.read().decode())
            return True, resp_data
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        return False, {"error": f"HTTP {exc.code}", "detail": detail}
    except Exception as exc:
        return False, {"error": str(exc)}


def get_instance_state() -> str:
    """Retorna estado da instância: open, connecting, close, etc."""
    success, data = evo_api_request("GET", f"/instance/connectionState/{get_env().get('EVOLUTION_INSTANCE_NAME', 'mila')}")
    if success and "instance" in data:
        return data["instance"].get("state", "unknown")
    return "error"


def get_instance_info() -> dict | None:
    """Retorna info completa da instância."""
    success, data = evo_api_request("GET", "/instance/fetchInstances")
    if success and isinstance(data, list):
        instance_name = get_env().get("EVOLUTION_INSTANCE_NAME", "mila")
        for inst in data:
            if inst.get("name") == instance_name:
                return inst
    return None


def create_instance() -> bool:
    """Cria instância na Evolution API."""
    env = get_env()
    instance = env.get("EVOLUTION_INSTANCE_NAME", "mila")
    success, data = evo_api_request("POST", "/instance/create", {
        "instanceName": instance,
        "qrcode": True,
        "integration": "WHATSAPP-BAILEYS"
    })
    return success


def get_qr_code() -> dict | None:
    """Obtém QR code da instância."""
    instance = get_env().get("EVOLUTION_INSTANCE_NAME", "mila")
    success, data = evo_api_request("GET", f"/instance/connect/{instance}")
    if success:
        return data
    return None


def set_webhook() -> bool:
    """Configura webhook na Evolution API."""
    env = get_env()
    instance = env.get("EVOLUTION_INSTANCE_NAME", "mila")
    # Detecta IP do host para o container acessar
    webhook_url = "http://host.docker.internal:5000/webhook"
    success, data = evo_api_request("POST", f"/webhook/set/{instance}", {
        "webhook": {
            "enabled": True,
            "url": webhook_url,
            "headers": {},
            "byEvents": False,
            "base64": False,
            "events": []
        }
    })
    return success


def force_reconnect() -> bool:
    """Força reconexão da instância (logout + nova conexão)."""
    instance = get_env().get("EVOLUTION_INSTANCE_NAME", "mila")
    # Logout
    evo_api_request("DELETE", f"/instance/logout/{instance}")
    time.sleep(2)
    # Nova conexão
    success, _ = evo_api_request("GET", f"/instance/connect/{instance}")
    return success


# ---------------------------------------------------------------------------
# Bot Python
# ---------------------------------------------------------------------------

BOT_PID_FILE = Path("/tmp/mila-bot.pid")

def port_open(port: int = 5000) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def bot_pid() -> int | None:
    """Retorna PID do bot se rodando."""
    if BOT_PID_FILE.exists():
        try:
            pid = int(BOT_PID_FILE.read_text().strip())
            # Verifica se processo existe
            os.kill(pid, 0)
            return pid
        except (ValueError, OSError, ProcessLookupError):
            BOT_PID_FILE.unlink(missing_ok=True)
    # Fallback: procura por processo
    result = run_cmd(["pgrep", "-f", "[p]ython bot.py"])
    if result.returncode == 0 and result.stdout.strip():
        try:
            return int(result.stdout.strip().split("\n")[0])
        except ValueError:
            pass
    return None


def bot_running() -> bool:
    return bot_pid() is not None or port_open(5000)


def start_bot(wait_health: bool = True) -> bool:
    """Inicia o bot Python."""
    if bot_running():
        info("Bot já está rodando.")
        return True
    
    # Verifica .env
    env = get_env()
    provider = env.get("LLM_PROVIDER", "nvidia")
    api_key_name = f"{provider.upper()}_API_KEY" if provider != "openai" else "OPENAI_API_KEY"
    if not env.get(api_key_name):
        fail(f"{api_key_name} não configurada no .env")
        return False
    
    # Verifica venv
    if not (ROOT / "venv").exists():
        info("Criando virtualenv...")
        run_cmd([sys.executable, "-m", "venv", "venv"])
    
    # Instala dependências
    info("Instalando dependências...")
    result = run_cmd(["bash", "-c", "source venv/bin/activate && pip install -q -r requirements.txt"])
    if result.returncode != 0:
        fail(f"Falha ao instalar dependências: {result.stderr}")
        return False
    
    # Inicia bot
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(LOG_FILE, "ab")
    try:
        proc = subprocess.Popen(
            ["bash", "-c", "source venv/bin/activate && python bot.py"],
            cwd=ROOT,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        BOT_PID_FILE.write_text(str(proc.pid))
    finally:
        log_file.close()
    
    if wait_health:
        print(f"{DIM}Aguardando webhook...{RESET}", end="", flush=True)
        for _ in range(30):
            time.sleep(1)
            print(".", end="", flush=True)
            if port_open(5000):
                print(f"\r{GREEN}Bot iniciado e webhook respondendo!{RESET}")
                return True
        print(f"\r{YELLOW}Bot iniciou mas webhook não respondeu em 30s.{RESET}")
        return False
    
    ok("Bot iniciado em background.")
    info(f"Log: {LOG_FILE}")
    return True


def stop_bot(quiet: bool = False) -> bool:
    """Para o bot Python."""
    pid = bot_pid()
    if not pid:
        if not quiet:
            info("Bot não está rodando.")
        return True
    
    # Tenta SIGTERM primeiro
    try:
        os.kill(pid, 15)
    except ProcessLookupError:
        pass
    
    # Aguarda
    for _ in range(10):
        time.sleep(0.5)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
    else:
        # Force kill
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass
    
    # Mata porta 5000 se necessário
    run_cmd(["bash", "-c", "lsof -ti :5000 2>/dev/null | xargs -r kill -9 2>/dev/null"])
    
    BOT_PID_FILE.unlink(missing_ok=True)
    
    if not quiet:
        ok("Bot parado.")
    return True


def restart_bot() -> bool:
    """Reinicia o bot."""
    info("Reiniciando bot...")
    stop_bot()
    return start_bot()


def get_bot_logs(lines: int = 50) -> str:
    """Obtém logs do bot."""
    if not LOG_FILE.exists():
        return "Log não encontrado."
    try:
        return run_cmd(["tail", "-n", str(lines), str(LOG_FILE)]).stdout
    except Exception:
        return "Erro ao ler log."


# ---------------------------------------------------------------------------
# Status e Health Checks
# ---------------------------------------------------------------------------

def check_webhook_health() -> bool:
    """Verifica se webhook responde."""
    try:
        result = run_cmd(["curl", "-s", "-f", "http://localhost:5000/health"], timeout=5)
        return result.returncode == 0
    except Exception:
        return False


def test_webhook_event() -> bool:
    """Envia evento de teste para webhook."""
    try:
        payload = {
            "event": "messages.upsert",
            "data": {
                "key": {"remoteJid": "5511999999999@s.whatsapp.net", "fromMe": False, "id": "healthcheck"},
                "message": {"conversation": "ping"}
            }
        }
        result = run_cmd([
            "curl", "-s", "-X", "POST", "http://localhost:5000/webhook",
            "-H", "Content-Type: application/json",
            "-d", json.dumps(payload)
        ], timeout=10)
        return result.returncode == 0 and "ok" in result.stdout.lower()
    except Exception:
        return False


def full_health_check() -> dict:
    """Verificação completa de saúde do sistema."""
    results = {}
    
    # Docker
    containers = docker_compose_ps()
    results["docker"] = {
        "running": len([c for c in containers if "running" in (c.get("State","") or c.get("Status","")).lower()]),
        "total": len(containers),
        "healthy": containers_healthy(),
    }
    
    # Evolution API
    state = get_instance_state()
    results["evolution"] = {
        "state": state,
        "connected": state == "open",
    }
    
    # Webhook
    results["webhook"] = {
        "port_5000": port_open(5000),
        "health_endpoint": check_webhook_health(),
        "test_event": test_webhook_event() if port_open(5000) else False,
    }
    
    # Bot
    results["bot"] = {
        "running": bot_running(),
        "pid": bot_pid(),
    }
    
    return results


# ---------------------------------------------------------------------------
# QR Code Terminal
# ---------------------------------------------------------------------------

def show_qr_code_in_terminal(env: EnvFile) -> None:
    """Exibe o QR code da Evolution API diretamente no terminal."""
    clear()
    print(f"{BOLD}{PINK}📱 QR Code para conectar WhatsApp{RESET}\n")
    
    qr_data = get_qr_code()
    
    if not qr_data:
        fail("Não foi possível obter o QR code da API.")
        info("Verifique se a Evolution API está rodando e a instância existe.")
        pause()
        return
    
    qr_code_data = qr_data.get("code", "")
    base64_qr = qr_data.get("base64", "")
    
    print(f"{CYAN}Escaneie com o WhatsApp (Configurações → Aparelhos conectados → Conectar aparelho){RESET}\n")
    
    # Método 1: Usa biblioteca qrcode para gerar QR code nativo (melhor qualidade)
    if QRCODE_AVAILABLE and qr_code_data:
        try:
            import qrcode
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_L,
                box_size=1,
                border=1,
            )
            qr.add_data(qr_code_data)
            qr.make(fit=True)
            
            # Renderiza usando half-blocks Unicode para ficar quadrado perfeito
            matrix = qr.get_matrix()
            rows = len(matrix)
            cols = len(matrix[0]) if rows > 0 else 0
            
            for y in range(0, rows, 2):
                line = ""
                for x in range(cols):
                    top = matrix[y][x] if y < rows else False
                    bottom = matrix[y + 1][x] if y + 1 < rows else False
                    
                    if top and bottom:
                        line += "█"
                    elif top and not bottom:
                        line += "▀"
                    elif not top and bottom:
                        line += "▄"
                    else:
                        line += " "
                print(line)
            
            server_url = env.get("EVOLUTION_SERVER_URL", "http://localhost:8080")
            api_key = env.get("EVOLUTION_API_KEY", "troque-por-uma-chave-forte")
            instance = env.get("EVOLUTION_INSTANCE_NAME", "mila")
            
            print(f"\n{CYAN}URL do painel: {server_url}/manager{RESET}")
            print(f"{CYAN}API Key: {mask_secret(api_key)}{RESET}")
            print(f"{DIM}Instância: {instance}{RESET}")
            print(f"{GREEN}✓ QR code gerado nativamente no terminal{RESET}")
            pause()
            return
            
        except Exception as e:
            print(f"{YELLOW}Falha ao gerar QR nativo: {e}. Tentando método alternativo...{RESET}\n")
    
    # Método 2: Salva PNG e usa visualizador
    if base64_qr:
        import base64
        import tempfile
        import subprocess
        
        if base64_qr.startswith("data:image"):
            base64_qr = base64_qr.split(",", 1)[1]
        
        qr_bytes = base64.b64decode(base64_qr)
        
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(qr_bytes)
            tmp_path = tmp.name
        
        try:
            viewers = [
                ["chafa", "--symbols=block", "--colors=2", tmp_path],
                ["viu", "-b", tmp_path],
                ["catimg", "-w", "60", tmp_path],
                ["icat", tmp_path],
            ]
            
            displayed = False
            for viewer_cmd in viewers:
                try:
                    result = subprocess.run(viewer_cmd, capture_output=True, timeout=5)
                    if result.returncode == 0 and result.stdout:
                        print(result.stdout.decode())
                        displayed = True
                        break
                except (FileNotFoundError, subprocess.TimeoutExpired):
                    continue
            
            if not displayed:
                print(f"{YELLOW}Nenhum visualizador de terminal encontrado.{RESET}")
                print(f"QR code salvo em: {tmp_path}")
                print(f"\n{CYAN}Abra este arquivo ou acesse: {env.get('EVOLUTION_SERVER_URL', 'http://localhost:8080')}/manager{RESET}")
                try:
                    subprocess.run(["xdg-open", tmp_path], capture_output=True)
                    print(f"{GREEN}✓ Arquivo aberto no visualizador padrão{RESET}")
                except:
                    pass
        finally:
            pass  # Mantém arquivo para visualização
    else:
        fail("Dados do QR code não disponíveis.")
        print(f"\n{CYAN}Acesse: {env.get('EVOLUTION_SERVER_URL', 'http://localhost:8080')}/manager{RESET}")
    
    print()
    pause()


# ---------------------------------------------------------------------------
# Configurações existentes (Providers, Modelos, Personas, Mídia, Reset)
# ---------------------------------------------------------------------------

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
    containers = docker_compose_ps()
    running = 0
    total = len(containers)
    for c in containers:
        state = c.get("State", "") or c.get("Status", "")
        if "running" in state.lower() or "healthy" in state.lower():
            running += 1
    return f"{running}/{total} containers"


def show_banner(env: EnvFile) -> None:
    provider = env.get("LLM_PROVIDER", "nvidia").lower()
    model = current_model(env, provider)
    persona = active_persona_name(env)
    contacts, mem_size = memory_stats()
    medias = media_stats()
    total_media = sum(c for c, _ in medias.values())
    
    health = full_health_check()
    docker_status = "✓" if health["docker"]["healthy"] else "✗"
    evo_status = "✓" if health["evolution"]["connected"] else "✗"
    bot_status = "✓" if health["bot"]["running"] else "✗"
    
    print(f"{PINK}{BANNER}{RESET}")
    print(f"{BOLD}{CYAN}        WhatsApp Bot · Evolution API · IA{RESET}")
    print(f"{DIM}        {REPO_URL}{RESET}")
    print(f"{PINK}╭──────────────────────────────────────────────────────────╮{RESET}")
    print(f"{PINK}│{RESET} 🐳 Docker    : {GREEN if health['docker']['healthy'] else RED}{docker_status}{RESET}  ({health['docker']['running']}/{health['docker']['total']})")
    print(f"{PINK}│{RESET} 🔗 Evolution : {GREEN if health['evolution']['connected'] else RED}{evo_status}{RESET}  ({health['evolution']['state']})")
    print(f"{PINK}│{RESET} 🤖 Bot       : {GREEN if health['bot']['running'] else RED}{bot_status}{RESET}  (PID: {health['bot']['pid'] or '—'})")
    print(f"{PINK}│{RESET} 🧠 Provider  : {BOLD}{provider_label(provider)}{RESET} {DIM}({model}){RESET}")
    print(f"{PINK}│{RESET} 🎭 Persona   : {persona}")
    print(f"{PINK}│{RESET} 💬 Memória   : {contacts} contato(s) · {mem_size}")
    print(f"{PINK}│{RESET} 📁 Mídia     : {total_media} arquivo(s)")
    print(f"{PINK}╰──────────────────────────────────────────────────────────╯{RESET}")


# --- Provider/Model config (resumido, mantém lógica original) ---

def fetch_llm_models(base_url: str, api_key: str) -> list[str] | None:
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


def show_llm_models(base_url: str, api_key: str, filter_text: str = "", limit: int = 80) -> list[str] | None:
    models = fetch_llm_models(base_url, api_key)
    if models is None:
        return None
    if filter_text:
        needle = filter_text.lower()
        models = [m for m in models if needle in m.lower()]
    if not models:
        warn("Nenhum modelo encontrado.")
        return []
    print(f"\n{BOLD}{len(models)} modelo(s) disponível(is){RESET}{DIM} (mostrando até {limit}){RESET}")
    for mid in models[:limit]:
        print(f"  · {mid}")
    if len(models) > limit:
        print(f"{DIM}  ... e mais {len(models) - limit}. Use um filtro para refinar.{RESET}")
    return models


def maybe_list_models(base_url: str, api_key: str) -> None:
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
        values["NVIDIA_API_KEY"] = ask_secret("NVIDIA_API_KEY", env.get("NVIDIA_API_KEY", ""))
        values["NVIDIA_BASE_URL"] = ask("Base URL", env.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"))
        maybe_list_models(values["NVIDIA_BASE_URL"], values["NVIDIA_API_KEY"])
        values["NVIDIA_MODEL"] = ask("Modelo de texto", env.get("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b"))
        values["NVIDIA_VISION_MODEL"] = ask("Modelo de visão", env.get("NVIDIA_VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"))
        test_key = values["NVIDIA_API_KEY"]
        test_url = values["NVIDIA_BASE_URL"]
        test_model = values["NVIDIA_MODEL"]

    elif provider == "groq":
        print(f"\n{BOLD}Configuração Groq{RESET}")
        print(f"{DIM}Chave em https://console.groq.com/keys{RESET}\n")
        values["GROQ_API_KEY"] = ask_secret("GROQ_API_KEY", env.get("GROQ_API_KEY", ""))
        maybe_list_models("https://api.groq.com/openai/v1", values["GROQ_API_KEY"])
        values["GROQ_MODEL"] = ask("Modelo de texto", env.get("GROQ_MODEL", "llama-3.1-70b-versatile"))
        test_key = values["GROQ_API_KEY"]
        test_url = "https://api.groq.com/openai/v1"
        test_model = values["GROQ_MODEL"]

    elif provider == "openrouter":
        print(f"\n{BOLD}Configuração OpenRouter{RESET}")
        print(f"{DIM}Chave em https://openrouter.ai/keys{RESET}")
        print(f"{DIM}Os IDs têm formato 'provedor/modelo', ex.: openai/gpt-4o-mini{RESET}\n")
        values["OPENROUTER_API_KEY"] = ask_secret("OPENROUTER_API_KEY", env.get("OPENROUTER_API_KEY", ""))
        values["OPENROUTER_BASE_URL"] = ask("Base URL", env.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"))
        maybe_list_models(values["OPENROUTER_BASE_URL"], values["OPENROUTER_API_KEY"])
        values["OPENROUTER_MODEL"] = ask("Modelo de texto", env.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"))
        values["OPENROUTER_VISION_MODEL"] = ask("Modelo de visão (opcional, Enter para usar NVIDIA)", env.get("OPENROUTER_VISION_MODEL", ""))
        test_key = values["OPENROUTER_API_KEY"]
        test_url = values["OPENROUTER_BASE_URL"]
        test_model = values["OPENROUTER_MODEL"]

    else:
        print(f"\n{BOLD}Configuração OpenAI / API compatível{RESET}")
        print(f"{DIM}Serve para OpenAI, Together, DeepSeek, Ollama etc.{RESET}")
        print(f"{DIM}Para OpenRouter use a opção própria no menu.{RESET}\n")
        values["OPENAI_API_KEY"] = ask_secret("OPENAI_API_KEY", env.get("OPENAI_API_KEY", ""))
        values["OPENAI_BASE_URL"] = ask("Base URL", env.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))
        maybe_list_models(values["OPENAI_BASE_URL"], values["OPENAI_API_KEY"])
        values["OPENAI_MODEL"] = ask("Modelo de texto", env.get("OPENAI_MODEL", "gpt-4o-mini"))
        values["OPENAI_VISION_MODEL"] = ask("Modelo de visão (opcional, Enter para usar NVIDIA)", env.get("OPENAI_VISION_MODEL", ""))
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
    if not api_key:
        fail("Chave vazia.")
        return False
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Responda apenas: ok"}],
        "max_tokens": 8,
        "temperature": 0,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.loads(response.read().decode())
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
        print(f"  {CYAN}3{RESET} · OpenAI / API compatível {DIM}(DeepSeek, Ollama...){RESET}")
        print(f"  {CYAN}4{RESET} · OpenRouter {DIM}(vários modelos numa API só){RESET}")
        print(f"  {CYAN}5{RESET} · Testar API atual")
        print(f"  {CYAN}6{RESET} · Listar modelos do provider atual")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        if choice == "5":
            base, key, model = provider_connection(env, current)
            if test_llm_api(base, key, model):
                ok("API atual está funcionando.")
            pause()
            continue
        if choice == "6":
            base, key, _ = provider_connection(env, current)
            if not key:
                warn("Nenhuma API key configurada para o provider atual.")
                pause()
                continue
            filt = ask("Filtrar por nome (Enter = mostrar todos)", "")
            show_llm_models(base, key, filt.strip())
            pause()
            continue
        if choice not in ("1", "2", "3", "4"):
            fail("Opção inválida.")
            pause()
            continue

        provider = {"1": "nvidia", "2": "groq", "3": "openai", "4": "openrouter"}[choice]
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
        print(f"  {CYAN}3{RESET} · Modelo de visão OpenAI/OpenRouter ({env.get('OPENAI_VISION_MODEL') or env.get('OPENROUTER_VISION_MODEL') or '—'})")
        print(f"  {CYAN}4{RESET} · Whisper ({env.get('WHISPER_MODEL', 'small')})")
        print(f"  {CYAN}5{RESET} · Análise de voz: {'ativada' if env.get('VOICE_ANALYSIS', 'true').lower() == 'true' else 'desativada'}")
        print(f"  {CYAN}6{RESET} · Auto-save figurinhas: {'ativado' if env.get('AUTO_SAVE_STICKERS', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}7{RESET} · Censura NSFW: {'ativada' if env.get('CENSOR_NSFW', 'false').lower() == 'true' else 'desativada'}")
        print(f"  {CYAN}8{RESET} · Aprendizado agressivo: {'ativado' if env.get('AGGRESSIVE_LEARNING', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}9{RESET} · Aprende em grupos: {'ativado' if env.get('LEARN_FROM_GROUPS', 'true').lower() == 'true' else 'desativado'}")
        print(f"  {CYAN}10{RESET} · Listar modelos do provider atual")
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
            env.set("NVIDIA_VISION_MODEL", ask("Modelo de visão NVIDIA", env.get("NVIDIA_VISION_MODEL", "")))
            env.save()
        elif choice == "3":
            if provider == "openrouter":
                print(f"{DIM}Sugestões de visão com raciocínio:{RESET}")
                print(f"  {CYAN}anthropic/claude-3.5-sonnet{RESET}   - visão + raciocínio forte (pago)")
                print(f"  {CYAN}google/gemini-1.5-flash{RESET}       - visão rápida + raciocínio (pago)")
                print(f"  {CYAN}openai/gpt-4o{RESET}                  - visão + raciocínio (pago)")
                env.set("OPENROUTER_VISION_MODEL", ask("Modelo de visão OpenRouter (vazio = usar NVIDIA)", env.get("OPENROUTER_VISION_MODEL", "")))
            else:
                env.set("OPENAI_VISION_MODEL", ask("Modelo de visão OpenAI/compatível (vazio = usar NVIDIA)", env.get("OPENAI_VISION_MODEL", "")))
            env.save()
        elif choice == "4":
            print(f"{DIM}Opções: tiny, base, small, medium, large-v3{RESET}")
            print(f"{DIM}small = rápido. medium/large-v3 entendem melhor crianças e vozes agudas.{RESET}")
            env.set("WHISPER_MODEL", ask("Modelo Whisper", env.get("WHISPER_MODEL", "small")))
            beam = ask("Precisão (beam size 1-8, maior = mais preciso e lento)", env.get("WHISPER_BEAM_SIZE", "5"))
            try:
                beam = str(max(1, min(8, int(beam))))
            except ValueError:
                beam = "5"
            env.set("WHISPER_BEAM_SIZE", beam)
            limpar = ask("Limpar ruído/volume antes de transcrever? (s/n)", "s" if env.get("WHISPER_PREPROCESS", "true").lower() == "true" else "n")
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


# --- Personas (resumido) ---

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


# --- Mídia (resumido) ---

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
        files = sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))
        total = sum(p.stat().st_size for p in files)
        print(f"{BOLD}{label}{RESET} ({len(files)} · {human_size(total)})")
        if not files:
            print(f"  {DIM}(vazia){RESET}")
        for path in files:
            print(f"  · {path.name} {DIM}({human_size(path.stat().st_size)}){RESET}")
        print()
    print(f"{DIM}Para enviar no WhatsApp: '!foto', '!video', '!audio' ou 'me manda uma foto'{RESET}")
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
    print("Recalcula hashes perceptuais para reconhecimento reverso.\n")
    if not confirm("Continuar?", default=True):
        return
    try:
        from image_index import scan_media_index, get_image_index
        novos, att = scan_media_index(force=True)
        ok(f"Índice atualizado: {novos} novas, {att} reindexadas")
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
        print(f"  {CYAN}5{RESET} · Reindexar imagens")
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


# --- Reset (resumido) ---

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
    path.write_text(json.dumps({"version": 2, "contacts": {}}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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


# --- Config Bot ---

def configure_bot() -> None:
    env = get_env()
    while True:
        clear()
        print(f"{BOLD}{PINK}⚙️ Configuração do Bot{RESET}\n")
        
        # Status atual
        typing_gen = env.get('BOT_TYPING', 'true').lower() == 'true'
        typing_priv = env.get('BOT_TYPING_PRIVATE', '')
        typing_priv_status = 'USA GERAL' if not typing_priv else ('ATIVADO' if typing_priv.lower() == 'true' else 'DESATIVADO')
        
        print(f"  {CYAN}1{RESET} · Nome do bot: {env.get('BOT_NAME', 'Mila')}")
        print(f"  {CYAN}2{RESET} · Gatilho: {env.get('BOT_TRIGGER', '!mila')}")
        print(f"  {CYAN}3{RESET} · Ignorar grupos: {'SIM' if env.get('BOT_IGNORE_GROUPS', 'false').lower() == 'true' else 'NÃO'}")
        print(f"  {CYAN}4{RESET} · Modo em grupos: {env.get('BOT_GROUP_MODE', 'mention').upper()}")
        print(f"  {CYAN}5{RESET} · --- Configurações de PRIVADO ---")
        print(f"  {CYAN}6{RESET} · --- Digitação (typing) ---")
        print(f"  {CYAN}7{RESET} · --- Auto-reconhecimento (próprio número/foto) ---")
        print(f"  {CYAN}8{RESET} · Número do dono: {env.get('OWNER_NUMBER', 'não configurado')}")
        print(f"  {CYAN}0{RESET} · Voltar")
        choice = ask("Escolha")

        if choice == "0":
            return
        elif choice == "1":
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
        
        # --- SUBMENU: PRIVADO ---
        elif choice == "5":
            while True:
                clear()
                reply_priv = env.get('BOT_REPLY_IN_PRIVATE', 'true').lower() == 'true'
                max_priv = env.get('BOT_PRIVATE_MAX_MSGS', '0')
                group_max = env.get('BOT_GROUP_MAX_MSGS', '3')
                max_display = max_priv if max_priv != '0' else f'{group_max} (usa grupo)'
                print(f"{BOLD}{PINK}🔒 Configurações de PRIVADO{RESET}\n")
                print(f"  {CYAN}1{RESET} · Responder no privado: {'SIM' if reply_priv else 'NÃO'}")
                print(f"  {CYAN}2{RESET} · Máx msgs por resposta: {max_display}")
                print(f"  {CYAN}0{RESET} · Voltar")
                sub = ask("Escolha")
                if sub == "0":
                    break
                elif sub == "1":
                    env.set("BOT_REPLY_IN_PRIVATE", "false" if reply_priv else "true")
                    ok(f"Responder no privado {'desativado' if reply_priv else 'ativado'}.")
                elif sub == "2":
                    val = ask(f"Máx msgs (0 = usa grupo, 1+ = limite)", max_priv)
                    try:
                        val = str(max(0, int(val)))
                    except ValueError:
                        val = "0"
                    env.set("BOT_PRIVATE_MAX_MSGS", val)
                    ok(f"Máx msgs no privado: {val if val != '0' else 'usa config de grupo'}")
                else:
                    fail("Opção inválida.")
                pause()
        
        # --- SUBMENU: DIGITAÇÃO ---
        elif choice == "6":
            while True:
                clear()
                typing_gen = env.get('BOT_TYPING', 'true').lower() == 'true'
                typing_hold = env.get('BOT_TYPING_HOLD', '20')
                typing_priv = env.get('BOT_TYPING_PRIVATE', '')
                typing_priv_hold = env.get('BOT_TYPING_HOLD_PRIVATE', '')
                
                print(f"{BOLD}{PINK}⌨️ Digitação (typing indicator){RESET}\n")
                print(f"  {CYAN}1{RESET} · Geral: {'ATIVADO' if typing_gen else 'DESATIVADO'} (fallback)")
                print(f"  {CYAN}2{RESET} · Tempo geral: {typing_hold}s")
                print(f"  {CYAN}3{RESET} · Privado: {'USA GERAL' if not typing_priv else ('ATIVADO' if typing_priv.lower() == 'true' else 'DESATIVADO')}")
                print(f"  {CYAN}4{RESET} · Tempo privado: {typing_priv_hold if typing_priv_hold else f'{typing_hold}s (usa geral)'}s")
                print(f"  {CYAN}0{RESET} · Voltar")
                sub = ask("Escolha")
                if sub == "0":
                    break
                elif sub == "1":
                    env.set("BOT_TYPING", "false" if typing_gen else "true")
                    ok(f"Digitação geral {'desativada' if typing_gen else 'ativada'}.")
                elif sub == "2":
                    val = ask("Segundos (1-60)", typing_hold)
                    try:
                        val = str(max(1, min(60, int(val))))
                    except ValueError:
                        val = "20"
                    env.set("BOT_TYPING_HOLD", val)
                    ok(f"Tempo geral: {val}s")
                elif sub == "3":
                    if not typing_priv:
                        env.set("BOT_TYPING_PRIVATE", "true")
                        ok("Digitação no privado: ATIVADA")
                    elif typing_priv.lower() == "true":
                        env.set("BOT_TYPING_PRIVATE", "false")
                        ok("Digitação no privado: DESATIVADA")
                    else:
                        env.set("BOT_TYPING_PRIVATE", "")
                        ok("Digitação no privado: USA GERAL")
                elif sub == "4":
                    val = ask("Segundos (0 = usa geral, 1-60)", typing_priv_hold or "0")
                    try:
                        val = str(max(0, min(60, int(val))))
                    except ValueError:
                        val = "0"
                    env.set("BOT_TYPING_HOLD_PRIVATE", val if val != "0" else "")
                    ok(f"Tempo privado: {val if val != '0' else 'usa geral'}s")
                else:
                    fail("Opção inválida.")
                pause()
        
        # --- SUBMENU: AUTO-RECONHECIMENTO ---
        elif choice == "7":
            while True:
                clear()
                own_number = env.get('BOT_OWN_NUMBER', '')
                own_photo = env.get('BOT_OWN_PHOTO', '')
                print(f"{BOLD}{PINK}🤖 Auto-reconhecimento do Bot{RESET}\n")
                print(f"  {CYAN}1{RESET} · Número próprio: {own_number if own_number else 'não configurado'}")
                print(f"  {CYAN}2{RESET} · Foto de perfil: {own_photo if own_photo else 'não configurada'}")
                print(f"  {CYAN}0{RESET} · Voltar")
                sub = ask("Escolha")
                if sub == "0":
                    break
                elif sub == "1":
                    val = ask("Número do WhatsApp do bot (só dígitos, ex: 5511999999999)", own_number)
                    env.set("BOT_OWN_NUMBER", val)
                    ok(f"Número próprio: {val if val else 'removido'}")
                elif sub == "2":
                    val = ask("Caminho da foto (ex: midia/fotos/minha_foto.jpg)", own_photo)
                    env.set("BOT_OWN_PHOTO", val)
                    ok(f"Foto de perfil: {val if val else 'removida'}")
                else:
                    fail("Opção inválida.")
                pause()
        
        elif choice == "8":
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
# Menus principais organizados por categoria
# ---------------------------------------------------------------------------

def docker_menu() -> None:
    """Menu de gerenciamento Docker/Evolution API."""
    while True:
        clear()
        health = full_health_check()
        containers = docker_compose_ps()
        
        print(f"{BOLD}{PINK}🐳 Docker / Evolution API{RESET}\n")
        
        # Status containers
        for c in containers:
            name = c.get("Name", c.get("Service", "?"))
            state = c.get("State", c.get("Status", "?"))
            status_icon = "🟢" if "running" in state.lower() or "healthy" in state.lower() else "🔴"
            print(f"  {status_icon} {name}: {state}")
        
        print()
        print(f"  {CYAN}1{RESET} · Subir containers (docker compose up -d)")
        print(f"  {CYAN}2{RESET} · Parar containers (docker compose down)")
        print(f"  {CYAN}3{RESET} · Reiniciar containers")
        print(f"  {CYAN}4{RESET} · Ver logs (evolution-api)")
        print(f"  {CYAN}5{RESET} · Ver logs (todos)")
        print(f"  {CYAN}6{RESET} · Criar instância 'mila' (se não existir)")
        print(f"  {CYAN}7{RESET} · Configurar webhook")
        print(f"  {CYAN}8{RESET} · Forçar reconexão WhatsApp (logout + novo QR)")
        print(f"  {CYAN}9{RESET} · Status detalhado da instância")
        print(f"  {CYAN}0{RESET} · Voltar")
        
        choice = ask("Escolha")
        
        if choice == "0":
            return
        elif choice == "1":
            info("Subindo containers...")
            if docker_compose_up():
                ok("Containers subidos!")
                wait_for_services()
            else:
                fail("Falha ao subir containers.")
            pause()
        elif choice == "2":
            if confirm("Parar todos containers?", default=False):
                if docker_compose_down():
                    ok("Containers parados.")
                else:
                    fail("Falha ao parar containers.")
            pause()
        elif choice == "3":
            info("Reiniciando containers...")
            if docker_compose_restart():
                ok("Containers reiniciados!")
                wait_for_services()
            else:
                fail("Falha ao reiniciar.")
            pause()
        elif choice == "4":
            clear()
            print(f"{BOLD}Logs - evolution-api (últimas 100 linhas){RESET}\n")
            print(docker_compose_logs("evolution-api", tail=100))
            pause()
        elif choice == "5":
            clear()
            print(f"{BOLD}Logs - todos containers (últimas 50 linhas){RESET}\n")
            print(docker_compose_logs("", tail=50))
            pause()
        elif choice == "6":
            info("Verificando/criando instância...")
            inst = get_instance_info()
            if inst:
                ok(f"Instância já existe: {inst.get('name')} ({inst.get('connectionStatus')})")
            else:
                if create_instance():
                    ok("Instância criada! Escaneie o QR code.")
                    show_qr_code_in_terminal(get_env())
                else:
                    fail("Falha ao criar instância.")
            pause()
        elif choice == "7":
            info("Configurando webhook...")
            if set_webhook():
                ok("Webhook configurado!")
            else:
                fail("Falha ao configurar webhook.")
            pause()
        elif choice == "8":
            if confirm("Forçar reconexão? Isso vai desconectar o WhatsApp atual.", default=False):
                info("Forçando reconexão...")
                if force_reconnect():
                    ok("Reconexão iniciada. Novo QR code será gerado.")
                    show_qr_code_in_terminal(get_env())
                else:
                    fail("Falha ao forçar reconexão.")
            pause()
        elif choice == "9":
            clear()
            inst = get_instance_info()
            if inst:
                print(f"{BOLD}Informações da instância:{RESET}\n")
                print(f"  Nome: {inst.get('name')}")
                print(f"  ID: {inst.get('id')}")
                print(f"  Status: {inst.get('connectionStatus')}")
                print(f"  Número: {inst.get('number') or '—'}")
                print(f"  Perfil: {inst.get('profileName') or '—'}")
                print(f"  Integração: {inst.get('integration')}")
                print(f"  Criado em: {inst.get('createdAt')}")
                print(f"  Atualizado em: {inst.get('updatedAt')}")
                setting = inst.get('Setting', {})
                if setting:
                    print(f"\n  Configurações:")
                    print(f"    Rejeitar chamadas: {setting.get('rejectCall')}")
                    print(f"    Ignorar grupos: {setting.get('groupsIgnore')}")
                    print(f"    Sempre online: {setting.get('alwaysOnline')}")
                    print(f"    Ler mensagens: {setting.get('readMessages')}")
            else:
                warn("Instância não encontrada.")
            pause()
        else:
            fail("Opção inválida.")
            pause()


def bot_menu() -> None:
    """Menu de gerenciamento do Bot Python."""
    while True:
        clear()
        health = full_health_check()
        
        print(f"{BOLD}{PINK}🤖 Bot Python{RESET}\n")
        print(f"  Status: {'🟢 RODANDO' if health['bot']['running'] else '🔴 PARADO'}")
        if health['bot']['pid']:
            print(f"  PID: {health['bot']['pid']}")
        print(f"  Webhook (5000): {'🟢' if health['webhook']['port_5000'] else '🔴'}")
        print(f"  Health endpoint: {'🟢' if health['webhook']['health_endpoint'] else '🔴'}")
        print()
        print(f"  {CYAN}1{RESET} · Iniciar bot")
        print(f"  {CYAN}2{RESET} · Parar bot")
        print(f"  {CYAN}3{RESET} · Reiniciar bot")
        print(f"  {CYAN}4{RESET} · Ver logs (últimas 50 linhas)")
        print(f"  {CYAN}5{RESET} · Ver logs (últimas 200 linhas)")
        print(f"  {CYAN}6{RESET} · Testar webhook (enviar ping)")
        print(f"  {CYAN}7{RESET} · Health check completo")
        print(f"  {CYAN}0{RESET} · Voltar")
        
        choice = ask("Escolha")
        
        if choice == "0":
            return
        elif choice == "1":
            if start_bot():
                ok("Bot iniciado!")
            pause()
        elif choice == "2":
            stop_bot()
            pause()
        elif choice == "3":
            if restart_bot():
                ok("Bot reiniciado!")
            pause()
        elif choice == "4":
            clear()
            print(f"{BOLD}Logs do Bot (últimas 50 linhas){RESET}\n")
            print(get_bot_logs(50))
            pause()
        elif choice == "5":
            clear()
            print(f"{BOLD}Logs do Bot (últimas 200 linhas){RESET}\n")
            print(get_bot_logs(200))
            pause()
        elif choice == "6":
            info("Enviando evento de teste para webhook...")
            if test_webhook_event():
                ok("Webhook respondeu OK!")
            else:
                fail("Webhook não respondeu corretamente.")
            pause()
        elif choice == "7":
            clear()
            print(f"{BOLD}Health Check Completo{RESET}\n")
            health = full_health_check()
            print(json.dumps(health, indent=2, ensure_ascii=False))
            pause()
        else:
            fail("Opção inválida.")
            pause()


def connection_menu() -> None:
    """Menu de conexão WhatsApp / QR Code."""
    while True:
        clear()
        state = get_instance_state()
        inst = get_instance_info()
        
        print(f"{BOLD}{PINK}🔗 Conexão WhatsApp{RESET}\n")
        print(f"  Estado atual: ", end="")
        if state == "open":
            print(f"{GREEN}CONECTADO ✓{RESET}")
        elif state == "connecting":
            print(f"{YELLOW}CONECTANDO (aguardando QR){RESET}")
        elif state == "close":
            print(f"{RED}DESCONECTADO{RESET}")
        else:
            print(f"{state}")
        
        if inst:
            print(f"  Instância: {inst.get('name')}")
            print(f"  Número: {inst.get('number') or '—'}")
        
        print()
        print(f"  {CYAN}1{RESET} · Mostrar QR Code no terminal")
        print(f"  {CYAN}2{RESET} · Verificar estado da conexão")
        print(f"  {CYAN}3{RESET} · Forçar novo QR Code (logout + connect)")
        print(f"  {CYAN}4{RESET} · Configurar webhook")
        print(f"  {CYAN}0{RESET} · Voltar")
        
        choice = ask("Escolha")
        
        if choice == "0":
            return
        elif choice == "1":
            show_qr_code_in_terminal(get_env())
        elif choice == "2":
            state = get_instance_state()
            info(f"Estado: {state}")
            if state == "open":
                ok("WhatsApp conectado!")
            elif state == "connecting":
                warn("Aguardando escaneamento do QR code.")
            else:
                fail("WhatsApp desconectado.")
            pause()
        elif choice == "3":
            if confirm("Forçar novo QR Code? Isso desconecta a sessão atual.", default=False):
                info("Forçando nova conexão...")
                if force_reconnect():
                    ok("Nova conexão iniciada.")
                    show_qr_code_in_terminal(get_env())
                else:
                    fail("Falha ao forçar reconexão.")
            pause()
        elif choice == "4":
            info("Configurando webhook...")
            if set_webhook():
                ok("Webhook configurado!")
            else:
                fail("Falha ao configurar webhook.")
            pause()
        else:
            fail("Opção inválida.")
            pause()


def status_menu() -> None:
    """Status detalhado do sistema."""
    clear()
    health = full_health_check()
    env = get_env()
    provider = env.get("LLM_PROVIDER", "nvidia").lower()
    model = current_model(env, provider)
    persona = active_persona_name(env)
    contacts, mem_size = memory_stats()
    medias = media_stats()
    total_media = sum(c for c, _ in medias.values())
    
    print(f"{BOLD}{PINK}📊 Status Detalhado do Sistema{RESET}\n")
    
    # Infra
    print(f"{BOLD}Infraestrutura:{RESET}")
    print(f"  Docker: {'✓' if health['docker']['healthy'] else '✗'} ({health['docker']['running']}/{health['docker']['total']} containers)")
    for c in docker_compose_ps():
        name = c.get("Name", c.get("Service", "?"))
        state = c.get("State", c.get("Status", "?"))
        print(f"    {name}: {state}")
    
    print(f"\n  Evolution API: {'✓ Conectado' if health['evolution']['connected'] else '✗ ' + health['evolution']['state']}")
    print(f"  Webhook (porta 5000): {'✓' if health['webhook']['port_5000'] else '✗'}")
    print(f"  Health endpoint: {'✓' if health['webhook']['health_endpoint'] else '✗'}")
    print(f"  Teste evento: {'✓' if health['webhook']['test_event'] else '✗'}")
    print(f"  Bot Python: {'✓ Rodando (PID: ' + str(health['bot']['pid']) + ')' if health['bot']['running'] else '✗ Parado'}")
    
    # Config
    print(f"\n{BOLD}Configuração:{RESET}")
    print(f"  Provider: {provider_label(provider)} ({model})")
    if provider == "openrouter" and env.get("OPENROUTER_VISION_MODEL"):
        vision = env.get("OPENROUTER_VISION_MODEL")
    elif env.get("OPENAI_VISION_MODEL"):
        vision = env.get("OPENAI_VISION_MODEL")
    else:
        vision = env.get("NVIDIA_VISION_MODEL", "—")
    print(f"  Modelo visão: {vision}")
    print(f"  Whisper: {env.get('WHISPER_MODEL', 'small')}")
    print(f"  Análise voz: {'ativada' if env.get('VOICE_ANALYSIS', 'true').lower() == 'true' else 'desativada'}")
    print(f"  Auto-save fig: {'ativado' if env.get('AUTO_SAVE_STICKERS', 'true').lower() == 'true' else 'desativado'}")
    print(f"  Censura NSFW: {'ativada' if env.get('CENSOR_NSFW', 'false').lower() == 'true' else 'desativada'}")
    print(f"  Aprend. agressivo: {'ativado' if env.get('AGGRESSIVE_LEARNING', 'true').lower() == 'true' else 'desativado'}")
    print(f"  Aprende em grupos: {'ativado' if env.get('LEARN_FROM_GROUPS', 'true').lower() == 'true' else 'desativado'}")
    print(f"  Persona: {persona}")
    print(f"  Trigger: {env.get('BOT_TRIGGER', '!mila')}")
    print(f"  Digitando: {'ativado' if env.get('BOT_TYPING', 'true').lower() == 'true' else 'desativado'}")
    
    # Memória e Mídia
    print(f"\n{BOLD}Memória & Mídia:{RESET}")
    print(f"  Contatos: {contacts} ({mem_size})")
    for kind, label in MEDIA_KINDS.items():
        count, size = medias[kind]
        print(f"  {label}: {count} arquivo(s), {human_size(size)}")
    print(f"  Total mídia: {total_media} arquivos")
    print(f"  Pasta mídia: {MEDIA_DIR}")
    print(f"  Log bot: {LOG_FILE}")
    
    pause()


# ---------------------------------------------------------------------------
# Grupos (API Evolution)
# ---------------------------------------------------------------------------

def group_moderation_menu() -> None:
    """Menu de grupos - funcionalidades disponíveis via API.
    
    ⚠️ NOTA: A Evolution API v2.3.8 atual NÃO possui a maioria dos endpoints
    de moderação (promover, expulsar, travar, link convite, etc.).
    
    Para moderação completa, use o PAINEL WEB:
    🌐 http://localhost:8080/manager
    Login: URL http://localhost:8080 + API Key do .env
    """
    env = get_env()
    if not env.get("EVOLUTION_API_KEY") or env.get("EVOLUTION_API_KEY") == "troque-por-uma-chave-forte":
        fail("Configure a EVOLUTION_API_KEY primeiro (Opção 1 → APIs).")
        pause()
        return

    while True:
        clear()
        print(f"{BOLD}{PINK}🛡️ Grupos (API Evolution){RESET}\n")
        print(f"{YELLOW}⚠️  A Evolution API v2.3.8 tem endpoints limitados.{RESET}")
        print(f"{DIM}Para moderação completa (promover, expulsar, travar, link, etc.),{RESET}")
        print(f"{DIM}use o PAINEL WEB: http://localhost:8080/manager{RESET}\n")
        
        print(f"  {CYAN}1{RESET} · Listar grupos onde o bot está")
        print(f"  {CYAN}2{RESET} · Ver info e participantes de um grupo")
        print(f"  {CYAN}3{RESET} · 🆕 Criar novo grupo")
        print(f"  {CYAN}4{RESET} · Alterar nome do grupo (precisa ser admin)")
        print(f"  {CYAN}5{RESET} · 🌐 Abrir Painel Web Evolution (moderação completa)")
        print(f"  {CYAN}0{RESET} · Voltar")
        
        choice = ask("Escolha")
        
        if choice == "0":
            return
        elif choice == "1":
            list_groups()
        elif choice == "2":
            view_group_info()
        elif choice == "3":
            create_group()
        elif choice == "4":
            change_group_subject()
        elif choice == "5":
            open_web_panel()
        else:
            fail("Opção inválida.")
            pause()


def create_group() -> None:
    """Cria um novo grupo."""
    clear()
    print(f"{BOLD}{PINK}🆕 Criar Novo Grupo{RESET}\n")
    subject = ask("Nome do grupo")
    if not subject:
        return
    
    print(f"\n{DIM}Digite os JIDs dos participantes (um por linha).{RESET}")
    print(f"{DIM}Formato: 5511999999999@s.whatsapp.net{RESET}")
    print(f"{DIM}Linha vazia para finalizar.{RESET}\n")
    
    participants = []
    while True:
        jid = ask(f"Participante {len(participants) + 1} (vazio para finalizar)")
        if not jid:
            break
        if "@s.whatsapp.net" not in jid and "@g.us" not in jid:
            fail("JID inválido. Use formato: 5511999999999@s.whatsapp.net")
            continue
        participants.append(jid)
        print(f"  ✓ Adicionado: {jid}")
    
    if not participants:
        warn("Nenhum participante adicionado.")
        pause()
        return
    
    if not confirm(f"Criar grupo '{subject}' com {len(participants)} participante(s)?", default=True):
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    
    async def create():
        result = await evo.create_group(subject, participants)
        if result:
            ok(f"Grupo criado com sucesso!")
            print(f"  Nome: {result.get('subject', subject)}")
            print(f"  JID: {result.get('id', '?')}")
            print(f"  Participantes: {len(participants)}")
        else:
            fail("Falha ao criar grupo.")
    
    asyncio.run(create())
    pause()


async def run_group_action(coro):
    """Executa uma corrotina de ação de grupo."""
    try:
        result = await coro
        if result:
            ok("Ação executada com sucesso!")
        else:
            fail("Falha ao executar ação.")
    except Exception as e:
        fail(f"Erro: {e}")
    pause()


def list_groups() -> None:
    """Lista grupos onde o bot está."""
    clear()
    print(f"{BOLD}{PINK}📋 Grupos do Bot{RESET}\n")
    try:
        from bot import EvolutionClient, Config
        import asyncio
        config = Config()
        evo = EvolutionClient(config)
        
        async def fetch():
            # Usa fetchAllGroups da Evolution API
            url = f"{config.server_url}/group/fetchAllGroups/{config.instance_name}"
            resp = await evo.client.get(url, headers=evo.headers)
            resp.raise_for_status()
            return resp.json()
        
        groups = asyncio.run(fetch())
        
        if not groups:
            info("Nenhum grupo encontrado.")
        else:
            for g in groups:
                name = g.get("subject", "Sem nome")
                jid = g.get("id", "?")
                participants = g.get("participants", [])
                admins = sum(1 for p in participants if p.get("admin"))
                print(f"  📱 {name}")
                print(f"     JID: {jid}")
                print(f"     Participantes: {len(participants)} (Admins: {admins})")
                print()
    except Exception as e:
        fail(f"Erro ao listar grupos: {e}")
    pause()


def view_group_info() -> None:
    """Mostra info e participantes de um grupo."""
    clear()
    print(f"{BOLD}{PINK}🔍 Info do Grupo{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    
    try:
        from bot import EvolutionClient, Config
        import asyncio
        config = Config()
        evo = EvolutionClient(config)
        
        async def fetch():
            info = await evo.get_group_info(group_jid)
            participants = await evo.get_group_participants(group_jid)
            return info, participants
        
        info, participants = asyncio.run(fetch())
        
        if info:
            print(f"  📱 Nome: {info.get('subject', '—')}")
            print(f"  🆔 JID: {info.get('id', '—')}")
            print(f"  👥 Participantes: {len(participants)}")
            admins = [p for p in participants if p.get("admin")]
            print(f"  👑 Admins: {len(admins)}")
            print()
            for p in participants[:20]:
                role = "👑 " if p.get("admin") else "   "
                print(f"  {role}{p.get('id', '?')}")
            if len(participants) > 20:
                print(f"  ... e mais {len(participants) - 20} participantes")
        else:
            fail("Grupo não encontrado.")
    except Exception as e:
        fail(f"Erro: {e}")
    pause()


def _get_jids(prompt: str) -> tuple:
    """Helper para obter group_jid e participant_jid."""
    group_jid = ask(f"{prompt} - JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return None, None
    participant_jid = ask("JID do participante (ex: 5511999999999@s.whatsapp.net)")
    if not participant_jid:
        return None, None
    return group_jid, participant_jid


def promote_admin() -> None:
    """Promove participante a admin."""
    clear()
    print(f"{BOLD}{PINK}⬆️ Promover a Admin{RESET}\n")
    group_jid, participant_jid = _get_jids("Promover")
    if not group_jid or not participant_jid:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.promote_to_admin(group_jid, participant_jid)))


def demote_admin() -> None:
    """Remove admin do participante."""
    clear()
    print(f"{BOLD}{PINK}⬇️ Remover Admin (Rebaixar){RESET}\n")
    group_jid, participant_jid = _get_jids("Rebaixar")
    if not group_jid or not participant_jid:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.demote_from_admin(group_jid, participant_jid)))


def remove_participant() -> None:
    """Expulsa participante do grupo."""
    clear()
    print(f"{BOLD}{PINK}👢 Expulsar Participante (Kick/Ban){RESET}\n")
    group_jid, participant_jid = _get_jids("Expulsar")
    if not group_jid or not participant_jid:
        return
    
    if not confirm(f"Tem certeza que quer expulsar {participant_jid} do grupo {group_jid}?", default=False):
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.remove_participant(group_jid, participant_jid)))


def add_participant() -> None:
    """Adiciona participante ao grupo."""
    clear()
    print(f"{BOLD}{PINK}➕ Adicionar Participante{RESET}\n")
    group_jid, participant_jid = _get_jids("Adicionar")
    if not group_jid or not participant_jid:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.add_participant(group_jid, participant_jid)))


def change_group_subject() -> None:
    """Altera nome do grupo."""
    clear()
    print(f"{BOLD}{PINK}📝 Alterar Nome do Grupo{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    subject = ask("Novo nome do grupo")
    if not subject:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.update_group_subject(group_jid, subject)))


def change_group_description() -> None:
    """Altera descrição do grupo."""
    clear()
    print(f"{BOLD}{PINK}📄 Alterar Descrição do Grupo{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    description = ask("Nova descrição")
    if not description:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.update_group_description(group_jid, description)))


def change_group_picture() -> None:
    """Altera foto do grupo."""
    clear()
    print(f"{BOLD}{PINK}🖼️ Alterar Foto do Grupo{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    photo_path = ask("Caminho da imagem (ex: midia/fotos/foto.jpg)")
    if not photo_path:
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.update_group_picture(group_jid, photo_path)))


def toggle_group_lock() -> None:
    """Trava/Destrava grupo (só admins falam)."""
    clear()
    print(f"{BOLD}{PINK}🔒 Travar/Destrar Grupo{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    action = ask("Travar (apenas admins falam) ou Destravrar? (travar/destravrar)", "travar").lower()
    lock = action in ("travar", "lock", "true", "1", "sim", "s")
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.toggle_group_lock(group_jid, lock)))


def manage_invite_link() -> None:
    """Obtém/Reseta link de convite."""
    clear()
    print(f"{BOLD}{PINK}🔗 Link de Convite{RESET}\n")
    group_jid = ask("JID do grupo (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    
    print("  1 · Ver link atual")
    print("  2 · Resetar link (revoga atual e cria novo)")
    print("  0 · Voltar")
    sub = ask("Escolha")
    
    if sub == "0":
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    
    async def fetch():
        if sub == "1":
            link = await evo.get_group_invite_link(group_jid, reset=False)
            if link:
                print(f"\n🔗 Link de convite: {link}")
            else:
                fail("Link não encontrado.")
        elif sub == "2":
            if confirm("Isso vai revogar o link atual e gerar um novo. Continuar?", default=False):
                link = await evo.get_group_invite_link(group_jid, reset=True)
                if link:
                    print(f"\n🔗 Novo link de convite: {link}")
                else:
                    fail("Falha ao resetar link.")
    
    asyncio.run(fetch())
    pause()


def delete_message_everyone() -> None:
    """Apaga mensagem para todos."""
    clear()
    print(f"{BOLD}{PINK}🗑️ Apagar Mensagem para Todos{RESET}\n")
    group_jid = ask("JID do grupo/chat (ex: 5511999999999-123456@g.us)")
    if not group_jid:
        return
    message_id = ask("ID da mensagem")
    if not message_id:
        return
    from_me = ask("A mensagem é sua (do bot)? (s/n)", "s").lower().startswith("s")
    
    if not confirm(f"Apagar mensagem {message_id} para todos?", default=False):
        return
    
    from bot import EvolutionClient, Config
    import asyncio
    config = Config()
    evo = EvolutionClient(config)
    asyncio.run(run_group_action(evo.delete_message_for_everyone(group_jid, message_id, from_me)))


def toggle_announcement_mode() -> None:
    """Modo anúncio (só admins falam) - NÃO FUNCIONA na API atual."""
    clear()
    print(f"{BOLD}{PINK}📢 Modo Anúncio (Só Admins Falam){RESET}\n")
    print(f"{YELLOW}⚠️  Endpoint não disponível na Evolution API v2.3.8{RESET}")
    print(f"{DIM}Use o painel web: http://localhost:8080/manager{RESET}\n")
    pause()


def open_web_panel() -> None:
    """Abre o painel web do Evolution API para moderação completa."""
    clear()
    print(f"{BOLD}{PINK}🌐 Painel Web Evolution API{RESET}\n")
    print(f"Para moderação completa de grupos, use o painel web:\n")
    print(f"  {CYAN}URL:{RESET} http://localhost:8080/manager")
    print(f"  {CYAN}Login:{RESET} URL: http://localhost:8080")
    print(f"  {CYAN}API Key:{RESET} (a mesma do .env)")
    print(f"\n{DIM}No painel você pode:{RESET}")
    print(f"  • Promover/rebaixar admins")
    print(f"  • Expulsar/adicionar participantes")
    print(f"  • Alterar nome, descrição, foto")
    print(f"  • Travar/destravrar grupo (só admins falam)")
    print(f"  • Gerenciar link de convite")
    print(f"  • Modo anúncio (só admins)")
    print(f"  • Apagar mensagens para todos")
    print(f"  • Ver logs e status em tempo real")
    print(f"\n{YELLOW}Dica:{RESET} O bot precisa ser admin no grupo para algumas ações.")
    pause()


# ---------------------------------------------------------------------------
# Menu Principal
# ---------------------------------------------------------------------------

BANNER = r"""
███╗   ███╗██╗██╗      █████╗
████╗ ████║██║██║     ██╔══██╗
██╔████╔██║██║██║     ███████║
██║╚██╔╝██║██║██║     ██╔══██║
██║ ╚═╝ ██║██║███████╗██║  ██║
╚═╝     ╚═╝╚═╝╚══════╝╚═╝  ╚═╝
"""

def main_menu() -> None:
    while True:
        env = get_env()
        clear()
        show_banner(env)
        print(f"\n{BOLD}  Menu Principal - Mila WhatsApp Bot{RESET}\n")
        
        print(f"  {CYAN}1{RESET} · 🐳 Docker / Evolution API")
        print(f"  {CYAN}2{RESET} · 🤖 Bot Python")
        print(f"  {CYAN}3{RESET} · 🔗 Conexão WhatsApp / QR Code")
        print(f"  {CYAN}4{RESET} · 📊 Status Completo")
        print(f"  {CYAN}5{RESET} · 🔑 APIs e Provedores (LLM)")
        print(f"  {CYAN}6{RESET} · 🧠 Modelos de IA")
        print(f"  {CYAN}7{RESET} · 🎭 Personalidades")
        print(f"  {CYAN}8{RESET} · 📤 Mídia (fotos, vídeos, áudios)")
        print(f"  {CYAN}9{RESET} · ⚙️ Configuração do Bot")
        print(f"  {CYAN}10{RESET} · 🛡️ Moderação de Grupos (Admin)")
        print(f"  {CYAN}11{RESET} · ♻ Resetar Dados")
        print(f"  {CYAN}0{RESET} · Sair")
        
        choice = ask("Escolha")
        
        if choice == "0":
            clear()
            print(f"{PINK}{BANNER}{RESET}")
            print(f"{GREEN}Até logo! 🌸{RESET}\n")
            return
        elif choice == "1":
            docker_menu()
        elif choice == "2":
            bot_menu()
        elif choice == "3":
            connection_menu()
        elif choice == "4":
            status_menu()
        elif choice == "5":
            configure_provider()
        elif choice == "6":
            change_models()
        elif choice == "7":
            manage_personas()
        elif choice == "8":
            manage_media()
        elif choice == "9":
            configure_bot()
        elif choice == "10":
            group_moderation_menu()
        elif choice == "11":
            reset_menu()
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