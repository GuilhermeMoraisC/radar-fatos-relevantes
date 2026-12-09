"""Provedor Claude (API da Anthropic).

Usa "tool use" com tool_choice forçado: o Claude é obrigado a responder chamando
a ferramenta, e os argumentos da chamada já chegam como JSON no formato do schema.
"""

from __future__ import annotations

from dataclasses import dataclass

from radar.llm.base import ErroLLM, ProvedorLLM


@dataclass
class ProvedorAnthropic(ProvedorLLM):
    api_key: str = ""
    max_tokens: int = 4096

    def __post_init__(self) -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise ErroLLM("Instale o pacote: pip install anthropic") from exc
        if not self.api_key:
            raise ErroLLM("Defina ANTHROPIC_API_KEY no .env para usar o Claude.")
        self._cliente = anthropic.Anthropic(api_key=self.api_key)

    def _gerar_json(self, sistema, usuario, schema, nome_schema):
        try:
            resposta = self._cliente.messages.create(
                model=self.modelo,
                max_tokens=self.max_tokens,
                # o prompt de sistema se repete em todo documento: o cache barateia
                system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
                tools=[
                    {
                        "name": nome_schema,
                        "description": "Registra o resultado estruturado da análise.",
                        "input_schema": schema,
                    }
                ],
                tool_choice={"type": "tool", "name": nome_schema},
                messages=[{"role": "user", "content": usuario}],
            )
        except Exception as exc:
            raise ErroLLM(f"Falha na API da Anthropic: {exc}") from exc

        for bloco in resposta.content:
            if getattr(bloco, "type", "") == "tool_use":
                uso = resposta.usage
                return dict(bloco.input), uso.input_tokens, uso.output_tokens
        raise ErroLLM("O Claude não devolveu a chamada de ferramenta esperada.")
