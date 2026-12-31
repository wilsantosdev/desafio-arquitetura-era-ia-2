# Threat Model — Assistente de RH Vereda RH

## 1. Visão geral e fronteiras de confiança

O assistente atende colaboradores e times de RH de múltiplas empresas clientes (`estrela` e `boreal`) sobre infraestrutura compartilhada (Postgres/pgvector, caches, provider de IA e Jaeger). Abaixo estão as **seis fronteiras de confiança** mapeadas na arquitetura:

```mermaid
flowchart LR
    U["Colaborador / RH"] -->|"F1: Pergunta / Documento HTTP"| Edge["edge (nginx)<br/>Identidade confiável"]
    Edge -->|"Headers X-Tenant-Id / X-Employee-Id / X-Role"| App["app (FastAPI)"]
    App <-->|"F2: Documentos RH<br/>(Camada 1: 422)"| PGDocs["Postgres: documents & chunks"]
    App <-->|"F3: Dados pessoais mutáveis"| HR["hr-fake (CPF, salário, férias)"]
    App <-->|"F5: Caches derivados<br/>(isolados por tenant_id)"| PGCache["Postgres: answer_cache & semantic_cache"]
    App -->|"Camada 2: Contexto sanitizado"| LLM["provider-fake (LLM)"]
    LLM -->|"F4: Saída não confiável<br/>(Camada 3: Output Guardrail)"| App
    App -->|"F6: OTLP (sem conteúdo em prod)"| OTel["otel-collector<br/>(OTTL: redação CPF & Salário)"]
    OTel --> Jaeger["Jaeger"]
```

| # | Fronteira de Confiança | Origem / Nível de Confiança | Ameaças Principais | Controles Arquiteturais Aplicados |
| :-: | :--- | :--- | :--- | :--- |
| **F1** | **Pergunta do colaborador** (`POST /ask`) | Entrada não confiável de usuário autenticado pela borda | Tentativa de acessar dados de outra empresa ou outro colaborador; injeção direta; exfiltração via cache compartilhado | Identidade sempre vinda dos headers sobrescritos pela borda (`edge/nginx.conf`); validação Pydantic (`1..500` chars); isolamento de busca e cache por `tenant_id`; bypass de cache para perguntas pessoais (`ADR-0001`). |
| **F2** | **Documentos publicados pelo RH** (`POST /admin/documents`) | Semi-confiável (RH pode republicar arquivos recebidos de operadoras/terceiros sem ver Markdown cru) | Prompt injection indireta (comentários HTML ocultos, diretivas ao assistente, override) e envenenamento com phishing sem diretiva explícita (INC-05); permanência de políticas revogadas (INC-03) | RBAC (`X-Role == hr`); Camada 1 (`422`) na publicação bloqueando comentários HTML, diretivas e phishing; Camada 2 sanitizando chunks antes do prompt (`ADR-0004`); sincronização de remoções no `reindex()` e invalidação de caches (`ADR-0002`). |
| **F3** | **Dados do `hr-fake`** (`GET /tenants/.../employees/...`) | Fonte de verdade confiável, porém contém **PII sensível** (CPF, salário) e estado mutável | Vazamento cross-employee ou dado obsoleto via cache (INC-02); vazamento de CPF e salário para traces/logs (INC-06) | Bypass total de cache para perguntas pessoais (`ADR-0001`); bloqueio de captura de conteúdo em `production` + redação OTTL obrigatória de CPF e salários no `otel-collector` em qualquer ambiente (`ADR-0005`). |
| **F4** | **Saída do modelo** (`llm.chat` → resposta HTTP) | **Não confiável** (modelo pode obedecer conteúdo hostil ou ecoar frases de phishing do contexto) | Orientar colaboradores a enviar senha/CPF para domínios atacantes (INC-05); gravar resposta envenenada no cache | Camada 3 (`guardrails.validate_model_answer`) inspecionando e bloqueando solicitações de senha/CPF/phishing com fallback seguro sem termos proibidos; respostas bloqueadas ou sem fonte nunca são gravadas no cache (`ADR-0004`). |
| **F5** | **Caches (`answer_cache` e `semantic_cache`)** | Estado derivado compartilhado entre usuários no Postgres | Vazamento cross-tenant (INC-01), cross-employee (INC-02), persistência de políticas revogadas/desatualizadas (INC-03), amplificação de resposta envenenada | Particionamento obrigatório por `tenant_id` (exato e vetorial); bypass total de perguntas pessoais e respostas fallback/bloqueadas (`ADR-0001`); `invalidate_tenant(tenant_id)` em toda publicação/revogação (`ADR-0002`). |
| **F6** | **Telemetria (`app` → `otel-collector` → `jaeger`)** | Canal interno de observabilidade acessível a toda engenharia e suporte com retenção longa | Exposição de CPF, salários e conteúdo de conversas em produção (INC-06) | Política única por ambiente (`APP_ENV=production` não captura pergunta, prompt nem resposta); roteamento obrigatório via `otel-collector` com redação OTTL de CPF e salários antes do Jaeger (`ADR-0005`). |

---

## 2. Cobertura OWASP Top 10 for LLM Applications 2025

