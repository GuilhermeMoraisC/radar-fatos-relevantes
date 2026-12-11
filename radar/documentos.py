"""Download do arquivo de cada documento e extração do texto."""

from __future__ import annotations

import io
import re

import requests

from radar.cvm import CABECALHO_HTTP


class DocumentoIndisponivel(Exception):
    """O arquivo não pôde ser baixado ou não tem texto extraível."""


def baixar_arquivo(link: str) -> bytes:
    if not link:
        raise DocumentoIndisponivel("Documento sem link de download.")
    resposta = requests.get(link, headers=CABECALHO_HTTP, timeout=120)
    resposta.raise_for_status()
    return resposta.content


def extrair_texto(conteudo: bytes) -> str:
    """Extrai texto de PDF ou XML; senão, tenta tratar como HTML/texto."""
    if conteudo[:5] == b"%PDF-":
        texto = _texto_pdf(conteudo)
    elif conteudo.lstrip()[:5] == b"<?xml":
        texto = _texto_xml(conteudo)
    else:
        texto = _texto_html(conteudo.decode("utf-8", errors="ignore"))
    texto = re.sub(r"[ \t]+", " ", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    if len(texto) < 40:
        raise DocumentoIndisponivel(
            "Pouco ou nenhum texto extraído (pode ser um PDF escaneado, sem camada de texto)."
        )
    return texto


def _texto_pdf(conteudo: bytes) -> str:
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(conteudo))
    return "\n".join((pagina.extract_text() or "") for pagina in leitor.pages)


def _texto_xml(conteudo: bytes) -> str:
    """XML estruturado (ex.: aviso de rendimentos de FII) como linhas "Campo: valor".

    Só tirar as tags deixaria valores soltos ("2026-09-30 1.15 2026-10-13"), sem dizer
    qual é a data-base e qual é o pagamento; os nomes dos campos dão esse contexto ao LLM.
    """
    from xml.etree import ElementTree

    try:
        raiz = ElementTree.fromstring(conteudo)
    except ElementTree.ParseError:
        return _texto_html(conteudo.decode("utf-8", errors="ignore"))
    linhas: list[str] = []

    def visitar(elemento, nivel: int) -> None:
        valor = (elemento.text or "").strip()
        filhos = list(elemento)
        if filhos:
            linhas.append(f"{'  ' * nivel}{elemento.tag}:")
            for filho in filhos:
                visitar(filho, nivel + 1)
        elif valor:
            linhas.append(f"{'  ' * nivel}{elemento.tag}: {valor}")

    visitar(raiz, 0)
    return "\n".join(linhas)


def _texto_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return re.sub(r"<[^>]+>", " ", html)


def obter_texto(link: str) -> str:
    return extrair_texto(baixar_arquivo(link))
