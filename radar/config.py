"""Leitura de configuração: variáveis de ambiente (.env) e lista de empresas (YAML)."""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
PASTA_DADOS = RAIZ / "data"
PASTA_RELATORIOS = RAIZ / "relatorios"
ARQUIVO_EMPRESAS = RAIZ / "config" / "empresas.yaml"
ARQUIVO_FIIS = RAIZ / "config" / "fiis.yaml"


def carregar_env() -> None:
    """Carrega o .env da raiz do projeto, se o python-dotenv estiver instalado."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(RAIZ / ".env")


def normalizar(texto: str) -> str:
    """Maiúsculas, sem acentos e sem espaços repetidos — para comparar nomes."""
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(sem_acento.upper().split())


def so_digitos(texto: str) -> str:
    return "".join(c for c in (texto or "") if c.isdigit())


@dataclass
class Empresa:
    ticker: str
    setor: str
    busca: list[str] = field(default_factory=list)
    cnpj: str | None = None

    def casa_com(self, nome_companhia: str, cnpj_companhia: str) -> bool:
        if self.cnpj:
            return so_digitos(self.cnpj) == so_digitos(cnpj_companhia)
        nome = normalizar(nome_companhia)
        return bool(self.busca) and all(normalizar(t) in nome for t in self.busca)


@dataclass
class ConfigRadar:
    empresas: list[Empresa]
    categorias: list[str]
    sempre_resumir: list[str]
    # categoria -> tipos aceitos; categoria ausente aceita qualquer tipo
    tipos: dict[str, list[str]] = field(default_factory=dict)
    # categorias que vão para o e-mail de resultados (o resto vai para o de notícias)
    resultados: list[str] = field(default_factory=list)

    def empresa_de(self, nome_companhia: str, cnpj_companhia: str) -> Empresa | None:
        for empresa in self.empresas:
            if empresa.casa_com(nome_companhia, cnpj_companhia):
                return empresa
        return None

    def categoria_monitorada(self, categoria: str) -> bool:
        alvo = normalizar(categoria)
        return any(normalizar(c) == alvo for c in self.categorias)

    def tipo_monitorado(self, categoria: str, tipo: str) -> bool:
        alvo = normalizar(categoria)
        for cat, aceitos in self.tipos.items():
            if normalizar(cat) == alvo:
                return normalizar(tipo) in {normalizar(t) for t in aceitos}
        return True

    def e_resultado(self, categoria: str) -> bool:
        alvo = normalizar(categoria)
        return any(normalizar(c) == alvo for c in self.resultados)

    def dispensa_triagem(self, categoria: str) -> bool:
        alvo = normalizar(categoria)
        return any(normalizar(c) == alvo for c in self.sempre_resumir)


def carregar_config(caminho: Path = ARQUIVO_EMPRESAS) -> ConfigRadar:
    with open(caminho, encoding="utf-8") as arq:
        dados = yaml.safe_load(arq) or {}
    empresas = []
    for item in dados.get("empresas") or dados.get("fundos") or []:
        busca = item.get("busca") or []
        if isinstance(busca, str):
            busca = [busca]
        empresas.append(
            Empresa(
                ticker=item["ticker"],
                setor=item.get("setor", "Outros"),
                busca=busca,
                cnpj=str(item["cnpj"]) if item.get("cnpj") else None,
            )
        )
    return ConfigRadar(
        empresas=empresas,
        categorias=dados.get("categorias", ["Fato Relevante"]),
        sempre_resumir=dados.get("sempre_resumir", ["Fato Relevante"]),
        tipos=dados.get("tipos") or {},
        resultados=dados.get("resultados") or [],
    )


def env(nome: str, padrao: str | None = None) -> str | None:
    valor = os.getenv(nome)
    return valor if valor not in (None, "") else padrao
