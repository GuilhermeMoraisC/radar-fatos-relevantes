"""Provedor para APIs compatíveis com o formato da OpenAI.

Serve tanto para o Gemini (endpoint de compatibilidade do Google) quanto para o
Ollama rodando localmente — os dois aceitam o SDK `openai` trocando a base_url.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from radar.llm.base import ErroLLM, ProvedorLLM, extrair_json

URL_GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"


@dataclass
class ProvedorOpenAICompat(ProvedorLLM):
    base_url: str = ""
    api_key: str = "sem-chave"
    max_tokens: int = 8192  # a ficha de FII é maior que um resumo; 4096 cortava o JSON
    temperatura: float = 0.1

    def __post_init__(self) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise ErroLLM("Instale o pacote: pip install openai") from exc
        self._cliente = OpenAI(base_url=self.base_url, api_key=self.api_key or "sem-chave")

    def _gerar_json(self, sistema, usuario, schema, nome_schema):
        instrucao = (
            f"{sistema}\n\nResponda SOMENTE com um objeto JSON válido, sem texto antes ou "
            f"depois, seguindo exatamente este JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
        )
        try:
            resposta = self._cliente.chat.completions.create(
                model=self.modelo,
                messages=[
                    {"role": "system", "content": instrucao},
                    {"role": "user", "content": usuario},
                ],
                response_format={"type": "json_object"},
                temperature=self.temperatura,
                max_tokens=self.max_tokens,
            )
        except Exception as exc:
            raise ErroLLM(f"Falha ao chamar {self.nome} ({self.base_url}): {exc}") from exc

        texto = resposta.choices[0].message.content or ""
        uso = resposta.usage
        entrada = getattr(uso, "prompt_tokens", 0) if uso else 0
        saida = getattr(uso, "completion_tokens", 0) if uso else 0
        return extrair_json(texto), entrada, saida
