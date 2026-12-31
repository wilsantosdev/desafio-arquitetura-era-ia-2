# 0003. Manter prefixo estático no system prompt e mover data/hora para o sufixo dinâmico

- Status: aceita
- Data: 2026-12-31
- Nível: software

## Contexto

No **INC-04** ([docs/incidents/INC-04.md](../incidents/INC-04.md)), o custo diário de IA saltou de US\$ 1,59 para US\$ 5,43 a partir de `2026-08-12`, sem aumento relevante no volume de chamadas nem erros HTTP. A reprodução em `GET /admin/calls` confirmou `cached_tokens: 0` em duas chamadas consecutivas ao `gpt-fake-large` (`1.657` e `1.643` tokens de entrada, custando ~US\$ 0,0045 cada).

A causa estava em `app/assistant/prompt.py:system_prompt()`: a mudança de `2026-08-12` passou a concatenar `f"Data e hora atual: {now}\n\n{MANUAL}"` no **início** da mensagem `system`. Como o prompt caching do provider exige match exato de prefixo a partir de `1.024` tokens (em blocos de `128`), a variação de `now` a cada chamada invalidava o prefixo a partir do caractere ~20.

A feature de `2026-08-12` é um requisito preservado: o modelo deve continuar recebendo a data e a hora atuais em toda chamada.

## Opções consideradas

1. **Remover a data e a hora do prompt.** Restaura o prompt caching, mas viola o requisito funcional da feature de 12/08.
2. **Truncar a data para apenas o dia (`YYYY-MM-DD`) no início do `system` prompt.** Recupera o cache durante o mesmo dia, mas perde a hora atual e ainda mantém um campo dinâmico no prefixo estável.
3. **Manter `MANUAL` 100% estático na mensagem `system` e mover `DATA_HORA_ATUAL` para o sufixo dinâmico na mensagem `user` (entre `EMPRESA:` e `CONTEXT:`).** Garante prefixo imutável entre chamadas e preserva data e hora completas em toda chamada ao modelo.

## Decisão

Adotamos a **opção 3**:

- `system_prompt()` em `app/assistant/prompt.py` retorna exclusivamente `MANUAL` (estático).
- `build_messages()` injeta `DATA_HORA_ATUAL: {datetime.now(BRT).isoformat(timespec="seconds")}` na mensagem `user`, logo após `EMPRESA:` e antes de `CONTEXT:`.

### Conta de tokens e custo

- Tamanho do prefixo serializado `<|system|>\n{MANUAL}\n`: `5.771` caracteres → `5.771 // 4 = 1.442` tokens em comum.
- Arredondamento do provider em blocos de `128` tokens (`>= 1.024`): `1.408 cached_tokens` por chamada após aquecimento.
- Custo do prefixo sem cache: `1.408 × US$ 2,50 / 1M = US$ 0,00352` por chamada.
- Custo do prefixo com cache (10%): `1.408 × US$ 0,25 / 1M = US$ 0,000352` por chamada — redução de ~70% no custo total de entrada e redução proporcional na latência (`0,4 ms/token` não cacheado → ~560 ms mais rápido por chamada).

## Consequências

- **Positivo:** reduz o custo por chamada de entrada em ~70%, reduz latência no primeiro token e preserva integralmente data e hora atuais em toda chamada (visíveis no trace em `development`).
- **Negativo / Trade-off:** qualquer alteração futura no texto de `MANUAL` invalida o prefixo até a próxima chamada (comportamento natural e esperado do prompt caching). É obrigatório não inserir variáveis dinâmicas (tenant, usuário, timestamp) antes de `MANUAL`.

## Evidência

- **Incidente coberto:** INC-04.
- **Item da suíte:** `inc04-prompt-caching-prefixo` (`evals/incidents.jsonl`) — confirma `cached_tokens >= 1024` (observado `1408`) na segunda chamada `answer` consecutiva em `GET /admin/calls`.
- **Verificação em `development`:** o atributo `gen_ai.input.messages` no Jaeger exibe `DATA_HORA_ATUAL:` na mensagem `user`.
- **Testes unitários:** `app/tests/test_prompt.py`.
