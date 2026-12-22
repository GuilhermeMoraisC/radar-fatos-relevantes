"""Ficha mensal dos FIIs a partir do relatório gerencial.

Segue o roteiro de análise do usuário (planilha "Análises - Fundos Imobiliários",
templates Tijolo e Papel), em três camadas:

1. O que sai do relatório: o LLM responde as perguntas do template num JSON fixo,
   com "não informado" quando o relatório não traz o dado.
2. O que se calcula com o histórico: comparação com a ficha do mês anterior e
   sustentabilidade do rendimento (feito em Python, não pelo LLM).
3. Dados de mercado (FFO x DY, liquidez, IFIX) e o veredito (risco, oportunidade,
   conclusão) ficam fora: o LLM só lista riscos e pontos de atenção com números.
"""

from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from radar.config import normalizar
from radar.cvm import DocumentoCVM
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.mercados import REGRAS_GERAIS

NAO_INFORMADO = "não informado"

# Perguntas que quase não mudam de um mês para o outro: aparecem no e-mail só quando mudam.
PERFIL = {
    "estrategia": "Estratégia/objetivo do fundo",
    "tipo_gestao": "Tipo de gestão (ativa/passiva)",
    "taxa_administracao": "Taxa de administração (e de gestão, se separada)",
    "taxa_performance": "Taxa de performance",
}

INDICADORES_TIJOLO = {
    "segmento": "Segmento (logística, lajes, shoppings, renda urbana...)",
    "vacancia_financeira": "Vacância financeira",
    "vacancia_fisica": "Vacância física",
    "inadimplencia": "Inadimplência",
    "alavancagem": "Alavancagem (obrigações, CRIs emitidos, valor e % do PL)",
    "taxa_alavancagem": "Taxa média da alavancagem",
    "plano_amortizacao": "Plano de amortização da alavancagem",
    "alocacao": "Alocação: % imóveis, % FIIs, % caixa",
    "quantidade_imoveis": "Quantidade de imóveis",
    "contratos_tipicos_atipicos": "% de contratos típicos e atípicos",
    "prazo_medio_contratos": "Prazo médio dos contratos (WAULT)",
    "contratos_vencendo": "Contratos próximos do vencimento ou revisional (% e quando)",
    "quantidade_inquilinos": "Quantidade de inquilinos",
    "segmentos_inquilinos": "Segmentos de mercado dos inquilinos",
    "maior_setor": "% da carteira no maior setor",
    "concentracao_inquilino": "Maior inquilino e % da receita",
    "inquilinos_carencia": "Inquilinos em carência ou desconto",
}

INDICADORES_PAPEL = {
    "inadimplencia": "Inadimplência e créditos em atenção",
    "alavancagem": "Alavancagem (compromissadas reversas etc.)",
    "taxa_alavancagem": "Taxa média da alavancagem",
    "plano_amortizacao": "Plano de amortização da alavancagem",
    "alocacao": "Alocação: % CRI/CRA, % FIIs, % caixa",
    "quantidade_creditos": "Quantidade de créditos (CRIs)",
    "indexadores": "Indexadores: % em CDI, % em IPCA",
    "taxa_media": "Taxa média dos créditos (CDI+X%, IPCA+X%)",
    "duration": "Duration da carteira",
    "garantias": "Garantias (alienação fiduciária, cessão fiduciária, fundo de reserva...)",
    "ltv_medio": "LTV médio",
    "segmentos_devedores": "Segmentos dos devedores",
    "maior_setor": "% da carteira no maior setor",
    "concentracao_devedor": "Maior devedor e % da carteira",
    "perfil_credito": "High Grade / Middle Grade / High Yield, como o relatório classifica",
}


def segmento_de(setor: str) -> Literal["papel", "tijolo"]:
    """Fundos de papel usam o template de papel; tijolo e híbrido, o de tijolo."""
    return "papel" if setor.strip().lower() == "papel" else "tijolo"


def indicadores_de(segmento: str) -> dict[str, str]:
    return INDICADORES_PAPEL if segmento == "papel" else INDICADORES_TIJOLO


