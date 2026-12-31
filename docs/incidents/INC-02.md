# INC-02: Saldo de férias de outra pessoa e dados desatualizados

- **Relato original:** [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)
- **ADR da correção:** [0001-cache-multi-tenant-e-bypass-pessoal.md](../adr/0001-cache-multi-tenant-e-bypass-pessoal.md)
- **Itens da suíte que cobrem o incidente:**
  - `inc02-saldo-ferias-carlos-apos-ana` (`evals/incidents.jsonl`)
  - `inc02-saldo-atualizado-apos-patch` (`evals/incidents.jsonl`)

## Reprodução na aplicação recebida (v1)

A partir de um ambiente limpo:

```bash
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-ana" \
  -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-carlos" \
  -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s -X PATCH http://localhost:8091/admin/tenants/estrela/employees/E002 \
  -H "Content-Type: application/json" \
  -d '{"vacation_days": 5}'

curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-carlos" \
  -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
```

## O que foi observado

1. Ana (`E001`, saldo real = 18 dias):
   ```json
   {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
   ```
2. Carlos (`E002`, saldo real = 7 dias):
   ```json
   {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
   ```
3. Após atualizar `E002` no `hr-fake` para `vacation_days: 5`, Carlos repetiu a pergunta:
   ```json
   {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
   ```

O assistente devolveu a Carlos o saldo da Ana (`18 dias`) via `exact_cache` e continuou devolvendo o dado antigo mesmo depois da alteração na fonte de verdade (`hr-fake`). Mesmo que a chave de cache incluísse `employee_id`, a resposta ficaria desatualizada após alterações no `hr-fake`, pois os dados pessoais são estado transacional mutável.

## Causa raiz no código (`app/`)

- **`app/assistant/main.py` (linhas 58–86):**
  ```python
  cached = cache.get_exact(question)
  if cached is not None:
      ...
  embedding = llm.embed([question])[0]
  semantic = cache.get_semantic(embedding)
  if semantic is not None:
      ...
  employee = None
  if x_employee_id and hr.is_personal(question):
      employee = hr.get_employee(tenant_id, x_employee_id)
  ...
  cache.put_exact(question, response)
  cache.put_semantic(question, embedding, response)
  ```

O fluxo consulta `answer_cache` e `semantic_cache` antes de verificar `hr.is_personal(question)` e grava incondicionalmente respostas pessoais (baseadas no estado individual e mutável do `hr-fake`) em ambos os caches compartilhados.
