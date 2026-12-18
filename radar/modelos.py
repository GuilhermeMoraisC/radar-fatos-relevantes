"""Formatos de saída esperados dos LLMs (validados com Pydantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TiposEvento = Literal[
    "proventos",
    "resultado",
    "operacional",
    "fusao_aquisicao",
    "governanca",
    "guidance",
    "regulatorio",
    "captacao_divida",
    "outro",
]


class Triagem(BaseModel):
    relevante: bool
    tipo_evento: TiposEvento = "outro"
    motivo: str = Field(default="", description="Uma frase explicando a decisão.")


class Provento(BaseModel):
    tipo: str = Field(description="Dividendos, JCP, bonificação etc.")
    valor_por_acao: str | None = Field(default=None, description="Como consta no documento, ex.: R$ 0,25")
    classe_acao: str | None = None
    data_com: str | None = None
    data_pagamento: str | None = None


class Resumo(BaseModel):
    titulo: str
    tipo_evento: TiposEvento
    resumo: str
    pontos_chave: list[str] = Field(default_factory=list)
    proventos: list[Provento] = Field(default_factory=list)
    numeros_citados: list[str] = Field(default_factory=list)
    impacto: Literal["positivo", "negativo", "neutro", "incerto"] = "incerto"
    justificativa_impacto: str = ""
    # comparação com os documentos recentes da mesma empresa (ver radar/analise.py)
    novidade: Literal["novo", "atualizacao", "repeticao"] = "novo"
    o_que_mudou: str = ""


# Schemas escritos à mão (sem $ref) para funcionar igual em todos os provedores.
_TIPOS = list(TiposEvento.__args__)

SCHEMA_TRIAGEM = {
    "type": "object",
    "properties": {
        "relevante": {
            "type": "boolean",
            "description": "true se o documento traz informação que pode afetar a tese ou o preço",
        },
        "tipo_evento": {"type": "string", "enum": _TIPOS},
        "motivo": {"type": "string", "description": "Uma frase explicando a decisão"},
    },
    "required": ["relevante", "tipo_evento", "motivo"],
}

SCHEMA_RESUMO = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string", "description": "Título curto e informativo, até 90 caracteres"},
        "tipo_evento": {"type": "string", "enum": _TIPOS},
        "resumo": {"type": "string", "description": "2 a 4 frases objetivas"},
        "pontos_chave": {"type": "array", "items": {"type": "string"}, "description": "Até 5 pontos"},
        "proventos": {
            "type": "array",
            "description": "Somente se o documento anunciar proventos; senão, lista vazia",
            "items": {
                "type": "object",
                "properties": {
                    "tipo": {"type": "string"},
                    "valor_por_acao": {"type": ["string", "null"]},
                    "classe_acao": {"type": ["string", "null"]},
                    "data_com": {"type": ["string", "null"]},
                    "data_pagamento": {"type": ["string", "null"]},
                },
                "required": ["tipo"],
            },
        },
        "numeros_citados": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Números importantes copiados do documento, com unidade",
        },
        "impacto": {"type": "string", "enum": ["positivo", "negativo", "neutro", "incerto"]},
        "justificativa_impacto": {"type": "string"},
        "novidade": {
            "type": "string",
            "enum": ["novo", "atualizacao", "repeticao"],
            "description": "Comparando com os documentos recentes da mesma empresa",
        },
        "o_que_mudou": {
            "type": "string",
            "description": "Se atualizacao: 1 ou 2 frases só com o que é novo. Se repeticao: qual documento repete.",
        },
    },
    "required": ["titulo", "tipo_evento", "resumo", "pontos_chave", "proventos", "impacto", "novidade"],
}
