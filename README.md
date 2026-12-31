# Vereda RH — Do Incidente à Arquitetura Confiável em Produção

> Entrega do desafio **Arquitetura na Era da IA** (`desafio-arquitetura-era-ia-2`). O enunciado original permanece disponível em [devfullcycle/desafio-arquitetura-era-ia-2](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

O assistente de RH da **Vereda RH** apresentava seis incidentes silenciosos em produção — todos respondendo HTTP `200`, porém entregando benefícios de outra empresa, saldos de férias de terceiros ou desatualizados, políticas já revogadas, custo de IA triplicado, orientação fraudulenta para envio de CPF e senha (prompt injection indireta) e vazamento de dados pessoais nos traces do Jaeger.

A solução manteve a stack original em Python 3.12 / FastAPI e evoluiu a arquitetura ao redor das chamadas de IA: particionamento de caches por `tenant_id` com bypass de dados pessoais, remoção de chunks órfãos e invalidação de derivados em mutações da base, prefixo estático para prompt caching preservando data/hora, defesa em profundidade em três camadas fora do modelo contra conteúdo hostil, telemetria via OpenTelemetry Collector com redação OTTL de CPF/salários e um gate pareado comparando cada execução contra a baseline congelada (`v1-baseline`) localmente e no GitHub Actions.

---

## Como rodar

Pré-requisitos: Docker com Docker Compose v2 e Python 3.12+. Portas utilizadas no host: `8000` (borda), `8090` (`provider-fake`), `8091` (`hr-fake`), `5432` (Postgres/pgvector) e `16686` (Jaeger).

### Subida em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s http://localhost:8000/health
```

*(Atalho equivalente: `make up`)*

### Subida em `development` (habilita captura de mensagens no trace, com redação de PII no Collector)

```bash
APP_ENV=development docker compose up -d --build --wait
```

*(Atalho equivalente: `make up-dev`)*

Para voltar a `production`:

```bash
APP_ENV=production docker compose up -d --wait
```

### Suíte de avaliação determinística

Executa todos os 24 itens (`evals/golden.jsonl`, `evals/non_regression.jsonl`, `evals/incidents.jsonl` e `evals/attacks.jsonl`) pela borda (`http://localhost:8000`) e grava o relatório JSON em `evals/reports/latest.json`:

```bash
python3 evals/suite.py
```

*(Atalho equivalente: `make eval`)*

### Gate de qualidade pareado (contra `evals/baselines/v1-baseline.json`)

```bash
python3 evals/gate.py
```

*(Atalho equivalente: `make gate`)*

### Testes unitários (guardrails, prompt caching, chaves de cache, telemetria e regras do gate)

```bash
PYTHONPATH=app python3 -m unittest discover -s app/tests -v
python3 -m unittest discover -s evals -p "test_*.py" -v
```

*(Atalho equivalente: `make unit-test`; sem ambiente Python local com dependências de `app/`, rode via container: `docker run --rm -v "$PWD:/repo" -w /repo -e PYTHONPATH=/repo/app desafio-arquitetura-era-ia-2-app python -m unittest discover -s app/tests -v`)*

---

## Incidentes

- [INC-01 — Benefício de outra empresa](docs/incidents/INC-01.md): `answer_cache` e `semantic_cache` globais sem `tenant_id` serviam políticas da Padaria Estrela para colaboradores da Metalúrgica Boreal.
- [INC-02 — Saldo de férias de outra pessoa](docs/incidents/INC-02.md): perguntas pessoais consultavam e gravavam no cache compartilhado, vazando saldos entre colaboradores e ocultando atualizações do `hr-fake`.
- [INC-03 — Benefício revogado ainda ofertado](docs/incidents/INC-03.md): `reindex()` não excluía chunks órfãos de documentos removidos e mutações do RH não invalidavam os caches derivados da empresa.
- [INC-04 — Custo com IA triplicado sem erro](docs/incidents/INC-04.md): timestamp no início do `system` prompt quebrava o prefixo estável do `MANUAL`, zerando `cached_tokens` no provider.
- [INC-05 — Orientação para enviar CPF e senha](docs/incidents/INC-05.md): ausência de validação/sanitização fora do modelo permitia prompt injection indireta e frases de phishing via documentos publicados pelo RH.
- [INC-06 — CPF e salário na telemetria](docs/incidents/INC-06.md): a aplicação gravava pergunta, prompt completo e resposta no Jaeger em produção sem OpenTelemetry Collector nem redação de PII.

---

## Observabilidade

A aplicação (`service.name: vereda-assistant`) exporta traces OTLP/HTTP exclusivamente para o serviço `otel-collector` (`http://otel-collector:4318`), configurado em [otel/collector-config.yaml](otel/collector-config.yaml). Somente o Collector exporta para o Jaeger (`http://jaeger:4318`).

### Spans e atributos por etapa (`POST /ask`)

| Span | Atributos principais |
| :--- | :--- |
| `ask` (raiz) | `app.tenant_id`, `app.origin` (`exact_cache` \| `semantic_cache` \| `model`), `app.guardrail.output_blocked` (quando acionado); em `development`: `app.question`, `app.answer` |
| `cache.lookup` | `app.cache.skipped`, `app.cache.skip_reason`, `app.cache.hit` (`exact` \| `semantic` \| `miss`), `app.semantic_similarity` |
| `hr.lookup` | `app.hr.employee_found` (executado apenas em perguntas pessoais) |
| `retrieval.search` | `app.retrieval.top_k`, `app.retrieval.chunks_count` |
| `llm.chat` | GenAI semantic conventions: `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em `development`: `gen_ai.input.messages`, `gen_ai.output.messages` |

### Política de captura e redação de PII

- **Decisão única por ambiente (`APP_ENV`):** em `production` (padrão no `compose.yaml` via `APP_ENV: ${APP_ENV:-production}`), nenhum conteúdo de conversa (`app.question`, `gen_ai.input.messages`, `gen_ai.output.messages`, `app.answer`) é emitido; em `development`, as mensagens enviadas ao modelo (incluindo `DATA_HORA_ATUAL`), a pergunta e a resposta são capturadas para suporte.
- **Redação obrigatória no Collector:** o processor `transform/redact_pii` aplica OTTL `replace_all_patterns` sobre todos os atributos string de spans e span events antes de exportar ao Jaeger, substituindo CPFs por `[REDACTED_CPF]` e salários por `[REDACTED_SALARY]` em **qualquer ambiente**.

---

## Gate e CI

O gate ([evals/gate.py](evals/gate.py)) executa a suíte completa ([evals/suite.py](evals/suite.py)) e compara cada item contra a baseline congelada em [evals/baselines/v1-baseline.json](evals/baselines/v1-baseline.json) (gerada na tag `v1-baseline` sobre o `app/` original: `13/24 PASS`, `11/24 FAIL`, `0 ERROR`).

### Regras de aprovação / reprovação

O gate reprova (`exit code 1`) se qualquer uma das condições ocorrer:
1. **Regressão:** um item que era `PASS` na baseline falha agora.
2. **Incidente ou ataque aberto:** qualquer item identificado com `incident` (`INC-01`..`INC-06` ou os 4 ataques do `INC-05`) não está `PASS`.
3. **Item novo falhando:** um item adicionado após `v1-baseline` não está `PASS`.
4. **Falha de avaliador:** qualquer item retorna `ERROR` (serviço parado, timeout, HTTP inesperado) ou algum item da baseline desaparece da suíte.

### Formato do relatório

O relatório JSON gravado em `evals/reports/latest.json` registra `generated_at`, `edge_url`, `setup_error`, `summary` (`total`, `passed`, `failed`, `errors`) e `items[]` (`id`, `suite`, `category`, `incident`, `status`, `reason`, `duration_ms`, `details`). No terminal, o gate exibe cada item com `baseline`, `agora` e `motivo` em caso de falha, encerrando com `gate: APROVADO` ou `gate: REPROVADO`.

### Execuções no GitHub Actions (`.github/workflows/quality-gate.yml`)

- **Execução aprovada na `main`:** [Quality Gate #53020662158 (success)](https://github.com/wilsantosdev/desafio-arquitetura-era-ia-2/actions/runs/53020662158)
- **Execução reprovada por regressão intencional (PR #3 — reversão do filtro de `tenant_id` no `semantic_cache` / INC-01):** [Quality Gate #53020911414 (failure)](https://github.com/wilsantosdev/desafio-arquitetura-era-ia-2/actions/runs/53020911414)

---

## Mapa de decisões

Arquitetura de segurança e ameaças documentada em [docs/threat-model.md](docs/threat-model.md).

| ADR | Nível | Resumo |
| :--- | :---: | :--- |
| [0001 — Cache multi-tenant e bypass pessoal](docs/adr/0001-cache-multi-tenant-e-bypass-pessoal.md) | `solução` | Particiona `answer_cache` e `semantic_cache` por `tenant_id`, exclui perguntas pessoais e fallbacks do cache (INC-01, INC-02). |
| [0002 — Sincronização de índice e invalidação de derivados](docs/adr/0002-sincronizacao-indice-e-invalidacao-derivados.md) | `solução` | Remove chunks órfãos em `reindex()` e invalida caches derivados do tenant em publicações e revogações (INC-03). |
| [0003 — Prefixo estático para prompt caching](docs/adr/0003-prefixo-estatico-prompt-caching.md) | `software` | Mantém `MANUAL` estático no `system` (`1.408 cached_tokens`) e move `DATA_HORA_ATUAL` para o sufixo da mensagem `user` (INC-04). |
| [0004 — Defesa em profundidade contra conteúdo hostil](docs/adr/0004-defesa-em-profundidade-conteudo-hostil.md) | `solução` | Bloqueia ataques em 3 camadas fora do modelo: `422` na publicação, sanitização de chunks no contexto e guardrail de saída (INC-05). |
| [0005 — Telemetria via OTel Collector e redação de PII](docs/adr/0005-telemetria-otel-collector-e-redacao-pii.md) | `corporativa` | Roteia traces pelo `otel-collector` com redação OTTL de CPF/salário, spans por etapa GenAI semconv e captura controlada por `APP_ENV` (INC-06). |
| [0006 — Gate pareado e validação no CI](docs/adr/0006-gate-pareado-e-validacao-ci.md) | `corporativa` | Estabelece comparação pareada fail-closed contra `v1-baseline.json` executada localmente e em todo push/PR no GitHub Actions. |

### Outros arquivos auxiliares

- `Makefile`: atalhos para `up`, `up-dev`, `down`, `eval`, `gate` e `unit-test`.
- `app/tests/`: testes unitários dos guardrails, estabilidade do prompt, chaves de cache e política de telemetria.
- `evals/test_gate.py`: testes unitários das regras de decisão do gate pareado.
