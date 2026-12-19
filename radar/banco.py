"""Histórico em SQLite: evita processar (e pagar) o mesmo documento duas vezes."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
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
    processado_em   TEXT NOT NULL,
    assinatura      TEXT                  -- impressão digital do texto (radar/similaridade.py)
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
        self._migrar()

    def _migrar(self) -> None:
        """Bancos criados antes da coluna de assinatura ganham a coluna (vazia)."""
        colunas = {linha["name"] for linha in self.conexao.execute("PRAGMA table_info(documentos)")}
        if "assinatura" not in colunas:
            self.conexao.execute("ALTER TABLE documentos ADD COLUMN assinatura TEXT")
            self.conexao.commit()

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
        assinatura: list[int] | None = None,
    ) -> None:
        self.conexao.execute(
            """INSERT OR REPLACE INTO documentos
               (protocolo, versao, cnpj, companhia, ticker, setor, categoria, tipo, assunto,
                data_entrega, link, status, relevante, tipo_evento, motivo_triagem,
                provedor_triagem, resumo_json, provedor_resumo, erro, processado_em, assinatura)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                doc.protocolo, doc.versao, doc.cnpj, doc.companhia, doc.ticker, doc.setor,
                doc.categoria, doc.tipo, doc.assunto, doc.data_entrega.isoformat(), doc.link,
                status,
                None if relevante is None else int(relevante),
                tipo_evento, motivo_triagem, provedor_triagem,
                json.dumps(resumo, ensure_ascii=False) if resumo else None,
                provedor_resumo, erro,
                datetime.now().isoformat(timespec="seconds"),
                json.dumps(assinatura) if assinatura else None,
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

    def resumidos_por_protocolo(self, protocolos: list[str]) -> list[sqlite3.Row]:
        """Os resumos destes protocolos (os desta execução), na ordem do relatório."""
        if not protocolos:
            return []
        marcas = ",".join("?" * len(protocolos))
        return self.conexao.execute(
            f"""SELECT * FROM documentos
                WHERE status = 'resumido' AND protocolo IN ({marcas})
                ORDER BY setor, data_entrega DESC, companhia""",
            protocolos,
        ).fetchall()

    def resumidos_processados_em(self, dia: date) -> list[sqlite3.Row]:
        """Os resumos feitos neste dia (todas as execuções do dia), na ordem do relatório."""
        return self.conexao.execute(
            """SELECT * FROM documentos
               WHERE status = 'resumido' AND substr(processado_em, 1, 10) = ?
               ORDER BY setor, data_entrega DESC, companhia""",
            (dia.isoformat(),),
        ).fetchall()

    def ficha_anterior(self, ticker: str, antes_de: date, excluir: str = "") -> dict | None:
        """A ficha mensal mais recente do fundo entregue antes de `antes_de` (radar/fichas.py)."""
        linha = self.conexao.execute(
            """SELECT resumo_json FROM documentos
               WHERE ticker = ? AND protocolo != ? AND status = 'resumido' AND data_entrega < ?
                 AND resumo_json LIKE '%"ficha":%'
               ORDER BY data_entrega DESC, processado_em DESC LIMIT 1""",
            (ticker, excluir, antes_de.isoformat()),
        ).fetchone()
        return json.loads(linha["resumo_json"])["ficha"] if linha else None

    def recentes_do_ticker(self, ticker: str, ate: date, dias: int, excluir: str = "") -> list[sqlite3.Row]:
        """Documentos da mesma empresa ou fundo entregues nos `dias` anteriores a `ate`."""
        return self.conexao.execute(
            """SELECT * FROM documentos
               WHERE ticker = ? AND protocolo != ? AND status IN ('resumido', 'descartado')
                 AND data_entrega BETWEEN ? AND ?
               ORDER BY data_entrega DESC, processado_em DESC""",
            (ticker, excluir, (ate - timedelta(days=dias)).isoformat(), ate.isoformat()),
        ).fetchall()

    def contagem_desde(self, desde: date) -> dict[str, int]:
        linhas = self.conexao.execute(
            "SELECT status, COUNT(*) AS n FROM documentos WHERE data_entrega >= ? GROUP BY status",
            (desde.isoformat(),),
        ).fetchall()
        return {linha["status"]: linha["n"] for linha in linhas}
