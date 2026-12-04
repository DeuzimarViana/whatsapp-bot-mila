"""
Índice local de imagens para reconhecimento reverso.
Usa perceptual hash (dHash) para encontrar imagens similares/iguais.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

INDEX_FILE = Path("midia/index.json")
MEDIA_DIR = Path("midia")
PHASH_SIZE = 16  # 16x16 = 256 bits
THRESHOLD = 8    # distância de Hamming máxima para considerar "mesma" imagem


@dataclass
class ImageEntry:
    path: str
    phash: str  # hex string 64 chars (256 bits)
    size: int
    mtime: float


class ImageIndex:
    """Índice de imagens locais com busca por similaridade perceptual."""

    def __init__(self, media_dir: Path = MEDIA_DIR, index_file: Path = INDEX_FILE):
        self.media_dir = media_dir
        self.index_file = index_file
        self._entries: list[ImageEntry] = []
        self._lock = threading.Lock()
        self._loaded = False

    def _compute_phash(self, img_path: Path) -> Optional[str]:
        """Calcula dHash (difference hash) da imagem via ffmpeg."""
        try:
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-i", str(img_path),
                "-vf", f"scale=17:16:flags=lanczos,format=gray",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ]
            result = subprocess.run(cmd, capture_output=True, timeout=10)
            if result.returncode != 0 or len(result.stdout) != 17 * 16:
                return None

            pixels = result.stdout
            bits = []
            for y in range(16):
                row_start = y * 17
                for x in range(16):
                    left = pixels[row_start + x]
                    right = pixels[row_start + x + 1]
                    bits.append("1" if left > right else "0")

            phash = "".join(
                f"{int(''.join(bits[i:i+4]), 2):x}" for i in range(0, 256, 4)
            )
            return phash
        except Exception:
            return None

    def _hamming(self, a: str, b: str) -> int:
        """Distância de Hamming entre dois hashes hex."""
        if len(a) != len(b):
            return 999
        return sum(bin(int(x, 16) ^ int(y, 16)).count("1") for x, y in zip(a, b))

    def load(self) -> int:
        """Carrega índice do disco."""
        with self._lock:
            if self._loaded:
                return len(self._entries)
            if not self.index_file.exists():
                self._entries = []
                self._loaded = True
                return 0
            try:
                with open(self.index_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._entries = [ImageEntry(**e) for e in data.get("entries", [])]
                self._loaded = True
                return len(self._entries)
            except Exception:
                self._entries = []
                self._loaded = True
                return 0

    def save(self) -> bool:
        """Salva índice no disco (atômico)."""
        with self._lock:
            try:
                tmp = self.index_file.with_suffix(".tmp")
                data = {"version": 1, "entries": [asdict(e) for e in self._entries]}
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                os.replace(tmp, self.index_file)
                return True
            except Exception:
                return False

    def scan(self, force: bool = False) -> tuple[int, int]:
        """Escaneia pastas de mídia e atualiza índice.
        Returns: (novos, atualizados)"""
        self.load()
        exts = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tiff"}
        novos = 0
        atualizados = 0

        for kind in ("fotos", "videos", "audios"):
            pasta = self.media_dir / kind
            if not pasta.exists():
                continue
            for img_path in pasta.iterdir():
                if not img_path.is_file() or img_path.suffix.lower() not in exts:
                    continue
                if img_path.name == ".gitkeep":
                    continue

                stat = img_path.stat()
                existente = next((e for e in self._entries if e.path == str(img_path)), None)
                if existente and not force and abs(existente.mtime - stat.st_mtime) < 0.5:
                    continue

                phash = self._compute_phash(img_path)
                if not phash:
                    continue

                entry = ImageEntry(
                    path=str(img_path),
                    phash=phash,
                    size=stat.st_size,
                    mtime=stat.st_mtime,
                )
                if existente:
                    self._entries = [e for e in self._entries if e.path != str(img_path)]
                    self._entries.append(entry)
                    atualizados += 1
                else:
                    self._entries.append(entry)
                    novos += 1

        if novos or atualizados:
            self.save()
        return novos, atualizados

    def find_similar(self, img_path: Path, threshold: int = THRESHOLD) -> Optional[ImageEntry]:
        """Encontra a imagem mais similar no índice."""
        self.load()
        phash = self._compute_phash(img_path)
        if not phash:
            return None

        melhor = None
        melhor_dist = threshold + 1
        for entry in self._entries:
            dist = self._hamming(phash, entry.phash)
            if dist < melhor_dist:
                melhor_dist = dist
                melhor = entry
        if melhor and melhor_dist <= threshold:
            return melhor
        return None

    def find_by_phash(self, phash: str, threshold: int = THRESHOLD) -> list[ImageEntry]:
        """Busca por hash perceptual (para uso futuro)."""
        self.load()
        resultados = []
        for entry in self._entries:
            if self._hamming(phash, entry.phash) <= threshold:
                resultados.append(entry)
        return resultados

    def stats(self) -> dict:
        self.load()
        por_pasta = {}
        for e in self._entries:
            pasta = Path(e.path).parent.name
            por_pasta[pasta] = por_pasta.get(pasta, 0) + 1
        return {
            "total": len(self._entries),
            "por_pasta": por_pasta,
            "arquivo_indice": str(self.index_file),
        }


# Instância global singleton
_image_index: Optional[ImageIndex] = None
_index_lock = threading.Lock()


def get_image_index() -> ImageIndex:
    global _image_index
    with _index_lock:
        if _image_index is None:
            _image_index = ImageIndex()
        return _image_index


def scan_media_index(force: bool = False) -> tuple[int, int]:
    """Função conveniente para escanear o índice."""
    return get_image_index().scan(force=force)


def recognize_image(img_path: Path) -> Optional[dict]:
    """Reconhece uma imagem contra o índice local.
    Returns dict com info da imagem encontrada ou None."""
    idx = get_image_index()
    match = idx.find_similar(img_path)
    if not match:
        return None
    return {
        "path": match.path,
        "kind": Path(match.path).parent.name,
        "filename": Path(match.path).name,
        "size": match.size,
    }
