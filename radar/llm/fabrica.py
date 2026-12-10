"""Cria o provedor certo a partir do nome configurado no .env."""

from __future__ import annotations

from radar.config import env
from radar.llm.base import ErroLLM, ProvedorLLM

PROVEDORES = ("anthropic", "gemini", "ollama")


def criar_provedor(nome: str) -> ProvedorLLM:
    nome = (nome or "").strip().lower()
    if nome == "anthropic":
        from radar.llm.anthropic_provider import ProvedorAnthropic

        return ProvedorAnthropic(
            nome="anthropic",
            modelo=env("ANTHROPIC_MODEL", "claude-haiku-5-5"),
            api_key=env("ANTHROPIC_API_KEY", ""),
        )
    if nome == "gemini":
        from radar.llm.openai_compat import URL_GEMINI, ProvedorOpenAICompat

        chave = env("GEMINI_API_KEY", "")
        if not chave:
            raise ErroLLM("Defina GEMINI_API_KEY no .env para usar o Gemini.")
        return ProvedorOpenAICompat(
            nome="gemini",
            modelo=env("GEMINI_MODEL", "gemini-flash-latest"),
            base_url=URL_GEMINI,
            api_key=chave,
        )
    if nome == "ollama":
        from radar.llm.openai_compat import ProvedorOpenAICompat

        return ProvedorOpenAICompat(
            nome="ollama",
            modelo=env("OLLAMA_MODEL", "qwen2.5:7b"),
            base_url=env("OLLAMA_URL", "http://localhost:11434/v1"),
            api_key="ollama",
        )
    raise ErroLLM(f"Provedor desconhecido: {nome!r}. Use um de: {', '.join(PROVEDORES)}.")
