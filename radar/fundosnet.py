"""Coleta de documentos de FIIs no Fundos.NET (B3).

Os fundos imobiliários não entram no IPE da CVM: publicam no Fundos.NET, que tem uma
busca pública paginada por período. Cada registro traz o nome do fundo, a categoria
(Fato Relevante, Relatórios, Aviso aos Cotistas...) e um id para baixar o arquivo
(PDF, ou XML nos avisos estruturados).
"""

from __future__ import annotations

import time
from datetime import date, datetime

import requests

from radar.config import ConfigRadar, normalizar
from radar.cvm import DocumentoCVM

URL_BASE = "https://fnet.bmfbovespa.com.br/fnet/publico"
URL_BUSCA = f"{URL_BASE}/pesquisarGerenciadorDocumentosDados"
URL_DOWNLOAD = f"{URL_BASE}/downloadDocumento?id={{id}}"
TIPO_FUNDO_FII = "1"
POR_PAGINA = 200  # páginas maiores fazem o servidor responder com redirecionamento


class ErroFundosNet(Exception):
    pass


def _sessao() -> requests.Session:
    sessao = requests.Session()
    sessao.headers["User-Agent"] = "Mozilla/5.0 (radar-fatos-relevantes; projeto de estudo)"
    # a busca exige o cookie de sessão que a página do gerenciador cria
    sessao.get(f"{URL_BASE}/abrirGerenciadorDocumentosCVM", timeout=60)
    return sessao


def buscar(desde: date, ate: date | None = None) -> list[dict]:
    """Todos os documentos de FII entregues no período (inclusive)."""
    ate = ate or date.today()
    sessao = _sessao()
    registros: list[dict] = []
    inicio = 0
    while True:
        parametros = {
            "d": "1", "s": str(inicio), "l": str(POR_PAGINA),
            "o[0][dataEntrega]": "desc", "tipoFundo": TIPO_FUNDO_FII,
            "idCategoriaDocumento": "0", "idTipoDocumento": "0", "idEspecieDocumento": "0",
            "situacao": "A", "dataInicial": f"{desde:%d/%m/%Y}", "dataFinal": f"{ate:%d/%m/%Y}",
        }
        resposta = sessao.get(URL_BUSCA, params=parametros, timeout=90, allow_redirects=False)
        if resposta.status_code != 200:
            raise ErroFundosNet(f"Fundos.NET respondeu {resposta.status_code} na busca.")
        dados = resposta.json()
        pagina = dados.get("data") or []
        registros += pagina
        inicio += len(pagina)
        if not pagina or inicio >= int(dados.get("recordsTotal", 0)):
            return registros
        time.sleep(0.3)


def _limpo(texto: str | None) -> str:
    return " ".join((texto or "").split())


def para_documento(registro: dict) -> DocumentoCVM | None:
    try:
        entrega = datetime.strptime(registro["dataEntrega"][:10], "%d/%m/%Y").date()
        identificador = str(registro["id"])
    except (KeyError, TypeError, ValueError):
        return None
    categoria = _limpo(registro.get("categoriaDocumento"))
    tipo = _limpo(registro.get("tipoDocumento"))
    referencia = _limpo(registro.get("dataReferencia"))
    assunto = tipo or categoria
    if referencia:
        assunto += f" (ref. {referencia})"
    return DocumentoCVM(
        protocolo=f"fnet-{identificador}",
        versao=str(registro.get("versao") or 1),
        cnpj="",
        companhia=_limpo(registro.get("descricaoFundo")),
        codigo_cvm="",
        categoria=categoria,
        tipo=tipo,
        especie=_limpo(registro.get("especieDocumento")),
        assunto=assunto,
        data_referencia=referencia,
        data_entrega=entrega,
        link=URL_DOWNLOAD.format(id=identificador),
    )


def filtrar_documentos(registros: list[dict], config: ConfigRadar, desde: date) -> list[DocumentoCVM]:
    """Mantém só os fundos, categorias e tipos monitorados, entregues a partir de `desde`."""
    documentos: dict[str, DocumentoCVM] = {}
    for registro in registros:
        doc = para_documento(registro)
        if doc is None or doc.data_entrega < desde:
            continue
        if not config.categoria_monitorada(doc.categoria) or not config.tipo_monitorado(doc.categoria, doc.tipo):
            continue
        fundo = config.empresa_de(doc.companhia, "")
        if fundo is None:
            continue
        doc.ticker, doc.setor = fundo.ticker, fundo.setor
        documentos[doc.protocolo] = doc
    return sorted(documentos.values(), key=lambda d: (d.data_entrega, d.companhia))


def buscar_fundos(registros: list[dict], termo: str) -> list[tuple[str, int]]:
    """Nomes de fundo (como o Fundos.NET escreve) que contêm o termo, com nº de documentos."""
    alvo = normalizar(termo)
    contagem: dict[str, int] = {}
    for registro in registros:
        nome = _limpo(registro.get("descricaoFundo"))
        pregao = _limpo(registro.get("nomePregao"))
        if alvo in normalizar(nome) or alvo in normalizar(pregao):
            contagem[nome] = contagem.get(nome, 0) + 1
    return sorted(contagem.items(), key=lambda item: -item[1])
