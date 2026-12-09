"""Histórico em SQLite: evita processar (e pagar) o mesmo documento duas vezes."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from radar.config import PASTA_DADOS
from radar.cvm import DocumentoCVM

ESQUEMA = """
CREATE TABLE IF NOT EXISTS documentos (
    protocolo       TEXT PRIMARY KEY,
    versao          TEXT,
    cnpj            TEXT,
    companhia       TEXT,
    ticker          TEXT,
    setor           TEXT,
    categoria       TEXT,
    tipo            TEXT,
    assunto         TEXT,
    data_entrega    TEXT,
    link            TEXT,
    status          TEXT NOT NULL,        -- descartado | resumido | erro
    relevante       INTEGER,
    tipo_evento     TEXT,
    motivo_triagem  TEXT,
    provedor_triagem TEXT,
    resumo_json     TEXT,
    provedor_resumo TEXT,
    erro            TEXT,
    processado_em   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documentos_entrega ON documentos (data_entrega);
"""


class Banco:
    def __init__(self, caminho: Path | str = PASTA_DADOS / "radar.db"):
        if str(caminho) != ":memory:":
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self.conexao = sqlite3.connect(str(caminho))
        self.conexao.row_factory = sqlite3.Row
        self.conexao.executescript(ESQUEMA)

    def ja_processado(self, protocolo: str, versao: str) -> bool:
        linha = self.conexao.execute(
            "SELECT versao, status FROM documentos WHERE protocolo = ?", (protocolo,)
        ).fetchone()
        # documentos com erro são tentados de novo; reapresentações (versão nova) também
        return linha is not None and linha["status"] != "erro" and linha["versao"] == versao

    def salvar(
        self,
        doc: DocumentoCVM,
        status: str,
        *,
        relevante: bool | None = None,
        tipo_evento: str | None = None,
        motivo_triagem: str | None = None,
        provedor_triagem: str | None = None,
        resumo: dict | None = None,
        provedor_resumo: str | None = None,
        erro: str | None = None,
    ) -> None:
        self.conexao.execute(
            """INSERT OR REPLACE INTO documentos VALUES
               (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                doc.protocolo, doc.versao, doc.cnpj, doc.companhia, doc.ticker, doc.setor,
                doc.categoria, doc.tipo, doc.assunto, doc.data_entrega.isoformat(), doc.link,
                status,
                None if relevante is None else int(relevante),
                tipo_evento, motivo_triagem, provedor_triagem,
                json.dumps(resumo, ensure_ascii=False) if resumo else None,
                provedor_resumo, erro,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        self.conexao.commit()

    def resumidos_desde(self, desde: date) -> list[sqlite3.Row]:
        return self.conexao.execute(
            """SELECT * FROM documentos
               WHERE status = 'resumido' AND data_entrega >= ?
               ORDER BY setor, data_entrega DESC, companhia""",
            (desde.isoformat(),),
        ).fetchall()

    def contagem_desde(self, desde: date) -> dict[str, int]:
        linhas = self.conexao.execute(
            "SELECT status, COUNT(*) AS n FROM documentos WHERE data_entrega >= ? GROUP BY status",
            (desde.isoformat(),),
        ).fetchall()
        return {linha["status"]: linha["n"] for linha in linhas}
