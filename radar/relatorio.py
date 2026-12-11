"""Gera o relatório em Markdown a partir do histórico."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from radar.banco import Banco
from radar.config import PASTA_RELATORIOS

ICONE_IMPACTO = {"positivo": "🟢", "negativo": "🔴", "neutro": "⚪", "incerto": "🟡"}


def montar_relatorio(
    banco: Banco, desde: date, hoje: date | None = None,
    titulo: str = "Radar de fatos relevantes", rotulo_valor: str = "Valor/ação",
) -> str:
    hoje = hoje or date.today()
    linhas = banco.resumidos_desde(desde)
    contagem = banco.contagem_desde(desde)

    partes = [
        f"# {titulo} — {hoje:%d/%m/%Y}",
        "",
        f"Documentos entregues desde {desde:%d/%m/%Y}: "
        f"{contagem.get('resumido', 0)} resumidos, "
        f"{contagem.get('descartado', 0)} descartados (triagem ou versão em inglês), "
        f"{contagem.get('erro', 0)} com erro.",
        "",
    ]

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
            icone = ICONE_IMPACTO.get(resumo.get("impacto", "incerto"), "🟡")
            data_entrega = date.fromisoformat(linha["data_entrega"])
            partes.append(f"### {icone} {linha['ticker']} — {resumo['titulo']}")
            partes.append(
                f"*{linha['categoria']} · {data_entrega:%d/%m/%Y} · "
                f"[documento original]({linha['link']})*"
            )
            partes += ["", resumo["resumo"], ""]
            for ponto in resumo.get("pontos_chave", []):
                partes.append(f"- {ponto}")
            if resumo.get("justificativa_impacto"):
                partes += ["", f"**Impacto ({resumo.get('impacto')}):** {resumo['justificativa_impacto']}"]
            partes.append("")

    partes += ["---", "Gerado automaticamente a partir de documentos públicos da CVM. Não é recomendação de investimento."]
    return "\n".join(partes)


def salvar_relatorio(conteudo: str, hoje: date | None = None, pasta: Path = PASTA_RELATORIOS) -> Path:
    hoje = hoje or date.today()
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{hoje.isoformat()}.md"
    destino.write_text(conteudo, encoding="utf-8")
    return destino