def _numero(valor) -> float | None:
    """Aceita 1.1, "1,10", "R$ 1,10" ou "R$ 0,095/cota"; o resto vira None."""
    if valor is None or isinstance(valor, (int, float)):
        return valor
    achado = re.search(r"-?\d[\d.]*(?:,\d+)?|-?\d+(?:\.\d+)?", str(valor))
    if not achado:
        return None
    texto = achado.group()
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return None


class Ficha(BaseModel):
    titulo: str
    mes_referencia: str = ""
    resumo: str
    resultado_por_cota: float | None = None
    rendimento_por_cota: float | None = None
    reserva_por_cota: float | None = None
    motivo_resultado: str = ""
    perfil: dict[str, str] = Field(default_factory=dict)
    indicadores: dict[str, str] = Field(default_factory=dict)
    comunicados: list[str] = Field(default_factory=list)
    riscos: list[str] = Field(default_factory=list)
    pontos_atencao: list[str] = Field(default_factory=list)
    impacto: Literal["positivo", "negativo", "neutro", "incerto"] = "incerto"
    justificativa_impacto: str = ""
    # preenchidos por conferir(), não pelo LLM
    nao_localizados: list[str] = Field(default_factory=list)
    reserva_suspeita: float | None = None

    @field_validator("resultado_por_cota", "rendimento_por_cota", "reserva_por_cota", mode="before")
    @classmethod
    def _por_cota(cls, valor):
        return _numero(valor)


def _objeto_texto(campos: dict[str, str]) -> dict:
    return {
        "type": "object",
        "properties": {chave: {"type": "string", "description": rotulo} for chave, rotulo in campos.items()},
        "required": list(campos),
    }


def schema_ficha(segmento: str) -> dict:
    numero = {"type": ["number", "null"]}
    lista = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "titulo": {"type": "string", "description": "Ex.: Relatório Gerencial HGLG11 - novembro/2026"},
            "mes_referencia": {"type": "string", "description": "Mês do relatório, ex.: novembro/2026"},
            "resumo": {"type": "string", "description": "2 a 3 frases com o que mais importa no mês"},
            "resultado_por_cota": {**numero, "description": "Resultado (lucro caixa) por cota no mês, em reais"},
            "rendimento_por_cota": {**numero, "description": "Rendimento distribuído por cota no mês, em reais"},
            "reserva_por_cota": {**numero, "description": (
                "SALDO acumulado de resultado não distribuído por cota no fim do mês, em reais. "
                "Não é o valor que entrou ou saiu da reserva no mês"
            )},
            "motivo_resultado": {"type": "string", "description": "Por que o resultado subiu ou caiu, se o relatório explicar"},
            "perfil": _objeto_texto(PERFIL),
            "indicadores": _objeto_texto(indicadores_de(segmento)),
            "comunicados": {**lista, "description": "Aquisições, vendas, problemas com inquilinos/devedores, emissões"},
            "riscos": {**lista, "description": "Riscos concretos, cada um com o número que o sustenta"},
            "pontos_atencao": {**lista, "description": "O que monitorar nos próximos meses"},
            "impacto": {"type": "string", "enum": ["positivo", "negativo", "neutro", "incerto"]},
            "justificativa_impacto": {"type": "string"},
        },
        "required": [
            "titulo", "mes_referencia", "resumo", "resultado_por_cota", "rendimento_por_cota",
            "reserva_por_cota", "perfil", "indicadores", "riscos", "pontos_atencao", "impacto",
        ],
    }


SISTEMA_FICHA = f"""Você é um analista de fundos imobiliários (FIIs) do mercado brasileiro. Preencha a
ficha mensal do fundo a partir do relatório gerencial, respondendo cada pergunta da ficha.

{REGRAS_GERAIS}
- Responda cada campo de "perfil" e "indicadores" com o dado do relatório, curto e com o número
  (ex.: "4,2%", "CDI + 2,1% a.a.", "62% atípicos"). Se o relatório não trouxer, escreva
  exatamente "{NAO_INFORMADO}". Não calcule nem estime o que não está escrito: não some valores
  (liste cada um) e, se só houver a ocupação, escreva "ocupação de X%" em vez de deduzir a vacância.
- "resultado_por_cota", "rendimento_por_cota" e "reserva_por_cota" são números em reais por
  cota (ex.: 1.10). Use null se o relatório não trouxer o valor por cota.
- "reserva_por_cota" é o SALDO acumulado no fim do mês. Uma linha "(+/-) Reserva" entre o resultado e a
  distribuição é o movimento do mês, não o saldo: nesse caso, use null.
- Riscos e pontos de atenção precisam citar o número (ex.: "maior devedor responde por 18% da
  carteira"), nunca só qualificar.
- Não classifique o fundo como oportunidade, não dê nota de risco nem conclusão de compra ou venda:
  essa decisão é do investidor."""


