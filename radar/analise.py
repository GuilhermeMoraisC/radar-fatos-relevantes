"""Etapas que usam LLM: triagem (barata, local) e resumo (completo, na nuvem)."""

from __future__ import annotations

from pydantic import ValidationError

from radar.cvm import DocumentoCVM
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.mercados import ACOES, Mercado
from radar.modelos import SCHEMA_RESUMO, SCHEMA_TRIAGEM, Resumo, Triagem

CARACTERES_TRIAGEM = 4000

# Mantidos por compatibilidade: os prompts agora ficam em radar/mercados.py
SISTEMA_TRIAGEM = ACOES.sistema_triagem
SISTEMA_RESUMO = ACOES.sistema_resumo


INSTRUCAO_NOVIDADE = """Classifique também o campo "novidade", comparando com os documentos recentes da
mesma empresa listados na mensagem:
- "novo": assunto que não aparece nos documentos recentes. Relatórios periódicos (release de
  resultado, relatório gerencial mensal) são sempre "novo".
- "atualizacao": mesmo assunto de um documento recente, mas com informação nova (conclusão de
  operação anunciada, resultado de oferta, novos valores ou datas). Em "o_que_mudou", escreva
  só o que é novo em relação ao documento anterior.
- "repeticao": mesmo assunto e nenhuma informação nova relevante (o mesmo anúncio em outra
  categoria, convite repetido, reapresentação sem mudança). Em "o_que_mudou", diga qual
  documento ele repete.
Se não houver documentos recentes listados, use "novo"."""


def _cabecalho(doc: DocumentoCVM, mercado: Mercado = ACOES) -> str:
    return (
        f"{mercado.entidade}: {doc.companhia} ({doc.ticker})\n"
        f"Setor: {doc.setor}\n"
        f"Categoria: {doc.categoria} | Tipo: {doc.tipo} | Espécie: {doc.especie}\n"
        f"Assunto: {doc.assunto}\n"
        f"Data de entrega: {doc.data_entrega:%d/%m/%Y}\n"
    )


def triar(provedor: ProvedorLLM, doc: DocumentoCVM, texto: str, mercado: Mercado = ACOES) -> Triagem:
    usuario = f"{_cabecalho(doc, mercado)}\nInício do documento:\n{texto[:CARACTERES_TRIAGEM]}"
    dados = provedor.gerar_json(mercado.sistema_triagem, usuario, SCHEMA_TRIAGEM, "registrar_triagem")
    try:
        return Triagem.model_validate(dados)
    except ValidationError as exc:
        raise ErroLLM(f"Triagem fora do formato: {exc}") from exc


def resumir(
    provedor: ProvedorLLM, doc: DocumentoCVM, texto: str, max_caracteres: int, mercado: Mercado = ACOES,
    anteriores: str = "",
) -> Resumo:
    """Resume o documento; `anteriores` descreve os resumos recentes da mesma empresa."""
    if len(texto) > max_caracteres:
        texto = texto[:max_caracteres] + "\n\n[documento cortado por tamanho]"
    recentes = anteriores or "Nenhum."
    usuario = (
        f"{_cabecalho(doc, mercado)}\nDocumentos recentes já resumidos desta empresa:\n{recentes}\n\n"
        f"Documento completo:\n{texto}"
    )
    sistema = f"{mercado.sistema_resumo}\n\n{INSTRUCAO_NOVIDADE}"
    dados = provedor.gerar_json(sistema, usuario, SCHEMA_RESUMO, "registrar_resumo")
    try:
        return Resumo.model_validate(dados)
    except ValidationError as exc:
        raise ErroLLM(f"Resumo fora do formato: {exc}") from exc
