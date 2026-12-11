from datetime import date

from radar import fundosnet
from radar.config import ARQUIVO_FIIS, ConfigRadar, Empresa, carregar_config
from radar.documentos import extrair_texto
from radar.mercados import ACOES, FII


def _registro(id_, fundo, categoria, tipo="", entrega="10/12/2026 18:30", referencia="30/11/2026"):
    return {
        "id": id_, "descricaoFundo": fundo, "categoriaDocumento": categoria,
        "tipoDocumento": tipo, "especieDocumento": "", "dataEntrega": entrega,
        "dataReferencia": referencia, "versao": 1, "nomePregao": "",
    }


def _config():
    return ConfigRadar(
        empresas=[
            Empresa(ticker="KNRI11", setor="Tijolo", busca=["KINEA RENDA IMOBILIARIA FUNDO"]),
            Empresa(ticker="HGLG11", setor="Tijolo", busca=["PATRIA LOG - FUNDO"]),
        ],
        categorias=["Fato Relevante", "Relatórios", "Aviso aos Cotistas - Estruturado"],
        sempre_resumir=["Fato Relevante"],
        tipos={"Relatórios": ["Relatório Gerencial"]},
    )


def test_para_documento_monta_link_e_assunto():
    doc = fundosnet.para_documento(
        _registro(1407904, "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Relatórios", "Relatório Gerencial ")
    )
    assert doc.protocolo == "fnet-1407904"
    assert doc.link.endswith("downloadDocumento?id=1407904")
    assert doc.tipo == "Relatório Gerencial"  # espaço sobrando removido
    assert doc.assunto == "Relatório Gerencial (ref. 30/11/2026)"
    assert doc.data_entrega == date(2026, 12, 10)


def test_filtrar_documentos_por_fundo_categoria_tipo_e_data():
    registros = [
        _registro(1, "KINEA RENDA IMOBILIÁRIA FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Fato Relevante"),
        # nome parecido, mas é outro fundo (KNCR11)
        _registro(2, "KINEA RENDIMENTOS IMOBILIÁRIOS FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Fato Relevante"),
        _registro(3, "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Relatórios", "Relatório Gerencial"),
        _registro(4, "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Relatórios", "Outros Relatórios"),
        _registro(5, "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Informes Periódicos", "Informe Mensal"),
        _registro(6, "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO", "Fato Relevante", entrega="01/11/2026 10:00"),
    ]
    docs = fundosnet.filtrar_documentos(registros, _config(), desde=date(2026, 12, 1))
    assert [(d.protocolo, d.ticker) for d in docs] == [("fnet-1", "KNRI11"), ("fnet-3", "HGLG11")]


def test_buscar_fundos_conta_documentos_por_nome():
    registros = [
        _registro(1, "KINEA RENDA IMOBILIÁRIA FUNDO", "Fato Relevante"),
        _registro(2, "KINEA RENDA IMOBILIÁRIA FUNDO", "Relatórios"),
        _registro(3, "MAXI RENDA FUNDO", "Relatórios"),
    ]
    assert fundosnet.buscar_fundos(registros, "kinea") == [("KINEA RENDA IMOBILIÁRIA FUNDO", 2)]


def test_aviso_estruturado_em_xml_vira_campos_rotulados():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><DadosEconomicoFinanceiros><InformeRendimentos>'
        "<Provento><CodNegociacao>KNRI11</CodNegociacao><Rendimento><DataBase>2026-11-30</DataBase>"
        "<ValorProvento>1.00</ValorProvento><DataPagamento>2026-12-12</DataPagamento>"
        "</Rendimento></Provento></InformeRendimentos></DadosEconomicoFinanceiros>"
    ).encode()
    texto = extrair_texto(xml)
    assert "CodNegociacao: KNRI11" in texto
    assert "DataBase: 2026-11-30" in texto and "DataPagamento: 2026-12-12" in texto


def test_config_de_fiis_e_separada_da_de_acoes():
    fiis = carregar_config(ARQUIVO_FIIS)
    assert len(fiis.empresas) == 15
    assert {f.setor for f in fiis.empresas} == {"Papel", "Tijolo", "Híbrido"}
    assert FII.arquivo_banco != ACOES.arquivo_banco
    assert FII.pasta_relatorios != ACOES.pasta_relatorios
    assert FII.titulo != ACOES.titulo