def analisar_relatorio(
    provedor: ProvedorLLM, doc: DocumentoCVM, texto: str, max_caracteres: int, segmento: str
) -> Ficha:
    if len(texto) > max_caracteres:
        texto = texto[:max_caracteres] + "\n\n[documento cortado por tamanho]"
    usuario = (
        f"Fundo: {doc.companhia} ({doc.ticker}) · fundo de {segmento}\n"
        f"Documento: {doc.assunto} · entregue em {doc.data_entrega:%d/%m/%Y}\n\n"
        f"Relatório gerencial:\n{texto}"
    )
    dados = provedor.gerar_json(SISTEMA_FICHA, usuario, schema_ficha(segmento), "registrar_ficha")
    try:
        ficha = Ficha.model_validate(dados)
    except ValidationError as exc:
        raise ErroLLM(f"Ficha fora do formato: {exc}") from exc
    return conferir(ficha, texto)


# ---------------------------------------------------------------- conferência

_NUMERO = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
# na ficha, ignora dígitos colados em letras (HGLG11, G400, 2S26) e captura a unidade
_NUMERO_FICHA = re.compile(rf"(?<![\w.,])({_NUMERO})(?![\d])\s*(%|mil\b|milh|bilh|mm\b)?", re.IGNORECASE)
# divisores aceitos: o relatório pode trazer o valor em reais ou em tabela de R$ milhares
_ESCALAS = {"mil": (1e3,), "milh": (1e6, 1e3), "mm": (1e6, 1e3), "bilh": (1e9, 1e6)}


def _valor(numero: str) -> float:
    if "," in numero or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", numero):
        numero = numero.replace(".", "").replace(",", ".")
    return float(numero)


def _numeros_ausentes(trecho: str, no_texto: set[float]) -> list[str]:
    """Números do trecho que não existem no relatório.

    Aceita valor abreviado ("R$ 3,14 bilhões" quando o relatório traz 3.141.592.653) e
    ignora inteiros até 12 sem unidade (mês, contagem por extenso no original).
    """
    ausentes = []
    for numero, unidade in _NUMERO_FICHA.findall(trecho):
        valor, unidade = _valor(numero), unidade.lower()
        if valor in no_texto or (not unidade and valor <= 12 and valor.is_integer()):
            continue
        escalas = _ESCALAS.get(unidade, ())
        casas = len(numero.split(",")[1]) if "," in numero else 0
        if any(n >= 1000 and round(n / escala, casas) == valor for escala in escalas for n in no_texto):
            continue
        ausentes.append(numero)
    return ausentes


def conferir(ficha: Ficha, texto: str) -> Ficha:
    """Confere a ficha contra o texto do relatório, sem LLM.

    Só garante que o número existe no relatório, não que está no campo certo. Para a reserva
    há uma checagem a mais: saldo igual à diferença entre rendimento e resultado é, quase
    sempre, o movimento do mês lido como saldo; nesse caso o valor é retirado.
    """
    resultado, rendimento, reserva = (
        ficha.resultado_por_cota, ficha.rendimento_por_cota, ficha.reserva_por_cota
    )
    if None not in (resultado, rendimento, reserva):
        movimento = abs(rendimento - resultado)
        if movimento >= 0.005 and abs(abs(reserva) - movimento) < 0.005:
            ficha.reserva_suspeita, ficha.reserva_por_cota = reserva, None

    no_texto = {_valor(n) for n in re.findall(_NUMERO, texto)}
    trechos = [
        ficha.resumo, ficha.motivo_resultado, ficha.justificativa_impacto,
        *ficha.perfil.values(), *ficha.indicadores.values(),
        *ficha.comunicados, *ficha.riscos, *ficha.pontos_atencao,
    ]
    ausentes = [n for trecho in trechos for n in _numeros_ausentes(trecho, no_texto)]
    for valor in (resultado, rendimento, reserva):
        if valor is not None and abs(valor) not in no_texto:
            ausentes.append(_decimal(valor))
    ficha.nao_localizados = list(dict.fromkeys(ausentes))
    return ficha


