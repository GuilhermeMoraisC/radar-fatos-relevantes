"""Detecção simples de idioma, para pular a versão em inglês de documentos.

As companhias costumam entregar o mesmo documento em português e em inglês
(releases de resultados, fatos relevantes, avisos). O assunto não é confiável para
separar os dois ("Earnings Release - Português", "Earnings 4T25" sem versão em PT),
então olhamos o próprio texto: palavras curtas e muito frequentes de cada idioma.
"""

from __future__ import annotations

import re

# Palavras funcionais: aparecem em qualquer texto do idioma, mas quase nunca no outro.
PALAVRAS_PT = frozenset(
    "de da do das dos que não para com uma por pela pelo nas nos ao aos foi são "
    "como mais também sobre está será às".split()
)
PALAVRAS_EN = frozenset(
    "the of and to which with for that this from by are was were will has have "
    "its on be been is an".split()
)

_PALAVRA = re.compile(r"[a-zà-ú]+")


def contar(texto: str) -> tuple[int, int]:
    """Quantas palavras funcionais de português e de inglês aparecem no texto."""
    palavras = _PALAVRA.findall(texto.lower())
    pt = sum(1 for p in palavras if p in PALAVRAS_PT)
    en = sum(1 for p in palavras if p in PALAVRAS_EN)
    return pt, en


def parece_ingles(texto: str) -> bool:
    """True quando o documento está em inglês e pode ser pulado."""
    pt, en = contar(texto[:20_000])
    if en < 15:  # pouca evidência (título, tabela, PDF escaneado): na dúvida, resume
        return False
    # Quase nada de português. A folga absorve nomes próprios ("Banco do Brasil") e
    # trechos em PT dentro da versão inglesa. Medido em documentos reais de 2026:
    # versões em inglês ficaram em até 15% (pt/en); bilíngues, acima de 84%.
    return pt < en * 0.25
