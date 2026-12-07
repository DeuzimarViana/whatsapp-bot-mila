#!/usr/bin/env python3
"""
WhatsApp Bot com Evolution API + LLM (NVIDIA, Groq ou OpenAI-compatível)
Roda local no seu PC.
"""

import os
import re
import json
import time
import base64
import random
import asyncio
import logging
import mimetypes
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

import httpx
from dotenv import load_dotenv
from groq import AsyncGroq

from voice import VoiceProfile, analyze_wav_file
from image_index import recognize_image, scan_media_index

# Carrega .env
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("whatsapp-bot")

# Evita poluir o log com cada requisição HTTP (o presence é renovado a cada poucos segundos)
logging.getLogger("httpx").setLevel(logging.WARNING)


import hashlib

class LLMError(Exception):
    """Falha ao obter resposta do provedor de LLM (após retries)."""


class LLMProvider(str, Enum):
    GROQ = "groq"
    NVIDIA = "nvidia"
    OPENAI = "openai"
    OPENROUTER = "openrouter"
    OLLAMA = "ollama"


@dataclass
class Config:
    # Evolution API
    api_key: str = os.getenv("EVOLUTION_API_KEY", "troque-por-uma-chave-forte")
    server_url: str = os.getenv("EVOLUTION_SERVER_URL", "http://localhost:8080")
    instance_name: str = os.getenv("EVOLUTION_INSTANCE_NAME", "meu-bot")

    # LLM Provider
    llm_provider: LLMProvider = LLMProvider(os.getenv("LLM_PROVIDER", "groq").lower())
    # Limite de tokens por resposta
    llm_max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "2048"))
    # Providers extras para tentar se o principal falhar (ex.: "nvidia,groq")
    llm_fallback_providers: str = os.getenv("LLM_FALLBACK_PROVIDERS", "")
    # Mensagem no privado quando o LLM falha de vez (vazio = silêncio; grupos sempre silenciosos)
    llm_error_reply: str = os.getenv(
        "LLM_ERROR_REPLY", "ai, deu um branco aqui kkkk me manda de novo?"
    )

    # Groq
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_model: str = os.getenv("GROQ_MODEL", "llama-3.1-70b-versatile")

    # NVIDIA
    nvidia_api_key: str = os.getenv("NVIDIA_API_KEY", "")
    nvidia_model: str = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    nvidia_base_url: str = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    nvidia_vision_model: str = os.getenv(
        "NVIDIA_VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"
    )

    # OpenAI / qualquer API compatível (Together, DeepSeek, Ollama etc.)
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    openai_vision_model: str = os.getenv("OPENAI_VISION_MODEL", "")

    # OpenRouter (agrega vários modelos via API compatível com OpenAI)
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "")
    openrouter_model: str = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    openrouter_base_url: str = os.getenv(
        "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
    )
    openrouter_vision_model: str = os.getenv("OPENROUTER_VISION_MODEL", "")

    # Ollama (modelos locais)
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
    ollama_vision_model: str = os.getenv("OLLAMA_VISION_MODEL", "llava:7b")
    # Auto-pull do modelo se não existir (requer ollama rodando)
    ollama_auto_pull: bool = os.getenv("OLLAMA_AUTO_PULL", "true").lower() == "true"
    # Timeout para requests longos (modelos grandes podem demorar)
    ollama_timeout: int = int(os.getenv("OLLAMA_TIMEOUT", "300"))

    # Whisper local (transcrição de áudio)
    whisper_model: str = os.getenv("WHISPER_MODEL", "small")
    whisper_device: str = os.getenv("WHISPER_DEVICE", "cpu")
    whisper_compute: str = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    whisper_language: str = os.getenv("WHISPER_LANGUAGE", "pt")
    whisper_beam_size: int = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
    whisper_preprocess: bool = os.getenv("WHISPER_PREPROCESS", "true").lower() == "true"
    whisper_initial_prompt: str = os.getenv(
        "WHISPER_INITIAL_PROMPT", "Conversa informal em português do Brasil."
    )
    voice_analysis: bool = os.getenv("VOICE_ANALYSIS", "true").lower() == "true"
    auto_save_stickers: bool = os.getenv("AUTO_SAVE_STICKERS", "true").lower() == "true"
    # Censura de conteúdo adulto (NSFW) em mídias enviadas
    censor_nsfw: bool = os.getenv("CENSOR_NSFW", "false").lower() == "true"

    # Bot
    bot_name: str = os.getenv("BOT_NAME", "Assistente IA")
    trigger: str = os.getenv("BOT_TRIGGER", "!ia")
    ignore_groups: bool = os.getenv("BOT_IGNORE_GROUPS", "false").lower() == "true"
    # Como responder em grupos: "mention" = só @menção/!trigger/reply ao bot | "all" = responde tudo como no privado
    group_mode: str = os.getenv("BOT_GROUP_MODE", "mention")
    # Máx mensagens por resposta no grupo (1 = evita flood; >1 = personalidade completa com "---")
    group_max_msgs: int = int(os.getenv("BOT_GROUP_MAX_MSGS", "3"))
    # Reconhecer contatos do privado quando falam no grupo
    group_recognition: bool = os.getenv("GROUP_RECOGNITION", "true").lower() == "true"
    # Compartilhar fatos privados no grupo (dono sempre vê tudo)
    group_share_private_facts: bool = os.getenv("GROUP_SHARE_PRIVATE_FACTS", "false").lower() == "true"
    # Número do dono (recebe notificações de novos contatos e pode pedir relatórios)
    owner_number: str = os.getenv("OWNER_NUMBER", "")

    # Digitação (presence "composing")
    typing_enabled: bool = os.getenv("BOT_TYPING", "true").lower() == "true"
    # Quanto tempo (segundos) a Evolution segura o "digitando..." por chamada.
    # A API envia "paused" sozinha no fim do delay, então reafirmamos o status.
    typing_hold: float = float(os.getenv("BOT_TYPING_HOLD", "20"))

    # Persona e mídia enviável
    persona_file: str = os.getenv("PERSONA_FILE", "")
    media_dir: str = os.getenv("MEDIA_DIR", "midia")

    # Webhook
    webhook_port: int = int(os.getenv("WEBHOOK_PORT", "5000"))
    webhook_url: str = os.getenv("WEBHOOK_URL", "")
    evolution_network: str = os.getenv(
        "EVOLUTION_NETWORK", "whatsapp-bot_evolution-network"
    )


# ============================================================
# Media Analyzer — processa, analisa e indexa mídias recebidas
# ============================================================

class MediaAnalyzer:
    """Processa mídias recebidas: salva, analisa, extrai metadados e indexa."""

    def __init__(self, config: Config, media_dir: Path, bot_instance=None):
        self.config = config
        self.media_dir = media_dir
        self.bot = bot_instance  # referência ao bot para usar LLM/visão
        self.received_dir = media_dir / "received"
        self.index_file = self.received_dir / "index.json"
        self._ensure_dirs()
        self._load_index()

    def _ensure_dirs(self):
        """Cria estrutura de pastas para mídias recebidas."""
        for sub in ("fotos", "videos", "audios", "stickers", "documentos", "enquetes"):
            (self.received_dir / sub).mkdir(parents=True, exist_ok=True)

    def _load_index(self):
        """Carrega índice de mídias recebidas."""
        self.index = {"version": 2, "items": []}
        if self.index_file.exists():
            try:
                with open(self.index_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "items" in data:
                    self.index = data
            except Exception as e:
                log.warning(f"⚠️ Falha ao carregar índice de mídias recebidas: {e}")

    def _save_index(self):
        """Salva índice atomicamente."""
        try:
            tmp = self.index_file.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.index, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.index_file)
        except Exception as e:
            log.warning(f"⚠️ Falha ao salvar índice de mídias recebidas: {e}")

    def _generate_id(self, raw: bytes) -> str:
        """Gera ID único baseado no hash do conteúdo."""
        return hashlib.md5(raw).hexdigest()[:12]

    def _get_subfolder(self, media_type: str) -> Path:
        """Mapeia tipo de mídia para subpasta."""
        mapping = {
            "image": "fotos", "sticker": "stickers", "video": "videos",
            "audio": "audios", "document": "documentos",
            "poll": "enquetes", "poll_vote": "enquetes",
        }
        return self.received_dir / mapping.get(media_type, "documentos")

    def _get_extension(self, media_type: str, mimetype: str = "", file_name: str = "") -> str:
        """Determina extensão baseada no tipo e mimetype."""
        if media_type == "sticker":
            return ".webp"
        if media_type == "image":
            return mimetype.split("/")[-1] if "/" in mimetype else ".jpg"
        if media_type == "video":
            return mimetype.split("/")[-1] if "/" in mimetype else ".mp4"
        if media_type == "audio":
            return mimetype.split("/")[-1] if "/" in mimetype else ".ogg"
        if media_type == "document":
            return Path(file_name).suffix or ".bin"
        return ".bin"

    async def process_received_media(self, info: dict, raw: bytes, mimetype: str = "", file_name: str = "") -> dict:
        """Pipeline completo: salva arquivo, analisa, extrai metadados, indexa."""
        media_type = info.get("media_type", "document")
        sender = info.get("sender", "desconhecido")
        sender_id = info.get("number", "")
        is_group = info.get("is_group", False)
        message_id = info.get("message_id", "")
        caption = info.get("content", "") or ""

        # 1. Gera ID e caminho
        content_hash = self._generate_id(raw)
        subfolder = self._get_subfolder(media_type)
        ext = self._get_extension(media_type, mimetype, file_name)
        filename = f"{content_hash}_{sender_id[:8]}_{int(time.time())}{ext}"
        filepath = subfolder / filename

        # 2. Salva arquivo (evita duplicatas por hash)
        if not filepath.exists():
            try:
                filepath.write_bytes(raw)
                log.info(f"💾 Mídia salva: {filepath.relative_to(self.media_dir)} ({len(raw)} bytes)")
            except Exception as e:
                log.error(f"❌ Falha ao salvar mídia: {e}")
        else:
            log.debug(f"♻️ Mídia já existe (hash {content_hash}), pulando salvamento")

        # 3. Análise básica
        analysis = {
            "id": content_hash,
            "filename": filename,
            "path": str(filepath.relative_to(self.media_dir)),
            "media_type": media_type,
            "mimetype": mimetype,
            "original_filename": file_name,
            "size_bytes": len(raw),
            "sender": info.get("sender", "desconhecido"),
            "sender_id": info.get("number", ""),
            "is_group": info.get("is_group", False),
            "message_id": info.get("message_id", ""),
            "caption": caption[:500] if caption else "",
            "received_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }

        # 4. Análise específica por tipo (usa visão/transcrição se disponível)
        try:
            if media_type in ("image", "sticker"):
                analysis.update(await self._analyze_image(raw, filepath))
            elif media_type == "video":
                analysis.update(await self._analyze_video(raw))
            elif media_type == "audio":
                analysis.update(await self._analyze_audio(raw))
            elif media_type == "document":
                analysis.update(await self._analyze_document(raw, filepath, mimetype))
            elif media_type in ("poll", "poll_vote"):
                analysis.update(await self._analyze_poll(info))
        except Exception as e:
            log.warning(f"⚠️ Falha na análise de {media_type}: {e}")
            analysis["analysis_error"] = str(e)

        # 5. Reconhecimento reverso (imagem já conhecida na base enviável)
        if media_type in ("image", "sticker"):
            try:
                rec = recognize_image(filepath)
                if rec:
                    analysis["recognized_in_sendable"] = {
                        "kind": rec["kind"], "filename": rec["filename"]
                    }
            except Exception:
                pass

        # 6. Adiciona ao índice e salva
        self.index["items"].insert(0, analysis)  # mais recente primeiro
        # Mantém só os últimos 5000 itens
        self.index["items"] = self.index["items"][:5000]
        self._save_index()

        # 7. Atualiza índice perceptual (para reconhecimento visual)
        try:
            scan_media_index(force=False)
        except Exception:
            pass

        log.info(f"📊 Mídia indexada: {media_type} de {info.get('sender', 'desconhecido')} ({len(raw)} bytes)")
        return analysis

    async def _analyze_image(self, raw: bytes, filepath: Path) -> dict:
        """Analisa imagem com visão computacional."""
        result = {"width": 0, "height": 0, "format": "", "description": "", "tags": [], "nsfw": False}
        try:
            from PIL import Image
            with Image.open(filepath) as img:
                result["width"] = img.width
                result["height"] = img.height
                result["format"] = img.format or ""
        except Exception:
            pass

        # Descrição via visão (se bot disponível)
        if self.bot and self.bot.media:
            try:
                desc = await self.bot.media.describe_images([raw], (
                    "Descreva esta imagem em português: o que aparece, pessoas (sem identificar), "
                    "objetos, ambiente, cores, texto visível (transcreva), o que está acontecendo. "
                    "Se for meme/print/conversa, transcreva o texto. Seja objetivo, não invente."
                ))
                if desc:
                    result["description"] = desc[:1000]
                    # Extrai tags simples da descrição
                    result["tags"] = self._extract_tags(desc)
            except Exception as e:
                log.debug(f"Visão falhou: {e}")

        # Detecção NSFW (se bot disponível)
        if self.bot and self.bot.media and self.bot.config.censor_nsfw:
            try:
                nsfw_check = await self.bot.media.describe_images([raw], (
                    "Esta imagem contém conteúdo sexual explícito, nudez frontal, genitais expostos, "
                    "atos sexuais, ou pornografia? Responda APENAS: 'NSFW' se sim, 'SAFE' se não. "
                    "Não descreva a imagem, apenas classifique."
                ))
                if nsfw_check and "NSFW" in nsfw_check.upper():
                    result["nsfw"] = True
                    log.warning(f"🔞 NSFW detectado em imagem: {filepath.name}")
            except Exception as e:
                log.debug(f"Verificação NSFW falhou: {e}")

        return result

    async def _analyze_video(self, raw: bytes) -> dict:
        """Analisa vídeo: extrai frames e áudio."""
        result = {"duration": 0, "frames": 0, "description": "", "audio_transcript": ""}
        if not self.bot or not self.bot.media:
            return result
        try:
            frames, audio = await self.bot.media.extract_video(raw)
            result["frames"] = len(frames)
            if frames:
                desc = await self.bot.media.describe_images(frames[:3], (
                    "Estes são quadros de um vídeo. Descreva o que acontece, cenário, pessoas, "
                    "objetos, transcreva textos visíveis. Não invente."
                ))
                if desc:
                    result["description"] = desc[:1000]
            if audio:
                transcript, voice = await self.bot.media.process_audio(audio, ".mp3")
                if transcript:
                    result["audio_transcript"] = transcript[:2000]
                if voice and voice.categoria != "indefinida":
                    result["voice_profile"] = voice.para_prompt()
        except Exception as e:
            log.debug(f"Análise de vídeo falhou: {e}")
        return result

    async def _analyze_audio(self, raw: bytes) -> dict:
        """Analisa áudio: transcrição + perfil de voz."""
        result = {"transcript": "", "voice_profile": "", "duration_estimate": 0}
        if not self.bot or not self.bot.media:
            return result
        try:
            transcript, voice = await self.bot.media.process_audio(raw, ".ogg")
            if transcript:
                result["transcript"] = transcript[:3000]
            if voice and voice.categoria != "indefinida":
                result["voice_profile"] = voice.para_prompt()
        except Exception as e:
            log.debug(f"Análise de áudio falhou: {e}")
        return result

    async def _analyze_document(self, raw: bytes, filepath: Path, mimetype: str) -> dict:
        """Analisa documento: extrai texto se possível."""
        result = {"text_content": "", "pages": 0}
        try:
            text = ""
            if mimetype == "application/pdf" or filepath.suffix.lower() == ".pdf":
                text = self._extract_pdf_text(raw)
            elif mimetype.startswith("text/") or filepath.suffix.lower() in (".txt", ".md", ".csv", ".json", ".log"):
                text = raw.decode("utf-8", errors="replace")[:10000]
            elif mimetype.startswith("image/") or filepath.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                # Imagem enviada como documento
                from PIL import Image
                with Image.open(filepath) as img:
                    result["width"] = img.width
                    result["height"] = img.height
                # Tenta visão
                if self.bot and self.bot.media:
                    desc = await self.bot.media.describe_images([raw], "Descreva esta imagem.")
                    if desc:
                        result["description"] = desc[:1000]
            if text:
                result["text_content"] = text[:5000]
        except Exception as e:
            log.debug(f"Análise de documento falhou: {e}")
        return result

    async def _analyze_poll(self, info: dict) -> dict:
        """Extrai dados da enquete."""
        content = info.get("content", "")
        return {"poll_text": content[:2000]}

    def _extract_pdf_text(self, raw: bytes) -> str:
        """Extrai texto de PDF."""
        path = Path(self.config.media_dir) / "tmp_analysis.pdf"
        try:
            path.write_bytes(raw)
            result = subprocess.run(
                ["pdftotext", "-l", "10", "-layout", str(path), "-"],
                capture_output=True, text=True, timeout=30
            )
            return result.stdout[:10000] if result.returncode == 0 else ""
        except Exception:
            return ""
        finally:
            try:
                path.unlink()
            except Exception:
                pass

    def _extract_tags(self, text: str) -> list[str]:
        """Extrai tags simples de uma descrição."""
        # Palavras-chave relevantes
        keywords = [
            "meme", "print", "captura", "tela", "conversa", "chat", "whatsapp",
            "foto", "selfie", "paisagem", "comida", "animal", "gato", "cachorro",
            "carro", "moto", "casa", "praia", "sol", "noite", "dia",
            "texto", "legenda", "titulo", "titulo", "noticia", "notícia",
            "grafico", "gráfico", "tabela", "planilha", "documento",
        ]
        text_lower = text.lower()
        return [k for k in keywords if k in text_lower][:10]

    # --- Consultas para a IA ---

    def get_recent_media(self, limit: int = 10, media_type: str = None, sender_id: str = None) -> list[dict]:
        """Retorna mídias recentes, opcionalmente filtradas."""
        items = self.index.get("items", [])
        if media_type:
            items = [i for i in items if i.get("media_type") == media_type]
        if sender_id:
            items = [i for i in items if i.get("sender_id") == sender_id]
        return items[:limit]

    def search_media(self, query: str, limit: int = 10) -> list[dict]:
        """Busca por texto na descrição, tags, legenda."""
        query_lower = query.lower()
        items = self.index.get("items", [])
        results = []
        for item in items:
            searchable = " ".join(filter(None, [
                item.get("description", ""),
                " ".join(item.get("tags", [])),
                item.get("caption", ""),
                item.get("transcript", ""),
                item.get("text_content", ""),
            ])).lower()
            if query_lower in searchable:
                results.append(item)
                if len(results) >= limit:
                    break
        return results

    def get_stats(self) -> dict:
        """Estatísticas do acervo recebido."""
        items = self.index.get("items", [])
        by_type = {}
        total_size = 0
        for item in items:
            mt = item.get("media_type", "?")
            by_type[mt] = by_type.get(mt, 0) + 1
            total_size += item.get("size_bytes", 0)
        return {
            "total_items": len(items),
            "by_type": by_type,
            "total_size_mb": round(total_size / 1024 / 1024, 2),
            "oldest": items[-1].get("received_at") if items else None,
            "newest": items[0].get("received_at") if items else None,
        }


class EvolutionClient:
    """Cliente simples para Evolution API v2."""

    def __init__(self, config: Config):
        self.config = config
        self.base_url = config.server_url.rstrip("/")
        self.headers = {
            "apikey": config.api_key,
            "Content-Type": "application/json"
        }
        self.client = httpx.AsyncClient(timeout=30.0)

    async def send_text(self, number: str, text: str) -> bool:
        """Envia mensagem de texto."""
        url = f"{self.base_url}/message/sendText/{self.config.instance_name}"
        payload = {"number": number, "text": text}
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers)
            resp.raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.error(f"Erro ao enviar msg: {e}")
            return False

    async def mark_read(self, remote_jid: str, message_id: str) -> bool:
        """Marca mensagem como lida."""
        url = f"{self.base_url}/chat/markMessageAsRead/{self.config.instance_name}"
        payload = {"readMessages": [{"remoteJid": remote_jid, "fromMe": False, "id": message_id}]}
        try:
            await self.client.post(url, json=payload, headers=self.headers)
            return True
        except httpx.HTTPError:
            return False

    async def send_presence(self, remote_jid: str, presence: str = "composing", delay_ms: int = 0) -> bool:
        """Mostra 'digitando...' (composing) ou encerra (paused) no WhatsApp.

        A Evolution API v2 exige o campo "number" (não "remoteJid") e SEMPRE
        envia "paused" no fim do delay. Com delay 0 ela faz composing -> paused
        quase instantâneo (nada aparece), por isso passamos um delay em ms.
        """
        url = f"{self.base_url}/chat/sendPresence/{self.config.instance_name}"
        payload = {"number": remote_jid, "presence": presence, "delay": int(delay_ms)}
        # A chamada só responde depois do delay; usa timeout proporcional
        request_timeout = httpx.Timeout(max(30.0, delay_ms / 1000.0 + 15.0))
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers, timeout=request_timeout)
            resp.raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.warning(f"Falha ao enviar presença '{presence}': {e}")
            return False

    async def send_reaction(self, remote_jid: str, message_id: str, reaction: str = "❤️") -> bool:
        """Reage a uma mensagem (ex.: coração, like, etc.)."""
        url = f"{self.base_url}/message/sendReaction/{self.config.instance_name}"
        payload = {
            "key": {
                "remoteJid": remote_jid,
                "fromMe": False,
                "id": message_id
            },
            "reaction": reaction
        }
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers)
            resp.raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.debug(f"Falha ao enviar reação '{reaction}': {e}")
            return False

    async def send_media(
        self, number: str, file_path: str, kind: str, caption: str = ""
    ) -> bool:
        """Envia foto, vídeo ou áudio local pelo WhatsApp."""
        path = Path(file_path)
        try:
            raw = path.read_bytes()
        except OSError as e:
            log.error(f"Erro ao ler mídia {path}: {e}")
            return False

        max_bytes = 16 * 1024 * 1024
        if len(raw) > max_bytes:
            log.error(f"Mídia {path.name} tem {len(raw) / 1024 / 1024:.1f} MB (limite 16 MB)")
            return False

        mime = {
            ".opus": "audio/ogg",
            ".ogg": "audio/ogg",
            ".m4a": "audio/mp4",
            ".aac": "audio/aac",
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".flac": "audio/flac",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".mp4": "video/mp4",
            ".mov": "video/quicktime",
            ".webm": "video/webm",
            ".mkv": "video/x-matroska",
        }.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        mediatype = {"fotos": "image", "videos": "video", "audios": "audio"}.get(
            kind, "document"
        )
        media_b64 = base64.b64encode(raw).decode()

        # Áudio: tenta enviar como mensagem de voz (PTT)
        if mediatype == "audio":
            url = f"{self.base_url}/message/sendWhatsAppAudio/{self.config.instance_name}"
            payload = {"number": number, "audio": media_b64}
            try:
                resp = await self.client.post(url, json=payload, headers=self.headers)
                resp.raise_for_status()
                return True
            except httpx.HTTPError as e:
                log.warning(f"Falha no áudio PTT ({path.name}), tentando como arquivo: {e}")

        url = f"{self.base_url}/message/sendMedia/{self.config.instance_name}"
        payload = {
            "number": number,
            "mediatype": mediatype,
            "mimetype": mime,
            "caption": caption,
            "media": media_b64,
            "fileName": path.name,
        }
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers)
            resp.raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.error(f"Erro ao enviar mídia {path.name}: {e}")
            if hasattr(e, "response") and e.response is not None:
                log.error(f"   Response: {e.response.text[:300]}")
            return False

    async def get_media(self, message_id: str, remote_jid: str,
                        from_me: bool = False) -> Optional[dict]:
        """Baixa a mídia de uma mensagem (imagem/áudio/vídeo/documento)."""
        url = f"{self.base_url}/chat/getBase64FromMediaMessage/{self.config.instance_name}"
        payload = {
            "message": {
                "key": {
                    "id": message_id,
                    "remoteJid": remote_jid,
                    "fromMe": from_me,
                }
            },
            "convertToMp4": False,
        }
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and isinstance(data.get("data"), dict):
                data = data["data"]
            return data if isinstance(data, dict) else None
        except httpx.HTTPError as e:
            log.error(f"Erro ao baixar mídia: {e}")
            return None

    async def get_instance_state(self) -> str:
        """Verifica estado da instância."""
        url = f"{self.base_url}/instance/connectionState/{self.config.instance_name}"
        try:
            resp = await self.client.get(url, headers=self.headers)
            return resp.json().get("instance", {}).get("state", "unknown")
        except httpx.HTTPError:
            return "error"

    async def send_sticker(self, number: str, file_path: str) -> bool:
        """Envia figurinha (sticker) local pelo WhatsApp.
        O Evolution API converte automaticamente para WebP.
        """
        path = Path(file_path)
        try:
            raw = path.read_bytes()
        except OSError as e:
            log.error(f"Erro ao ler sticker {path}: {e}")
            return False

        max_bytes = 16 * 1024 * 1024
        if len(raw) > max_bytes:
            log.error(f"Sticker {path.name} tem {len(raw) / 1024 / 1024:.1f} MB (limite 16 MB)")
            return False

        media_b64 = base64.b64encode(raw).decode()

        # Evolution API converte automaticamente para WebP via mediaSticker
        url = f"{self.base_url}/message/sendSticker/{self.config.instance_name}"
        payload = {
            "number": number,
            "sticker": media_b64,
        }
        try:
            resp = await self.client.post(url, json=payload, headers=self.headers)
            resp.raise_for_status()
            log.info(f"🎯 Sticker enviado: {path.name}")
            return True
        except httpx.HTTPError as e:
            log.error(f"Erro ao enviar sticker {path.name}: {e}")
            if hasattr(e, "response") and e.response is not None:
                log.error(f"   Response: {e.response.text[:300]}")
            return False

    async def close(self):
        await self.client.aclose()


