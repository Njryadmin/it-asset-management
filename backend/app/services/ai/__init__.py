"""AI assistant services (v3.1): semantic Q&A, advisory engine, import/export shaping.

Design rules:

* The rule + statistics engine is the product: everything works with no model
  configured. An LLM is an optional enhancement (see :mod:`app.services.ai.llm`).
* Row-level data is never sent to an external model; only the question text,
  header texts and aggregate numbers leave the process.
* No free-form text-to-SQL: questions are mapped onto a fixed intent registry
  (:mod:`app.services.ai.intent`) whose queries are hand-written and always
  apply the caller's data scope (:mod:`app.services.ai.semantic`).
* Every response key that identifies data is camelCase (the frontend response
  interceptor rewrites snake_case keys, so column keys, row keys and field keys
  must already be camelCase and identical everywhere).

Modules:

``intent``       Chinese rule parser -> intent + params (time window, department, ...)
``semantic``     metric/dimension registry + parameterised, scoped queries
``advisor``      rule/statistics engine producing suggestion cards
``llm``          optional OpenAI-compatible / Ollama client (fail-open)
``shaping``      CSV/XLSX parsing, header mapping, normalisation, duplicate checks
``export_plan``  natural-language export instruction -> export plan (plan only)
"""
from __future__ import annotations

__all__ = [
    "advisor",
    "export_plan",
    "intent",
    "llm",
    "semantic",
    "shaping",
]
