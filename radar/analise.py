"""Etapas que usam LLM: triagem (barata, local) e resumo (completo, na nuvem)."""

from __future__ import annotations

from pydantic import ValidationError

from radar.cvm import DocumentoCVM
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.modelos import SCHEMA_RESUMO, SCHEMA_TRIAGEM, Resumo, Triagem

CARACTERES_TRIAGEM = 4000

SISTEMA_TRIAGEM = """Você faz a triagem de documentos que companhias abertas brasileiras entregam à CVM.
Decida se o documento merece ser resumido para um analista de ações focado em longo prazo e dividendos.

É RELEVANTE: proventos (dividendos, JCP), resultados e prévias, guidance, fusões e aquisições,
venda de ativos, emissão de dívida ou ações, mudanças regulatórias ou tarifárias, troca de
CEO/CFO, recompra de ações, disputas judiciais relevantes, mudanças operacionais materiais.

NÃO É RELEVANTE: rotina societária sem efeito econômico (mudança de endereço, convocação
padrão sem pauta econômica, correção de formulário, calendário de eventos sem novidade,
participação em conferências).

Na dúvida, marque como relevante."""

SISTEMA_RESUMO = """Você é um analista de ações do mercado brasileiro. Resuma o documento entregue à CVM
para um investidor de longo prazo focado em dividendos.

Regras:
- Escreva em português do Brasil, de forma objetiva.
- Use SOMENTE informações do documento. Nunca invente números, datas ou valores.
- Copie valores por ação e datas exatamente como aparecem.
- Se o documento não anunciar proventos, devolva a lista de proventos vazia.
- Em "impacto", avalie o efeito provável para o acionista; use "incerto" se não der para dizer.
- Não faça recomendação de compra ou venda."""


def _cabecalho(doc: DocumentoCVM) -> str:
    return (
        f"Companhia: {doc.companhia} ({doc.ticker})\n"
        f"Setor: {doc.setor}\n"
        f"Categoria: {doc.categoria} | Tipo: {doc.tipo} | Espécie: {doc.especie}\n"
        f"Assunto: {doc.assunto}\n"
        f"Data de entrega: {doc.data_entrega:%d/%m/%Y}\n"
    )


def triar(provedor: ProvedorLLM, doc: DocumentoCVM, texto: str) -> Triagem:
    usuario = f"{_cabecalho(doc)}\nInício do documento:\n{texto[:CARACTERES_TRIAGEM]}"
    dados = provedor.gerar_json(SISTEMA_TRIAGEM, usuario, SCHEMA_TRIAGEM, "registrar_triagem")
    try:
        return Triagem.model_validate(dados)
    except ValidationError as exc:
        raise ErroLLM(f"Triagem fora do formato: {exc}") from exc


def resumir(provedor: ProvedorLLM, doc: DocumentoCVM, texto: str, max_caracteres: int) -> Resumo:
    if len(texto) > max_caracteres:
        texto = texto[:max_caracteres] + "\n\n[documento cortado por tamanho]"
    usuario = f"{_cabecalho(doc)}\nDocumento completo:\n{texto}"
    dados = provedor.gerar_json(SISTEMA_RESUMO, usuario, SCHEMA_RESUMO, "registrar_resumo")
    try:
        return Resumo.model_validate(dados)
    except ValidationError as exc:
        raise ErroLLM(f"Resumo fora do formato: {exc}") from exc
