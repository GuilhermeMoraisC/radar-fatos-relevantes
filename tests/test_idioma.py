from radar.idioma import parece_ingles
from tests.test_pipeline import TEXTO_EN, TEXTO_PT


def test_texto_em_ingles():
    assert parece_ingles(TEXTO_EN)


def test_texto_em_portugues():
    assert not parece_ingles(TEXTO_PT)


def test_documento_bilingue_nao_e_pulado():
    # alguns avisos trazem as duas versões no mesmo PDF: o português tem que passar
    assert not parece_ingles(TEXTO_PT + "\n\n" + TEXTO_EN)


def test_pouco_texto_nao_e_pulado():
    # sem evidência suficiente (PDF escaneado, tabela, texto curto), na dúvida resume
    assert not parece_ingles("")
    assert not parece_ingles("x" * 100)
    assert not parece_ingles("Earnings Release 3Q26")
