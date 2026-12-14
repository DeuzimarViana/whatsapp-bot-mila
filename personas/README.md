# 🎭 Personalidades da Mila

Cada arquivo `.txt` ou `.md` desta pasta é um **prompt de personalidade** que pode
substituir o prompt embutido da Mila. Use o menu para criar, editar e ativar:

```bash
./mila-menu.sh
# 3 · Personalidades
```

## Como funciona

- O menu grava `PERSONA_FILE=personas/seu-arquivo.txt` no `.env`.
- Se `PERSONA_FILE` estiver vazio, o bot usa a **Mila padrão** (prompt embutido no `bot.py`).
- A persona escolhida é carregada quando o bot inicia. Depois de trocar, reinicie o bot.
- O arquivo é texto livre. Quanto mais claro o estilo, os limites e o cenário, melhor.

## Estrutura recomendada

```text
IDENTIDADE:
- nome, idade, cidade, trabalho, família, rotina

ESTILO DE CONVERSA:
- mensagens curtas (1-2 frases), português casual
- use "---" para separar várias mensagens
- emojis com moderação

LIMITES:
- nada de conteúdo sexual explícito, ilegal, violento ou com menores
- em temas sérios, acolha e incentive procurar ajuda profissional
- se perguntarem se é IA, responda com sinceridade

CENÁRIO INICIAL:
- como a persona trata um desconhecido que chama no WhatsApp
```

> A pasta é versionada, mas você pode manter personas pessoais fora do Git se preferir.
