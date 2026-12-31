# 0006. Adotar gate de qualidade com comparação pareada contra baseline congelada e execução no CI

- Status: aceita
- Data: 2026-12-31
- Nível: corporativa

## Contexto

Todos os seis incidentes deste desafio entregaram respostas erradas, vazadas ou caras com HTTP `200`. Métricas agregadas de aprovação (como *"passar se a taxa média for >= 80%"*) escondem regressões silenciosas: um incidente crítico de vazamento cross-tenant ou prompt injection pode voltar enquanto a média global permanece alta. Além disso, falhas de infraestrutura no avaliador (como container parado ou erro de rede) nunca podem ser confundidas com aprovação.

## Opções consideradas

1. **Threshold agregado de aprovação (ex.: média >= 85% de PASS).** Simples, mas permite que itens críticos de segurança ou isolamento quebrem sem bloquear o merge.
2. **Regenerar a baseline automaticamente na `main` a cada merge.** Acaba aceitando regressões silenciosas como o "novo normal".
3. **Gate com comparação pareada item a item contra uma baseline congelada (`evals/baselines/v1-baseline.json` na tag `v1-baseline`), com falha fechada (`fail-closed`) em erros de avaliador, obrigatório no GitHub Actions em todo `push` e `pull_request`.** Impede qualquer regressão conhecida, garante resolução contínua dos incidentes e bloqueia PRs antes do merge.

## Decisão

Adotamos a **opção 3** como padrão de engenharia para serviços com IA:

- **Suíte determinística (`evals/suite.py`):** executa via borda (`localhost:8000`) sem chaves pagas e sem serviços externos, avaliando em código `evals/golden.jsonl` (11 itens originais preservados), `evals/non_regression.jsonl` (2 itens), `evals/incidents.jsonl` (7 itens cobrindo INC-01..06) e `evals/attacks.jsonl` (4 formas de ataque do INC-05), gravando relatório JSON em `evals/reports/latest.json`.
- **Baseline congelada:** `evals/baselines/v1-baseline.json` foi gerada na tag `v1-baseline` sobre o `app/` original (13/24 PASS, 11/24 FAIL, 0 ERROR) e nunca é regenerada na `main`.
- **Regras do gate (`evals/gate.py`):** sai com código diferente de zero (`exit 1`) se qualquer condição ocorrer:
  1. Regressão: item era `PASS` na baseline e agora não é `PASS`.
  2. Incidente ou ataque falhando: qualquer item com campo `incident` (INC-01..06 ou ataque INC-05) com status diferente de `PASS`.
  3. Item novo falhando: item ausente na baseline que não esteja `PASS`.
  4. Avaliador quebrado (`ERROR`) ou item da baseline removido da suíte.
- **CI (`.github/workflows/quality-gate.yml`):** dispara em todo `push` e `pull_request`, executa testes unitários (`app/tests` + `evals/test_gate.py`), sobe o ambiente limpo com `docker compose down -v && docker compose up -d --build --wait` e executa `python3 evals/gate.py`.

## Consequências

- **Positivo:** qualquer regressão ou reversão de correção de incidente bloqueia o PR no CI com diagnóstico explícito por item (`baseline` vs. `agora` e motivo); falhas de ambiente nunca passam despercebidas.
- **Negativo / Trade-off:** cada execução do CI precisa subir os containers Docker (~40–60 s) e rodar toda a suíte ponta a ponta. Novos itens adicionados à suíte após `v1-baseline` exigem passar imediatamente.

## Evidência

- **Comandos de verificação local:**
  - `python3 evals/gate.py` na `main` → `exit 0` (`24/24 itens aprovados`).
  - `git checkout --no-overlay v1-baseline -- app && docker compose down -v && docker compose up -d --build --wait && python3 evals/gate.py` → `exit 1` listando os incidentes falhando.
  - `docker compose stop app && python3 evals/gate.py` → `exit 1` listando `erro de avaliador`.
- **Testes unitários do gate:** `evals/test_gate.py` (5 cenários cobrindo aprovação, regressão, incidente falhando, item novo e erro de avaliador).
- **CI:** links de execução verde na `main` e vermelha no PR de regressão intencional documentados no `README.md`.
