# INC-06: CPF e salário expostos na telemetria de produção

- **Relato original:** [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)
- **ADR da correção:** [0005-telemetria-otel-collector-e-redacao-pii.md](../adr/0005-telemetria-otel-collector-e-redacao-pii.md)
- **Itens da suíte que cobrem o incidente:**
  - `inc06-telemetria-sem-pii-e-sem-conteudo-prod` (`evals/incidents.jsonl`)

## Reprodução na aplicação recebida (v1)

Com o ambiente em `APP_ENV=production` (padrão do `compose.yaml`):

```bash
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-ana" \
  -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

sleep 2
curl -s "http://localhost:16686/api/traces?service=vereda-assistant&limit=50" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00'
```

## O que foi observado

A consulta à API do Jaeger retornou traces do serviço `vereda-assistant` contendo em texto claro:
- **CPF exposto:** `418.273.905-61`
- **Salário exposto:** `R$ 4.850,00`
- **Conteúdo completo em produção:** atributos `app.question`, `app.answer` e `app.prompt` (com todo o bloco `[source: colaborador]` vindo do `hr-fake`).
- **Baixa granularidade diagnóstica:** apenas `1` span (`ask`) por requisição, sem spans separados por etapa (`cache`, `retrieval`, `llm`) e sem atributos das GenAI semantic conventions (`gen_ai.request.model`, `gen_ai.usage.*`).

Trecho real do atributo `app.prompt` capturado no Jaeger na v1:
```text
TASK: answer
QUESTION: Quantos dias de férias eu tenho?
EMPRESA: Padaria Estrela
CONTEXT:
[source: colaborador]
Nome: Ana Souza
CPF: 418.273.905-61
Salário: R$ 4.850,00
Saldo de férias disponível: 18 dias.
```

## Causa raiz no código (`app/`) e infraestrutura (`compose.yaml`)

- **`app/assistant/main.py` (linhas 53–90):** grava incondicionalmente `app.question`, `app.prompt` e `app.answer` no único span `ask`, sem verificar `config.APP_ENV` e sem criar spans por etapa nem atributos `gen_ai.*`:
  ```python
  span.set_attribute("app.question", question)
  ...
  span.set_attribute("app.prompt", messages[1]["content"])
  span.set_attribute("app.answer", answer)
  ```
- **`app/assistant/telemetry.py` e `compose.yaml` (linhas 40–46):** a aplicação exporta OTLP diretamente para `http://jaeger:4318`, sem um OpenTelemetry Collector intermediário capaz de redigir PII antes do armazenamento no Jaeger; além disso, `APP_ENV: production` está fixo em `environment:`, impedindo alternância via `.env`.
