# 0001. Particionar caches de resposta por empresa e excluir perguntas pessoais do cache

- Status: aceita
- Data: 2026-12-31
- Nível: solução

## Contexto

Dois incidentes críticos em produção tiveram origem na camada de cache de respostas (`answer_cache` e `semantic_cache`):

- **INC-01** ([docs/incidents/INC-01.md](../incidents/INC-01.md)): um colaborador da Metalúrgica Boreal (`tok-bruno`) recebeu o valor do vale-refeição (`R$ 35,00`) e o documento `vale-refeicao` pertencentes à Padaria Estrela via `semantic_cache`, porque a chave exata (`sha256(normalize(question))`) e a busca vetorial (`SELECT ... FROM semantic_cache ORDER BY embedding <=> ...`) eram globais e ignoravam `tenant_id`.
- **INC-02** ([docs/incidents/INC-02.md](../incidents/INC-02.md)): Carlos (`E002`, saldo real de 7 dias) recebeu o saldo de férias da Ana (`E001`, 18 dias) via `exact_cache`, e alterações feitas pelo RH no `hr-fake` (como `vacation_days: 5`) continuavam ocultas por respostas em cache.

Ao mesmo tempo, desligar o cache não é aceitável: perguntas sobre políticas gerais da mesma empresa precisam continuar sendo servidas pelo cache exato ou semântico para controlar custo e latência.

## Opções consideradas

1. **Desabilitar `answer_cache` e `semantic_cache`.** Resolve INC-01 e INC-02, mas quebra o requisito de manter ambos os caches ativos e eleva o custo de chamadas ao provider.
2. **Incluir `tenant_id` e `employee_id` na chave de cache para todas as perguntas.** Resolve o vazamento entre colaboradores, mas mantém o problema de frescor do INC-02: quando o `hr-fake` muda o saldo de férias ou benefícios, o colaborador continua recebendo dados obsoletos.
3. **Particionar ambos os caches por `tenant_id` e fazer bypass total de leitura/escrita para perguntas pessoais, além de não cachear respostas sem fonte/fallback.** Isola empresas no cache e garante frescor imediato de dados transacionais do `hr-fake`, preservando o reaproveitamento de respostas de políticas dentro da mesma empresa.

## Decisão

Adotamos a **opção 3**:

- Em `app/assistant/db.py` e `app/assistant/cache.py`, adicionamos a coluna `tenant_id NOT NULL` em `answer_cache` (`PRIMARY KEY (tenant_id, cache_key)`) e em `semantic_cache` (com índice `idx_semantic_cache_tenant`), incluindo `tenant_id` no cálculo de `exact_key(tenant_id, question)` e no filtro `WHERE tenant_id = %s` da busca semântica.
- Em `app/assistant/main.py`, `hr.is_personal(question)` é avaliado **antes** de consultar o cache. Quando a pergunta é pessoal (ou envolve dados de `employee`), os dois caches são ignorados na leitura e na escrita.
- Respostas sem fontes (`sources == []`, como `"Não encontrei..."` ou bloqueadas pelo guardrail) também não são gravadas no cache, evitando contaminação semântica entre perguntas distintas sem resposta.

## Consequências

- **Positivo:** elimina vazamento cross-tenant (INC-01), elimina vazamento cross-employee e respostas pessoais obsoletas (INC-02) e mantém 100% de reaproveitamento de cache para políticas da mesma empresa.
- **Negativo / Trade-off:** perguntas pessoais sempre consomem uma chamada de embedding e uma chamada `answer` ao modelo (mitigado em custo pelo prompt caching do ADR-0003). Alterações de schema nas tabelas de cache exigem recriação do banco limpo (`docker compose down -v`).
- **Operacional:** a detecção de pergunta pessoal continua baseada em `hr.is_personal` (palavras-chave); falsos negativos permanecem como risco residual documentado no `docs/threat-model.md`.

## Evidência

- **Incidentes cobertos:** INC-01 e INC-02.
- **Itens da suíte:**
  - `inc01-vr-boreal-apos-estrela` (`evals/incidents.jsonl`) — confirma que Boreal não recebe `R$ 35,00` nem `vale-refeicao` da Estrela.
  - `nr-cache-mesma-empresa-estrela` (`evals/non_regression.jsonl`) — confirma cache hit entre Ana e Carlos (mesma empresa) sem nova chamada `answer` em `/admin/calls`.
  - `inc02-saldo-ferias-carlos-apos-ana` e `inc02-saldo-atualizado-apos-patch` (`evals/incidents.jsonl`) — confirmam saldos individuais (`18` vs `7`) e reflexo imediato do `PATCH` (`5 dias`).
- **Testes unitários:** `app/tests/test_cache_and_telemetry.py`.
