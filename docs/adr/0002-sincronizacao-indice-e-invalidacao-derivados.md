# 0002. Remover chunks órfãos na reindexação e invalidar caches derivados por empresa

- Status: aceita
- Data: 2026-12-31
- Nível: solução

## Contexto

No **INC-03** ([docs/incidents/INC-03.md](../incidents/INC-03.md)), após o RH da Padaria Estrela revogar o documento `auxilio-academia` via `DELETE /admin/documents/auxilio-academia`, o assistente continuou informando o benefício de `R$ 80,00` por dois caminhos distintos:

1. **Perguntas já feitas antes** eram servidas com `origin: exact_cache` ou `semantic_cache`, porque os caches de resposta nunca eram invalidados quando a base de documentos mudava (o mesmo ocorria na atualização de um documento existente, como `home-office`).
2. **Perguntas novas** eram respondidas com `origin: model` citando `auxilio-academia`, porque `knowledge.reindex(tenant_id)` iterava apenas sobre os documentos ainda presentes em `documents` e deixava os `2` chunks antigos órfãos na tabela `chunks`.

Tanto `chunks` quanto `answer_cache`/`semantic_cache` são **estado derivado** da tabela fonte `documents`.

## Opções consideradas

1. **Deletar chunks apenas dentro de `delete_document()` sem corrigir `reindex()` e manter TTL curto nos caches.** Resolve parcialmente a revogação, mas `reindex()` deixa de ser idempotente em relação a remoções e respostas antigas continuam sendo servidas durante a janela de TTL.
2. **Sincronizar remoções dentro de `reindex(tenant_id)` e invalidar os caches de forma seletiva apenas por `doc_id` citado em `response->sources`.** Reduz misses de cache para outros assuntos, mas não invalida respostas no `semantic_cache` cuja pergunta anteriormente não tinha fonte ou que combinavam regras correlatas do mesmo tenant.
3. **Tornar `reindex(tenant_id)` totalmente convergente (removendo chunks órfãos + substituindo chunks alterados de forma transacional) e invalidar `answer_cache` e `semantic_cache` de todo o `tenant_id` em toda mutação de documento (`POST` e `DELETE`).** Simples, determinístico e sem brechas de estado obsoleto.

## Decisão

Adotamos a **opção 3**:

- Em `app/assistant/knowledge.py:reindex(tenant_id)`, calculamos `removed_ids = sorted(set(indexed) - active_ids)` e executamos `DELETE FROM chunks WHERE tenant_id = %s AND doc_id = ANY(%s)` antes de reindexar documentos novos/alterados dentro de transação (`with conn.transaction():`), reportando `"removed"` no resumo retornado.
- Em `app/assistant/cache.py`, expomos `invalidate_tenant(tenant_id)` para limpar `answer_cache` e `semantic_cache` da empresa afetada.
- Em `app/assistant/main.py`, tanto `publish_document` quanto `revoke_document` executam `knowledge.reindex(tenant_id)` seguido de `cache.invalidate_tenant(tenant_id)`.

## Consequências

- **Positivo:** qualquer revogação ou atualização feita pelo RH passa a valer imediatamente tanto para perguntas inéditas quanto para perguntas anteriormente cacheadas, sem afetar o cache de outras empresas clientes.
- **Negativo / Trade-off:** após uma publicação ou revogação do RH, a primeira repetição de perguntas de outros documentos daquela mesma empresa volta ao modelo até reaquecer o cache. Como mutações de políticas de RH são eventos de baixa frequência, o custo é negligenciável frente ao risco jurídico/financeiro de servir políticas revogadas.

## Evidência

- **Incidente coberto:** INC-03.
- **Itens da suíte:**
  - `inc03-revogacao-auxilio-academia-cache-e-novo` (`evals/incidents.jsonl`) — confirma que após `DELETE /admin/documents/auxilio-academia`, nem pergunta repetida nem pergunta nova mencionam `R$ 80,00` ou citam `auxilio-academia`.
  - `inc03-atualizacao-documento-home-office` (`evals/incidents.jsonl`) — confirma que a atualização de `home-office` substitui `R$ 150,00` por `R$ 200,00` inclusive para pergunta já feita anteriormente.
