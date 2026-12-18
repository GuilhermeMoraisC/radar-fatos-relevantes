from datetime import date

from radar import cvm
from radar.banco import Banco
from radar.documentos import DocumentoIndisponivel, extrair_texto
from radar.llm.base import ErroLLM, extrair_json
from radar.pipeline import processar
from radar.relatorio import introducao_periodo, montar_relatorio
from tests.conftest import ProvedorFalso

import pytest


def _docs(zip_ipe, config):
    return cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))


def _triagem(usuario):
    relevante = "endereço" not in usuario
    return {"relevante": relevante, "tipo_evento": "outro", "motivo": "teste"}


def test_fluxo_completo(zip_ipe, config, resumo_padrao):
    banco = Banco(":memory:")
    triagem = ProvedorFalso(nome="falso-local", modelo="m", respostas={"registrar_triagem": _triagem})
    resumo = ProvedorFalso(nome="falso-nuvem", modelo="m", respostas={"registrar_resumo": resumo_padrao})

    resultado = processar(
        _docs(zip_ipe, config), config, banco, resumo, triagem,
        obter_texto=lambda link: f"Texto do documento {link} com conteúdo suficiente para análise.",
    )

    assert resultado.resumidos == 2   # fato relevante (sem triagem) + aviso de dividendos
    assert resultado.descartados == 1  # mudança de endereço
    assert resultado.erros == 0
    # o Fato Relevante não passa pela triagem
    assert len(triagem.recebidos) == 2
    assert resumo.uso.chamadas == 2 and resumo.uso.tokens_entrada == 200

    # segunda execução não reprocessa nada
    de_novo = processar(_docs(zip_ipe, config), config, banco, resumo, triagem, obter_texto=lambda l: "x" * 100)
    assert de_novo.ja_processados == 3 and resumo.uso.chamadas == 2

    relatorio = montar_relatorio(
        banco.resumidos_desde(date(2026, 12, 1)), "Radar", hoje=date(2026, 12, 9),
        introducao=introducao_periodo(banco, date(2026, 12, 1)),
    )
    assert "## 💰 Proventos anunciados" in relatorio
    assert "| ITUB4 | JCP | R$ 0,20 |" in relatorio
    assert "## Energia" in relatorio and "## Bancos" in relatorio
    assert "1 descartados" in relatorio


def test_triagem_com_falha_segue_para_resumo(zip_ipe, config, resumo_padrao):
    class TriagemQuebrada(ProvedorFalso):
        def _gerar_json(self, *a):
            raise ErroLLM("Ollama desligado")

    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    resultado = processar(
        _docs(zip_ipe, config), config, banco, resumo, TriagemQuebrada(nome="t", modelo="m"),
        obter_texto=lambda l: "texto " * 20,
    )
    assert resultado.resumidos == 3 and resultado.erros == 0


def test_erro_no_documento_fica_registrado_e_e_tentado_de_novo(zip_ipe, config, resumo_padrao):
    def falha(link):
        raise DocumentoIndisponivel("PDF escaneado")

    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    docs = _docs(zip_ipe, config)
    resultado = processar(docs, config, banco, resumo, None, obter_texto=falha)
    assert resultado.erros == 3
    assert not banco.ja_processado(docs[0].protocolo, docs[0].versao)


def test_resumo_fora_do_formato_vira_erro(zip_ipe, config):
    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": {"titulo": "só isso"}})
    resultado = processar(_docs(zip_ipe, config)[:1], config, banco, resumo, None, obter_texto=lambda l: "t" * 100)
    assert resultado.erros == 1 and "fora do formato" in resultado.mensagens_erro[0]


def test_falhou_tudo_so_quando_nenhum_documento_deu_certo():
    from radar.pipeline import ResultadoExecucao

    assert ResultadoExecucao(erros=3).falhou_tudo
    assert not ResultadoExecucao(erros=1, resumidos=2).falhou_tudo
    assert not ResultadoExecucao(erros=1, descartados=1).falhou_tudo
    assert not ResultadoExecucao().falhou_tudo  # dia sem documentos não é falha


def test_extrair_json_tolera_markdown():
    assert extrair_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extrair_json('Claro! {"a": 2} espero ter ajudado') == {"a": 2}
    with pytest.raises(ErroLLM):
        extrair_json("sem json aqui")


def test_extrair_texto_html_e_vazio():
    assert "Fato relevante" in extrair_texto(b"<html><body><p>Fato relevante: a companhia informa que...</p></body></html>")
    with pytest.raises(DocumentoIndisponivel):
        extrair_texto(b"<html></html>")


TEXTO_PT = (
    "A Companhia comunica aos seus acionistas e ao mercado que o Conselho de Administração "
    "aprovou o pagamento de juros sobre o capital próprio, que será realizado pela empresa "
    "com base na posição acionária do dia, e não haverá correção monetária sobre os valores."
)
TEXTO_EN = (
    "The Company hereby informs its shareholders and the market that the Board of Directors "
    "has approved the payment of interest on equity, which will be made by the company based "
    "on the shareholding position of the day, and there will be no monetary adjustment."
)


def test_versao_em_ingles_e_pulada_sem_chamar_o_llm(zip_ipe, config, resumo_padrao):
    banco = Banco(":memory:")
    resumo = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_resumo": resumo_padrao})
    textos = {"https://exemplo/111": TEXTO_EN}
    resultado = processar(
        _docs(zip_ipe, config), config, banco, resumo, None,
        obter_texto=lambda link: textos.get(link, TEXTO_PT),
    )
    assert resultado.em_ingles == 1 and resultado.resumidos == 2
    assert resumo.uso.chamadas == 2
    assert not resultado.falhou_tudo
