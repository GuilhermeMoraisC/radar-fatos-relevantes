from datetime import date

import pytest

from radar import cvm
from radar.config import Empresa, normalizar


def test_normalizar_remove_acentos_e_caixa():
    assert normalizar("  Itaú   Unibanco ") == "ITAU UNIBANCO"


def test_empresa_casa_por_cnpj():
    empresa = Empresa(ticker="X", setor="Y", cnpj="17.155.730/0001-64")
    assert empresa.casa_com("qualquer nome", "17155730000164")
    assert not empresa.casa_com("qualquer nome", "11111111000111")


def test_ler_ipe_normaliza_colunas(zip_ipe):
    linhas = cvm.ler_ipe(zip_ipe)
    assert len(linhas) == 7
    assert linhas[0]["nome_companhia"].startswith("CIA ENERGETICA")
    assert linhas[2]["nome_companhia"] == "ITAÚ UNIBANCO HOLDING S.A."  # latin-1 decodificado


def test_ler_ipe_avisa_quando_layout_muda():
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("x.csv", "Coluna_A;Coluna_B\n1;2\n")
    with pytest.raises(ValueError, match="layout do IPE mudou"):
        cvm.ler_ipe(buffer.getvalue())


def test_filtrar_documentos(zip_ipe, config):
    docs = cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))
    protocolos = [d.protocolo for d in docs]
    # fora: outra empresa (444), categoria não monitorada (555), data antiga (666)
    assert protocolos == ["111", "222", "333"]
    itau = docs[-1]
    assert itau.ticker == "ITUB4" and itau.setor == "Bancos"
    assert itau.versao == "2" and itau.link.endswith("v2")  # ficou a reapresentação



def test_filtro_de_tipos_vale_so_para_a_categoria_listada(config):
    config.tipos = {"Dados Economico-Financeiros": ["Press-release"]}
    categoria = "Dados Econômico-Financeiros"
    assert config.tipo_monitorado(categoria, "Press-release")
    assert config.tipo_monitorado(categoria, "PRESS-RELEASE")
    assert not config.tipo_monitorado(categoria, "Relatório de Agente Fiduciário")
    # categoria sem filtro aceita qualquer tipo, inclusive vazio
    assert config.tipo_monitorado("Fato Relevante", "")


def test_filtrar_documentos_respeita_tipos(zip_ipe, config):
    config.tipos = {"Comunicado ao Mercado": ["Press-release"]}
    docs = cvm.filtrar_documentos(cvm.ler_ipe(zip_ipe), config, desde=date(2026, 12, 1))
    # o comunicado 222 não tem tipo, então sai; fato relevante e aviso seguem
    assert [d.protocolo for d in docs] == ["111", "333"]

def test_buscar_empresas(zip_ipe):
    achadas = cvm.buscar_empresas(cvm.ler_ipe(zip_ipe), "cemig")
    assert achadas == [("CIA ENERGETICA DE MINAS GERAIS - CEMIG", "17.155.730/0001-64", "2453")]
