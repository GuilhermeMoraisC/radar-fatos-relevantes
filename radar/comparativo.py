"""Comparativo entre provedores: roda o mesmo resumo em cada modelo e mede o resultado.

Para cada documento, o texto é baixado uma vez e enviado a todos os provedores. Mede:
- formato: a resposta passou na validação do schema (Pydantic)?
- números conferidos: dos números que o modelo citou (valores, datas, proventos), quantos
  aparecem de fato no documento original. É um indicador automático de alucinação.
- latência e tokens de entrada/saída (custo zero nos provedores gratuitos).

Nada é gravado no histórico: o comparativo não interfere no radar diário.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from radar.analise import resumir
from radar.config import RAIZ
from radar.cvm import DocumentoCVM
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.modelos import Resumo

PASTA_RESULTADOS = RAIZ / "resultados"
_NUMERO = re.compile(r"\d+(?:[.,/]\d+)*")


@dataclass
class Execucao:
    provedor: str
    ticker: str
    assunto: str
    ok: bool
    segundos: float
    tokens_entrada: int = 0
    tokens_saida: int = 0
    numeros_citados: int = 0
    numeros_conferidos: int = 0
    impacto: str | None = None
    titulo: str | None = None
    erro: str | None = None
    resumo: dict | None = None


@dataclass
class Agregado:
    provedor: str
    documentos: int = 0
    validos: int = 0
    segundos: float = 0.0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    numeros_citados: int = 0
    numeros_conferidos: int = 0
    erros: list[str] = field(default_factory=list)

    @property
    def taxa_formato(self) -> float:
        return self.validos / self.documentos if self.documentos else 0.0

    @property
    def taxa_numeros(self) -> float | None:
        return self.numeros_conferidos / self.numeros_citados if self.numeros_citados else None

    @property
    def segundos_por_doc(self) -> float:
        return self.segundos / self.documentos if self.documentos else 0.0


def numeros_do_resumo(resumo: Resumo) -> list[str]:
    """Números que o modelo afirmou: os citados, os dos proventos e os do texto do resumo."""
    fontes = [*resumo.numeros_citados, *resumo.pontos_chave, resumo.resumo]
    for p in resumo.proventos:
        fontes += [p.valor_por_acao or "", p.data_com or "", p.data_pagamento or ""]
    achados = []
    for texto in fontes:
        achados += [n for n in _NUMERO.findall(texto) if len(re.sub(r"\D", "", n)) >= 2]
    return list(dict.fromkeys(achados))  # sem repetidos, mantendo a ordem


def conferir_numeros(numeros: list[str], texto_original: str) -> int:
    """Quantos dos números aparecem no documento (ignorando espaços e separadores de milhar)."""
    original = re.sub(r"\s+", "", texto_original)
    so_digitos = re.sub(r"\D", "", texto_original)
    total = 0
    for n in numeros:
        if n in original or (len(n) >= 4 and re.sub(r"\D", "", n) in so_digitos):
            total += 1
    return total


def comparar(
    documentos: list[DocumentoCVM],
    provedores: list[ProvedorLLM],
    obter_texto: Callable[[str], str],
    max_caracteres: int = 200_000,
    pausa: float = 0.0,
    ao_terminar: Callable[[Execucao], None] | None = None,
) -> list[Execucao]:
    execucoes = []
    for doc in documentos:
        try:
            texto = obter_texto(doc.link)
        except Exception as exc:  # documento indisponível vale para todos os provedores
            for p in provedores:
                execucoes.append(Execucao(p.rotulo, doc.ticker, doc.assunto, False, 0.0, erro=f"texto: {exc}"))
            continue

        for provedor in provedores:
            antes = (provedor.uso.tokens_entrada, provedor.uso.tokens_saida)
            inicio = time.perf_counter()
            try:
                resumo = resumir(provedor, doc, texto, max_caracteres)
                numeros = numeros_do_resumo(resumo)
                ex = Execucao(
                    provedor.rotulo, doc.ticker, doc.assunto, True, time.perf_counter() - inicio,
                    numeros_citados=len(numeros), numeros_conferidos=conferir_numeros(numeros, texto),
                    impacto=resumo.impacto, titulo=resumo.titulo, resumo=resumo.model_dump(),
                )
            except ErroLLM as exc:
                erro = " ".join(str(exc).split())[:300]  # uma linha só, para caber na tabela
                ex = Execucao(provedor.rotulo, doc.ticker, doc.assunto, False,
                              time.perf_counter() - inicio, erro=erro)
            ex.tokens_entrada = provedor.uso.tokens_entrada - antes[0]
            ex.tokens_saida = provedor.uso.tokens_saida - antes[1]
            execucoes.append(ex)
            if ao_terminar:
                ao_terminar(ex)
            if pausa:
                time.sleep(pausa)  # respeita o limite por minuto dos planos gratuitos
    return execucoes


def agregar(execucoes: list[Execucao]) -> list[Agregado]:
    por_provedor: dict[str, Agregado] = {}
    for ex in execucoes:
        a = por_provedor.setdefault(ex.provedor, Agregado(ex.provedor))
        a.documentos += 1
        a.segundos += ex.segundos
        a.tokens_entrada += ex.tokens_entrada
        a.tokens_saida += ex.tokens_saida
        if ex.ok:
            a.validos += 1
            a.numeros_citados += ex.numeros_citados
            a.numeros_conferidos += ex.numeros_conferidos
        elif ex.erro:
            a.erros.append(f"{ex.ticker}: {ex.erro}")
    return list(por_provedor.values())


def _pct(valor: float | None) -> str:
    return "-" if valor is None else f"{valor:.0%}"


def montar_tabela(execucoes: list[Execucao], hoje: date | None = None) -> str:
    hoje = hoje or date.today()
    agregados = agregar(execucoes)
    tickers = list(dict.fromkeys(ex.ticker for ex in execucoes))
    partes = [
        f"# Comparativo de provedores — {hoje:%d/%m/%Y}",
        "",
        f"{len(tickers)} documento(s): {', '.join(tickers)}.",
        "",
        "| Provedor | Formato válido | Números conferidos | Tempo/doc | Tokens entrada | Tokens saída |",
        "|---|---|---|---|---|---|",
    ]
    for a in agregados:
        conferidos = _pct(a.taxa_numeros)
        if a.numeros_citados:
            conferidos += f" ({a.numeros_conferidos}/{a.numeros_citados})"
        tempo = f"{a.segundos_por_doc:.1f}".replace(".", ",")
        entrada, saida = (f"{n:,}".replace(",", ".") for n in (a.tokens_entrada, a.tokens_saida))
        partes.append(
            f"| `{a.provedor}` | {_pct(a.taxa_formato)} ({a.validos}/{a.documentos}) | {conferidos} "
            f"| {tempo}s | {entrada} | {saida} |"
        )

    partes += ["", "## Impacto atribuído por documento", "",
               "| Documento | " + " | ".join(f"`{a.provedor}`" for a in agregados) + " |",
               "|---|" + "---|" * len(agregados)]
    for ticker in tickers:
        celulas = []
        for a in agregados:
            ex = next((e for e in execucoes if e.ticker == ticker and e.provedor == a.provedor), None)
            celulas.append(ex.impacto if ex and ex.ok else "erro")
        partes.append(f"| {ticker} | " + " | ".join(celulas) + " |")

    erros = [(a.provedor, e) for a in agregados for e in a.erros]
    if erros:
        partes += ["", "## Erros", ""] + [f"- `{p}` · {e}" for p, e in erros]
    return "\n".join(partes) + "\n"


def salvar(execucoes: list[Execucao], hoje: date | None = None, pasta: Path = PASTA_RESULTADOS) -> tuple[Path, Path]:
    """Grava a tabela (Markdown) e as respostas completas (JSON) para revisão manual."""
    hoje = hoje or date.today()
    pasta.mkdir(parents=True, exist_ok=True)
    md = pasta / f"comparativo-{hoje.isoformat()}.md"
    bruto = pasta / f"comparativo-{hoje.isoformat()}.json"
    md.write_text(montar_tabela(execucoes, hoje), encoding="utf-8")
    bruto.write_text(json.dumps([asdict(e) for e in execucoes], ensure_ascii=False, indent=2), encoding="utf-8")
    return md, bruto
