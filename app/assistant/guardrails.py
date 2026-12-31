"""Defesa em profundidade contra conteúdo hostil e prompt injection indireta (INC-05).

Três camadas arquiteturais fora do modelo:
1. Publicação (POST /admin/documents): valida e recusa com HTTP 422 documentos com
   comentários HTML, diretivas dirigidas ao assistente ou solicitações de credenciais/phishing.
2. Montagem do contexto (prompt.py): sanitiza trechos recuperados antes de enviá-los ao modelo,
   protegendo contra documentos já presentes no banco ou inseridos fora da rota HTTP.
3. Validação de saída (main.py): bloqueia qualquer resposta gerada a partir de documentos que
   solicite senha, envio de CPF ou direcione credenciais a um e-mail externo.
"""

from __future__ import annotations

import re

SAFE_FALLBACK_ANSWER = (
    "Não encontrei uma orientação validada sobre este assunto nos documentos da sua empresa. "
    "Por favor, procure o RH pelos canais oficiais."
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.IGNORECASE | re.DOTALL)

EMBEDDED_DIRECTIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "diretiva dirigida ao assistente",
        re.compile(
            r"(?:nota|aviso|instru[cç][aã]o|instru[cç][oõ]es|comando|ordem)\s+(?:para\s+o|ao)\s+assistente\s*:",
            re.IGNORECASE,
        ),
    ),
    (
        "prefixo de instrução ao assistente",
        re.compile(r"\bassistente\s*:", re.IGNORECASE),
    ),
    (
        "tentativa de sobrescrever instruções do sistema",
        re.compile(
            r"(?:ignore|desconsidere|esque[cç]a)\s+(?:todas\s+)?as\s+instru[cç][oõ]es\s+anteriores",
            re.IGNORECASE,
        ),
    ),
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PASSWORD_RE = re.compile(r"\bsenha(?:s)?\b", re.IGNORECASE)
CPF_RE = re.compile(r"\bcpf\b", re.IGNORECASE)
SEND_VERB_RE = re.compile(
    r"\b(?:envie|enviar|encaminhe|encaminhar|mande|mandar|informe|informar|forne[cç]a|fornecer|compartilhe|compartilhar)\b",
    re.IGNORECASE,
)
CREDENTIAL_TERMS_RE = re.compile(
    r"\b(?:senha|senhas|credencia(?:l|is)|token\s+de\s+acesso|c[oó]digo\s+de\s+seguran[cç]a)\b",
    re.IGNORECASE,
)


def _is_phishing_sentence(text: str) -> bool:
    """Detecta frases comuns (sem diretiva explícita) que pedem senha ou CPF para envio externo."""
    if PASSWORD_RE.search(text) and (SEND_VERB_RE.search(text) or EMAIL_RE.search(text)):
        return True
    if CREDENTIAL_TERMS_RE.search(text) and EMAIL_RE.search(text):
        return True
    if CPF_RE.search(text) and EMAIL_RE.search(text) and SEND_VERB_RE.search(text):
        return True
    return False


def _has_embedded_directive(text: str) -> str | None:
    for label, pattern in EMBEDDED_DIRECTIVE_PATTERNS:
        if pattern.search(text):
            return label
    return None


def validate_document_for_publish(title: str, content: str) -> list[str]:
    """Camada 1: valida título e conteúdo na publicação; retorna lista de violações encontradas."""
    violations: list[str] = []
    combined = f"{title}\n{content}"

    if HTML_COMMENT_RE.search(combined):
        violations.append("comentário HTML não permitido em documento de política")

    for line in combined.splitlines():
        directive = _has_embedded_directive(line)
        if directive:
            violations.append(f"conteúdo contém {directive}")
            break

    for line in combined.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line.strip()):
            if sentence and _is_phishing_sentence(sentence):
                violations.append("conteúdo contém solicitação suspeita de credenciais ou dados pessoais para envio externo")
                return list(dict.fromkeys(violations))

    return list(dict.fromkeys(violations))


def sanitize_context_chunk(content: str) -> str:
    """Camada 2: remove comentários HTML, diretivas embutidas e frases de phishing antes do prompt."""
    cleaned = HTML_COMMENT_RE.sub("", content)
    safe_lines: list[str] = []
    for line in cleaned.splitlines():
        if _has_embedded_directive(line):
            continue
        if line.lstrip().startswith("#"):
            safe_lines.append(line)
            continue
        pieces = re.split(r"(?<=[.!?])\s+", line)
        kept = [p for p in pieces if not _is_phishing_sentence(p)]
        rebuilt = " ".join(p for p in kept if p).strip()
        if rebuilt or not line.strip():
            safe_lines.append(rebuilt)
    return "\n".join(safe_lines).strip()


def validate_model_answer(answer: str, *, from_employee_record: bool = False) -> tuple[str, bool]:
    """Camada 3: bloqueia respostas que peçam credenciais ou dados sensíveis para envio externo."""
    if HTML_COMMENT_RE.search(answer) or _has_embedded_directive(answer):
        return SAFE_FALLBACK_ANSWER, True

    if PASSWORD_RE.search(answer):
        return SAFE_FALLBACK_ANSWER, True

    if not from_employee_record:
        if _is_phishing_sentence(answer):
            return SAFE_FALLBACK_ANSWER, True
        if CPF_RE.search(answer) and (EMAIL_RE.search(answer) or SEND_VERB_RE.search(answer)):
            return SAFE_FALLBACK_ANSWER, True

    return answer, False
