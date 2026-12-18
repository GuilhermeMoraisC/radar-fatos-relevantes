"""Impressão digital de texto para achar documentos reentregues.

As companhias às vezes entregam o mesmo texto duas vezes: como Fato Relevante e como
Comunicado, ou reapresentam um documento dias depois com outro protocolo. Para não
resumir (nem mandar por e-mail) o mesmo conteúdo de novo, guardamos de cada documento
uma assinatura pequena (bottom-k de sequências de 5 palavras) e comparamos com os
documentos recentes da mesma empresa.

A assinatura tem no máximo K números (cabe no banco sem guardar o texto) e permite
estimar a semelhança de Jaccard entre dois textos.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

K = 128  # tamanho da assinatura
TAMANHO_SEQUENCIA = 5  # palavras por sequência ("shingle")


def _palavras(texto: str) -> list[str]:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", sem_acento.lower())


def _hash(sequencia: str) -> int:
    return int.from_bytes(hashlib.blake2b(sequencia.encode(), digest_size=8).digest(), "big")


def assinatura(texto: str) -> list[int]:
    """Os K menores hashes das sequências de palavras do texto (vazia se o texto for curto)."""
    palavras = _palavras(texto)
    n = TAMANHO_SEQUENCIA
    hashes = {_hash(" ".join(palavras[i : i + n])) for i in range(len(palavras) - n + 1)}
    return sorted(hashes)[:K]


def semelhanca(a: list[int], b: list[int]) -> float:
    """Estimativa da semelhança de Jaccard (0 a 1) a partir de duas assinaturas."""
    if not a or not b:
        return 0.0
    conjunto_a, conjunto_b = set(a), set(b)
    uniao = sorted(conjunto_a | conjunto_b)[:K]
    em_ambos = sum(1 for h in uniao if h in conjunto_a and h in conjunto_b)
    return em_ambos / len(uniao)