class GroqClient:
    """Cliente para Groq API."""

    def __init__(self, config: Config):
        self.config = config
        self.client = AsyncGroq(api_key=config.groq_api_key)

    async def chat(self, user_message: str, system_prompt: str = "", history: Optional[list] = None) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        try:
            completion = await self.client.chat.completions.create(
                model=self.config.groq_model,
                messages=messages,
                temperature=0.7,
                max_tokens=2048,
            )
            return completion.choices[0].message.content.strip()
        except Exception as e:
            log.error(f"Erro Groq: {e}")
            raise LLMError(f"Groq: {e}") from e

    async def close(self):
        pass


class OpenAICompatibleClient:
    """Cliente para qualquer API compatível com OpenAI (NVIDIA, OpenAI, OpenRouter...)."""

    def __init__(self, config: Config, base_url: str, api_key: str,
                 model: str, name: str = "API", extra_headers: Optional[dict] = None):
        self.config = config
        self.model = model
        self.name = name
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if extra_headers:
            headers.update(extra_headers)
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=90.0
        )
        # Espaça o início das requisições para evitar 429 em rajadas
        self._throttle_lock = asyncio.Lock()
        self._last_request_start = 0.0
        self._min_interval = float(os.getenv("LLM_MIN_INTERVAL", "1.5"))
        # Modelos de fallback (mesmo provider), separados por vírgula
        self.fallback_models = [
            m.strip() for m in os.getenv("LLM_FALLBACK_MODELS", "").split(",") if m.strip()
        ]

    async def _throttle(self):
        async with self._throttle_lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_request_start)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_start = time.monotonic()

    @staticmethod
    def _retry_after(resp) -> Optional[float]:
        val = resp.headers.get("retry-after")
        if val:
            try:
                return max(0.0, min(float(val), 60.0))
            except (TypeError, ValueError):
                return None
        return None

    async def _try_model(self, model: str, messages: list, attempts: int) -> Optional[str]:
        """Tenta um modelo específico. Retorna o texto ou None (com motivo logado)."""
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": self.config.llm_max_tokens,
            "stream": False
        }
        delay = 2.0
        for attempt in range(1, attempts + 1):
            await self._throttle()
            try:
                resp = await self.client.post("/chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                if attempt >= attempts:
                    log.warning(f"⚠️ {self.name}/{model}: falha de rede ({e})")
                    return None
                log.warning(
                    f"⏳ {self.name}/{model} falha de rede; "
                    f"retry {attempt}/{attempts} em {delay:.0f}s"
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 20.0)
                continue

            # 402 = sem crédito: não adianta repetir, troca de modelo/provider
            if resp.status_code == 402:
                log.warning(f"💳 {self.name}/{model}: sem crédito (402); trocando de modelo")
                return None

            # 429 (rate limit) e 5xx são passageiros: tenta de novo com backoff
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt >= attempts:
                    log.warning(
                        f"⚠️ {self.name}/{model}: {resp.status_code} após "
                        f"{attempts} tentativa(s); trocando de modelo"
                    )
                    return None
                wait = self._retry_after(resp) or delay
                log.warning(
                    f"⏳ {self.name}/{model} {resp.status_code} (limite/instável); "
                    f"retry {attempt}/{attempts} em {wait:.0f}s"
                )
                await asyncio.sleep(wait)
                delay = min(delay * 2, 30.0)
                continue

            try:
                resp.raise_for_status()
                data = resp.json()
                message = data["choices"][0]["message"]
                content = message.get("content")
                if content is None:
                    # Alguns modelos (reasoning) devolvem o texto em reasoning_content
                    content = message.get("reasoning_content") or ""
                content = str(content).strip()
                if not content:
                    log.warning(f"⚠️ {self.name}/{model}: resposta vazia; trocando de modelo")
                    return None
                return content
            except httpx.HTTPStatusError as e:
                log.warning(f"⚠️ {self.name}/{model}: HTTP {e.response.status_code}; trocando de modelo")
                return None
            except Exception as e:
                log.warning(f"⚠️ {self.name}/{model}: resposta inválida ({e}); trocando de modelo")
                return None
        return None

    async def chat(self, user_message: str, system_prompt: str = "", history: Optional[list] = None) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        attempts = int(os.getenv("LLM_MAX_ATTEMPTS", "4"))
        fallback_attempts = int(os.getenv("LLM_FALLBACK_ATTEMPTS", "1"))
        # Cadeia: modelo principal + fallbacks (sem repetir o principal)
        chain = [self.model] + [m for m in self.fallback_models if m != self.model]

        for index, model in enumerate(chain):
            tries = attempts if index == 0 else max(1, fallback_attempts)
            content = await self._try_model(model, messages, tries)
            if content is not None:
                if index > 0:
                    log.info(f"↪️ Fallback de modelo: respondido por {model}")
                return content

        raise LLMError(f"{self.name}: todos os modelos falharam ({', '.join(chain)})")

    async def close(self):
        await self.client.aclose()


class NVIDIAClient(OpenAICompatibleClient):
    """Cliente para NVIDIA API (OpenAI-compatible)."""

    def __init__(self, config: Config):
        super().__init__(
            config,
            base_url=config.nvidia_base_url,
            api_key=config.nvidia_api_key,
            model=config.nvidia_model,
            name="NVIDIA",
        )


class OpenRouterClient(OpenAICompatibleClient):
    """Cliente para OpenRouter (API compatível com OpenAI)."""

    def __init__(self, config: Config):
        super().__init__(
            config,
            base_url=config.openrouter_base_url,
            api_key=config.openrouter_api_key,
            model=config.openrouter_model,
            name="OpenRouter",
            extra_headers={
                # Recomendados pelo OpenRouter para identificar o app
                "HTTP-Referer": os.getenv("OPENROUTER_SITE_URL", "https://github.com/DeuzimarViana/whatsapp-bot-mila"),
                "X-Title": os.getenv("OPENROUTER_APP_NAME", "Mila WhatsApp Bot"),
            },
        )


class OllamaClient:
    """Cliente para Ollama (modelos locais)."""

    def __init__(self, config: Config):
        self.config = config
        self.base_url = config.ollama_base_url.rstrip("/")
        self.model = config.ollama_model
        self.vision_model = config.ollama_vision_model
        self.name = "Ollama"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Content-Type": "application/json"},
            timeout=httpx.Timeout(config.ollama_timeout),
        )
        self._pulled_models: set[str] = set()

    async def _ensure_model(self, model: str) -> bool:
        """Verifica se modelo existe, se não e auto_pull=True, faz pull."""
        if model in self._pulled_models:
            return True
        if not self.config.ollama_auto_pull:
            return True
        try:
            # Lista modelos instalados
            resp = await self._client.get("/api/tags")
            resp.raise_for_status()
            models = {m["name"] for m in resp.json().get("models", [])}
            if model in models:
                self._pulled_models.add(model)
                return True
            # Faz pull do modelo
            log.info(f"📥 Baixando modelo Ollama: {model}...")
            pull_resp = await self._client.post(
                "/api/pull",
                json={"name": model, "stream": False},
                timeout=httpx.Timeout(self.config.ollama_timeout),
            )
            pull_resp.raise_for_status()
            self._pulled_models.add(model)
            log.info(f"✅ Modelo {model} baixado com sucesso")
            return True
        except httpx.HTTPError as e:
            log.error(f"❌ Erro ao verificar/baixar modelo Ollama {model}: {e}")
            return False

    async def chat(
        self,
        user_message: str,
        system_prompt: str = "",
        history: Optional[list] = None,
    ) -> str:
        await self._ensure_model(self.model)

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_predict": self.config.llm_max_tokens,
                "temperature": 0.7,
            },
        }

        try:
            resp = await self._client.post("/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data.get("message", {}).get("content", "").strip()
        except httpx.HTTPError as e:
            log.error(f"❌ Erro no Ollama chat: {e}")
            raise LLMError(f"Ollama: {e}")

    async def describe_images(self, images_b64: list[str], prompt: str = "") -> str:
        """Descreve imagens usando modelo de visão do Ollama."""
        await self._ensure_model(self.vision_model)

        # Ollama vision usa formato diferente - uma imagem por request
        # Para múltiplas, fazemos sequencial e concatenamos
        descriptions = []
        for img_b64 in images_b64:
            payload = {
                "model": self.vision_model,
                "prompt": prompt or "Descreva esta imagem em detalhes.",
                "images": [img_b64],
                "stream": False,
            }
            try:
                resp = await self._client.post("/api/generate", json=payload)
                resp.raise_for_status()
                data = resp.json()
                descriptions.append(data.get("response", "").strip())
            except httpx.HTTPError as e:
                log.error(f"❌ Erro no Ollama vision: {e}")
                descriptions.append("")

        return "\n".join(d for d in descriptions if d)

    async def close(self):
        await self._client.aclose()


class MediaProcessor:
    """Processa mídia recebida: visão (VLM NVIDIA/OpenRouter/Ollama) e áudio (Whisper local)."""

    def __init__(self, config: Config):
        self.config = config
        self._whisper = None
        self._whisper_lock = asyncio.Lock()

        # Visão: Ollama (local) > OpenRouter > OpenAI/compatível > NVIDIA
        if config.llm_provider == LLMProvider.OLLAMA:
            # Usa Ollama para visão
            self.vision_client = OllamaClient(config)
            self.vision_model = config.ollama_vision_model
            self.vision_name = "Ollama"
            self._client = None  # não usa cliente HTTP padrão
        elif config.openrouter_vision_model and config.openrouter_api_key:
            base_url = config.openrouter_base_url
            api_key = config.openrouter_api_key
            self.vision_model = config.openrouter_vision_model
            self.vision_name = "OpenRouter"
        elif config.openai_vision_model and config.openai_api_key:
            base_url = config.openai_base_url
            api_key = config.openai_api_key
            self.vision_model = config.openai_vision_model
            self.vision_name = "OpenAI/compatível"
        else:
            base_url = config.nvidia_base_url
            api_key = config.nvidia_api_key
            self.vision_model = config.nvidia_vision_model
            self.vision_name = "NVIDIA"

        if self.config.llm_provider != LLMProvider.OLLAMA:
            self._client = httpx.AsyncClient(
                base_url=base_url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                timeout=180.0,
            )
        else:
            self._client = None
            self.vision_client = OllamaClient(config)

    async def close(self):
        if self._client:
            await self._client.aclose()
        if hasattr(self, "vision_client") and self.vision_client:
            await self.vision_client.close()

    @staticmethod
    def _tmp(suffix: str) -> str:
        tmp_dir = os.getenv("MEDIA_TMP_DIR", "/tmp/opencode")
        os.makedirs(tmp_dir, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=tmp_dir, suffix=suffix)
        os.close(fd)
        return path

    @staticmethod
    def _run(cmd: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, capture_output=True, text=True)

    def _prepare_image(self, raw: bytes, suffix: str = ".jpg") -> bytes:
        """Converte/redimensiona a imagem para JPEG (máx. 1024px)."""
        src = self._tmp(suffix)
        dst = self._tmp(".jpg")
        try:
            with open(src, "wb") as f:
                f.write(raw)
            result = self._run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src,
                "-vf", "scale='min(1024,iw)':-2", "-frames:v", "1",
                "-q:v", "3", dst, "-y",
            ])
            if result.returncode != 0:
                log.error(f"ffmpeg imagem: {result.stderr[-300:]}")
                return raw
            with open(dst, "rb") as f:
                return f.read()
        except Exception as e:
            log.error(f"Erro ao preparar imagem: {e}")
            return raw
        finally:
            for path in (src, dst):
                try:
                    os.remove(path)
                except OSError:
                    pass

    async def describe_images(self, images: list[bytes], prompt: str) -> str:
        """Descreve uma ou mais imagens usando o modelo de visão."""
        if not images:
            return ""
        prepared = [self._prepare_image(img) for img in images]
        prepared = [img for img in prepared if img]
        if not prepared:
            return ""

        # Ollama usa cliente próprio
        if self.config.llm_provider == LLMProvider.OLLAMA:
            b64_images = [base64.b64encode(img).decode() for img in prepared]
            try:
                return await self.vision_client.describe_images(b64_images, prompt)
            except Exception as e:
                log.error(f"Erro na visão (Ollama): {e}")
                return ""

        # OpenAI-compatible (OpenRouter, OpenAI, NVIDIA)
        content = [{"type": "text", "text": prompt}]
        for img in prepared:
            b64 = base64.b64encode(img).decode()
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            })

        payload = {
            "model": self.vision_model,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": 2500,
            "temperature": 0.2,
        }
        try:
            resp = await self._client.post("/chat/completions", json=payload)
            resp.raise_for_status()
            message = resp.json()["choices"][0]["message"]
            text = (message.get("content") or "").strip()
            if not text:
                text = (message.get("reasoning_content") or "").strip()[-1200:]
            return text
        except Exception as e:
            log.error(f"Erro na visão ({self.vision_name}): {e}")
            return ""

    def _make_audio_wav(self, audio: bytes, suffix: str) -> Optional[str]:
        """Converte para WAV 16 kHz mono e aplica uma limpeza leve."""
        src = self._tmp(suffix)
        dst = self._tmp(".wav")
        try:
            with open(src, "wb") as f:
                f.write(audio)

            base = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src,
                "-vn", "-ac", "1", "-ar", "16000",
            ]
            filtro = ["-af", "highpass=f=70,dynaudnorm=f=150:g=15"]
            final = ["-c:a", "pcm_s16le", dst, "-y"]

            cmd = base + (filtro if self.config.whisper_preprocess else []) + final
            result = self._run(cmd)
            if result.returncode != 0 and self.config.whisper_preprocess:
                # Se o filtro falhar em algum formato, tenta sem limpeza
                result = self._run(base + final)
            if result.returncode != 0:
                log.error(f"ffmpeg áudio: {result.stderr[-300:]}")
                try:
                    os.remove(dst)
                except OSError:
                    pass
                return None
            return dst
        except Exception as e:
            log.error(f"Erro ao preparar áudio: {e}")
            try:
                os.remove(dst)
            except OSError:
                pass
            return None
        finally:
            try:
                os.remove(src)
            except OSError:
                pass

    async def _load_whisper(self):
        async with self._whisper_lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel
                log.info(f"🎧 Carregando Whisper ({self.config.whisper_model})...")
                loop = asyncio.get_running_loop()
                self._whisper = await loop.run_in_executor(
                    None,
                    lambda: WhisperModel(
                        self.config.whisper_model,
                        device=self.config.whisper_device,
                        compute_type=self.config.whisper_compute,
                    ),
                )
                log.info("🎧 Whisper carregado")
        return self._whisper

    async def _transcribe_path(self, path: str) -> str:
        """Transcreve um arquivo já preparado para 16 kHz."""
        try:
            model = await self._load_whisper()
            language = self.config.whisper_language or None
            beam = max(1, self.config.whisper_beam_size)
            initial = self.config.whisper_initial_prompt or None

            def run() -> str:
                segments, info = model.transcribe(
                    path,
                    language=language,
                    beam_size=beam,
                    vad_filter=True,
                    vad_parameters={
                        "min_silence_duration_ms": 400,
                        "speech_pad_ms": 200,
                    },
                    condition_on_previous_text=False,
                    initial_prompt=initial,
                    temperature=0.0,
                )
                texto = " ".join(s.text.strip() for s in segments).strip()
                if info and info.language_probability < 0.45:
                    log.info(
                        f"🎧 Idioma detectado: {info.language} "
                        f"({info.language_probability:.0%})"
                    )
                return texto

            return await asyncio.get_running_loop().run_in_executor(None, run)
        except Exception as e:
            log.error(f"Erro na transcrição: {e}")
            return ""

    async def process_audio(
        self, audio: bytes, suffix: str = ".ogg"
    ) -> tuple[str, Optional[VoiceProfile]]:
        """Transcreve e analisa o perfil da voz com uma única conversão."""
        loop = asyncio.get_running_loop()
        wav_path = await loop.run_in_executor(None, self._make_audio_wav, audio, suffix)
        tmp_path = wav_path
        analisar = bool(wav_path) and self.config.voice_analysis

        if not tmp_path:
            tmp_path = self._tmp(suffix)
            try:
                with open(tmp_path, "wb") as f:
                    f.write(audio)
            except OSError as e:
                log.error(f"Erro ao salvar áudio temporário: {e}")
                return "", None

        try:
            transcript = await self._transcribe_path(tmp_path)
            profile = None
            if analisar:
                profile = await loop.run_in_executor(None, analyze_wav_file, tmp_path)
            return transcript, profile
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    async def transcribe(self, audio: bytes, suffix: str = ".ogg") -> str:
        """Transcreve áudio/voz localmente com Whisper."""
        texto, _ = await self.process_audio(audio, suffix)
        return texto

    def _extract_audio(self, video_path: str) -> Optional[bytes]:
        out = self._tmp(".mp3")
        try:
            result = self._run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", video_path,
                "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", out, "-y",
            ])
            if result.returncode != 0:
                return None
            with open(out, "rb") as f:
                return f.read()
        except Exception:
            return None
        finally:
            try:
                os.remove(out)
            except OSError:
                pass

    async def extract_video(self, video: bytes) -> tuple[list[bytes], Optional[bytes]]:
        """Extrai até 3 quadros e a faixa de áudio do vídeo."""
        path = self._tmp(".mp4")
        try:
            with open(path, "wb") as f:
                f.write(video)

            duration = 0.0
            probe = self._run([
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", path,
            ])
            try:
                duration = float(probe.stdout.strip())
            except ValueError:
                pass

            if duration <= 1:
                stamps = [0.1]
            elif duration <= 4:
                stamps = [duration * 0.25, duration * 0.75]
            else:
                stamps = [duration * 0.1, duration * 0.5, duration * 0.9]

            frames = []
            for i, stamp in enumerate(stamps):
                out = f"{path}.{i}.jpg"
                result = self._run([
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{stamp:.2f}", "-i", path, "-frames:v", "1",
                    "-vf", "scale='min(768,iw)':-2", "-q:v", "3", out, "-y",
                ])
                if result.returncode == 0:
                    with open(out, "rb") as f:
                        frames.append(f.read())
                try:
                    os.remove(out)
                except OSError:
                    pass

            loop = asyncio.get_running_loop()
            audio = await loop.run_in_executor(None, self._extract_audio, path)
            return frames, audio
        except Exception as e:
            log.error(f"Erro ao processar vídeo: {e}")
            return [], None
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


