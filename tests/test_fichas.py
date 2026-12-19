from datetime import date

from radar import fichas
from radar.banco import Banco
from radar.config import ConfigRadar, Empresa
from radar.fundosnet import filtrar_documentos
from radar.mercados import FII
from radar.pipeline import processar
from radar.relatorio import montar_relatorio
from tests.conftest import ProvedorFalso

RELATORIO = (
    "Relatório gerencial do fundo. O resultado do mês foi de R$ 1,00 por cota e a distribuição "
    "foi de R$ 1,10 por cota. A reserva acumulada é de R$ 0,55 por cota. A vacância física "
    "ficou em 3,1% e a financeira em 2,8%, com contratos atípicos representando 62% da receita."
)

OUTRO_MES = (
    "No mês de novembro o fundo concluiu a renovação de dois contratos em Cajamar e recebeu "
    "multa rescisória de um locatário em Extrema. O caixa foi reforçado com a venda de cotas de "
    "outros fundos e a gestão manteve a distribuição em linha com o guidance do semestre."
)


def _ficha(mes, resultado, vacancia):
    def responder(usuario):
        return {
            "titulo": f"Relatório Gerencial HGLG11 - {mes}", "mes_referencia": mes,
            "resumo": "Mês estável.", "resultado_por_cota": resultado, "rendimento_por_cota": "R$ 1,10",
            "reserva_por_cota": 0.55, "motivo_resultado": "",
            "perfil": {"estrategia": "Galpões logísticos", "tipo_gestao": "ativa",
                       "taxa_administracao": "0,6% a.a.", "taxa_performance": "não informado"},
            "indicadores": {"vacancia_fisica": vacancia, "vacancia_financeira": "não informado"},
            "comunicados": [], "riscos": ["62% dos contratos são atípicos"], "pontos_atencao": [],
            "impacto": "neutro",
        }
    return responder


def _registro(id_, entrega, categoria="Relatórios", tipo="Relatório Gerencial"):
    return {
        "id": id_, "descricaoFundo": "PATRIA LOG - FUNDO DE INVESTIMENTO IMOBILIARIO",
        "categoriaDocumento": categoria, "tipoDocumento": tipo, "especieDocumento": "",
        "dataEntrega": entrega, "dataReferencia": "", "versao": 1,
    }


CONFIG = ConfigRadar(
    empresas=[Empresa(ticker="HGLG11", setor="Tijolo", busca=["PATRIA LOG - FUNDO"])],
    categorias=["Relatórios", "Fato Relevante"],
    sempre_resumir=["Fato Relevante"],
    resultados=["Relatórios"],
)


def test_numero_por_cota_aceita_formatos_do_relatorio():
    assert fichas._numero("R$ 1,10") == 1.10
    assert fichas._numero("R$ 1.234,56/cota") == 1234.56
    assert fichas._numero(0.095) == 0.095
    assert fichas._numero("não informado") is None


def test_diagnostico_da_reserva():
    assert fichas.diagnostico_reserva(None, 1.1, 0.5) == ""
    assert "formou R$ 0,10" in fichas.diagnostico_reserva(1.2, 1.1, 0.5)
    texto = fichas.diagnostico_reserva(1.0, 1.1, 0.55)
    assert "usou R$ 0,10" in texto and "cerca de 5 meses" in texto
    assert "Sem reserva" in fichas.diagnostico_reserva(1.0, 1.1, 0.0)


def test_segmento_pelo_setor():
    assert fichas.segmento_de("Papel") == "papel"
    assert fichas.segmento_de("Tijolo") == fichas.segmento_de("Híbrido") == "tijolo"
    assert "ltv_medio" in fichas.schema_ficha("papel")["properties"]["indicadores"]["properties"]
    assert "vacancia_fisica" in fichas.schema_ficha("tijolo")["properties"]["indicadores"]["properties"]


def test_relatorio_gerencial_vira_ficha_comparada_com_o_mes_anterior():
    banco = Banco(":memory:")
    outubro = filtrar_documentos([_registro(1, "10/11/2026 18:00")], CONFIG, date(2026, 11, 1))
    novembro = filtrar_documentos([_registro(2, "10/12/2026 18:00")], CONFIG, date(2026, 12, 1))

    provedor = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_ficha": _ficha("outubro/2026", 1.10, "2,5%")})
    processar(outubro, CONFIG, banco, provedor, None, obter_texto=lambda l: RELATORIO, mercado=FII)
    provedor = ProvedorFalso(nome="n", modelo="m", respostas={"registrar_ficha": _ficha("novembro/2026", 1.00, "3,1%")})
    resultado = processar(novembro, CONFIG, banco, provedor, None, obter_texto=lambda l: OUTRO_MES, mercado=FII)
    assert resultado.resumidos == 1

    md = montar_relatorio(banco.resumidos_por_protocolo(resultado.protocolos_resumidos), "Radar de FIIs — Resultados")
    assert "### ⚪ HGLG11 — Relatório Gerencial HGLG11 - novembro/2026" in md
    assert "Resultado por cota: R$ 1,00 (mês anterior R$ 1,10, ▼ 9,1%)" in md
    assert "usou R$ 0,10 por cota da reserva" in md
    assert "| Indicador | Este mês | outubro/2026 |" in md
    assert "| Vacância física | 3,1% | 2,5% |" in md
    assert "Vacância financeira" not in md  # não informado fica fora da tabela
    assert "Perfil do fundo" not in md  # perfil igual ao do mês anterior não se repete
    assert "- 62% dos contratos são atípicos" in md
