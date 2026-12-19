"""Gera o relatório em Markdown a partir do histórico."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from radar.banco import Banco
from radar.config import PASTA_RELATORIOS, ConfigRadar
from radar.fichas import renderizar as renderizar_ficha

ICONE_IMPACTO = {"positivo": "🟢", "negativo": "🔴", "neutro": "⚪", "incerto": "🟡"}


def introducao_periodo(banco: Banco, desde: date) -> str:
    contagem = banco.contagem_desde(desde)
    return (
        f"Documentos entregues desde {desde:%d/%m/%Y}: "
        f"{contagem.get('resumido', 0)} resumidos, "
        f"{contagem.get('descartado', 0)} descartados (triagem, repetidos ou versão em inglês), "
        f"{contagem.get('erro', 0)} com erro."
    )


def separar(linhas: list, config: ConfigRadar) -> tuple[list, list]:
    """Divide os resumos em (notícias, resultados) pelas categorias de `resultados` da config."""
    noticias = [linha for linha in linhas if not config.e_resultado(linha["categoria"])]
    resultados = [linha for linha in linhas if config.e_resultado(linha["categoria"])]
    return noticias, resultados


def montar_relatorio(
    linhas: list, titulo: str, hoje: date | None = None,
    rotulo_valor: str = "Valor/ação", introducao: str = "",
) -> str:
    """Relatório em Markdown com os resumos `linhas` (linhas da tabela documentos)."""
    hoje = hoje or date.today()
    partes = [f"# {titulo} — {hoje:%d/%m/%Y}", ""]
    if introducao:
        partes += [introducao, ""]

    proventos = []
    por_setor: dict[str, list] = defaultdict(list)
    for linha in linhas:
        resumo = json.loads(linha["resumo_json"])
        por_setor[linha["setor"]].append((linha, resumo))
        for p in resumo.get("proventos", []):
            proventos.append((linha["ticker"], p))

    if proventos:
        partes += ["## 💰 Proventos anunciados", "", f"| Ticker | Tipo | {rotulo_valor} | Data-com | Pagamento |", "|---|---|---|---|---|"]
        for ticker, p in proventos:
            partes.append(
                f"| {ticker} | {p.get('tipo') or '-'} | {p.get('valor_por_acao') or '-'} "
                f"| {p.get('data_com') or '-'} | {p.get('data_pagamento') or '-'} |"
            )
        partes.append("")

    if not linhas:
        partes.append("Nenhum documento relevante no período.")

    for setor in sorted(por_setor):
        partes += [f"## {setor}", ""]
        for linha, resumo in por_setor[setor]:
            if resumo.get("ficha"):
                partes += renderizar_ficha(linha, resumo)
                continue
            icone = ICONE_IMPACTO.get(resumo.get("impacto", "incerto"), "🟡")
            data_entrega = date.fromisoformat(linha["data_entrega"])
            atualizacao = resumo.get("novidade") == "atualizacao" and resumo.get("o_que_mudou")
            marca = "🔄 Atualização · " if atualizacao else ""
            partes.append(f"### {icone} {linha['ticker']} — {resumo['titulo']}")
            partes.append(
                f"*{marca}{linha['categoria']} · {data_entrega:%d/%m/%Y} · "
                f"[documento original]({linha['link']})*"
            )
            if atualizacao:
                # assunto já noticiado: só o que mudou, sem repetir o resumo inteiro
                partes += ["", resumo["o_que_mudou"], ""]
                continue
            partes += ["", resumo["resumo"], ""]
            for ponto in resumo.get("pontos_chave", []):
                partes.append(f"- {ponto}")
            if resumo.get("justificativa_impacto"):
                partes += ["", f"**Impacto ({resumo.get('impacto')}):** {resumo['justificativa_impacto']}"]
            partes.append("")

    partes += ["---", "Gerado automaticamente a partir de documentos públicos (CVM e B3). Não é recomendação de investimento."]
    return "\n".join(partes)


def salvar_relatorio(
    conteudo: str, hoje: date | None = None, pasta: Path = PASTA_RELATORIOS, sufixo: str = ""
) -> Path:
    hoje = hoje or date.today()
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{hoje.isoformat()}{sufixo}.md"
    destino.write_text(conteudo, encoding="utf-8")
    return destino