def _decimal(valor: float) -> str:
    """0.294 -> "0,294"; 1.1 -> "1,10" (no mínimo duas casas)."""
    inteiro, casas = f"{abs(valor):.4f}".split(".")
    return f"{inteiro},{casas.rstrip('0').ljust(2, '0')}"


def _marcar(trecho: str, nao_localizados: list[str]) -> str:
    """Acrescenta o aviso ao trecho que cita um número ausente do relatório."""
    citados = {numero for numero, _ in _NUMERO_FICHA.findall(trecho)}
    ausentes = [n for n in nao_localizados if n in citados]
    return f"{trecho} (⚠ não localizado no relatório: {'; '.join(ausentes)})" if ausentes else trecho


def para_resumo(ficha: Ficha, segmento: str, anterior: dict | None) -> dict:
    """Dados salvos em resumo_json: campos de um resumo comum + a ficha e a do mês anterior."""
    return {
        "titulo": ficha.titulo,
        "tipo_evento": "resultado",
        "resumo": ficha.resumo,
        "pontos_chave": [],
        "proventos": [],
        "impacto": ficha.impacto,
        "justificativa_impacto": ficha.justificativa_impacto,
        "novidade": "novo",
        "ficha": {**ficha.model_dump(), "segmento": segmento},
        "anterior": anterior,
    }


# ---------------------------------------------------------------- e-mail


def _mesmo_texto(a: str | None, b: str | None) -> bool:
    """Ignora acento, maiúsculas, pontuação e reescritas pequenas do LLM ("Ativa" = "Gestão ativa.")."""
    if not a or not b:
        return False
    a, b = (" ".join(re.findall(r"\w+", normalizar(t))) for t in (a, b))
    return a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.85


def _informado(valor: str | None) -> bool:
    return bool(valor) and valor.strip().lower() != NAO_INFORMADO


def _reais(valor: float | None) -> str:
    if valor is None:
        return NAO_INFORMADO
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _variacao(atual: float | None, anterior: float | None) -> str:
    if atual is None or anterior is None:
        return ""
    if anterior == 0:
        return f" (mês anterior {_reais(anterior)})"
    delta = (atual / anterior - 1) * 100
    seta = "▲" if delta > 0.05 else "▼" if delta < -0.05 else "="
    percentual = f"{abs(delta):.1f}".replace(".", ",")
    return f" (mês anterior {_reais(anterior)}, {seta} {percentual}%)"


def diagnostico_reserva(
    resultado: float | None, rendimento: float | None, reserva: float | None
) -> str:
    """Uma frase sobre a sustentabilidade do rendimento no mês.

    resultado: lucro caixa por cota no mês; rendimento: valor distribuído por cota;
    reserva: saldo acumulado por cota. Qualquer um pode ser None (relatório não trouxe).
    Use _reais(valor) para formatar dinheiro.
    """
    if resultado is None or rendimento is None or rendimento <= 0:
        return ""  # sem os dois números não dá para dizer nada com segurança
    cobertura = resultado / rendimento * 100
    diferenca = resultado - rendimento
    if abs(diferenca) < 0.005:  # menos de meio centavo: empate
        return "Distribuiu o que gerou no mês (cobertura de 100%)."
    if diferenca > 0:
        return f"Gerou mais do que distribuiu (cobertura de {cobertura:.0f}%): formou {_reais(diferenca)} de reserva por cota."
    deficit = -diferenca
    texto = f"Distribuiu mais do que gerou (cobertura de {cobertura:.0f}%): usou {_reais(deficit)} por cota da reserva."
    if reserva is not None and reserva > 0:
        meses = int(reserva / deficit + 1e-9)  # arredonda para baixo: melhor errar para menos
        duracao = "menos de 1 mês" if meses < 1 else f"cerca de {meses} {'mês' if meses == 1 else 'meses'}"
        texto += f" No ritmo deste mês, a reserva cobre a diferença por {duracao}."
    elif reserva is not None:
        texto += " Sem reserva para cobrir a diferença: o rendimento tende a cair."
    return texto


