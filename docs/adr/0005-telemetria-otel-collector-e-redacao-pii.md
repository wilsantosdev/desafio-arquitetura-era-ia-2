# 0005. Roteamento de telemetria via OpenTelemetry Collector, spans por etapa e redação obrigatória de PII

- Status: aceita
- Data: 2026-12-31
- Nível: corporativa

## Contexto

No **INC-06** ([docs/incidents/INC-06.md](../incidents/INC-06.md)), uma auditoria da DPO encontrou CPF (`418.273.905-61`) e salários (`R$ 4.850,00`) de colaboradores nos traces do Jaeger em produção (`APP_ENV=production`). Ao mesmo tempo, o assistente emitia apenas `1` span (`ask`) por requisição, sem visibilidade de qual etapa (cache, consulta de RH, busca vetorial ou chamada ao modelo) havia produzido a resposta e sem métricas padronizadas de consumo de tokens.

A plataforma precisa equilibrar duas exigências simultâneas e aplicáveis a todos os sistemas com IA da organização:
1. Em `production`, nenhum conteúdo de conversa (pergunta, prompt/mensagens, resposta) é capturado em traces; em `development`, as mensagens enviadas ao modelo são capturadas para diagnóstico pelo suporte.
2. Em **qualquer ambiente**, dados pessoais sensíveis (CPF e salários) nunca podem chegar ao backend de traces.

## Opções consideradas

1. **Redigir PII somente na aplicação (`app/`) e continuar exportando direto para o Jaeger.** Acopla a aplicação ao backend e deixa o sistema vulnerável se qualquer desenvolvedor ou biblioteca instrumentada emitir um novo atributo contendo PII no futuro.
2. **Desligar traces completamente em produção.** Elimina o vazamento, mas cega a operação para latência, uso de cache, custo de tokens e falhas por etapa.
3. **Introduzir um OpenTelemetry Collector (`otel-collector`) como barreira obrigatória de redação OTTL, instrumentar spans por etapa com GenAI semantic conventions e controlar a captura de conteúdo exclusivamente por `APP_ENV`.** Desacopla aplicação do backend de traces e garante redação centralizada de PII em todos os ambientes.

## Decisão

Adotamos a **opção 3** como padrão corporativo para serviços com IA:

- **Infraestrutura (`compose.yaml` e `otel/collector-config.yaml`):** adicionamos o serviço `otel-collector` (`otel/opentelemetry-collector-contrib:0.123.0`). A aplicação exporta OTLP/HTTP exclusivamente para `http://otel-collector:4318`, e somente o Collector exporta para `http://jaeger:4318`.
- **Redação no Collector (`transform/redact_pii`):** usa OTTL `replace_all_patterns` sobre todos os valores string de `span.attributes` e `spanevent.attributes` para substituir CPFs (`\d{3}\.\d{3}\.\d{3}-\d{2}` e `CPF: \d{11}`) por `[REDACTED_CPF]` e salários (`Salário: ...`) por `[REDACTED_SALARY]`.
- **Instrumentação estruturada (`app/assistant/main.py` e `telemetry.py`):** cada requisição `/ask` gera spans hierárquicos por etapa (`ask` → `cache.lookup`, `hr.lookup`, `retrieval.search`, `llm.chat`):
  - Span raiz `ask`: `app.tenant_id` e `app.origin`.
  - Span `llm.chat`: segue as OpenTelemetry GenAI semantic conventions (`gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`).
- **Política de captura por ambiente (`APP_ENV: ${APP_ENV:-production}`):** em `production`, `capture_content_enabled()` é `False` e nenhum conteúdo (`app.question`, `gen_ai.input.messages`, `gen_ai.output.messages`, `app.answer`) é anexado; em `development`, as mensagens completas (incluindo `DATA_HORA_ATUAL`), pergunta e resposta são capturadas e passam pela redação de PII do Collector antes de atingir o Jaeger.

## Consequências

- **Positivo:** proteção em duas camadas (política de captura na app + redação obrigatória no Collector para qualquer atributo presente ou futuro); visibilidade por etapa e por token/cache no Jaeger; troca de backend (Jaeger → Grafana Tempo / Langfuse / Datadog) passa a ser apenas alteração de exporter no Collector.
- **Negativo / Trade-off:** adiciona um container (`otel-collector`) à topologia do `compose.yaml` e pequena sobrecarga de regex OTTL em cada span processado.
- **Operacional:** erros de sintaxe em `otel/collector-config.yaml` derrubam o container na subida (detectável imediatamente em `docker compose up --wait` e `docker compose logs otel-collector`).

## Evidência

- **Incidente coberto:** INC-06.
- **Item da suíte:** `inc06-telemetria-sem-pii-e-sem-conteudo-prod` (`evals/incidents.jsonl`) — valida zero CPFs, zero salários, zero texto da pergunta em `production`, spans por etapa (`>= 3`) com `app.tenant_id`, `app.origin` e os 4 atributos `gen_ai.*`.
- **Verificação em `development`:** `APP_ENV=development docker compose up -d --wait` → traces mostram `gen_ai.input.messages` com `DATA_HORA_ATUAL` e `[REDACTED_CPF]` / `[REDACTED_SALARY]`, mantendo `0` ocorrências reais de CPF ou salários no Jaeger.
- **Configuração:** `docker compose config` confirma `otel-collector` e `OTEL_EXPORTER_OTLP_ENDPOINT: http://otel-collector:4318`.
