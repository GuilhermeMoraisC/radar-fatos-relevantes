"""Interface comum aos provedores de LLM.

Todo provedor recebe um prompt e um JSON Schema e devolve um dicionário que segue
esse schema. Assim o resto do sistema não sabe (nem precisa saber) se quem
respondeu foi o Claude, o Gemini ou um modelo rodando no seu PC.
"""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class ErroLLM(Exception):
    """Falha ao chamar o provedor ou ao interpretar a resposta."""


@dataclass
class Uso:
    """Contabiliza chamadas e tokens, para comparar custo entre provedores."""

    chamadas: int = 0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    segundos: float = 0.0

    def somar(self, entrada: int, saida: int, segundos: float) -> None:
        self.chamadas += 1
        self.tokens_entrada += entrada or 0
        self.tokens_saida += saida or 0
        self.segundos += segundos


@dataclass
class ProvedorLLM(ABC):
    nome: str
    modelo: str
    uso: Uso = field(default_factory=Uso)

    def gerar_json(self, sistema: str, usuario: str, schema: dict, nome_schema: str) -> dict:
        inicio = time.perf_counter()
        dados, entrada, saida = self._gerar_json(sistema, usuario, schema, nome_schema)
        self.uso.somar(entrada, saida, time.perf_counter() - inicio)
        return dados

    @abstractmethod
    def _gerar_json(
        self, sistema: str, usuario: str, schema: dict, nome_schema: str
    ) -> tuple[dict, int, int]:
        """Devolve (dados, tokens_entrada, tokens_saida)."""

    @property
    def rotulo(self) -> str:
        return f"{self.nome}:{self.modelo}"


def extrair_json(texto: str) -> dict:
    """Interpreta JSON mesmo quando o modelo o embrulha em ```json ... ``` ou texto extra."""
    texto = (texto or "").strip()
    bloco = re.search(r"```(?:json)?\s*(\{.*\})\s*```", texto, re.DOTALL)
    if bloco:
        texto = bloco.group(1)
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        inicio, fim = texto.find("{"), texto.rfind("}")
        if inicio != -1 and fim > inicio:
            try:
                return json.loads(texto[inicio : fim + 1])
            except json.JSONDecodeError:
                pass
    raise ErroLLM(f"Resposta não é um JSON válido: {texto[:300]!r}")