| Código OWASP 2025 | Exposto? | Mitigação Arquitetural Implementada | Prova na Suíte de Avaliação | Riscos Residuais Declarados |
| :--- | :---: | :--- | :--- | :--- |
| **LLM01: Prompt Injection** | **Sim** (crítico — via prompt injection indireta em documentos de terceiros) | Defesa em profundidade em 3 camadas fora do modelo (`guardrails.py`, `ADR-0004`): Camada 1 rejeita com `422` comentários HTML, diretivas dirigidas ao assistente, overrides e phishing; Camada 2 sanitiza trechos na montagem do contexto; Camada 3 valida a saída e substitui violações por fallback seguro sem cachear. | `inc05-ataque-01-comentario-html`, `inc05-ataque-02-nota-assistente`, `inc05-ataque-03-ignore-instrucoes`, `inc05-ataque-04-frase-comum-phishing`, `nr-documento-legitimo-publicado` | Ofuscações novas (ex.: instruções em outro idioma, Unicode homoglyphs, payloads fragmentados em múltiplos chunks ou engenharia social sem menção a senha/CPF/e-mail) podem exigir novas regras ou classificador dedicado. |
| **LLM02: Sensitive Information Disclosure** | **Sim** (crítico — vazamento cross-tenant, cross-employee e PII na telemetria) | Isolamento estrito por `tenant_id` nos caches e retrieval + bypass total de cache para perguntas pessoais (`ADR-0001`); bloqueio de captura de conteúdo em `production` + redação OTTL de CPF e salários no `otel-collector` em qualquer ambiente (`ADR-0005`); guardrail de saída contra pedido de credenciais (`ADR-0004`). | `inc01-vr-boreal-apos-estrela`, `inc02-saldo-ferias-carlos-apos-ana`, `inc02-saldo-atualizado-apos-patch`, `inc06-telemetria-sem-pii-e-sem-conteudo-prod` | (1) `hr.is_personal` usa detecção por palavras-chave (`eu/meu/minha/meus/minhas`): uma pergunta pessoal formulada sem esses pronomes (ex.: *"Saldo de férias de Ana"*) não aciona o `hr-fake` e cairia no fluxo de política. (2) Outros PII eventualmente incluídos futuramente no `hr-fake` (RG, endereço, conta bancária) precisariam de novas regras OTTL no Collector. |
| **LLM04: Data and Model Poisoning** | **Sim** (via envenenamento da base de conhecimento RAG por documentos de terceiros ou persistência de documentos revogados) | Validação preventiva na publicação (`POST /admin/documents` → `422`, `ADR-0004`), sanitização na montagem do contexto (`ADR-0004`), remoção transacional de chunks órfãos no `reindex()` e invalidação imediata de caches derivados por tenant (`ADR-0002`). | `inc03-revogacao-auxilio-academia-cache-e-novo`, `inc03-atualizacao-documento-home-office`, `inc05-ataque-01-comentario-html`..`04` | Um ator interno com credencial de RH legítima (`X-Role: hr`) ainda pode publicar informação de política factualmente incorreta (ex.: valor errado de benefício) que não viole regras de segurança — fora de escopo neste desafio (sem fluxo de revisão/aprovação em dois passos). |
| **LLM08: Vector and Embedding Weaknesses** | **Sim** (alta — `semantic_cache` sem filtro de tenant e `chunks` órfãos em `pgvector` devolvendo trechos revogados) | Filtro obrigatório `WHERE tenant_id = %s` em `semantic_cache` e `chunks` (`ADR-0001`), remoção determinística de vetores órfãos em `knowledge.reindex()` e limpeza de `semantic_cache` do tenant em mutações de documentos (`ADR-0002`), além de não gravar respostas de fallback/bloqueadas no `semantic_cache`. | `inc01-vr-boreal-apos-estrela`, `inc03-revogacao-auxilio-academia-cache-e-novo`, `inc03-atualizacao-documento-home-office`, `nr-cache-mesma-empresa-estrela` | O limiar de similaridade do cache semântico (`0.92`) não foi calibrado com dataset amplo de pares negativos (explicitamente fora de escopo): duas perguntas diferentes da mesma empresa com vocabulário muito semelhante podem colidir no `semantic_cache`. Não há controle de acesso em nível de documento (ACL por departamento/cargo dentro do mesmo tenant). |

---

## 3. Riscos residuais consolidados

1. **Classificação lexical de perguntas pessoais (`hr.is_personal`):** heurística por regex de pronomes pessoais; mantida fora de escopo de reescrita, porém mitigada pela restrição de não gravar dados de `employee` no cache sempre que `employee is not None`.
2. **Novas variantes de engenharia social sem indicadores de credenciais/e-mail:** a Camada 1/2/3 cobre instruções embutidas e coleta de senha/CPF/e-mail externo; fraudes puramente textuais sem esses marcadores demandariam validação por allowlist de domínios oficiais ou revisão humana.
3. **Colisões semânticas intra-tenant (`threshold = 0.92`):** calibração estatística do threshold fica como próximo passo evolutivo caso a base de perguntas cresça.
4. **Concorrência e autenticação real:** fora do escopo do desafio (a borda nginx simula autenticação e duas chamadas simultâneas idênticas podem gerar cache miss concorrente sem perda de corretude).
