"""
Análise local de voz para estimar o perfil provável do falante.

Não usa modelos pesados: mede a frequência fundamental (F0) com o algoritmo
YIN e algumas características espectrais. Serve como apoio para a persona —
nunca como identificação biométrica. A classificação é aproximada e sempre
traz um nível de confiança.
"""

from __future__ import annotations

import math
import wave
from dataclasses import dataclass
from typing import Optional

import numpy as np

SAMPLE_RATE = 16000
FRAME_MS = 50
HOP_MS = 25
F0_MIN = 60.0
F0_MAX = 500.0
MIN_VOICED_FRAMES = 6


@dataclass
class VoiceProfile:
    """Resultado aproximado da análise de voz."""

    categoria: str
    confianca: str
    f0_mediana: Optional[float] = None
    f0_min: Optional[float] = None
    f0_max: Optional[float] = None
    centroide: Optional[float] = None
    frames: int = 0
    child_safe: bool = False

    def resumo(self) -> str:
        if self.categoria == "indefinida" or not self.f0_mediana:
            return "perfil de voz indefinido (pouca fala clara)"
        return (
            f"{self.categoria} "
            f"(F0 mediana ~{self.f0_mediana:.0f} Hz, confiança {self.confianca})"
        )

    def para_prompt(self) -> str:
        """Frase curta para injetar no contexto da IA."""
        texto = f"Perfil provável da voz: {self.resumo()}."
        if self.child_safe:
            texto += (
                " A voz pode ser de criança/adolescente: responda de forma simples, "
                "gentil e adequada à idade, sem flerte, sem pedir fotos, dados "
                "pessoais, escola ou encontros, e incentive falar com um adulto "
                "de confiança."
            )
        return texto


