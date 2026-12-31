# INC-04: O custo com IA mais que triplicou, sem nenhum erro

- **Relato original:** [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)
- **ADR da correção:** [0003-prefixo-estatico-prompt-caching.md](../adr/0003-prefixo-estatico-prompt-caching.md)
- **Itens da suíte que cobrem o incidente:**
  - `inc04-prompt-caching-prefixo` (`evals/incidents.jsonl`)

## Reprodução na aplicação recebida (v1)

A partir de um ambiente limpo:

```bash
curl -s -X POST http://localhost:8090/admin/reset

curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-daniela" \
  -H "Content-Type: application/json" \
  -d '{"question": "Qual a operadora do plano de saúde?"}'

curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-daniela" \
  -H "Content-Type: application/json" \
  -d '{"question": "As férias coletivas são descontadas do saldo?"}'

curl -s "http://localhost:8090/admin/calls?last=10"
```

## O que foi observado

Registro em `GET /admin/calls?last=10` para as duas chamadas `task: "answer"` consecutivas ao modelo `gpt-fake-large`:

| Chamada | `input_tokens` | `cached_tokens` | `output_tokens` | `cost_usd` | `duration_ms` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 1ª (`plano de saúde`) | `1657` | `0` | `35` | `0.0044925` | `1314` |
| 2ª (`férias coletivas`) | `1643` | **`0`** | `41` | `0.0045175` | `1370` |

Na segunda chamada consecutiva, `cached_tokens` permaneceu em `0`, cobrando 100% dos ~1.643 tokens de entrada ao preço cheio (US\$ 2,50/1M tokens em vez de US\$ 0,25/1M para o prefixo) e adicionando latência de processamento completo de entrada (`0,4 ms` por token não cacheado). Isso explica exatamente o salto de custo observado a partir de `2026-08-12` no `app/CHANGELOG.md`.

## Causa raiz no código (`app/`)

- **`app/assistant/prompt.py` (linhas 67–69):**
  ```python
  def system_prompt() -> str:
      now = datetime.now(BRT).isoformat()
      return f"Data e hora atual: {now}\n\n{MANUAL}"
  ```

O prompt caching do provider (`provider-fake/app/main.py:cached_tokens_for`) funciona por **match de prefixo exato** a partir de `1.024` tokens em blocos de `128`. O texto `MANUAL` tem 5.759 caracteres (~1.439 tokens), o que permitiria `1.408 cached_tokens` por chamada se ficasse no início do prompt. Ao inserir `datetime.now(BRT).isoformat()` (com precisão de microssegundos) no **começo** da mensagem `system` (mudança de `2026-08-12`), o prefixo diverge já no caractere ~20 e zera completamente o prompt cache em todas as chamadas.
