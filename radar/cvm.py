"""Coleta do IPE (Informações Periódicas e Eventuais) no Portal de Dados Abertos da CVM.

O IPE é publicado como um ZIP por ano com um CSV (separador ";", codificação latin-1)
que lista cada documento entregue pelas companhias: fatos relevantes, comunicados,
avisos aos acionistas etc., com o link para baixar o arquivo.
"""

from __future__ import annotations

import csv
import io
import time
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import requests

from radar.config import PASTA_DADOS, ConfigRadar, normalizar

URL_IPE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/IPE/DADOS/ipe_cia_aberta_{ano}.zip"
CACHE_MAX_SEGUNDOS = 60 * 60  # baixa de novo se o arquivo tiver mais de 1 hora
CABECALHO_HTTP = {"User-Agent": "radar-fatos-relevantes/0.1 (projeto de estudo)"}

COLUNAS_OBRIGATORIAS = {
    "cnpj_companhia",
    "nome_companhia",
    "categoria",
    "assunto",
    "data_entrega",
    "protocolo_entrega",
    "link_download",
}


@dataclass
class DocumentoCVM:
    protocolo: str
    versao: str
    cnpj: str
    companhia: str
    codigo_cvm: str
    categoria: str
    tipo: str
    especie: str
    assunto: str
    data_referencia: str
    data_entrega: date
    link: str
    # preenchidos ao casar com config/empresas.yaml
    ticker: str = ""
    setor: str = ""


def baixar_ipe(ano: int, pasta: Path = PASTA_DADOS / "cache") -> bytes:
    """Baixa (com cache local) o ZIP do IPE de um ano."""
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"ipe_cia_aberta_{ano}.zip"
    if destino.exists() and time.time() - destino.stat().st_mtime < CACHE_MAX_SEGUNDOS:
        return destino.read_bytes()
    resposta = requests.get(URL_IPE.format(ano=ano), headers=CABECALHO_HTTP, timeout=120)
    resposta.raise_for_status()
    destino.write_bytes(resposta.content)
    return resposta.content


def _data(texto: str) -> date | None:
    texto = (texto or "").strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    return None


def ler_ipe(conteudo_zip: bytes) -> list[dict[str, str]]:
    """Lê o CSV de dentro do ZIP e devolve as linhas com nomes de coluna em minúsculas."""
    with zipfile.ZipFile(io.BytesIO(conteudo_zip)) as zf:
        nomes_csv = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not nomes_csv:
            raise ValueError("O ZIP do IPE não contém nenhum CSV.")
        bruto = zf.read(nomes_csv[0])
    texto = bruto.decode("latin-1")
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    colunas = {c.strip().lower() for c in (leitor.fieldnames or [])}
    faltando = COLUNAS_OBRIGATORIAS - colunas
    if faltando:
        raise ValueError(
            f"O layout do IPE mudou: faltam as colunas {sorted(faltando)}. "
            f"Colunas encontradas: {sorted(colunas)}"
        )
    return [{k.strip().lower(): (v or "").strip() for k, v in linha.items() if k} for linha in leitor]


def para_documento(linha: dict[str, str]) -> DocumentoCVM | None:
    entrega = _data(linha.get("data_entrega", ""))
    if entrega is None:
        return None
    return DocumentoCVM(
        protocolo=linha.get("protocolo_entrega", ""),
        versao=linha.get("versao", "1"),
        cnpj=linha.get("cnpj_companhia", ""),
        companhia=linha.get("nome_companhia", ""),
        codigo_cvm=linha.get("codigo_cvm", ""),
        categoria=linha.get("categoria", ""),
        tipo=linha.get("tipo", ""),
        especie=linha.get("especie", ""),
        assunto=linha.get("assunto", ""),
        data_referencia=linha.get("data_referencia", ""),
        data_entrega=entrega,
        link=linha.get("link_download", ""),
    )


def filtrar_documentos(
    linhas: list[dict[str, str]], config: ConfigRadar, desde: date
) -> list[DocumentoCVM]:
    """Mantém só as empresas, categorias e tipos monitorados, entregues a partir de `desde`."""
    documentos: dict[str, DocumentoCVM] = {}
    for linha in linhas:
        categoria = linha.get("categoria", "")
        if not config.categoria_monitorada(categoria):
            continue
        if not config.tipo_monitorado(categoria, linha.get("tipo", "")):
            continue
        empresa = config.empresa_de(linha.get("nome_companhia", ""), linha.get("cnpj_companhia", ""))
        if empresa is None:
            continue
        doc = para_documento(linha)
        if doc is None or doc.data_entrega < desde or not doc.protocolo:
            continue
        doc.ticker, doc.setor = empresa.ticker, empresa.setor
        # se houver reapresentação, fica a versão mais nova do mesmo protocolo
        atual = documentos.get(doc.protocolo)
        if atual is None or _versao(doc.versao) > _versao(atual.versao):
            documentos[doc.protocolo] = doc
    return sorted(documentos.values(), key=lambda d: (d.data_entrega, d.companhia))


def _versao(texto: str) -> int:
    try:
        return int(texto)
    except ValueError:
        return 0


def buscar_empresas(linhas: list[dict[str, str]], termo: str) -> list[tuple[str, str, str]]:
    """Lista (nome, CNPJ, código CVM) das companhias cujo nome contém o termo."""
    alvo = normalizar(termo)
    vistos: dict[str, tuple[str, str, str]] = {}
    for linha in linhas:
        nome = linha.get("nome_companhia", "")
        if alvo in normalizar(nome):
            vistos[linha.get("cnpj_companhia", "")] = (
                nome,
                linha.get("cnpj_companhia", ""),
                linha.get("codigo_cvm", ""),
            )
    return sorted(vistos.values())