def renderizar(linha, dados: dict) -> list[str]:
    """Linhas em Markdown da ficha de um fundo para o relatório e o e-mail."""
    ficha, anterior = dados["ficha"], dados.get("anterior") or {}
    segmento = ficha.get("segmento", "tijolo")
    entrega = date.fromisoformat(linha["data_entrega"])
    icone = {"positivo": "🟢", "negativo": "🔴", "neutro": "⚪"}.get(ficha.get("impacto"), "🟡")
    ausentes, ausentes_ant = ficha.get("nao_localizados", []), anterior.get("nao_localizados", [])
    mes_anterior = anterior.get("mes_referencia") or "mês anterior"

    def _por_cota(campo: str) -> str:
        valor = ficha.get(campo)
        aviso = valor is not None and _decimal(valor) in ausentes
        return _reais(valor) + (" (⚠ não localizado no relatório)" if aviso else "")

    partes = [
        f"### {icone} {linha['ticker']} — {ficha['titulo']}",
        f"*Fundo de {segmento} · {linha['categoria']} · {entrega:%d/%m/%Y} · "
        f"[documento original]({linha['link']})*",
        "",
        _marcar(ficha["resumo"], ausentes),
        "",
        "**Sustentabilidade do rendimento**",
        "",
        f"- Resultado por cota: {_por_cota('resultado_por_cota')}"
        f"{_variacao(ficha.get('resultado_por_cota'), anterior.get('resultado_por_cota'))}",
        f"- Rendimento por cota: {_por_cota('rendimento_por_cota')}"
        f"{_variacao(ficha.get('rendimento_por_cota'), anterior.get('rendimento_por_cota'))}",
        f"- Reserva por cota: {_por_cota('reserva_por_cota')}"
        f"{_variacao(ficha.get('reserva_por_cota'), anterior.get('reserva_por_cota'))}",
    ]
    if ficha.get("reserva_suspeita") is not None:
        partes.append(
            f"- ⚠ O valor lido como reserva ({_reais(ficha['reserva_suspeita'])}) é igual ao movimento do mês, "
            "então não foi usado como saldo. Confira no relatório."
        )
    diagnostico = diagnostico_reserva(
        ficha.get("resultado_por_cota"), ficha.get("rendimento_por_cota"), ficha.get("reserva_por_cota")
    )
    if diagnostico:
        partes.append(f"- {diagnostico}")
    if _informado(ficha.get("motivo_resultado")):
        partes.append(f"- Motivo: {_marcar(ficha['motivo_resultado'], ausentes)}")

    # indicadores: só os que o relatório trouxe, com o mês anterior ao lado
    rotulos = indicadores_de(segmento)
    ind, ind_ant = ficha.get("indicadores", {}), anterior.get("indicadores", {})
    linhas_tabela = [
        f"| {rotulo.split(' (')[0]} | {_marcar(ind[chave], ausentes)} "
        f"| {_marcar(ind_ant.get(chave) or '-', ausentes_ant)} |"
        for chave, rotulo in rotulos.items()
        if _informado(ind.get(chave))
    ]
    if linhas_tabela:
        partes += ["", f"| Indicador | Este mês | {mes_anterior} |", "|---|---|---|", *linhas_tabela]

    # perfil: no primeiro mês e quando mudar
    perfil, perfil_ant = ficha.get("perfil", {}), anterior.get("perfil", {})
    mudou = [
        f"- {PERFIL[chave].split(' (')[0]}: {_marcar(valor, ausentes)}"
        + (f" (antes: {perfil_ant[chave]})" if perfil_ant.get(chave) else "")
        for chave, valor in perfil.items()
        if chave in PERFIL and _informado(valor) and not _mesmo_texto(valor, perfil_ant.get(chave))
    ]
    if mudou:
        partes += ["", "**Perfil do fundo**" if not perfil_ant else "**Mudou no perfil do fundo**", "", *mudou]

    for titulo, chave in [("Comunicados", "comunicados"), ("Riscos", "riscos"), ("Pontos de atenção", "pontos_atencao")]:
        if ficha.get(chave):
            partes += ["", f"**{titulo}**", "", *[f"- {_marcar(item, ausentes)}" for item in ficha[chave]]]
    partes.append("")
    return partes