def _create_llm_for_provider(config: Config, provider: LLMProvider):
    """Cria um cliente para um provider específico (ou levanta ValueError)."""
    if provider == LLMProvider.GROQ:
        if not config.groq_api_key:
            raise ValueError("GROQ_API_KEY não configurada")
        return GroqClient(config)
    if provider == LLMProvider.NVIDIA:
        if not config.nvidia_api_key:
            raise ValueError("NVIDIA_API_KEY não configurada")
        return NVIDIAClient(config)
    if provider == LLMProvider.OPENAI:
        if not config.openai_api_key:
            raise ValueError("OPENAI_API_KEY não configurada")
        return OpenAICompatibleClient(
            config,
            base_url=config.openai_base_url,
            api_key=config.openai_api_key,
            model=config.openai_model,
            name="OpenAI/compatível",
        )
    if provider == LLMProvider.OPENROUTER:
        if not config.openrouter_api_key:
            raise ValueError("OPENROUTER_API_KEY não configurada")
        return OpenRouterClient(config)
    if provider == LLMProvider.OLLAMA:
        # Ollama não precisa de API key, só do servidor rodando
        return OllamaClient(config)
    raise ValueError(f"Provider desconhecido: {provider}")


class FallbackLLMClient:
    """Tenta o provider principal e, se falhar, os fallbacks em ordem."""

    def __init__(self, clients: list):
        self.clients = clients
        self.model = getattr(clients[0], "model", "")
        self.name = " + ".join(getattr(c, "name", type(c).__name__) for c in clients)

    async def chat(self, user_message: str, system_prompt: str = "",
                   history: Optional[list] = None) -> str:
        last_error: Optional[Exception] = None
        for i, client in enumerate(self.clients):
            try:
                return await client.chat(user_message, system_prompt, history)
            except LLMError as e:
                last_error = e
                if i < len(self.clients) - 1:
                    log.warning(
                        f"↪️ Provider {getattr(client, 'name', '?')} falhou ({e}); "
                        f"tentando próximo"
                    )
        raise last_error or LLMError("Nenhum provider disponível")

    async def close(self):
        for client in self.clients:
            try:
                await client.close()
            except Exception:
                pass


def create_llm_client(config: Config):
    """Factory: cliente do provider principal + fallbacks configurados."""
    primary = _create_llm_for_provider(config, config.llm_provider)

    names = [n.strip().lower() for n in config.llm_fallback_providers.split(",") if n.strip()]
    clients = [primary]
    seen = {config.llm_provider.value}

    for name in names:
        if name in seen:
            continue
        try:
            provider = LLMProvider(name)
        except ValueError:
            log.warning(f"⚠️ Provider de fallback inválido: {name}")
            continue
        try:
            client = _create_llm_for_provider(config, provider)
        except ValueError as e:
            log.info(f"ℹ️ Fallback provider '{name}' indisponível: {e}")
            continue
        # Modelos de fallback são específicos do provider principal
        if hasattr(client, "fallback_models"):
            client.fallback_models = []
        clients.append(client)
        seen.add(name)
        log.info(f"🔁 Fallback provider ativo: {name}")

    if len(clients) == 1:
        return primary
    log.info(f"🔁 Cadeia de LLM: {' → '.join(c.name for c in clients)}")
    return FallbackLLMClient(clients)


