"""One place to build LLMs: model from env, always with a request timeout."""

import os

from crewai import LLM


def build_llm(role_env: str = "INTAKE_MODEL") -> LLM:
    """Per-agent override (e.g. INTAKE_MODEL), else MODEL. Never crewai's default."""
    model = os.getenv(role_env) or os.getenv("MODEL")
    if not model:
        raise RuntimeError(
            f"Set MODEL (or {role_env}) in .env, e.g. MODEL=anthropic/claude-sonnet-5-5"
        )
    return LLM(
        model=model,
        timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
        max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
    )
