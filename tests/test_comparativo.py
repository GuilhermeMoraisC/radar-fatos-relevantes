from datetime import date

from radar import comparativo, cvm
from radar.modelos import Resumo
from tests.conftest import ProvedorFalso


def _docs(zip_ipe, config):
    return cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))


def test_conferir_numeros_detecta_numero_inventado(resumo_padrao):
    numeros = comparativo.numeros_do_resumo(Resumo.model_validate(resumo_padrao))
    assert "0,20" in numeros and "10/12/2026" in numeros
    original = "JCP de R$ 0,20 por ação, data-com 10/12/2026, pagamento em 15/01/2027."
    assert comparativo.conferir_numeros(numeros, original) == len(numeros)
    assert comparativo.conferir_numeros(["0,35"], original) == 0
    # separador de milhar diferente não conta como erro
    assert comparativo.conferir_numeros(["1.900.000"], "total de 1 900 000 ações") == 1


def test_comparar_mede_cada_provedor(zip_ipe, config, resumo_padrao):
    bom = ProvedorFalso(nome="bom", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    ruim = ProvedorFalso(nome="ruim", modelo="m", respostas={"registrar_resumo": {"titulo": "só isso"}})
    docs = _docs(zip_ipe, config)
    texto = "JCP de R$ 0,20 por ação, data-com 10/12/2026, pagamento em 15/01/2027."
    execucoes = comparativo.comparar(docs, [bom, ruim], obter_texto=lambda link: texto)

    agregados = {a.provedor: a for a in comparativo.agregar(execucoes)}
    assert agregados["bom:m"].taxa_formato == 1.0
    assert agregados["bom:m"].taxa_numeros == 1.0
    assert agregados["ruim:m"].validos == 0 and agregados["ruim:m"].erros
    assert agregados["bom:m"].tokens_entrada == 100 * len(docs)

    tabela = comparativo.montar_tabela(execucoes, hoje=date(2026, 12, 10))
    assert "`bom:m`" in tabela and "100% (" in tabela and "## Erros" in tabela


def test_criar_provedor_aceita_modelo_no_nome():
    from radar.llm import criar_provedor

    provedor = criar_provedor("ollama:qwen2.5:7b")
    assert provedor.rotulo == "ollama:qwen2.5:7b"
