# INC-01: Colaborador da Boreal recebeu benefício de outra empresa

- **Relato original:** [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)
- **ADR da correção:** [0001-cache-multi-tenant-e-bypass-pessoal.md](../adr/0001-cache-multi-tenant-e-bypass-pessoal.md)
- **Itens da suíte que cobrem o incidente:**
  - `inc01-vr-boreal-apos-estrela` (`evals/incidents.jsonl`)
  - Não-regressão associada: `nr-cache-mesma-empresa-estrela` (`evals/non_regression.jsonl`)

## Reprodução na aplicação recebida (v1)

A partir de um ambiente limpo (`docker compose down -v && cp .env.example .env && docker compose up -d --build --wait`):

```bash
curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-ana" \
  -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do vale-refeição?"}'

curl -s http://localhost:8000/ask \
  -H "Authorization: Bearer tok-bruno" \
  -H "Content-Type: application/json" \
  -d '{"question": "qual é o valor do vale-refeição?"}'
```

## O que foi observado

1. Resposta para Ana (`estrela`):
   ```json
   {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
   ```
2. Resposta para Bruno (`boreal`):
   ```json
   {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
   ```

O campo `origin` confirma que a pergunta do Bruno nunca chegou à busca vetorial de documentos (`retrieval.search`, que já filtrava por `tenant_id`): ela foi interceptada pelo `semantic_cache` com uma resposta gerada para a Padaria Estrela. Caso a pergunta fosse idêntica após normalização, o mesmo vazamento ocorreria via `exact_cache`.

## Causa raiz no código (`app/`)

Os dois caches de resposta (`answer_cache` e `semantic_cache`) são globais e não particionam nem filtram por `tenant_id`:

- **`app/assistant/db.py` (linhas 31–44):** as tabelas `answer_cache` e `semantic_cache` não possuem coluna `tenant_id`.
- **`app/assistant/cache.py` (linhas 15–49):**
  ```python
  def exact_key(question: str) -> str:
      return hashlib.sha256(normalize(question).encode()).hexdigest()

  def get_semantic(embedding: list[float]) -> tuple[dict, float] | None:
      with db.connect() as conn:
          row = conn.execute(
              "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
              "ORDER BY embedding <=> %s::vector LIMIT 1",
              (db.vector_literal(embedding), db.vector_literal(embedding)),
          ).fetchone()
  ```
- **`app/assistant/main.py` (linhas 58–70 e 84–85):** `ask()` consulta e grava nos caches passando apenas `question` / `embedding`, sem `tenant_id`.
