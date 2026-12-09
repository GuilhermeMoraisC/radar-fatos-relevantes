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
    """Extrai texto de PDF; se não for PDF, tenta tratar como HTML/texto."""
    if conteudo[:5] == b"%PDF-":
        texto = _texto_pdf(conteudo)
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


def _texto_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return re.sub(r"<[^>]+>", " ", html)


def obter_texto(link: str) -> str:
    return extrair_texto(baixar_arquivo(link))
