# 📤 Mídia da Mila

Coloque aqui os arquivos que a Mila pode enviar pelo WhatsApp.

```text
midia/
├── fotos/    jpg, jpeg, png, webp, gif
├── videos/   mp4, mov, mkv, webm
└── audios/   mp3, ogg, opus, m4a, aac, wav, flac
```

## Como usar

1. Copie os arquivos para a pasta correspondente (ou use o menu: `./mila-menu.sh` → 4).
2. No WhatsApp, peça:
   - `!foto` ou "me manda uma foto"
   - `!video` ou "manda um vídeo"
   - `!audio` ou "me manda um áudio"
3. Em grupos, use o gatilho: `!mila foto`, `!mila video`, `!mila audio`.

A Mila escolhe um arquivo aleatório, evitando repetir os últimos enviados, e usa
a persona para escrever uma legenda curta.

## Limites

- Tamanho máximo por arquivo: **16 MB** (limite do WhatsApp).
- Áudios são enviados como mensagem de voz quando possível.
- O conteúdo fica **fora do Git** (apenas esta pasta e os `.gitkeep` são versionados).
- Use apenas arquivos que você tem direito de compartilhar.