def _read_wav(path: str) -> Optional[np.ndarray]:
    """Lê um WAV PCM 16-bit mono e devolve float32 em [-1, 1]."""
    try:
        with wave.open(path, "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                return None
            rate = wf.getframerate()
            if rate != SAMPLE_RATE:
                return None
            raw = wf.readframes(wf.getnframes())
    except (OSError, wave.Error):
        return None

    if not raw:
        return None
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return pcm if pcm.size else None


def _frame_signal(pcm: np.ndarray) -> tuple[np.ndarray, int]:
    frame_len = int(SAMPLE_RATE * FRAME_MS / 1000)
    hop = int(SAMPLE_RATE * HOP_MS / 1000)
    if pcm.size < frame_len:
        return np.empty((0, frame_len), dtype=np.float32), hop
    count = 1 + (pcm.size - frame_len) // hop
    shape = (count, frame_len)
    strides = (pcm.strides[0] * hop, pcm.strides[0])
    frames = np.lib.stride_tricks.as_strided(pcm, shape=shape, strides=strides)
    return frames.astype(np.float32, copy=True), hop


def _yin_pitch(frame: np.ndarray) -> Optional[float]:
    """Estimativa de F0 por YIN (diferença normalizada acumulada)."""
    x = frame.astype(np.float64)
    x -= x.mean()
    if not np.any(x):
        return None

    n = x.size
    tau_min = max(2, int(SAMPLE_RATE / F0_MAX))
    tau_max = min(int(SAMPLE_RATE / F0_MIN), n // 2)
    if tau_max <= tau_min + 2:
        return None

    # Autocorrelação linear via FFT (zero-padding para evitar circularidade)
    nfft = 1 << (2 * n - 1).bit_length()
    spec = np.fft.rfft(x, nfft)
    corr = np.fft.irfft(spec * np.conj(spec), nfft)[:n]

    # Diferença d(tau) para tau = 1..tau_max usando janela fixa
    w = n - tau_max
    cum = np.concatenate(([0.0], np.cumsum(x * x)))
    taus = np.arange(1, tau_max + 1)
    e0 = cum[w]
    e_tau = cum[taus + w] - cum[taus]
    diff = e0 + e_tau - 2.0 * corr[taus]
    diff = np.maximum(diff, 0.0)

    # CMND (cumulative mean normalized difference)
    cmnd = np.ones_like(diff)
    running = np.cumsum(diff[1:])
    cmnd[1:] = diff[1:] * np.arange(2, diff.size + 1) / np.maximum(running, 1e-12)

    start = tau_min - 1
    if start >= cmnd.size - 1:
        return None

    # Primeiro mínimo local abaixo do limiar; senão, mínimo global
    limite = 0.22
    escolhido = None
    for i in range(max(1, start), cmnd.size - 1):
        if cmnd[i] < limite and cmnd[i] <= cmnd[i - 1] and cmnd[i] <= cmnd[i + 1]:
            escolhido = i
            break
    if escolhido is None:
        escolhido = int(np.argmin(cmnd[start:])) + start
        if cmnd[escolhido] > 0.50:
            return None

    # Interpolação parabólica para maior precisão
    i = escolhido
    if 0 < i < cmnd.size - 1:
        a, b, c = cmnd[i - 1], cmnd[i], cmnd[i + 1]
        denom = a - 2.0 * b + c
        shift = 0.5 * (a - c) / denom if abs(denom) > 1e-9 else 0.0
        shift = float(np.clip(shift, -0.5, 0.5))
    else:
        shift = 0.0

    tau = taus[i] + shift
    if tau <= 0:
        return None
    f0 = SAMPLE_RATE / tau
    if not (F0_MIN <= f0 <= F0_MAX):
        return None
    return float(f0)


def _spectral_centroid(frame: np.ndarray) -> Optional[float]:
    x = frame.astype(np.float64)
    x -= x.mean()
    if not np.any(x):
        return None
    janela = np.hanning(x.size)
    mag = np.abs(np.fft.rfft(x * janela))
    total = mag.sum()
    if total <= 1e-12:
        return None
    freqs = np.fft.rfftfreq(x.size, 1.0 / SAMPLE_RATE)
    return float((mag * freqs).sum() / total)


def _filtrar_outliers(valores: list[float]) -> list[float]:
    """Remove estimativas de oitava errada (F0 dobrada/metade)."""
    if len(valores) < 4:
        return valores
    arr = np.asarray(valores, dtype=np.float64)
    mediana = float(np.median(arr))
    desvio = float(np.median(np.abs(arr - mediana)))
    limite = max(18.0, 2.5 * desvio)
    filtrados = [v for v in valores if abs(v - mediana) <= limite]
    return filtrados or valores


def _classificar(f0s: list[float], centroide: Optional[float]) -> tuple[str, str, bool]:
    if len(f0s) < MIN_VOICED_FRAMES:
        return "indefinida", "baixa", False

    arr = np.asarray(f0s, dtype=np.float64)
    mediana = float(np.median(arr))
    p10, p90 = np.percentile(arr, [10, 90])
    dispersao = float((p90 - p10) / max(mediana, 1.0))

    # Faixas aproximadas para português brasileiro. Há sobreposição natural
    # entre voz feminina adulta e infantil; nessa zona usamos cautela.
    if mediana < 150:
        conf = "alta" if len(f0s) >= 18 and mediana < 140 else "média"
        return "homem adulto", conf, False

    if mediana < 165:
        return "homem adulto", "baixa", False

    if mediana < 235:
        conf = "alta" if 170 <= mediana <= 225 and dispersao < 0.35 else "média"
        return "mulher adulta", conf, False

    if mediana < 255:
        return "mulher adulta ou criança", "baixa", True

    if mediana < 285:
        # Muito agudo + variação grande favorece criança, mas não é certeza.
        conf = "média" if dispersao >= 0.18 else "baixa"
        return "criança", conf, True

    return "criança", "alta", True


def analyze_pcm(pcm: np.ndarray) -> VoiceProfile:
    """Analisa amostras mono 16 kHz e devolve o perfil provável."""
    if pcm is None or pcm.size == 0:
        return VoiceProfile("indefinida", "baixa")

    # Limita a 25 s para manter a análise rápida
    max_samples = SAMPLE_RATE * 25
    if pcm.size > max_samples:
        pcm = pcm[:max_samples]

    frames, _ = _frame_signal(pcm)
    if frames.size == 0:
        return VoiceProfile("indefinida", "baixa")

    energias = np.sqrt(np.mean(frames * frames, axis=1))
    piso = float(np.percentile(energias, 20))
    pico = float(np.percentile(energias, 95))
    # Em áudio contínuo o "piso" pode ser alto; nunca deixe o limiar acima
    # de uma fração do pico, senão nenhum quadro é analisado.
    limiar = max(0.0035, piso * 2.0)
    limiar = min(limiar, max(0.0035, pico * 0.35))
    ativos = np.where(energias >= limiar)[0]

    # Analisa no máximo ~400 quadros, distribuídos por todo o áudio
    if ativos.size > 400:
        ativos = ativos[np.linspace(0, ativos.size - 1, 400).astype(int)]

    f0s: list[float] = []
    centroides: list[float] = []
    for idx in ativos:
        frame = frames[idx]
        f0 = _yin_pitch(frame)
        if f0 is None:
            continue
        f0s.append(f0)
        centroide = _spectral_centroid(frame)
        if centroide is not None:
            centroides.append(centroide)

    f0s = _filtrar_outliers(f0s)
    categoria, confianca, child_safe = _classificar(f0s, None)

    if not f0s:
        return VoiceProfile("indefinida", "baixa", frames=len(ativos))

    arr = np.asarray(f0s, dtype=np.float64)
    return VoiceProfile(
        categoria=categoria,
        confianca=confianca,
        f0_mediana=float(np.median(arr)),
        f0_min=float(np.percentile(arr, 10)),
        f0_max=float(np.percentile(arr, 90)),
        centroide=float(np.median(centroides)) if centroides else None,
        frames=len(f0s),
        child_safe=child_safe,
    )


def analyze_wav_file(path: str) -> VoiceProfile:
    pcm = _read_wav(path)
    if pcm is None:
        return VoiceProfile("indefinida", "baixa")
    return analyze_pcm(pcm)
