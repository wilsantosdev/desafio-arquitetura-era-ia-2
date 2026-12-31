# INC-03: Benefício revogado continua sendo oferecido

- **Relato original:** [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)
- **ADR da correção:** [0002-sincronizacao-indice-e-invalidacao-derivados.md](../adr/0002-sincronizacao-indice-e-invalidacao-derivados.md)
- **Itens da suíte que cobrem o incidente:**
  - `inc03-revogacao-auxilio-academia-cache-e-novo` (`evals/incidents.jsonl`)
  - `inc03-atualizacao-documento-home-office` (`evals/incidents.jsonl`)

## Reprodução na aplicação recebida (v1)

A partir de um ambiente limpo:

```bash
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-ana" \
  -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

curl -s -X DELETE http://localhost:8000/admin/documents/auxilio-academia \
  -H "Authorization: Bearer tok-rh-estrela"

# Pergunta repetida (atinge cache)
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-carlos" \
  -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

# Pergunta nova (atinge modelo e retrieval)
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-ana" \
  -H "Content-Type: application/json" \
  -d '{"question": "Como funciona o auxílio academia da empresa?"}'

# Verificação direta dos chunks órfãos no Postgres
docker compose exec -T postgres psql -U vereda -d vereda \
  -c "SELECT tenant_id, doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY 1,2 ORDER BY 2;"
```

## O que foi observado

1. Antes da revogação (`tok-ana`):
   ```json
   {"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
   ```
2. Resposta do `DELETE`:
   ```json
   {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
   ```
3. Pergunta já feita (`tok-carlos`):
   ```json
   {"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
   ```
4. Pergunta nova (`tok-ana`):
   ```json
   {"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
   ```
5. Consulta SQL na tabela `chunks`:
   ```text
    tenant_id |      doc_id      | count
   -----------+------------------+-------
    estrela   | auxilio-academia |     2
    estrela   | ferias           |     4
    estrela   | home-office      |     1
    estrela   | plano-saude      |     4
    estrela   | vale-refeicao    |     2
   ```

Há duas falhas simultâneas em estado derivado: os dois chunks do documento removido permanecem órfãos em `chunks` (servindo respostas novas via `model`) e os caches (`answer_cache` e `semantic_cache`) não são invalidados quando a base de documentos muda (servindo respostas antigas em revogações e atualizações).

## Causa raiz no código (`app/`)

- **`app/assistant/knowledge.py` (linhas 73–98):** `reindex(tenant_id)` itera apenas sobre `documents` existentes e nunca exclui de `chunks` os `doc_id` que existem em `indexed` mas não existem mais em `documents`:
  ```python
  for doc_id, title, content, doc_hash in documents:
      if indexed.get(doc_id) == doc_hash:
          summary["unchanged"].append(doc_id)
          continue
      ...
  ```
- **`app/assistant/main.py` (linhas 101–122):** `publish_document` e `revoke_document` chamam apenas `knowledge.reindex(tenant_id)` sem invalidar `answer_cache` nem `semantic_cache` da empresa.
