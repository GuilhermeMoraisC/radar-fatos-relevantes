from datetime import date

from radar import cvm
from radar.banco import Banco
from radar.pipeline import processar
from radar.relatorio import separar
from radar.similaridade import assinatura, semelhanca
from tests.conftest import ProvedorFalso

TEXTO = (
    "A Companhia comunica aos seus acionistas e ao mercado que o Conselho de Administração "
    "aprovou a distribuição de juros sobre o capital próprio no montante de R$ 0,20 por ação, "
    "com base na posição acionária de 15 de dezembro, e o pagamento será realizado até o fim "
    "do exercício seguinte, sem correção monetária sobre os valores declarados."
)
OUTRO = (
    "A Companhia informa que concluiu a aquisição de participação societária em uma empresa "
    "de transmissão de energia elétrica, após o cumprimento das condições precedentes previstas "
    "no contrato, incluindo a aprovação do órgão de defesa da concorrência e da agência reguladora."
)


def test_assinatura_igual_para_mesmo_texto_com_formatacao_diferente():
    a = assinatura(TEXTO)
    b = assinatura("  " + TEXTO.upper().replace("ç", "c").replace(",", " ,") + "\n\n")
    assert semelhanca(a, b) == 1.0
    assert semelhanca(a, assinatura(OUTRO)) < 0.1
    assert semelhanca(a, []) == 0.0


def test_texto_repetido_em_outra_categoria_nao_e_resumido_de_novo(zip_ipe, config, resumo_padrao):
    # CMIG4 entrega o mesmo texto como Fato Relevante (111) e como Comunicado (222)
    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    textos = {"https://exemplo/111": TEXTO, "https://exemplo/222": TEXTO}
    docs = cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))
    resultado = processar(docs, config, banco, resumo, None, obter_texto=lambda l: textos.get(l, OUTRO))

    assert resultado.duplicados == 1 and resultado.resumidos == 2
    repetido = banco.conexao.execute("SELECT * FROM documentos WHERE protocolo = '222'").fetchone()
    assert repetido["status"] == "descartado"
    assert repetido["motivo_triagem"] == "mesmo texto de Fato Relevante de 2026-12-02"
    assert set(resultado.protocolos_resumidos) == {"111", "333"}


def test_texto_curto_nao_e_comparado(zip_ipe, config, resumo_padrao):
    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    docs = cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))
    resultado = processar(docs, config, banco, resumo, None, obter_texto=lambda l: "Comunicado sem texto.")
    assert resultado.duplicados == 0 and resultado.resumidos == 3


def test_separar_noticias_de_resultados(config):
    config.resultados = ["Dados Econômico-Financeiros"]
    linhas = [{"categoria": "Fato Relevante"}, {"categoria": "Dados Economico-Financeiros"}]
    noticias, resultados = separar(linhas, config)
    assert noticias == [linhas[0]] and resultados == [linhas[1]]


def test_contexto_e_repeticao_de_assunto(zip_ipe, config, resumo_padrao):
    # o resumo do Comunicado (222) é marcado pelo LLM como repetição do Fato Relevante (111)
    recebidos = []

    def responder(usuario):
        recebidos.append(usuario)
        if "Assunto: Alteração de endereço" in usuario:
            return {**resumo_padrao, "novidade": "repeticao", "o_que_mudou": "repete o Fato Relevante"}
        return resumo_padrao

    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": responder})
    textos = {"https://exemplo/111": TEXTO, "https://exemplo/222": OUTRO}
    docs = cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))
    resultado = processar(docs, config, banco, resumo, None, obter_texto=lambda l: textos.get(l, OUTRO))

    assert resultado.repeticoes == 1 and resultado.resumidos == 2
    assert "Documentos recentes já resumidos desta empresa:\nNenhum." in recebidos[0]
    contexto_222 = next(u for u in recebidos if "Alteração de endereço" in u)
    assert "- 02/12/2026 · Fato Relevante · " + resumo_padrao["titulo"] in contexto_222
    assert banco.resumidos_por_protocolo(["222"]) == []
