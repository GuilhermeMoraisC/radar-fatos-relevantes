"""Os dois radares: ações (IPE da CVM) e FIIs (Fundos.NET da B3).

O pipeline é o mesmo; o que muda por mercado é a lista monitorada, onde fica o
histórico, a pasta e o título do relatório (e do e-mail) e os prompts.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from radar.config import ARQUIVO_EMPRESAS, ARQUIVO_FIIS, PASTA_DADOS, PASTA_RELATORIOS

REGRAS_GERAIS = """Regras:
- Escreva em português do Brasil, de forma objetiva.
- Use SOMENTE informações do documento. Nunca invente números, datas ou valores.
- Copie valores e datas exatamente como aparecem.
- Se o documento não anunciar proventos, devolva a lista de proventos vazia.
- Em "impacto", avalie o efeito provável para o investidor; use "incerto" se não der para dizer.
- Não faça recomendação de compra ou venda."""

TRIAGEM_ACOES = """Você faz a triagem de documentos que companhias abertas brasileiras entregam à CVM.
Decida se o documento merece ser resumido para um analista de ações focado em longo prazo e dividendos.

É RELEVANTE: proventos (dividendos, JCP), resultados e prévias, guidance, fusões e aquisições,
venda de ativos, emissão de dívida ou ações, mudanças regulatórias ou tarifárias, troca de
CEO/CFO, recompra de ações, disputas judiciais relevantes, mudanças operacionais materiais.

NÃO É RELEVANTE: rotina societária sem efeito econômico (mudança de endereço, convocação
padrão sem pauta econômica, correção de formulário, calendário de eventos sem novidade,
participação em conferências).

Na dúvida, marque como relevante."""

# Texto original do radar de ações, mantido igual para não mudar o comportamento.
RESUMO_ACOES = """Você é um analista de ações do mercado brasileiro. Resuma o documento entregue à CVM
para um investidor de longo prazo focado em dividendos.

Regras:
- Escreva em português do Brasil, de forma objetiva.
- Use SOMENTE informações do documento. Nunca invente números, datas ou valores.
- Copie valores por ação e datas exatamente como aparecem.
- Se o documento não anunciar proventos, devolva a lista de proventos vazia.
- Em "impacto", avalie o efeito provável para o acionista; use "incerto" se não der para dizer.
- Não faça recomendação de compra ou venda."""

TRIAGEM_FII = """Você faz a triagem de documentos que fundos imobiliários (FIIs) publicam no Fundos.NET.
Decida se o documento merece ser resumido para um cotista de longo prazo focado em renda.

É RELEVANTE: rendimentos e amortizações, relatório gerencial, compra ou venda de imóveis ou
CRIs, emissão de cotas, vacância e inadimplência, renegociação ou rescisão de contratos,
mudança de gestor ou administrador, alteração de taxas.

NÃO É RELEVANTE: rotina sem efeito econômico (correção de formulário, mudança de endereço,
convocação padrão sem pauta econômica).

Na dúvida, marque como relevante."""

# Primeira versão do foco; dá para aprimorar com o uso.
FOCO_FII = """Destaque, quando houver no documento:
- Rendimento por cota e se ele se sustenta: resultado por cota contra a distribuição e reserva acumulada.
- Fundos de papel (CRIs): indexadores (CDI, IPCA), spread médio, inadimplência, devedores em atenção e LTV.
- Fundos de tijolo (imóveis): vacância física e financeira, principais inquilinos, revisionais e
  vencimento de contratos.
- Emissões de cotas, compra e venda de ativos e mudanças de gestão ou de taxas.
Cite sempre o número (ex.: "vacância de 4,2%") em vez de qualificar ("vacância baixa")."""

RESUMO_FII = f"""Você é um analista de fundos imobiliários (FIIs) do mercado brasileiro. Resuma o
documento publicado pelo fundo para um cotista de longo prazo focado em renda mensal.

{FOCO_FII}

{REGRAS_GERAIS}
- Nos proventos, use "valor_por_acao" para o valor por cota e "data_com" para a data-base."""


@dataclass(frozen=True)
class Mercado:
    nome: str
    titulo: str  # do relatório e do assunto do e-mail
    arquivo_config: Path
    arquivo_banco: Path
    pasta_relatorios: Path
    entidade: str  # "Companhia" ou "Fundo", no cabeçalho enviado ao LLM
    rotulo_valor: str  # coluna da tabela de proventos
    sistema_triagem: str
    sistema_resumo: str
    # relatórios periódicos (categorias de `resultados`) viram ficha em vez de resumo livre
    fichas: bool = False


ACOES = Mercado(
    nome="acoes",
    titulo="Radar de fatos relevantes",
    arquivo_config=ARQUIVO_EMPRESAS,
    arquivo_banco=PASTA_DADOS / "radar.db",
    pasta_relatorios=PASTA_RELATORIOS,
    entidade="Companhia",
    rotulo_valor="Valor/ação",
    sistema_triagem=TRIAGEM_ACOES,
    sistema_resumo=RESUMO_ACOES,
)

FII = Mercado(
    nome="fii",
    titulo="Radar de FIIs",
    arquivo_config=ARQUIVO_FIIS,
    arquivo_banco=PASTA_DADOS / "radar-fii.db",
    pasta_relatorios=PASTA_RELATORIOS / "fii",
    entidade="Fundo",
    rotulo_valor="Valor/cota",
    sistema_triagem=TRIAGEM_FII,
    sistema_resumo=RESUMO_FII,
    fichas=True,
)