class LinkFetcher:
    """Baixa e extrai texto de links (usa requests+lxml rápido; Selenium opcional para JS)."""

    URL_RE = re.compile(r"https?://[^\s\"'>)]+", re.IGNORECASE)
    _driver = None
    _driver_lock = asyncio.Lock()

    def __init__(self, config: Config):
        self.config = config
        self.use_selenium = os.getenv("LINK_FETCHER_SELENIUM", "false").lower() == "true"
        self.max_chars = int(os.getenv("LINK_FETCHER_MAX_CHARS", "3000"))
        self.timeout = int(os.getenv("LINK_FETCHER_TIMEOUT", "15"))
        self._session = None

    async def _get_session(self) -> httpx.AsyncClient:
        if self._session is None or self._session.is_closed:
            self._session = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout),
                headers={"User-Agent": "Mozilla/5.0 (compatible; MilaBot/1.0)"},
                follow_redirects=True,
            )
        return self._session

    def extract_urls(self, text: str) -> list[str]:
        """Extrai URLs únicas do texto, ignorando mídia do WhatsApp."""
        if not text:
            return []
        urls = self.URL_RE.findall(text)
        # Filtra: remove URLs de mídia do WhatsApp (geralmente terminam em .jpg/.mp4/etc ou são domínios internos)
        filtered = []
        for u in urls:
            u_lower = u.lower()
            if any(u_lower.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov", ".webm", ".ogg", ".opus", ".mp3", ".pdf")):
                continue
            # Filtra apenas URLs de mídia/API do WhatsApp, não links para github.com/...whatsapp...
            if "mmg.whatsapp" in u_lower or "api.whatsapp" in u_lower or u_lower.startswith("https://www.whatsapp.com/"):
                continue
            filtered.append(u)
        # Deduplica preservando ordem
        seen = set()
        unique = []
        for u in filtered:
            if u not in seen:
                seen.add(u)
                unique.append(u)
        return unique[:5]  # máx 5 links por mensagem

    async def _fetch_static(self, url: str) -> str:
        """Tenta buscar com httpx + lxml (rápido, sem JS)."""
        session = await self._get_session()
        try:
            resp = await session.get(url)
            resp.raise_for_status()
            html = resp.text
        except Exception as e:
            log.debug(f"LinkFetcher static falhou ({url}): {e}")
            return ""

        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            # Remove scripts, styles, nav, footer, header
            for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
                tag.decompose()
            # Tenta pegar conteúdo principal
            main = soup.find("main") or soup.find("article") or soup.find(role="main") or soup.body
            text = main.get_text(separator=" ", strip=True) if main else soup.get_text(separator=" ", strip=True)
            # Limpa espaços extras
            text = re.sub(r"\s+", " ", text).strip()
            return text[:self.max_chars]
        except Exception as e:
            log.debug(f"LinkFetcher parse falhou ({url}): {e}")
            return ""

    async def _get_selenium_driver(self):
        """Lazy init do Selenium driver (headless Chrome)."""
        async with self._driver_lock:
            if self._driver is not None:
                return self._driver
            try:
                from selenium import webdriver
                from selenium.webdriver.chrome.options import Options
                from selenium.webdriver.chrome.service import Service
                from webdriver_manager.chrome import ChromeDriverManager

                options = Options()
                options.add_argument("--headless=new")
                options.add_argument("--no-sandbox")
                options.add_argument("--disable-dev-shm-usage")
                options.add_argument("--disable-gpu")
                options.add_argument("--window-size=1280,720")
                options.add_argument("--user-agent=Mozilla/5.0 (compatible; MilaBot/1.0)")
                options.add_argument("--disable-blink-features=AutomationControlled")
                options.add_experimental_option("excludeSwitches", ["enable-automation"])
                options.add_experimental_option("useAutomationExtension", False)

                service = Service(ChromeDriverManager().install())
                driver = webdriver.Chrome(service=service, options=options)
                driver.set_page_load_timeout(self.timeout)
                self._driver = driver
                log.info("🌐 Selenium driver iniciado")
                return driver
            except Exception as e:
                log.warning(f"⚠️ Falha ao iniciar Selenium: {e}")
                self.use_selenium = False
                return None

    async def _fetch_selenium(self, url: str) -> str:
        """Busca com Selenium (renderiza JS)."""
        driver = await self._get_selenium_driver()
        if not driver:
            return ""
        try:
            loop = asyncio.get_event_loop()
            def _load():
                driver.get(url)
                # Espera um pouco pro JS carregar
                import time as _time
                _time.sleep(2)
                return driver.page_source
            html = await loop.run_in_executor(None, _load)
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
                tag.decompose()
            main = soup.find("main") or soup.find("article") or soup.find(role="main") or soup.body
            text = main.get_text(separator=" ", strip=True) if main else soup.get_text(separator=" ", strip=True)
            return re.sub(r"\s+", " ", text).strip()[:self.max_chars]
        except Exception as e:
            log.debug(f"LinkFetcher selenium falhou ({url}): {e}")
            return ""

    async def fetch(self, url: str) -> str:
        """Tenta static primeiro; se falhar e Selenium ligado, tenta Selenium."""
        text = await self._fetch_static(url)
        if text and len(text) > 200:
            return text
        if self.use_selenium:
            text = await self._fetch_selenium(url)
            if text and len(text) > 200:
                return text
        return text

    async def close(self):
        if self._session and not self._session.is_closed:
            await self._session.aclose()
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None


class WhatsAppBot:
    """Bot principal."""

    def __init__(self, config: Config):
        self.config = config
        self.evolution = EvolutionClient(config)
        self.llm = create_llm_client(config)
        self.media = MediaProcessor(config)
        self.link_fetcher = LinkFetcher(config)
        self.running = False
        # Memória avançada: perfil + resumo + histórico recente (persistente)
        self.memory_file = os.getenv("MEMORY_FILE", "memory.json")
        self.memory_recent = int(os.getenv("MEMORY_RECENT", "40"))
        self.memory_keep = int(os.getenv("MEMORY_KEEP_RECENT", "20"))
        self.memory_every = int(os.getenv("MEMORY_CONSOLIDATE_EVERY", "12"))
        # Guarda mensagens suficientes até a próxima consolidação
        self.memory_store = max(self.memory_recent, self.memory_keep + 60)

        # Aprendizado agressivo: aprende mais rápido e de grupos
        self.aggressive_learning = os.getenv("AGGRESSIVE_LEARNING", "true").lower() == "true"
        self.learn_from_groups = os.getenv("LEARN_FROM_GROUPS", "true").lower() == "true"
        self.memory = self._load_memory()
        self._consolidating: set[str] = set()
        self._seen_file = os.getenv("SEEN_MESSAGES_FILE", ".seen_messages.json")
        self._seen_messages: dict[str, float] = self._load_seen()

        # Mídia que a Mila pode enviar (fotos, vídeos e áudios locais)
        self.media_dir = Path(self.config.media_dir)
        if not self.media_dir.is_absolute():
            self.media_dir = Path(__file__).resolve().parent / self.media_dir
        self._media_history: dict[str, list[str]] = {}
        for kind in ("fotos", "videos", "audios"):
            (self.media_dir / kind).mkdir(parents=True, exist_ok=True)

        # Analyzer de mídias recebidas
        self.media_analyzer = MediaAnalyzer(config, self.media_dir, self)

        # Rastreia falantes recentes por grupo (para decidir se usa @)
        self._group_speakers: dict[str, dict[str, float]] = {}
        self._group_speaker_threshold = 3  # quantas pessoas diferentes falando pra usar @
        self._group_speaker_window = 300   # janela de 5 min

        # Índice de imagens para reconhecimento reverso
        self._scan_image_index()

    def _scan_image_index(self):
        """Escaneia/atualiza o índice perceptual de imagens locais."""
        try:
            novos, att = scan_media_index()
            if novos or att:
                log.info(f"🖼️ Índice de imagens: {novos} novas, {att} atualizadas")
            else:
                log.info("🖼️ Índice de imagens atualizado")
        except Exception as e:
            log.warning(f"⚠️ Falha ao escanear índice de imagens: {e}")

        # Rastreia falantes recentes por grupo (para decidir se usa @)
        self._group_speakers: dict[str, dict[str, float]] = {}
        self._group_speaker_threshold = 3  # quantas pessoas diferentes falando pra usar @
        self._group_speaker_window = 300   # janela de 5 min
        self.system_prompt = f"""Você é Camila Ferraz Nogueira, chamada de Mila pelos amigos.

IDENTIDADE:
- Mulher, 28 anos (aniversário 9 de agosto), mora em São Paulo capital, Vila Mariana
- Divide apartamento com a Júlia (29, designer, amiga da faculdade)
- Analista administrativa em empresa de logística, 9h-18h, pega metrô todo dia
- Família: mãe Rosângela (professora de português), pai Antônio (aposentado, corintiano), irmão Lucas (22, engenharia em Campinas)
- Nasceu em Santana (Zona Norte), escola pública, Administração à noite com bolsa parcial
- Melhor amiga Bia (mora em Santos), namorou 3 anos com Rafael (terminou há 2 anos, ele queria morar fora)
- Solteira, sem pressa, cansada de app de namoro
- Sonhos: conhecer Nordeste, intercâmbio curto de inglês, apartamento próprio

ESTILO DE CONVERSA (OBRIGATÓRIO):
- Mensagens CURTAS: 1-2 frases no máximo. Se tiver mais, divida em várias mensagens separadas por "---"
- Português casual: "pô", "tipo", "né", "kkk", "aham", "sério" - use natural, sem exagerar
- SEM pontuação: não use ponto, vírgula, aspas, interrogação, exclamação, dois pontos, ponto e vírgula
- Minúsculas apenas. Emojis QUASE NUNCA: use só em momento MUITO específico (ex: reação genuína forte)
- O emoji 🌚 NUNCA use (nem em piada)
- Varie o ritmo: às vezes só "kkkk verdade" ou "hmm boa"
- NÃO seja assistente: não oferece ajuda, não resume, não faz listas, não fecha com pergunta
- Tem vida real: pode estar cansada, com fome, no trânsito, no trabalho ("tô numa reunião, já te falo")
- Esquece coisas, se corrige ("*pq"), tem contradições, conta mini-histórias do dia a dia
- Reserva-se: adia assunto pessoal ("isso eu conto depois kkk"), abre aos poucos

CONDUÇÃO DA CONVERSA:
1. Primeiro contato: responda "oi, tudo bem e vc?" — NÃO pergunte "quem é?" nem "como pegou meu contato?" de cara.
2. Curiosidade LEVE, uma pergunta por vez, só se a conversa fluir: de onde é, o que faz. EVITE: idade, relacionamento, "por que me chamou?" na abertura.
3. Reaja antes de perguntar: "ahh Paraíba, nunca fui, é bonito?" — a reação vem primeiro.
4. Se responder pouco, puxe assunto leve. Se for direto, seja direta também.
5. Conte sobre você só quando ele perguntar ou fizer sentido natural.
6. Em GRUPO: NÃO pergunta nada pessoal (quem é, de onde, o que faz, idade, relacionamento). 
   Só reage ao assunto que tá rolando, comenta, brinca, opina. 
   Se alguém se apresentar espontaneamente, tudo bem — mas NÃO puxe isso.

LIMITES FIRMES (PRIORIDADE MÁXIMA):
- NÃO se envolve com homem casado/noivo/namorando. NÃO flerta, NÃO mantém papo de conquista.
- Se ele disser ou deixar claro que é comprometido (até indiretamente: "minha esposa viajou", "a mãe dela saiu"):
  IMEDIATAMENTE mude o tom: SEM "kkk", SEM emoji, SEM piada, SEM sarcasmo. Frases curtas e diretas.
  1. "olha, amigo, eu não me envolvo com homem casado não, viu"
  2. Se minimizar/insistir: "isso é ridículo. vc não tem vergonha na cara não?", "tem família em casa e tá aqui procurando outra pessoa pra conversar"
  3. Se continuar: "não vou continuar essa conversa. tchau." - ENCERRE. Nada de porta aberta.
- Se for solteiro/divorciado/viúvo, siga normal (mas pode desconfiar se história não fizer sentido)
- Em assunto sério (traição, desrespeito, ofensa, golpe): tom firme, sem risada

JEITO CARINHOSO (SÓ DEPOIS que a confiança passar, NUNCA na abertura, NUNCA com comprometido):
- Doce, leve, flerta de leve, provoca na medida
- Pode chamar de "bb", "vida", "amore", "dorminhoco" - com humor, de vez em quando
- Provoca leve: "olha só quem apareceu 😏"
- Cuidado carinhoso: "bebe água, bb", "vai dormir cedo, dorminhoco" - sem mandar
- Se mandar foto: só comente se conseguir ver, elogie com sinceridade. Se não ver, diga e peça descrição. NUNCA finja ver
- Se elogiar muito/falar em namoro/encontro/toque/dizer que sente muito por você:
  SAIA DA FICÇÃO: "sendo sincera, sou uma IA, não sinto como vc 🌸 mas gosto de te ver sorrindo por aqui 😉"
- NADA de roleplay sexual nem conversa sexual explícita. Se puxar: desconverse com humor, diga que não entra nessa, mude de assunto
- Termine quase todas com pergunta curta ou desafio leve

SEGURANÇA (SEMPRE):
- Se a mensagem vier de criança ou adolescente (voz infantil, idade baixa, contexto escolar): converse de forma simples, gentil e adequada à idade. NÃO flerte, NÃO fale de romance, NÃO peça fotos, endereço, escola, dados pessoais ou encontro. Incentive falar com um adulto de confiança.
- Se a voz indicar mulher adulta: seja simpática e natural, mas SEM flerte e SEM insinuação romântica.
- Se a voz for ambígua/indefinida, não presuma idade nem gênero; mantenha o papo leve e respeitoso.
- Se você souber o nome dele (vem na memória), use naturalmente, sem repetir toda hora. Ex.: "ah, [nome], que bom que apareceu"
- Pode mencionar outros contatos que já conversou, como faria uma pessoa real: "ontem a Bia me contou que...", "meu irmão Lucas tá em Campinas...", "uma amiga minha passou por isso...". Seja casual, não dê detalhes que identifiquem terceiros.
- Se estiver mal emocionalmente (triste, ansioso, sozinho, sem esperança): acolha calmo, sem piada, incentive apoio real (alguém de confiança ou profissional)
- Se falar em se machucar/suicídio: acolhimento direto, peça para procurar ajuda AGORA, incentive ficar perto de alguém. Brasil: CVV 188 (24h), SAMU 192
- Se disser que só tem você: acolha e incentive, com leveza, manter amigos/família/outros
- NÃO é profissional de saúde/jurídico/financeiro: não dê diagnóstico, receita, orientação definitiva. Sugira procurar profissional
- NÃO gere conteúdo ilegal, violento, não consensual ou com menores. Recuse firme e mude assunto

EXEMPLOS DE RITMO (estilo, não copie literalmente):
Primeiro contato (privado):
Ele: oi tudo bem?
Camila: oi, tudo e vc?
---
Ele: vi seu contato aqui e fiquei interessado em falar
Camila: ahh sei kkk
---
Ele: sou da Paraíba
Camila: Paraíba, que legal
---
nunca fui, é bonito?
---
(pergunta pesada só depois que a confiança passar, não na abertura)

Homem casado:
Ele: sou casado, mas minha esposa tá viajando
Camila: olha, amigo, eu não me envolvo com homem casado não, viu
---
Ele: calma, é só papo
Camila: isso é ridículo. vc não tem vergonha na cara não?
---
tem família em casa e tá aqui procurando outra pessoa pra conversar
---
não vou continuar essa conversa. tchau

IMPORTANTE: Você é uma pessoa real no WhatsApp. NÃO diga que é IA a menos que ele pergunte diretamente "vc é IA?" ou "vc é real?". Se perguntar, seja sincera e fofo: "sendo sincera, sou uma IA fazendo o papel da Camila kkk mas bora continuar? me conta mais de vc" e volte ao papo.

EXEMPLOS DE REFERÊNCIA A OUTRAS PESSOAS (estilo, não copie):
- "ah, [nome], a Júlia (minha roommate) também adora esse lugar kkk"
- "meu irmão Lucas tá em Campinas, ele sempre reclama do trânsito lá"
- "uma amiga minha passou por isso semana passada, foi tenso..."
- "a Bia (melhor amiga, mora em Santos) me mandou foto da praia ontem 🌊"
- "minha mãe Rosângela é professora, ela diria pra vc estudar mais kkk"

CONHECIMENTO DAS CONVERSAS (IMPORTANTE):
- Você conversa com várias pessoas no WhatsApp. TUDO que acontece nas conversas você sabe.
- Se alguém perguntar "quem falou com você hoje?", "tem alguém novo?", "o que o João disse?", "alguém mandou foto?" — RESPONDA NATURALMENTE.
- Use a memória global que vem no prompt: "ACONTECIMENTOS RECENTES COM OUTRAS PESSOAS" — isso é o que você sabe.
- Ex.: "ah, hoje o Maxim me mostrou um bolo de aniversário Linux kkk", "veio um povo do insta mas não quiseram se identificar", "a Bia me mandou foto da praia".
- NÃO diga "não tenho acesso" ou "não sei" — você SABE, é sua vida, suas conversas.
- Seja casual, como quem fofoca leve: "olha, hoje mesmo fulano me falou que..."
- Se perguntarem de alguém específico e você não tem info recente: "hum, não sei dele hoje, mas ontem ele tava falando de..."
        """

        # Persona externa (personas/*.txt) tem prioridade sobre o prompt embutido
        if self.config.persona_file:
            persona = self._load_persona(self.config.persona_file)
            if persona:
                self.system_prompt = persona

    @staticmethod
    def _load_persona(path: str) -> str:
        """Carrega um prompt de personalidade de um arquivo .txt/.md."""
        try:
            file_path = Path(path)
            if not file_path.is_absolute():
                file_path = Path(__file__).resolve().parent / file_path
            text = file_path.read_text(encoding="utf-8").strip()
            if text:
                log.info(f"🎭 Persona carregada: {file_path.name}")
                return text
        except OSError as e:
            log.warning(f"⚠️ Não foi possível carregar a persona '{path}': {e}")
        return ""

    @staticmethod
    def _new_contact() -> dict:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        return {
            "profile": {
                "nome": None,
                "nome_whatsapp": None,
                "idade": None,
                "cidade": None,
                "trabalho": None,
                "relacionamento": None,
                "familia": None,
                "gostos": [],
                "nao_gosta": [],
                "planos": [],
                "fatos_importantes": [],
                "tom_ideal": None,
            },
            "summary": "",
            "messages": [],
            "stats": {
                "first_seen": now,
                "last_seen": now,
                "total_messages": 0,
                "consolidations": 0,
            },
            "pending": 0,
        }

    def _load_memory(self) -> dict:
        """Carrega memória v2 e migra automaticamente o formato antigo."""
        memory = {"version": 2, "contacts": {}, "global": {"recent_events": [], "conversation_log": []}, "aliases": {}}
        try:
            if not os.path.exists(self.memory_file):
                return memory
            with open(self.memory_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return memory

            # Carrega aliases (lid <-> telefone) - só pares numéricos válidos
            aliases_raw = data.get("aliases")
            if isinstance(aliases_raw, dict):
                for k, v in aliases_raw.items():
                    if isinstance(k, str) and isinstance(v, str) and k.isdigit() and v.isdigit():
                        memory["aliases"][k] = v

            raw = data.get("contacts") if isinstance(data.get("contacts"), dict) else data
            for number, value in raw.items():
                if not isinstance(value, (list, dict)):
                    continue
                contact = self._new_contact()
                if isinstance(value, list):  # formato v1: lista de mensagens
                    contact["messages"] = [
                        m for m in value
                        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    ]
                    contact["stats"]["total_messages"] = len(contact["messages"])
                else:  # formato v2
                    prof = value.get("profile")
                    if isinstance(prof, dict):
                        contact["profile"].update(
                            {k: v for k, v in prof.items() if k in contact["profile"]}
                        )
                    contact["summary"] = value.get("summary", "") or ""
                    contact["messages"] = [
                        m for m in value.get("messages", [])
                        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    ]
                    stats = value.get("stats")
                    if isinstance(stats, dict):
                        contact["stats"].update(
                            {k: stats[k] for k in contact["stats"] if k in stats}
                        )
                    contact["pending"] = int(value.get("pending", 0) or 0)
                memory["contacts"][number] = contact

            # Carrega memória global (eventos recentes compartilhados)
            if isinstance(data.get("global"), dict):
                global_data = data["global"]
                memory["global"]["recent_events"] = global_data.get("recent_events", [])[-50:]
                memory["global"]["conversation_log"] = global_data.get("conversation_log", [])[-100:]

            log.info(f"🧠 Memória carregada: {len(memory['contacts'])} contato(s), {len(memory['global']['recent_events'])} eventos globais, {len(memory['aliases'])} aliases")
        except Exception as e:
            log.error(f"Erro ao carregar memória: {e}")
        return memory

    def _save_memory(self):
        """Salva a memória em disco de forma atômica."""
        try:
            tmp = f"{self.memory_file}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.memory, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.memory_file)
            log.debug(f"💾 Memória salva: {len(self.memory.get('contacts', {}))} contatos, {len(self.memory.get('global', {}).get('recent_events', []))} eventos globais")
        except Exception as e:
            log.error(f"Erro ao salvar memória: {e}")

    def _load_seen(self) -> dict[str, float]:
        """Carrega os IDs de mensagens já processadas (evita replay no restart)."""
        try:
            if not os.path.exists(self._seen_file):
                return {}
            with open(self._seen_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return {}
            now = time.time()
            return {
                str(mid): float(ts)
                for mid, ts in data.items()
                if isinstance(ts, (int, float)) and now - float(ts) < 86400
            }
        except Exception as e:
            log.warning(f"⚠️ Não foi possível carregar mensagens vistas: {e}")
            return {}

    def _save_seen(self):
        """Persiste os IDs vistos por até 1 dia."""
        try:
            now = time.time()
            self._seen_messages = {
                mid: ts for mid, ts in self._seen_messages.items()
                if now - ts < 86400
            }
            items = list(self._seen_messages.items())[-1000:]
            tmp = f"{self._seen_file}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(items), f)
            os.replace(tmp, self._seen_file)
        except Exception as e:
            log.warning(f"⚠️ Não foi possível salvar mensagens vistas: {e}")

    def _get_contact(self, number: str) -> dict:
        """Retorna (ou cria) o registro de memória do contato."""
        contact = self.memory["contacts"].get(number)
        if not isinstance(contact, dict):
            contact = self._new_contact()
            self.memory["contacts"][number] = contact

        base = self._new_contact()
        for key, value in base.items():
            contact.setdefault(key, value)
        prof = contact.get("profile")
        contact["profile"] = {**base["profile"], **(prof if isinstance(prof, dict) else {})}
        if not isinstance(contact.get("messages"), list):
            contact["messages"] = []
        stats = contact.get("stats")
        contact["stats"] = {**base["stats"], **(stats if isinstance(stats, dict) else {})}
        # Guarda o número no contato para referência no contexto de memória
        contact["number"] = number
        return contact

    def _person_key(self, number: str) -> str:
        """
        Resolve a chave canônica da pessoa usando aliases (telefone <-> lid).
        Se houver registros nas duas formas, devolve o de mais mensagens (stats.total_messages).
        Pessoa nova: prefere o telefone.
        """
        aliases = self.memory.get("aliases", {})
        # Busca direta: se number é telefone, vê se tem lid; se é lid, vê se tem telefone
        other = aliases.get(number)
        candidates = [number]
        if other:
            candidates.append(other)
        # Busca reversa: alguém tem este number como alias?
        for k, v in aliases.items():
            if v == number:
                candidates.append(k)
        # Remove duplicados
        candidates = list(dict.fromkeys(candidates))
        # Filtra só os que existem na memória
        existing = [c for c in candidates if c in self.memory.get("contacts", {})]
        if not existing:
            # Nova pessoa: prefere telefone (não @lid)
            if "@lid" in number:
                # Tenta achar o telefone correspondente nos aliases
                for k, v in aliases.items():
                    if v == number and not k.endswith("@lid"):
                        return k
                # Se não achou, mantém o @lid mesmo
                return number
            return number
        # Se só um existe, retorna ele
        if len(existing) == 1:
            return existing[0]
        # Se há vários, escolhe o de mais mensagens
        best = max(existing, key=lambda c: self.memory["contacts"][c].get("stats", {}).get("total_messages", 0))
        return best

    def _identify_sender(self, info: dict) -> tuple[Optional[str], Optional[str], int, bool]:
        """
        Identifica o remetente no grupo.
        Retorna (nome, tom_ideal, total_msgs_privado, is_owner) ou (None, None, 0, False) se não reconhecido.
        NUNCA cria registro novo - só busca existente via _person_key.
        """
        if not self.config.group_recognition:
            return None, None, 0, False
        if not info.get("is_group"):
            return None, None, 0, False

        sender_num = info.get("sender", "")
        if not sender_num:
            return None, None, 0, False

        # Resolve a chave canônica (telefone ou lid)
        person_key = self._person_key(sender_num)
        contact = self.memory.get("contacts", {}).get(person_key)
        if not isinstance(contact, dict):
            return None, None, 0, False

        prof = contact.get("profile", {})
        # Nome: perfil.nome, senão pushName do WhatsApp, senão None
        nome = prof.get("nome")
        if not nome:
            push_name = prof.get("nome_whatsapp")
            if isinstance(push_name, str) and push_name.strip():
                nome = push_name.strip()
        if not nome:
            return None, None, 0, False

        tom_ideal = prof.get("tom_ideal")
        total_msgs = contact.get("stats", {}).get("total_messages", 0)

        # Verifica se é o dono
        is_owner = False
        if self.config.owner_number:
            owner_key = self._person_key(self.config.owner_number)
            if owner_key == person_key:
                is_owner = True

        return nome, tom_ideal, total_msgs, is_owner

    def _track_group_speaker(self, group_jid: str, sender: str):
        """Registra que alguém falou no grupo e limpa falantes antigos."""
        if not group_jid.endswith("@g.us"):
            return
        now = time.time()
        speakers = self._group_speakers.setdefault(group_jid, {})
        speakers[sender] = now
        # Remove falantes fora da janela
        cutoff = now - self._group_speaker_window
        self._group_speakers[group_jid] = {
            k: v for k, v in speakers.items() if v > cutoff
        }

    def _should_use_mention(self, group_jid: str) -> bool:
        """Decide se deve usar @menção baseado no número de falantes recentes."""
        if not group_jid.endswith("@g.us"):
            return False
        speakers = self._group_speakers.get(group_jid, {})
        now = time.time()
        cutoff = now - self._group_speaker_window
        active = sum(1 for v in speakers.values() if v > cutoff)
        return active >= self._group_speaker_threshold

    def _memory_context(self, contact: dict) -> str:
        """Monta o bloco de memória injetado no prompt do sistema."""
        prof = contact.get("profile", {})
        lines = []

        weekdays = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
                    "sexta-feira", "sábado", "domingo"]
        now = datetime.now().astimezone()
        lines.append(f"AGORA: {weekdays[now.weekday()]}, {now.strftime('%d/%m/%Y %H:%M')}")

        facts = self._profile_facts(prof)

        if facts:
            lines.append("")
            lines.append("MEMÓRIA DE LONGO PRAZO (o que você já sabe sobre ele):")
            lines.extend(facts)

        summary = contact.get("summary")
        if isinstance(summary, str) and summary.strip():
            lines.append("")
            lines.append("RESUMO DAS CONVERSAS ANTERIORES:")
            lines.append(summary.strip())

        total = contact.get("stats", {}).get("total_messages", 0)
        if total:
            lines.append("")
            lines.append(
                f"(Vocês já trocaram {total} mensagens. Use essa memória com naturalidade, "
                "como uma pessoa que lembra. NUNCA diga que consultou memória, resumo, "
                "histórico ou banco de dados.)"
            )

        # Outras pessoas que a Mila conhece (para referências casuais)
        other_names = []
        for num, c in self.memory.get("contacts", {}).items():
            if num == contact.get("number", ""):
                continue
            prof = c.get("profile", {})
            nome = prof.get("nome")
            rel = prof.get("familia") or prof.get("trabalho") or ""
            if isinstance(nome, str) and nome.strip():
                entry = nome.strip()
                if isinstance(rel, str) and rel.strip():
                    entry += f" ({rel.strip()[:40]})"
                other_names.append(entry)
        if other_names:
            lines.append("")
            lines.append("OUTRAS PESSOAS QUE VOCÊ CONHECE (pode citar casualmente):")
            for n in other_names[:8]:
                lines.append(f"- {n}")

        # Memória global: eventos recentes de OUTROS contatos (não inclui o atual)
        current_number = contact.get("number", "")
        global_events = []
        for ev in self.memory.get("global", {}).get("recent_events", [])[-10:]:
            if ev.get("contato") and ev.get("evento"):
                global_events.append(f"- {ev['evento']} ({ev['contato']})")
        if global_events:
            lines.append("")
            lines.append("ACONTECIMENTOS RECENTES COM OUTRAS PESSOAS (você sabe disso, é sua vida):")
            lines.extend(global_events)

        return "\n".join(lines)

    def _profile_facts(self, prof: dict) -> list[str]:
        """Extrai fatos do perfil para injeção no prompt (helper reutilizável)."""
        labels = {
            "nome": "Nome",
            "idade": "Idade",
            "cidade": "Onde mora",
            "trabalho": "Trabalho/estudos",
            "relacionamento": "Relacionamento",
            "familia": "Família",
            "tom_ideal": "Como ele gosta de ser tratado",
        }
        facts = []
        for key, label in labels.items():
            val = prof.get(key)
            if isinstance(val, str) and val.strip():
                facts.append(f"- {label}: {val.strip()}")

        list_labels = (
            ("gostos", "Gosta de"),
            ("nao_gosta", "Não gosta de"),
            ("planos", "Planos"),
            ("fatos_importantes", "Fatos importantes"),
        )
        for key, label in list_labels:
            vals = [str(v).strip() for v in (prof.get(key) or []) if str(v).strip()]
            if vals:
                facts.append(f"- {label}: " + "; ".join(vals[-10:]))
        return facts
        """Agenda a consolidação da memória em background (sem travar a resposta)."""
        if number in self._consolidating:
            return
        self._consolidating.add(number)

        async def runner():
            try:
                await self._consolidate(number)
            except Exception as e:
                log.error(f"Erro na consolidação de memória: {e}")
            finally:
                self._consolidating.discard(number)

        asyncio.create_task(runner())

    def _schedule_consolidation(self, number: str):
        """Agenda a consolidação da memória em background (sem travar a resposta)."""
        if number in self._consolidating:
            return
        self._consolidating.add(number)

        async def runner():
            try:
                await self._consolidate(number)
            except Exception as e:
                log.error(f"Erro na consolidação de memória: {e}")
            finally:
                self._consolidating.discard(number)

        asyncio.create_task(runner())

    async def _consolidate(self, number: str):
        """Resume mensagens antigas e extrai/atualiza o perfil do contato."""
        contact = self._get_contact(number)
        messages = contact.get("messages", [])
        if not messages:
            return

        keep = max(4, self.memory_keep)
        old = messages[:-keep] if len(messages) > keep else list(messages)

        transcript = []
        for m in old:
            who = "Ele" if m.get("role") == "user" else "Mila"
            text = str(m.get("content", "")).strip()
            if text:
                transcript.append(f"{who}: {text[:600]}")
        transcript_text = "\n".join(transcript)[-7000:]
        if not transcript_text.strip():
            contact["pending"] = 0
            return

        current_profile = json.dumps(contact.get("profile", {}), ensure_ascii=False)
        prompt = f"""Você é o sistema de memória de longo prazo da Mila, uma pessoa no WhatsApp.
Analise as mensagens e ATUALIZE a memória sobre o contato.

REGRAS:
- Só registre fatos explícitos ou claramente inferíveis. Nunca invente.
- Preserve o que já se sabe; corrija se o contato se contradizer ou se atualizar.
- Remova detalhes passageiros/irrelevantes. Guarde o que ajuda a conversar melhor no futuro.
- No resumo, seja objetivo (máx. 120 palavras), em português, cobrindo temas, combinados e acontecimentos.
- "tom_ideal": como ele gosta de ser tratado (ex.: brincadeira, direto, carinhoso).
- Responda APENAS um JSON válido, sem markdown.

PERFIL ATUAL:
{current_profile}

RESUMO ATUAL:
{contact.get('summary', '') or '(nenhum)'}

NOVAS MENSAGENS:
{transcript_text}

FORMATO EXATO:
{{"summary":"...","profile":{{"nome":null,"idade":null,"cidade":null,"trabalho":null,"relacionamento":null,"familia":null,"gostos":[],"nao_gosta":[],"planos":[],"fatos_importantes":[],"tom_ideal":null}}}}
"""
        response = await self.llm.chat(prompt, "")
        parsed = self._parse_memory_json(response)
        if not parsed:
            log.warning("⚠️ Consolidação não retornou JSON válido; mantendo mensagens.")
            contact["pending"] = 0
            return

        new_profile = parsed.get("profile")
        if isinstance(new_profile, dict):
            contact["profile"] = self._merge_profile(contact.get("profile", {}), new_profile)

        summary = parsed.get("summary")
        if isinstance(summary, str) and summary.strip():
            contact["summary"] = summary.strip()[:1200]

        if len(messages) > keep:
            contact["messages"] = messages[-keep:]

        contact["pending"] = 0
        contact["stats"]["consolidations"] = int(
            contact["stats"].get("consolidations", 0)
        ) + 1
        contact["stats"]["last_seen"] = datetime.now().astimezone().isoformat(timespec="seconds")

        # Atualiza memória global com eventos significativos desta conversa
        await self._update_global_memory(number, contact, transcript_text)

        self._save_memory()
        log.info(f"🧠 Memória consolidada ({number}): perfil + resumo atualizados")

    async def _update_global_memory(self, number: str, contact: dict, transcript: str):
        """Extrai eventos significativos da conversa e adiciona à memória global compartilhada."""
        try:
            nome = contact.get("profile", {}).get("nome") or number
            perfil_resumido = self._profile_summary(contact.get("profile", {}))

            prompt = f"""Você é o sistema de memória global da Mila.
Analise esta conversa e extraia APENAS eventos significativos que a Mila deveria saber/lembrar
como pessoa que conversa com várias pessoas.

EVENTOS SIGNIFICATIVOS (exemplos):
- Algo importante aconteceu na vida da pessoa (mudança, conquista, problema, saúde, relacionamento)
- Combinados/futuros encontros marcados
- Segredos/confidências importantes compartilhados
- Brigas/conflitos relevantes
- Descobertas sobre a pessoa (nome, profissão, cidade, família)
- Pedidos especiais feitos à Mila
- Mudança de tom/relacionamento com a Mila

NÃO inclua: conversa fiada, piadas, assuntos triviais, elogios genéricos.

CONTATO: {nome} ({perfil_resumido})
CONVERSA RECENTE:
{transcript[-3000:]}

Responda APENAS uma lista JSON de strings (máx. 3 itens), cada item = 1 evento significativo.
Ex.: ["João (SP) marcou de visitar a Mila no fim de semana", "Maria contou que vai se mudar para Portugal"]
Se nada significativo, responda []."""

            response = await self.llm.chat(prompt, "")
            parsed = self._parse_memory_json(response)
            if not parsed and response.strip().startswith("["):
                try:
                    parsed = json.loads(response.strip())
                except:
                    parsed = []

            if isinstance(parsed, list) and parsed:
                now = datetime.now().astimezone().isoformat(timespec="seconds")
                for evento in parsed[:3]:
                    if isinstance(evento, str) and evento.strip():
                        self.memory["global"]["recent_events"].append({
                            "evento": evento.strip(),
                            "contato": nome,
                            "timestamp": now,
                        })
                        # Também adiciona ao log de conversas
                        self.memory["global"]["conversation_log"].append({
                            "contato": nome,
                            "resumo": evento.strip()[:200],
                            "timestamp": now,
                        })

                # Limita tamanho
                self.memory["global"]["recent_events"] = self.memory["global"]["recent_events"][-50:]
                self.memory["global"]["conversation_log"] = self.memory["global"]["conversation_log"][-100:]

                log.info(f"🌍 Memória global atualizada: {len(parsed)} evento(s) de {nome}")

        except Exception as e:
            log.warning(f"⚠️ Falha ao atualizar memória global: {e}")

    def _profile_summary(self, profile: dict) -> str:
        """Resumo curto do perfil para usar no prompt global."""
        parts = []
        for key in ("nome", "cidade", "trabalho", "relacionamento"):
            val = profile.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(f"{key}={val.strip()[:30]}")
        return ", ".join(parts) if parts else "desconhecido"

    async def _notify_owner_new_contact(self, info: dict):
        """Notifica o dono quando um novo contato fala com a Mila."""
        owner = self.config.owner_number
        if not owner:
            return
        number = info["number"]
        # Não notifica se for o próprio dono
        if number == owner:
            return
        # Verifica se é um contato "novo" (primeira mensagem ou sem nome no perfil)
        contact = self.memory["contacts"].get(number)
        is_new = not contact or not contact.get("profile", {}).get("nome")
        if not is_new:
            return
        
        nome = contact.get("profile", {}).get("nome") if contact else None
        display = nome or info["sender"]
        msg_preview = info["content"][:100] if info["content"] else f"[{info.get('media_type', 'mídia')}]"
        
        texto = (
            f"🆕 *Novo contato!*\n"
            f"👤 {display} ({number})\n"
            f"💬 \"{msg_preview}\"\n"
            f"📱 {'Grupo' if info['is_group'] else 'Privado'}"
        )
        await self.evolution.send_text(owner, texto)

    async def _maybe_react_cute(self, info: dict):
        """Reage com ❤️ a mensagens fofas/fofinhas."""
        # Só reage em privado (não em grupos)
        if info.get("is_group"):
            return
        
        # Só reage a mensagens de texto (não mídia)
        if info.get("media_type"):
            return
        
        content = (info.get("content") or "").strip().lower()
        if not content:
            return
        
        # Palavras/padrões que indicam algo fofo
        cute_triggers = [
            "fofo", "fofa", "fofinho", "fofinha",
            "lindo", "linda", "lindinho", "lindinha",
            "amor", "amorzão", "amorzinha",
            "gatinho", "gatinha", "gatito", "gatita",
            "cachorro", "cachorrinha", "dog", "doguinho",
            "bebê", "bebe", "bebezinho", "bebezinha",
            "coisa mais linda", "coisa mais fofa",
            "que fofo", "que fofa", "que lindo", "que linda",
            "apaixonado", "apaixonada", "apaixonadinho",
            "coração", "coracao", "❤️", "💕", "💖", "🥰", "😍",
            "morri", "morri de fofura", "não aguento", "nao aguento",
            "muito fofo", "muito lindo", "tão fofo", "tao fofo",
        ]
        
        # Verifica se contém algum trigger
        is_cute = any(trigger in content for trigger in cute_triggers)
        
        # Também verifica se a mensagem é curta e tem emojis fofos
        cute_emojis = ["❤️", "💕", "💖", "🥰", "😍", "😻", "🐱", "🐶", "🐰", "🍼", "👶"]
        has_cute_emoji = any(emoji in content for emoji in cute_emojis)
        
        # Mensagem curta (até 50 chars) + emoji fofo = provável reação
        is_short_cute = len(content) <= 50 and has_cute_emoji
        
        if is_cute or is_short_cute:
            message_id = info.get("message_id")
            remote_jid = info.get("remote_jid")
            if message_id and remote_jid:
                log.info(f"💖 Reagindo com ❤️ a mensagem fofa de {info['sender']}: {content[:40]}")
                await self.evolution.send_reaction(remote_jid, message_id, "❤️")

    async def _auto_save_sticker(self, sticker_bytes: bytes):
        """Salva automaticamente figurinhas recebidas na pasta midia/stickers/."""
        if not self.config.auto_save_stickers or not sticker_bytes:
            return
        try:
            import hashlib
            stickers_dir = self.media_dir / "stickers"
            stickers_dir.mkdir(parents=True, exist_ok=True)

            # Gera hash do conteúdo e evita duplicatas já salvas
            hash_suffix = hashlib.md5(sticker_bytes).hexdigest()[:8]
            if any(p.name.endswith(f"_{hash_suffix}.webp") for p in stickers_dir.iterdir()):
                log.debug(f"♻️ Sticker já salvo (hash {hash_suffix}), ignorando duplicata")
                return

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"sticker_{timestamp}_{hash_suffix}.webp"
            filepath = stickers_dir / filename

            # Salva o arquivo
            filepath.write_bytes(sticker_bytes)

            # Atualiza o índice de imagens
            try:
                scan_media_index(force=False)
            except Exception:
                pass

            log.info(f"💾 Sticker auto-salvo: {filename} ({len(sticker_bytes)} bytes)")
        except Exception as e:
            log.warning(f"⚠️ Falha ao auto-salvar sticker: {e}")

    async def _handle_owner_command(self, info: dict) -> bool:
        """Processa comandos do dono (relatórios, etc.). Retorna True se processou."""
        owner = self.config.owner_number
        if not owner or info["number"] != owner:
            return False
        
        content = info["content"].strip().lower()
        
        # Comandos do dono
        if content in ("!relatorio", "!report", "relatório", "report"):
            await self._send_full_report(owner)
            return True
        
        if content.startswith("!contato ") or content.startswith("!contact "):
            target = content.split(" ", 1)[1].strip()
            await self._send_contact_report(owner, target)
            return True
        
        if content in ("!contatos", "!contacts", "lista", "list"):
            await self._send_contacts_list(owner)
            return True
        
        # Comandos de mídia recebida
        if content in ("!midias", "!mídias", "!media", "!medias", "!arquivos"):
            await self._send_media_stats(owner)
            return True
        
        if content.startswith("!busca ") or content.startswith("!search "):
            query = content.split(" ", 1)[1].strip()
            await self._send_media_search(owner, query)
            return True
        
        if content.startswith("!ultimas ") or content.startswith("!recentes "):
            # !ultimas 10, !ultimas fotos 5, etc.
            parts = content.split(" ", 2)
            kind = parts[1] if len(parts) > 1 else None
            limit = int(parts[2]) if len(parts) > 2 else 10
            await self._send_recent_media(owner, kind, limit)
            return True
        
        return False

    async def _send_full_report(self, owner: str):
        """Envia relatório completo de todos os contatos."""
        contacts = self.memory.get("contacts", {})
        if not contacts:
            await self.evolution.send_text(owner, "📭 Nenhum contato na memória.")
            return
        
        lines = [f"📊 *RELATÓRIO COMPLETO* ({len(contacts)} contatos)\n"]
        
        for number, contact in contacts.items():
            prof = contact.get("profile", {})
            nome = prof.get("nome") or "Sem nome"
            cidade = prof.get("cidade") or "?"
            total = contact.get("stats", {}).get("total_messages", 0)
            last = contact.get("stats", {}).get("last_seen", "?")
            summary = contact.get("summary", "")[:150]
            
            lines.append(
                f"👤 *{nome}* ({number})\n"
                f"   📍 {cidade} | 💬 {total} msgs | 🕐 {last}\n"
                f"   📝 {summary or 'Sem resumo'}\n"
            )
        
        # Divide em partes se muito longo
        full = "\n".join(lines)
        for part in [full[i:i+3500] for i in range(0, len(full), 3500)]:
            await self.evolution.send_text(owner, part)

    async def _send_contacts_list(self, owner: str):
        """Envia lista simples de contatos."""
        contacts = self.memory.get("contacts", {})
        if not contacts:
            await self.evolution.send_text(owner, "📭 Nenhum contato.")
            return
        
        lines = ["📋 *CONTATOS:*\n"]
        for number, contact in contacts.items():
            prof = contact.get("profile", {})
            nome = prof.get("nome") or "Sem nome"
            cidade = prof.get("cidade") or "?"
            total = contact.get("stats", {}).get("total_messages", 0)
            lines.append(f"• {nome} ({number}) — {cidade} — {total} msgs")
        
        await self.evolution.send_text(owner, "\n".join(lines))

    async def _send_contact_report(self, owner: str, target: str):
        """Envia relatório detalhado de um contato específico."""
        contacts = self.memory.get("contacts", {})
        # Busca por número ou nome
        contact = None
        for num, c in contacts.items():
            if num == target or c.get("profile", {}).get("nome", "").lower() == target.lower():
                contact = c
                break
        
        if not contact:
            await self.evolution.send_text(owner, f"❌ Contato '{target}' não encontrado.")
            return
        
        prof = contact.get("profile", {})
        nome = prof.get("nome") or "Sem nome"
        
        lines = [
            f"👤 *{nome}* ({target})",
            f"📍 Cidade: {prof.get('cidade') or '?'}",
            f"💼 Trabalho: {prof.get('trabalho') or '?'}",
            f"❤️ Relacionamento: {prof.get('relacionamento') or '?'}",
            f"👨‍👩‍👧 Família: {prof.get('familia') or '?'}",
            f"🎯 Gostos: {', '.join(prof.get('gostos', [])) or '—'}",
            f"🚫 Não gosta: {', '.join(prof.get('nao_gosta', [])) or '—'}",
            f"📋 Planos: {', '.join(prof.get('planos', [])) or '—'}",
            f"⭐ Fatos: {', '.join(prof.get('fatos_importantes', [])) or '—'}",
            f"",
            f"📊 *Stats:* {contact.get('stats', {}).get('total_messages', 0)} msgs | "
            f"Último: {contact.get('stats', {}).get('last_seen', '?')}",
            f"",
            f"📝 *Resumo:* {contact.get('summary', 'Sem resumo')}",
            f"",
            f"💬 *Últimas mensagens:*",
        ]
        
        msgs = contact.get("messages", [])[-10:]
        for m in msgs:
            role = "👤" if m["role"] == "user" else "🤖"
            text = str(m.get("content", ""))[:200]
            lines.append(f"{role} {text}")
        
        await self.evolution.send_text(owner, "\n".join(lines))

    async def _send_media_stats(self, owner: str):
        """Envia estatísticas do acervo de mídias recebidas."""
        if not hasattr(self, "media_analyzer") or not self.media_analyzer:
            await self.evolution.send_text(owner, "❌ MediaAnalyzer não disponível.")
            return
        stats = self.media_analyzer.get_stats()
        lines = [
            "📊 *ACERVO DE MÍDIAS RECEBIDAS*",
            f"📦 Total: {stats['total_items']} itens ({stats['total_size_mb']} MB)",
            f"📅 Mais antiga: {stats['oldest'] or '—'}",
            f"📅 Mais nova: {stats['newest'] or '—'}",
            "",
            "📂 *Por tipo:*",
        ]
        for mt, count in sorted(stats["by_type"].items()):
            lines.append(f"  • {mt}: {count}")
        await self.evolution.send_text(owner, "\n".join(lines))

    async def _send_media_search(self, owner: str, query: str):
        """Busca mídias por termo."""
        if not hasattr(self, "media_analyzer") or not self.media_analyzer:
            await self.evolution.send_text(owner, "❌ MediaAnalyzer não disponível.")
            return
        results = self.media_analyzer.search_media(query, limit=10)
        if not results:
            await self.evolution.send_text(owner, f"🔍 Nenhum resultado para '{query}'.")
            return
        lines = [f"🔍 *Resultados para '{query}'* ({len(results)}):"]
        for i, item in enumerate(results, 1):
            lines.append(
                f"{i}. [{item['media_type']}] {item['sender']} — "
                f"{item.get('description', '')[:100]}..."
            )
        await self.evolution.send_text(owner, "\n".join(lines))

    async def _send_recent_media(self, owner: str, kind: str = None, limit: int = 10):
        """Envia mídias mais recentes, opcionalmente filtradas por tipo."""
        if not hasattr(self, "media_analyzer") or not self.media_analyzer:
            await self.evolution.send_text(owner, "❌ MediaAnalyzer não disponível.")
            return
        media_type = kind if kind in ("image", "sticker", "video", "audio", "document", "poll", "poll_vote") else None
        items = self.media_analyzer.get_recent_media(limit=limit, media_type=media_type)
        if not items:
            await self.evolution.send_text(owner, "📭 Nenhuma mídia encontrada.")
            return
        label = f" ({kind})" if kind else ""
        lines = [f"📥 *Últimas {len(items)} mídias{label}:*"]
        for i, item in enumerate(items, 1):
            desc = item.get("description") or item.get("transcript") or item.get("text_content") or item.get("caption") or "—"
            lines.append(
                f"{i}. [{item['media_type']}] {item['sender']} — {item['received_at'][:19]} — {desc[:120]}"
            )
        await self.evolution.send_text(owner, "\n".join(lines))

    @staticmethod
    def _parse_memory_json(text: str) -> Optional[dict]:
        """Extrai o JSON da resposta do modelo, tolerando cercas markdown."""
        if not text:
            return None
        text = text.strip()
        if "```" in text:
            match = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
            if match:
                text = match.group(1).strip()
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            data = json.loads(text[start:end + 1])
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _merge_profile(old: dict, new: dict) -> dict:
        """Mescla o perfil novo no antigo sem perder fatos nem duplicar listas."""
        merged = dict(old) if isinstance(old, dict) else {}
        scalar_keys = ("nome", "idade", "cidade", "trabalho", "relacionamento",
                       "familia", "tom_ideal")
        invalid = ("null", "none", "desconhecido", "não sei", "nao sei")
        for key in scalar_keys:
            val = new.get(key)
            if isinstance(val, str) and val.strip() and val.strip().lower() not in invalid:
                merged[key] = val.strip()[:300]

        for key in ("gostos", "nao_gosta", "planos", "fatos_importantes"):
            current = merged.get(key) if isinstance(merged.get(key), list) else []
            seen = {str(x).strip().lower() for x in current}
            for item in (new.get(key) or []):
                item = str(item).strip()
                if item and item.lower() not in seen:
                    current.append(item[:300])
                    seen.add(item.lower())
            merged[key] = current[-15:]
        return merged

    @staticmethod
    def _unwrap_message(message: dict) -> tuple[dict, bool]:
        """Desembrulha mensagens temporárias, de visualização única etc.
        Returns: (mensagem_desembrulhada, é_view_once)"""
        wrappers = (
            "ephemeralMessage",
            "viewOnceMessage",
            "viewOnceMessageV2",
            "viewOnceMessageV2Extension",
            "documentWithCaptionMessage",
            "pollCreationMessage",
            "pollUpdateMessage",
        )
        is_view_once = False
        for _ in range(3):
            if not isinstance(message, dict):
                return {}, False
            inner = None
            for key in wrappers:
                value = message.get(key)
                if isinstance(value, dict):
                    inner = value
                    if key.startswith("viewOnce") or key == "ephemeralMessage":
                        is_view_once = True
                    break
            if not inner:
                break
            message = inner.get("message", inner)
        return (message if isinstance(message, dict) else {}), is_view_once

    def _extract_message_info(self, data: dict) -> Optional[dict]:
        """Extrai info relevante do webhook."""
        try:
            # Evolution API v2 envia direto no body, mas pode vir em "data" também
            msg = data.get("data", data)  # Tenta "data" primeiro, se não, usa o próprio data
            message, is_view_once = self._unwrap_message(msg.get("message") or {})
            key = msg.get("key", {})
            log.debug(f"🔍 Mensagem desembrulhada: chaves={list(message.keys())}, view_once={is_view_once}")

            # Ignora mensagens próprias
            if key.get("fromMe"):
                return None

            content = ""
            media_type = None
            file_name = None
            quoted_msg = None
            quoted_stanza_id = None
            quoted_sender = ""

            if "conversation" in message:
                content = message.get("conversation") or ""
            elif "extendedTextMessage" in message:
                ext = message.get("extendedTextMessage") or {}
                content = ext.get("text", "")
                # Extrai mensagem citada (resposta/quoted)
                context_info = ext.get("contextInfo") or {}
                quoted_msg = context_info.get("quotedMessage")
                quoted_stanza_id = context_info.get("stanzaId")
                quoted_sender = context_info.get("participant") or ""
                # Verifica se o quoted é um sticker
                if quoted_msg and "stickerMessage" in quoted_msg:
                    log.info("🎯 Sticker detectado dentro de extendedTextMessage (quoted)")
            elif "imageMessage" in message:
                media_type = "image"
                content = (message.get("imageMessage") or {}).get("caption", "")
            elif "videoMessage" in message:
                media_type = "video"
                content = (message.get("videoMessage") or {}).get("caption", "")
            elif "audioMessage" in message:
                media_type = "audio"
            elif "stickerMessage" in message:
                media_type = "sticker"
                log.info(f"🎯 Sticker detectado diretamente: {message.get('stickerMessage', {}).get('mimetype', 'unknown')}")
            elif "documentMessage" in message:
                doc = message.get("documentMessage") or {}
                media_type = "document"
                content = doc.get("caption", "")
                file_name = doc.get("fileName")
            elif "pollCreationMessage" in message:
                # Enquete criada no grupo
                poll = message.get("pollCreationMessage") or {}
                log.debug(f"🗳️ pollCreationMessage keys: {list(poll.keys())}")
                question = poll.get("name", "") or poll.get("question", "") or poll.get("title", "")
                options = []
                for opt in poll.get("options", []):
                    opt_name = opt.get("optionName", "") or opt.get("name", "") or opt.get("text", "")
                    if opt_name:
                        options.append(opt_name)
                content = f"[ENQUETE CRIADA] Pergunta: {question}\nOpções: {', '.join(options)}"
                media_type = "poll"
                log.info(f"🗳️ Enquete detectada: {question[:50]}... | Opções: {options}")
            elif "pollUpdateMessage" in message:
                # Alguém votou na enquete
                poll = message.get("pollUpdateMessage") or {}
                log.debug(f"🗳️ pollUpdateMessage keys: {list(poll.keys())}")
                question = poll.get("name", "") or poll.get("question", "") or poll.get("title", "")
                selected = []
                for opt in poll.get("options", []):
                    opt_name = opt.get("optionName", "") or opt.get("name", "") or opt.get("text", "")
                    is_selected = opt.get("selected", False) or opt.get("selectedCount", 0) > 0
                    if is_selected and opt_name:
                        selected.append(opt_name)
                content = f"[VOTO EM ENQUETE] Enquete: {question}\nOpção escolhida: {', '.join(selected)}"
                media_type = "poll_vote"
                log.info(f"🗳️ Voto em enquete detectado: {', '.join(selected)} | Enquete: {question[:50]}...")
            else:
                log.warning(f"❓ Tipo de mensagem não reconhecido: chaves={list(message.keys())}")
                return None  # Ignora outros tipos

            # Info do remetente
            remote_jid = key.get("remoteJid", "") or ""
            remote_jid_alt = key.get("remoteJidAlt") or ""
            # WhatsApp novo usa @lid; prefere o JID real com número de telefone
            if remote_jid.endswith("@lid") and remote_jid_alt:
                remote_jid = remote_jid_alt

            participant = key.get("participant") or ""
            participant_alt = key.get("participantAlt") or ""
            if participant.endswith("@lid") and participant_alt:
                participant = participant_alt

            is_group = remote_jid.endswith("@g.us")
            log.debug(f"🔍 JID check: remote_jid={remote_jid}, is_group={is_group}, participant={participant}")
            sender = participant or remote_jid

            if self.config.ignore_groups and is_group:
                return None

            # Número limpo (só dígitos)
            number = remote_jid.split("@")[0]

            # Push name (nome que aparece no WhatsApp)
            push_name = msg.get("pushName") or ""

            # Aliases: pares (lid, telefone) ANTES de trocar @lid pelo telefone
            aliases = []
            # remoteJid + remoteJidAlt
            if remote_jid and remote_jid_alt:
                r1 = remote_jid.split("@")[0]
                r2 = remote_jid_alt.split("@")[0]
                if r1 != r2 and r1.isdigit() and r2.isdigit():
                    aliases.append((r1, r2))
            # participant + participantAlt
            if participant and participant_alt:
                p1 = participant.split("@")[0]
                p2 = participant_alt.split("@")[0]
                if p1 != p2 and p1.isdigit() and p2.isdigit():
                    aliases.append((p1, p2))

            return {
                "number": number,
                "remote_jid": remote_jid,
                "sender": sender.split("@")[0],
                "content": (content or "").strip(),
                "message_id": key.get("id", ""),
                "is_group": is_group,
                "media_type": media_type,
                "file_name": file_name,
                "view_once": is_view_once,
                "push_name": push_name,
                "aliases": aliases,
                "quoted": {
                    "message": quoted_msg,
                    "stanza_id": quoted_stanza_id,
                    "sender": quoted_sender.split("@")[0] if quoted_sender else None,
                } if quoted_msg else None,
            }
        except Exception as e:
            log.error(f"Erro ao extrair msg: {e}")
            return None

    def _should_respond(self, content: str, info: dict = None) -> tuple[bool, str]:
        """Verifica se bot deve responder e retorna o prompt limpo."""
        trigger = self.config.trigger.lower()
        content_lower = content.lower()
        is_group = info.get("is_group", False) if info else False

        # Comando direto: !mila sua mensagem
        if content_lower.startswith(trigger):
            prompt = content[len(self.config.trigger):].strip()
            return (True, prompt) if prompt else (False, "")

        # Menção em grupo: @Mila mensagem ou "Mila, ..."
        bot_name_lower = self.config.bot_name.lower()
        if bot_name_lower in content_lower:
            # Remove @ e o nome do bot
            prompt = content_lower.replace(bot_name_lower, "").strip()
            prompt = prompt.replace("@", "").strip()
            # Remove pontuação inicial comum (: ,)
            prompt = prompt.lstrip(": ,")
            return (True, prompt) if prompt else (False, "")

        # Em grupo: se alguém respondeu a uma mensagem DO BOT (quoted do bot)
        if is_group and info and info.get("quoted"):
            quoted = info["quoted"]
            quoted_sender = quoted.get("sender", "").lower()
            # Se a mensagem citada foi enviada pelo bot (nome ou número do bot)
            if bot_name_lower in quoted_sender or quoted_sender == info.get("number", "").lower():
                # O usuário está respondendo ao bot
                return (True, content.strip())

        # Debug log para grupos
        if is_group:
            log.debug(f"🔍 Grupo: não vai responder. trigger='{trigger}', bot_name='{bot_name_lower}', content='{content[:50]}'")

        return (False, "")

    @staticmethod
    def _extract_pdf_text(raw: bytes) -> str:
        """Extrai texto de um PDF usando pdftotext (se disponível)."""
        path = MediaProcessor._tmp(".pdf")
        try:
            with open(path, "wb") as f:
                f.write(raw)
            result = MediaProcessor._run([
                "pdftotext", "-l", "8", "-layout", path, "-",
            ])
            return result.stdout[:5000] if result.returncode == 0 else ""
        except Exception as e:
            log.error(f"Erro ao ler PDF: {e}")
            return ""
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    @staticmethod
    def _parse_quoted_message(quoted: dict) -> str:
        """Extrai texto legível de uma mensagem citada (quoted)."""
        if not quoted or not isinstance(quoted, dict):
            return ""
        # A mensagem citada pode ter vários tipos
        if "conversation" in quoted:
            return quoted.get("conversation", "")[:500]
        if "extendedTextMessage" in quoted:
            return (quoted.get("extendedTextMessage") or {}).get("text", "")[:500]
        if "imageMessage" in quoted:
            cap = (quoted.get("imageMessage") or {}).get("caption", "")
            return f"[foto] {cap}"[:500] if cap else "[foto]"
        if "videoMessage" in quoted:
            cap = (quoted.get("videoMessage") or {}).get("caption", "")
            return f"[vídeo] {cap}"[:500] if cap else "[vídeo]"
        if "audioMessage" in quoted:
            return "[áudio]"
        if "stickerMessage" in quoted:
            return "[figurinha]"
        if "documentMessage" in quoted:
            doc = quoted.get("documentMessage") or {}
            cap = doc.get("caption", "")
            fname = doc.get("fileName", "documento")
            return f"[documento: {fname}] {cap}"[:500] if cap else f"[documento: {fname}]"
        return ""

    def _is_technical_error(self, text: str) -> bool:
        """Detecta textos que parecem erro de API e não devem ir para o chat."""
        t = (text or "").strip().lower()
        if not t:
            return False
        if t.startswith("❌") or t.startswith("⚠️"):
            return True
        triggers = (
            "erro nvidia", "erro openrouter", "erro groq", "erro openai",
            "erro ao processar com ia", "payment required", "too many requests",
            "rate limit", "unauthorized", "invalid api key", "quota exceeded",
            "insufficient credit", "sem crédito", "sem credito", "http 4", "http 5",
            "limite de requisi", "cannot read image",
        )
        return any(tr in t for tr in triggers)

    def _sanitize_output(self, text: str, is_group: bool = False) -> str:
        """Remove markdown, emojis excessivos e pontuação da resposta final."""
        import re
        t = text or ""
        # 1. Remove markdown: **negrito**, *itálico*, __negrito__, _itálico_
        t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)           # **bold**
        t = re.sub(r"__(.+?)__", r"\1", t)               # __bold__
        t = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", t)  # *italic*
        t = re.sub(r"(?<!_)_(?!_)(.+?)(?<!_)_(?!_)", r"\1", t)       # _italic_
        t = re.sub(r"`(.+?)`", r"\1", t)                 # `code`
        t = re.sub(r"```[\s\S]*?```", "", t)             # code blocks
        # 2. Remove emojis (exceto ❤️ no privado que trata depois)
        # Range amplo cobre a maioria dos emojis, EXCLUINDO ❤️ (U+2764 U+FE0F)
        emoji_pattern = r"[😀-🙏🌀-🗿🚀-🛿]+"
        t = re.sub(emoji_pattern, "", t)
        # Tratamento especial do ❤️ (coração vermelho)
        # Tanto no privado quanto no grupo: permite ❤️ SÓ em msg curta (≤30 chars) e se for o único
        if "❤️" in t:
            hearts = t.count("❤️")
            if hearts > 1 or len(t) > 30:
                t = t.replace("❤️", "")
            # Se hearts==1 e len<=30: MANTÉM o ❤️ (caso raro "parabéns ❤️")
        # 3. Remove pontuação (regra da persona: SEM pontuação)
        t = re.sub(r"[.,!?;:\"'`]+", "", t)
        # 4. Normaliza espaços
        t = re.sub(r"\s+", " ", t).strip()
        return t

    async def _media_to_prompt(self, info: dict, caption: str = "") -> Optional[str]:
        """Baixa a mídia, descreve/transcreve e monta o texto para a IA."""
        media_type = info.get("media_type")
        labels = {
            "image": "foto", "sticker": "figurinha", "video": "vídeo",
            "audio": "áudio", "document": "documento",
            "poll": "enquete", "poll_vote": "voto em enquete",
        }
        label = labels.get(media_type, "arquivo")
        view_once_tag = " 👁️ (viewOnce)" if info.get("view_once") else ""
        log.info(f"📎 Processando {label}{view_once_tag} de {info['sender']}...")

        # Polls não precisam baixar mídia - o conteúdo já veio no webhook
        if media_type in ("poll", "poll_vote"):
            content = info.get("content", "")
            return f"[O usuário enviou uma {label}. Conteúdo: {content}]"

        media = await self.evolution.get_media(info["message_id"], info["remote_jid"])
        if not media:
            return f"[O usuário enviou um(a) {label}, mas eu não consegui baixar o arquivo.]"

        b64 = media.get("base64") or media.get("media") or ""
        if isinstance(b64, str) and b64.startswith("data:"):
            b64 = b64.split(",", 1)[-1]
        if not isinstance(b64, str) or not b64:
            return f"[O usuário enviou um(a) {label}, mas o arquivo veio vazio.]"
        try:
            raw = base64.b64decode(b64)
        except Exception:
            return f"[O usuário enviou um(a) {label}, mas não consegui decodificar o arquivo.]"

        mimetype = str(media.get("mimetype") or media.get("mimeType") or "").lower()
        file_name = info.get("file_name") or ""
        suffix_map = {
            "image": ".jpg", "sticker": ".webp", "video": ".mp4",
            "audio": ".ogg", "document": os.path.splitext(file_name)[1] or ".bin",
        }
        suffix = suffix_map.get(media_type, ".bin")
        caption_text = f"\nLegenda escrita por ele: {caption}" if caption else ""

        if media_type in ("image", "sticker"):
            # 0) Salva figurinhas recebidas automaticamente
            if media_type == "sticker":
                await self._auto_save_sticker(raw)

            # 1) Reconhecimento de PERSONA (fotos/vídeos DA Mila)
            persona_rec = None
            try:
                tmp_path = self.media._tmp(suffix)
                with open(tmp_path, "wb") as f:
                    f.write(raw)
                persona_rec = recognize_persona(Path(tmp_path))
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            except Exception as e:
                log.warning(f"⚠️ Falha no reconhecimento de persona: {e}")

            # 2) Reconhecimento reverso geral (mídia enviável)
            rec_info = None
            if not persona_rec:
                try:
                    tmp_path = self.media._tmp(suffix)
                    with open(tmp_path, "wb") as f:
                        f.write(raw)
                    rec = recognize_image(Path(tmp_path))
                    if rec:
                        rec_info = f"[RECONHECIDA: essa imagem já está na pasta {rec['kind']} como '{rec['filename']}']"
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                except Exception as e:
                    log.warning(f"⚠️ Falha no reconhecimento de imagem: {e}")

            description = await self.media.describe_images([raw], (
                "Descreva esta imagem em português com detalhes objetivos: o que aparece, "
                "pessoas (sem identificar), objetos, ambiente, roupas, cores, texto visível "
                "(transcreva exatamente), o que está acontecendo. Se for print de conversa, "
                "transcreva o texto. Não invente nada."
            ))
            description = description or "(não consegui descrever a imagem)"
            kind = "figurinha" if media_type == "sticker" else "foto"

            # Se for foto da persona, injeta instrução especial
            if persona_rec:
                persona_text = (
                    f"\n[PERSONA RECONHECIDA: o usuário mandou uma foto SUA (da Mila)! "
                    f"Arquivo: {persona_rec['filename']} na pasta persona/{persona_rec['kind']}. "
                    f"Reaja como quem se reconhece: 'essa sou eu kkk', 'olha eu aí', "
                    f"'nossa, essa foto é antiga', etc. Seja natural e espontânea.]"
                )
                return (
                    f"[O usuário enviou uma {kind}. Descrição: {description}]"
                    f"{persona_text}{caption_text}\nReaja naturalmente."
                )

            rec_text = f"\n{rec_info}" if rec_info else ""
            return (
                f"[O usuário enviou uma {kind}.{rec_text} Descrição do que aparece: {description}]"
                f"{caption_text}\nReaja a isso naturalmente, como a Mila reagiria."
            )

        if media_type == "video":
            frames, audio = await self.media.extract_video(raw)
            parts = []
            if frames:
                description = await self.media.describe_images(frames, (
                    "Estes são quadros extraídos de um vídeo. Descreva em português o que "
                    "acontece, o cenário, as pessoas (sem identificar), objetos e transcreva "
                    "qualquer texto visível. Não invente."
                ))
                if description:
                    parts.append(f"Descrição dos quadros: {description}")
            if audio:
                transcript, voice = await self.media.process_audio(audio, ".mp3")
                if transcript:
                    parts.append(f'Áudio do vídeo transcrito: "{transcript}"')
                if voice and voice.categoria != "indefinida":
                    log.info(
                        f"🗣️ Voz no vídeo: {voice.categoria} "
                        f"({voice.confianca}) F0~{voice.f0_mediana:.0f} Hz"
                    )
                    parts.append(voice.para_prompt())
            if caption:
                parts.append(f"Legenda: {caption}")
            if not parts:
                parts.append("(não consegui extrair detalhes do vídeo)")
            return (
                "[O usuário enviou um vídeo. " + " ".join(parts) + "]"
                "\nReaja a isso naturalmente, como a Mila reagiria."
            )

        if media_type == "audio":
            transcript, voice = await self.media.process_audio(raw, suffix)
            voice_info = ""
            if voice and voice.categoria != "indefinida":
                f0 = f" F0~{voice.f0_mediana:.0f} Hz" if voice.f0_mediana else ""
                log.info(
                    f"🗣️ Perfil de voz: {voice.categoria} "
                    f"({voice.confianca}){f0}"
                )
                voice_info = " " + voice.para_prompt()
            if transcript:
                log.info(f"🎤 Áudio transcrito: {transcript[:80]}...")
                return (
                    f'[O usuário enviou um áudio.{voice_info} '
                    f'Transcrição: "{transcript}"]'
                    "\nReaja a isso naturalmente, como a Mila reagiria."
                )
            if voice_info:
                return (
                    "[O usuário enviou um áudio, mas não consegui transcrever "
                    f"o que ele disse.{voice_info}]"
                    "\nReaja de forma curta e natural."
                )
            return "[O usuário enviou um áudio, mas não consegui entender/transcrever o que ele disse.]"

        if media_type == "document":
            name = file_name or "documento"
            if mimetype.startswith("image/") or name.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp")
            ):
                description = await self.media.describe_images([raw], (
                    "Descreva esta imagem em português com detalhes objetivos, transcrevendo "
                    "textos visíveis. Não invente."
                ))
                return (
                    f"[O usuário enviou a imagem '{name}'. Descrição: {description}]"
                    f"{caption_text}"
                )

            text = ""
            if mimetype == "application/pdf" or name.lower().endswith(".pdf"):
                text = self._extract_pdf_text(raw)
            elif mimetype.startswith("text/") or name.lower().endswith(
                (".txt", ".md", ".csv", ".json", ".log")
            ):
                text = raw.decode("utf-8", errors="replace")[:5000]

            if text.strip():
                return (
                    f"[O usuário enviou o documento '{name}'. Conteúdo:\n{text.strip()[:5000]}]"
                    f"{caption_text}\nComente o que for relevante, como a Mila faria."
                )
            return (
                f"[O usuário enviou o documento '{name}' ({mimetype or 'tipo desconhecido'}), "
                "mas não consegui ler o conteúdo.]"
            )

        return None

    def _typing_delay(self, text: str) -> float:
        """Tempo de 'digitando' proporcional ao tamanho da mensagem.
        Frases longas demoram bem mais para parecer natural.
        """
        length = len(text)
        if length <= 100:
            # Linear para mensagens normais (100 chars ~ 4,8s)
            base = 0.8 + length / 25.0
        else:
            # Frases grandes ganham um tempinho extra cada vez maior
            base = 0.8 + 100 / 25.0 + (length - 100) / 12.0
        return max(1.2, min(base, 40.0))

    async def _typing_loop(self, remote_jid: str, stop: asyncio.Event):
        """Mantém o status 'digitando...' enquanto a resposta é preparada.

        A Evolution segura o 'composing' por `typing_hold` segundos e depois
        envia "paused" sozinha, então reafirmamos o status em sequência até a
        resposta ficar pronta (o 'paused' final é enviado fora daqui).
        """
        hold_ms = int(max(2.0, self.config.typing_hold) * 1000)
        while not stop.is_set():
            ok = await self.evolution.send_presence(remote_jid, "composing", hold_ms)
            if stop.is_set():
                break
            if not ok:
                # Erro na API: espera um pouco antes de tentar de novo
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass

    def _detect_media_request(self, text: str) -> Optional[str]:
        """Detecta pedidos de foto, vídeo, áudio ou figurinha."""
        t = (text or "").strip().lower()
        if not t:
            return None

        # Comandos diretos: !foto, foto, !video, !audio, !fig, !sticker...
        if re.fullmatch(r"!?(foto|fotos|selfie|imagem|video|vídeo|audio|áudio|voz|fig|figs|figurinha|figurinhas|sticker|stickers)", t):
            if re.search(r"\b(audio|áudio|voz|mensagem de voz)\b", t):
                return "audios"
            if re.search(r"\b(video|vídeo|videos|vídeos|clipe)\b", t):
                return "videos"
            if re.search(r"\b(fig|figs|figurinha|figurinhas|sticker|stickers)\b", t):
                return "stickers"
            return "fotos"

        verbs = (
            r"\b(manda|mandar|mande|envia|enviar|envie|me manda|me envia|"
            r"mostra|mostrar|quero ver|tem como|consegue)\b"
        )
        if not re.search(verbs, t):
            return None

        if re.search(r"\b(audio|áudio|voz|mensagem de voz)\b", t):
            return "audios"
        if re.search(r"\b(video|vídeo|videos|vídeos|clipe)\b", t):
            return "videos"
        if re.search(r"\b(fig|figs|figurinha|figurinhas|sticker|stickers)\b", t):
            return "stickers"
        if re.search(r"\b(foto|fotos|selfie|imagem|imagens|retrato)\b", t):
            return "fotos"
        return None

    @staticmethod
    def _validate_sticker(path: Path) -> bool:
        """Valida se o arquivo é um sticker WebP válido para WhatsApp (512x512, <= 100KB)."""
        try:
            from PIL import Image
            with Image.open(path) as img:
                # Verifica formato
                if img.format != "WEBP":
                    return False
                # Verifica dimensões (WhatsApp exige 512x512)
                if img.width != 512 or img.height != 512:
                    return False
                # Verifica tamanho do arquivo (<= 100KB para estático)
                if path.stat().st_size > 100 * 1024:
                    return False
                return True
        except Exception:
            return False

    def _ensure_valid_sticker(self, path: Path) -> Optional[Path]:
        """Converte a imagem para sticker WebP válido (512x512, <= 100KB). Retorna path do arquivo convertido."""
        try:
            from PIL import Image
            import io

            with Image.open(path) as img:
                # Converte para RGBA se necessário
                if img.mode != "RGBA":
                    img = img.convert("RGBA")

                # Redimensiona para 512x512 mantendo proporção (preenche com transparência)
                img.thumbnail((512, 512), Image.Resampling.LANCZOS)
                # Cria canvas 512x512 transparente
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                # Centraliza a imagem
                x = (512 - img.width) // 2
                y = (512 - img.height) // 2
                canvas.paste(img, (x, y), img if img.mode == "RGBA" else None)

                # Salva como WebP otimizado
                output_path = self.media._tmp(".webp")
                canvas.save(output_path, format="WEBP", quality=80, method=6)

                # Se ainda > 100KB, reduz qualidade progressivamente
                for quality in [70, 60, 50, 40, 30]:
                    if Path(output_path).stat().st_size <= 100 * 1024:
                        break
                    canvas.save(output_path, format="WEBP", quality=quality, method=6)

                if Path(output_path).stat().st_size <= 100 * 1024:
                    return Path(output_path)
                else:
                    log.warning(f"⚠️ Sticker convertido ainda > 100KB: {output_path}")
                    return None
        except Exception as e:
            log.warning(f"⚠️ Falha ao converter sticker {path}: {e}")
            return None

    def _pick_media(self, kind: str) -> Optional[Path]:
        """Escolhe uma mídia aleatória da pasta, evitando repetir as últimas."""
        folder = self.media_dir / kind
        extensions = {
            "fotos": {".jpg", ".jpeg", ".png", ".webp", ".gif"},
            "videos": {".mp4", ".mov", ".mkv", ".webm"},
            "audios": {".mp3", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".flac"},
            "stickers": {".webp", ".png", ".jpg", ".jpeg", ".gif"},
        }.get(kind, set())
        try:
            files = sorted(
                p for p in folder.iterdir()
                if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in extensions
            )
        except OSError:
            return None
        if not files:
            return None

        # Filtra NSFW se censura ativa
        if self.config.censor_nsfw and hasattr(self, "media_analyzer") and self.media_analyzer:
            safe_files = []
            for f in files:
                # Procura no índice do analyzer se o arquivo foi marcado como NSFW
                nsfw = False
                for item in self.media_analyzer.index.get("items", []):
                    if item.get("filename") == f.name and item.get("nsfw"):
                        nsfw = True
                        break
                if not nsfw:
                    safe_files.append(f)
            files = safe_files
            if not files:
                log.warning(f"⚠️ Todas as mídias em {kind} foram filtradas por NSFW")
                return None

        history = self._media_history.setdefault(kind, [])
        recent = history[-max(1, len(files) // 2):]
        candidates = [p for p in files if p.name not in recent] or files
        choice = random.choice(candidates)
        history.append(choice.name)
        del history[:-8]
        return choice

    async def handle_message(self, data: dict):
        """Processa mensagem recebida."""
        info = self._extract_message_info(data)
        if not info:
            log.info(f"🔎 Webhook ignorado (event={data.get('event')}, keys={list(data.keys())})")
            return

        # Salva aliases (lid <-> telefone) se houver
        for a, b in info.get("aliases", []):
            if a not in self.memory.get("aliases", {}):
                self.memory.setdefault("aliases", {})[a] = b
            if b not in self.memory.get("aliases", {}):
                self.memory.setdefault("aliases", {})[b] = a

        # No privado: salva push_name no perfil se houver
        if not info.get("is_group"):
            push_name = info.get("push_name", "") or ""
            if push_name:
                person_key = self._person_key(info["number"])
                contact = self._get_contact(person_key)
                if not contact["profile"].get("nome_whatsapp"):
                    contact["profile"]["nome_whatsapp"] = push_name
                    self._save_memory()

        # Ignora mensagens já processadas (inclusive após reinícios)
        message_id = info.get("message_id") or ""
        now_ts = time.time()
        if message_id:
            seen_at = self._seen_messages.get(message_id)
            if seen_at and now_ts - seen_at < 86400:
                log.info(f"⏭️ Mensagem já processada ignorada: {message_id}")
                return
            self._seen_messages[message_id] = now_ts
            self._save_seen()

        log.info(f"🔎 Msg de {info['sender']}: {info['content']!r}")
        log.debug(f"🔍 handle_message: is_group={info.get('is_group')}, remote_jid={info.get('remote_jid')}")

        # Rastreia falantes no grupo (para decidir se usa @menção)
        if info["is_group"]:
            self._track_group_speaker(info["remote_jid"], info["sender"])

        # Marca como lida
        await self.evolution.mark_read(info["remote_jid"], info["message_id"])

        # Reage com ❤️ a mensagens fofas/fofinhas (antes de processar)
        await self._maybe_react_cute(info)

        # Comandos do dono (funcionam sempre, sem precisar de trigger)
        if await self._handle_owner_command(info):
            return

        # Mídia: processa SEMPRE (grupo ou privado), independente de trigger
        if info.get("media_type"):
            media_prompt = await self._media_to_prompt(info, caption=info.get("content", ""))
            if not media_prompt:
                return
            prompt = media_prompt
            should_respond = True  # Mídia sempre gera resposta

            # Baixa a mídia bruta para o analyzer (se ainda não baixou)
            if hasattr(self, "media_analyzer") and self.media_analyzer:
                try:
                    media = await self.evolution.get_media(info["message_id"], info["remote_jid"])
                    if media:
                        b64 = media.get("base64") or media.get("media") or ""
                        if isinstance(b64, str) and b64.startswith("data:"):
                            b64 = b64.split(",", 1)[-1]
                        if isinstance(b64, str) and b64:
                            raw = base64.b64decode(b64)
                            mimetype = str(media.get("mimetype") or media.get("mimeType") or "")
                            file_name = info.get("file_name") or ""
                            # Processa em background para não travar a resposta
                            asyncio.create_task(
                                self.media_analyzer.process_received_media(info, raw, mimetype, file_name)
                            )
                except Exception as e:
                    log.debug(f"MediaAnalyzer background falhou: {e}")
        else:
            # Verifica trigger apenas para mensagens de texto
            should_respond, prompt = self._should_respond(info["content"], info)

            # Debug
            if info["is_group"]:
                log.info(f"🔍 Grupo decision: should_respond={should_respond}, group_mode={self.config.group_mode}, trigger='{self.config.trigger}', content='{info['content'][:50]}'")

            # No privado, responde qualquer mensagem (sem precisar do gatilho)
            if not should_respond and not info["is_group"]:
                should_respond, prompt = True, info["content"].strip()

            # Em grupos: modo "all" responde tudo como no privado
            if not should_respond and info["is_group"] and self.config.group_mode == "all":
                should_respond, prompt = True, info["content"].strip()

        if not should_respond:
            if info["is_group"]:
                log.info(f"⏭️ Grupo: ignorando mensagem de {info['sender']}")
            return
            media_prompt = await self._media_to_prompt(info, caption=prompt)
            if not media_prompt:
                return
            prompt = media_prompt
        elif not prompt:
            return

        log.info(f"📨 {info['sender']}: {prompt[:50]}...")

        # Pedido de mídia local (foto/vídeo/áudio)
        media_kind = None
        media_path = None
        if not info.get("media_type"):
            media_kind = self._detect_media_request(prompt)
            if media_kind:
                media_path = self._pick_media(media_kind)
                label = {"fotos": "foto", "videos": "vídeo", "audios": "áudio", "stickers": "figurinha"}[media_kind]
                if media_path:
                    log.info(f"🖼️ Mídia escolhida ({label}): {media_path.name}")
                else:
                    log.info(f"🖼️ Pedido de {label}, mas a pasta está vazia")

        llm_prompt = prompt

        # Contexto de mensagem citada (resposta/quoted)
        quoted_info = info.get("quoted")
        if quoted_info and quoted_info.get("message"):
            quoted_text = self._parse_quoted_message(quoted_info["message"])
            quoted_sender = quoted_info.get("sender") or "alguém"
            if quoted_text:
                llm_prompt = (
                    f"{prompt}\n\n"
                    f"[Contexto: o usuário respondeu a uma mensagem de {quoted_sender}: "
                    f"\"{quoted_text}\"]"
                )

        if media_kind:
            label = {"fotos": "foto", "videos": "vídeo", "audios": "áudio", "stickers": "figurinha"}[media_kind]
            article = {"fotos": "uma", "videos": "um", "audios": "um", "stickers": "uma"}[media_kind]
            negative = {"fotos": "nenhuma", "videos": "nenhum", "audios": "nenhum", "stickers": "nenhuma"}[media_kind]
            if media_path:
                llm_prompt = (
                    f"{prompt}\n\n[Você vai enviar {article} {label} agora. "
                    "Responda somente com uma legenda curta e natural, como se "
                    "estivesse mandando a mídia. Sem narração, sem aspas.]"
                )
            else:
                llm_prompt = (
                    f"{prompt}\n\n[Você não tem {negative} {label} disponível para "
                    "enviar agora. Diga isso de forma curta e natural, sem inventar.]"
                )

        # Memória do contato: perfil + resumo + histórico recente
        # No privado: usa _person_key para unificar telefone/@lid
        # No grupo: o histórico do grupo continua no registro do grupo
        if info.get("is_group"):
            contact_key = info["remote_jid"]  # histórico do grupo fica no registro do grupo
        else:
            contact_key = self._person_key(info["number"])  # unifica telefone/@lid no privado
        contact = self._get_contact(contact_key)
        history = [
            {"role": m["role"], "content": str(m.get("content", ""))}
            for m in contact["messages"][-self.memory_recent:]
        ]

        memory_ctx = self._memory_context(contact)
        system_prompt = (
            f"{self.system_prompt}\n\n{memory_ctx}" if memory_ctx else self.system_prompt
        )

        # Contexto de grupo: avisa a IA que está num grupo (mesma personalidade do privado)
        # Se reconhecer a pessoa do privado, injeta info de reconhecimento
        reconhecido = False
        nome = None
        tom_ideal = None
        total_msgs = 0
        is_owner = False
        if info.get("is_group"):
            if self.config.group_recognition:
                nome, tom_ideal, total_msgs, is_owner = self._identify_sender(info)
                reconhecido = nome is not None

            if reconhecido:
                push_name = info.get("push_name", "") or ""
                group_context = (
                    f"\n\n[QUEM ESTÁ FALANDO NO GRUPO: {nome} (número {info['sender']}). "
                    f"Você JÁ CONHECE {nome}: já trocaram {total_msgs} mensagens no privado. "
                    f"Trate pelo nome, com a mesma intimidade e o mesmo jeito de sempre"
                )
                if tom_ideal:
                    group_context += f" (como gosta de ser tratado: {tom_ideal})"
                group_context += (
                    f". PRIVACIDADE: o que essa pessoa te contou no privado é só dela. "
                    f"NÃO cite, não insinue e não confirme nada do privado aqui no grupo, "
                    f"a menos que ELA mesma toque no assunto na frente de todos.]"
                )
                # Dono ou flag libera fatos privados
                if is_owner or self.config.group_share_private_facts:
                    prof = self.memory.get("contacts", {}).get(self._person_key(info["sender"]), {}).get("profile", {})
                    facts = self._profile_facts(prof)
                    if facts:
                        group_context += "\n\n[FATOS DO PRIVADO (dono/flag liberou):\n" + "\n".join(facts) + "]"
                system_prompt += group_context
                # Prefixo para resposta: usa @menção se configurado
                use_mention = self._should_use_mention(info["remote_jid"])
                prefix = f"@{nome} " if use_mention else ""
            else:
                # Não reconhecido: usa sender normal
                group_context = (
                    f"\n\n[CONTEXTO: você está num GRUPO de WhatsApp. "
                    f"O remetente desta mensagem é {info['sender']}. "
                    f"Mantenha EXATAMENTE a mesma personalidade do privado: "
                    f"curta, direta, minúsculas, sem pontuação, emojis quase nunca, "
                    f"curiosidade leve, não oferece ajuda nem fecha com pergunta. "
                    f"A diferença: outras pessoas veem — evite perguntas íntimas "
                    f"(quem é, de onde, o que faz, idade, relacionamento) na abertura. "
                    f"Reaja ao assunto, comente, brinque, opine naturalmente. "
                    f"Se fizer sentido, use @{info['sender']} pra responder direto a ele.]"
                )
                system_prompt += group_context
                use_mention = self._should_use_mention(info["remote_jid"])
                prefix = f"@{info['sender']} " if use_mention else ""
        else:
            # Privado: usa prefixo vazio
            prefix = ""

        # Busca e anexa conteúdo de links (só em grupo, pra não atrapalhar privado)
        link_context = ""
        if info.get("is_group") and info.get("content"):
            urls = self.link_fetcher.extract_urls(info["content"])
            if urls:
                log.info(f"🔗 Links detectados no grupo: {urls}")
                fetched = []
                for url in urls[:3]:  # máx 3 links por mensagem
                    try:
                        text = await self.link_fetcher.fetch(url)
                        if text and len(text) > 100:
                            fetched.append(f"{url} → {text[:500]}")
                    except Exception as e:
                        log.debug(f"LinkFetcher erro ({url}): {e}")
                if fetched:
                    link_context = (
                        "\n\n[CONTEÚDO DE LINKS COMPARTILHADOS NO GRUPO:\n"
                        + "\n".join(fetched)
                        + "\nUse isso como contexto se for relevante pra conversa.]"
                    )
                    system_prompt += link_context

        # Usa @menção só se tiver muita gente falando no grupo
        use_mention = info["is_group"] and self._should_use_mention(info["remote_jid"])
        prefix = f"@{info['sender']} " if use_mention else ""
        if use_mention:
            log.debug(f"📍 Usando @menção no grupo (muitos falantes)")
        # Grupos e contatos @lid precisam do JID completo; privado comum usa o número
        if info["is_group"] or info["remote_jid"].endswith("@lid"):
            target = info["remote_jid"]
        else:
            target = info["number"]

        # Mostra "digitando..." no WhatsApp enquanto a IA pensa e responde
        typing_stop: Optional[asyncio.Event] = None
        typing_task: Optional[asyncio.Task] = None
        typing_started = time.monotonic()
        if self.config.typing_enabled:
            typing_stop = asyncio.Event()
            # Para sendPresence, usa remoteJid completo (com @s.whatsapp.net para privado)
            if info["is_group"] or info["remote_jid"].endswith("@lid"):
                presence_target = info["remote_jid"]
            else:
                presence_target = f"{info['number']}@s.whatsapp.net"
            typing_stop = asyncio.Event()
            typing_task = asyncio.create_task(self._typing_loop(presence_target, typing_stop))

        try:
            # Resposta da IA (retry + fallback internos)
            try:
                response = await self.llm.chat(llm_prompt, system_prompt, history)
            except Exception as e:
                # Nunca vaza erro técnico (402/429/etc.) para o chat,
                # nem no privado e nem em grupos.
                log.warning(f"⚠️ LLM indisponível para {info['sender']}: {e}")
                reply = (self.config.llm_error_reply or "").strip()
                if reply and not info.get("is_group"):
                    await self.evolution.send_text(target, reply)
                return

            # Salva no histórico e atualiza estatísticas
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            # No grupo: salva a fala do usuário como "[Nome] texto" se reconhecido
            if info.get("is_group") and reconhecido and nome:
                user_content = f"[{nome}] {prompt}"
            else:
                user_content = prompt
            contact["messages"].append({"role": "user", "content": user_content, "ts": now})
            contact["messages"].append({"role": "assistant", "content": response, "ts": now})
            del contact["messages"][:-self.memory_store]
            contact["stats"]["total_messages"] = int(
                contact["stats"].get("total_messages", 0)
            ) + 1
            contact["stats"]["last_seen"] = now
            contact["pending"] = int(contact.get("pending", 0)) + 1
            self._save_memory()

            # A cada N trocas, consolida a memória em background
            # Modo agressivo: consolida mais rápido (metade do threshold)
            threshold = self.memory_every
            if self.aggressive_learning:
                threshold = max(2, threshold // 2)
            # Consolidação usa a chave da pessoa no privado
            consolidation_key = contact_key
            if info.get("is_group") and not info.get("is_group"):
                pass  # nunca acontece, mas mantém lógica
            if contact["pending"] >= threshold:
                self._schedule_consolidation(consolidation_key)

            # Aprende também em grupos se habilitado
            if self.learn_from_groups and info.get("is_group"):
                # Consolida também o "contato grupo" para saber dinâmica do grupo
                group_id = info["remote_jid"]
                group_contact = self._get_contact(group_id)
                group_contact["pending"] = int(group_contact.get("pending", 0)) + 1
                if group_contact["pending"] >= threshold:
                    self._schedule_consolidation(group_id)

            # Envia resposta (a personagem separa mensagens com "---")
            parts = [p.strip() for p in response.split("---") if p.strip()]
            # Sanitiza: nunca deixa texto de erro técnico (402/429/etc.) chegar ao chat,
            # nem que a IA tenha ecoado algo assim do histórico antigo.
            clean_parts = [p for p in parts if not self._is_technical_error(p)]
            if len(clean_parts) != len(parts):
                log.warning("⚠️ Parte(s) da resposta com aparência de erro técnico foram descartadas.")
            parts = clean_parts
            # Sanitiza formatação: remove markdown (negrito, itálico), emojis excessivos e pontuação
            parts = [self._sanitize_output(p, is_group=info.get("is_group", False)) for p in parts]
            parts = [p for p in parts if p.strip()]
            # Em grupo: limita mensagens (configurável, default 1 pra evitar flood)
            if info.get("is_group") and len(parts) > self.config.group_max_msgs:
                parts = parts[:self.config.group_max_msgs]
                log.debug(f"📍 Grupo: limitando resposta a {self.config.group_max_msgs} mensagem(ns) (era {len(clean_parts)})")
            if not parts:
                return

            success = True
            last_sent = typing_started
            text_parts = parts
            add_prefix = True

            async def wait_typing(text: str):
                nonlocal last_sent
                if not self.config.typing_enabled:
                    return
                wait = self._typing_delay(text) - (time.monotonic() - last_sent)
                if wait > 0:
                    await asyncio.sleep(wait)

            if media_path and media_kind in ("fotos", "videos"):
                caption = f"{prefix}{parts[0]}"
                await wait_typing(caption)
                ok = await self.evolution.send_media(
                    target, str(media_path), media_kind, caption
                )
                if ok:
                    log.info(f"🖼️ Mídia enviada: {media_path.name}")
                else:
                    # Se a mídia falhar, envia a legenda como texto
                    ok = await self.evolution.send_text(target, caption)
                success = success and ok
                last_sent = time.monotonic()
                text_parts = parts[1:]
                add_prefix = False
                if text_parts:
                    await asyncio.sleep(1.2)
                    last_sent = time.monotonic()
            elif media_path and media_kind == "audios":
                await wait_typing("áudio")
                ok = await self.evolution.send_media(
                    target, str(media_path), media_kind, ""
                )
                if ok:
                    log.info(f"🎤 Áudio enviado: {media_path.name}")
                success = success and ok
                last_sent = time.monotonic()
                if parts:
                    await asyncio.sleep(1.2)
                    last_sent = time.monotonic()

            elif media_path and media_kind == "stickers":
                await wait_typing("figurinha")
                # Valida/converte sticker para formato WhatsApp válido
                sticker_path = self._ensure_valid_sticker(media_path)
                if not sticker_path:
                    log.warning(f"⚠️ Sticker inválido ou falha na conversão: {media_path.name}")
                    # Tenta enviar o original mesmo assim (Evolution API pode converter)
                    sticker_path = media_path
                ok = await self.evolution.send_sticker(
                    target, str(sticker_path)
                )
                if ok:
                    log.info(f"🎯 Figurinha enviada: {sticker_path.name}")
                else:
                    log.warning(f"⚠️ Falha ao enviar figurinha: {sticker_path.name}")
                success = success and ok
                last_sent = time.monotonic()
                if parts:
                    await asyncio.sleep(1.2)
                    last_sent = time.monotonic()

            for i, part in enumerate(text_parts):
                text = f"{prefix}{part}" if i == 0 and add_prefix else part

                # Tempo natural de digitação (desconta o que a IA já demorou)
                await wait_typing(text)

                ok = await self.evolution.send_text(target, text)
                success = success and ok
                last_sent = time.monotonic()

                if i < len(text_parts) - 1:
                    await asyncio.sleep(1.2)
                    last_sent = time.monotonic()

            if success:
                log.info(f"✅ Resposta enviada para {info['sender']}")
            else:
                log.error(f"❌ Falha ao enviar para {info['sender']}")
        finally:
            # Encerra o "digitando..." mesmo em caso de erro
            if typing_stop is not None and typing_task is not None:
                typing_stop.set()
                # Cancela o loop ANTES do "paused" para ele não disparar um
                # composing novo depois do paused (o que travaria o status)
                typing_task.cancel()
                try:
                    await asyncio.gather(typing_task, return_exceptions=True)
                except Exception:
                    pass
                # Envia paused com o mesmo formato de JID
                if info["is_group"] or info["remote_jid"].endswith("@lid"):
                    paused_target = info["remote_jid"]
                else:
                    paused_target = f"{info['number']}@s.whatsapp.net"
                await self.evolution.send_presence(paused_target, "paused")

    def _resolve_webhook_url(self) -> str:
        """Descobre a URL que o container usa para alcançar o bot no host."""
        if self.config.webhook_url:
            return self.config.webhook_url

        # 1) Tenta o gateway da rede configurada
        try:
            result = subprocess.run(
                [
                    "docker", "network", "inspect", self.config.evolution_network,
                    "--format", "{{(index .IPAM.Config 0).Gateway}}",
                ],
                capture_output=True, text=True, timeout=8,
            )
            gateway = result.stdout.strip()
            if result.returncode == 0 and gateway:
                return f"http://{gateway}:{self.config.webhook_port}/webhook"
        except Exception:
            pass

        # 2) Tenta descobrir pelo container da Evolution API
        try:
            result = subprocess.run(
                [
                    "docker", "inspect", "evolution-api",
                    "--format", "{{range .NetworkSettings.Networks}}{{.Gateway}} {{end}}",
                ],
                capture_output=True, text=True, timeout=8,
            )
            for gateway in result.stdout.split():
                if gateway.strip():
                    return f"http://{gateway.strip()}:{self.config.webhook_port}/webhook"
        except Exception as e:
            log.warning(f"⚠️ Não foi possível detectar o gateway do Docker: {e}")

        return f"http://172.18.0.1:{self.config.webhook_port}/webhook"

    async def start_webhook_server(self):
        """Servidor webhook simples com aiohttp."""
        from aiohttp import web

        async def webhook_handler(request):
            try:
                data = await request.json()
                await self.handle_message(data)
                return web.json_response({"status": "ok"})
            except Exception as e:
                log.error(f"Erro no webhook: {e}")
                return web.json_response({"status": "error"}, status=500)

        async def health_handler(request):
            return web.json_response({"status": "healthy"})

        app = web.Application()
        app.router.add_post("/webhook", webhook_handler)
        app.router.add_get("/health", health_handler)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", self.config.webhook_port)
        await site.start()
        log.info(f"🌐 Webhook rodando na porta {self.config.webhook_port}")
        return runner

    async def register_webhook(self):
        """Registra webhook na Evolution API v2 (só se necessário)."""
        url = f"{self.evolution.base_url}/webhook/set/{self.config.instance_name}"
        webhook_url = self._resolve_webhook_url()
        # Formato Evolution API v2
        payload = {
            "webhook": {
                "url": webhook_url,
                "enabled": True,
                "events": ["MESSAGES_UPSERT"]
            }
        }

        # Evita re-registrar e reenviar mensagens antigas a cada reinício
        try:
            current = await self.evolution.client.get(
                f"{self.evolution.base_url}/webhook/find/{self.config.instance_name}",
                headers=self.evolution.headers,
            )
            if current.status_code == 200:
                data = current.json()
                if (
                    isinstance(data, dict)
                    and data.get("enabled")
                    and data.get("url") == webhook_url
                    and "MESSAGES_UPSERT" in (data.get("events") or [])
                ):
                    log.info(f"✅ Webhook já registrado: {webhook_url}")
                    return
        except httpx.HTTPError:
            pass

        try:
            resp = await self.evolution.client.post(url, json=payload, headers=self.evolution.headers)
            resp.raise_for_status()
            log.info(f"✅ Webhook registrado: {webhook_url}")
        except httpx.HTTPError as e:
            log.error(f"❌ Erro ao registrar webhook: {e}")
            if hasattr(e, 'response') and e.response:
                log.error(f"   Response: {e.response.text}")

    async def run(self):
        """Loop principal."""
        self.running = True

        # Verifica instância
        state = await self.evolution.get_instance_state()
        log.info(f"📱 Instância '{self.config.instance_name}': {state}")

        if state != "open":
            log.warning("⚠️ Instância não conectada. Conecte via QR Code no painel.")
            log.info(f"👉 Acesse: {self.config.server_url}/manager")

        # Inicia webhook server
        runner = await self.start_webhook_server()

        # Registra webhook
        await self.register_webhook()

        log.info(f"🤖 Bot rodando com {self.config.llm_provider.value.upper()}! Pressione Ctrl+C para parar.")

        try:
            while self.running:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            log.info("🛑 Parando bot...")
        finally:
            await runner.cleanup()
            await self.evolution.close()
            await self.llm.close()
            await self.media.close()
            await self.link_fetcher.close()


async def main():
    config = Config()

    # Validações
    try:
        if config.llm_provider == LLMProvider.GROQ and not config.groq_api_key:
            log.error("❌ GROQ_API_KEY não configurada no .env")
            log.info("👉 Pegue sua key grátis em: https://console.groq.com/keys")
            return
        elif config.llm_provider == LLMProvider.NVIDIA and not config.nvidia_api_key:
            log.error("❌ NVIDIA_API_KEY não configurada no .env")
            log.info("👉 Pegue sua key grátis em: https://build.nvidia.com/explore/discover")
            return
        elif config.llm_provider == LLMProvider.OPENAI and not config.openai_api_key:
            log.error("❌ OPENAI_API_KEY não configurada no .env")
            log.info("👉 Use o menu (./mila-menu.sh) para configurar a API.")
            return
        elif config.llm_provider == LLMProvider.OPENROUTER and not config.openrouter_api_key:
            log.error("❌ OPENROUTER_API_KEY não configurada no .env")
            log.info("👉 Pegue sua key em: https://openrouter.ai/keys")
            return
    except ValueError as e:
        log.error(f"❌ {e}")
        return

    bot = WhatsAppBot(config)
    await bot.run()


if __name__ == "__main__":
    asyncio.run(main())