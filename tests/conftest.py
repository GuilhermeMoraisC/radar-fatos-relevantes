import io
import zipfile
from dataclasses import dataclass

import pytest

from radar.config import ConfigRadar, Empresa
from radar.llm.base import ProvedorLLM

CABECALHO = (
    "CNPJ_Companhia;Nome_Companhia;Codigo_CVM;Data_Referencia;Categoria;Tipo;Especie;"
    "Assunto;Data_Entrega;Tipo_Apresentacao;Protocolo_Entrega;Versao;Link_Download"
)

LINHAS = [
    "17.155.730/0001-64;CIA ENERGETICA DE MINAS GERAIS - CEMIG;2453;2026-12-01;Fato Relevante;;;"
    "Aprovação de JCP;2026-12-02;AP - Apresentação;111;1;https://exemplo/111",
    "17.155.730/0001-64;CIA ENERGETICA DE MINAS GERAIS - CEMIG;2453;2026-12-01;Comunicado ao Mercado;;;"
    "Alteração de endereço;2026-12-03;AP - Apresentação;222;1;https://exemplo/222",
    "60.872.504/0001-23;ITAÚ UNIBANCO HOLDING S.A.;19348;2026-12-01;Aviso aos Acionistas;;;"
    "Pagamento de dividendos;2026-12-04;AP - Apresentação;333;1;https://exemplo/333",
    "60.872.504/0001-23;ITAÚ UNIBANCO HOLDING S.A.;19348;2026-12-01;Aviso aos Acionistas;;;"
    "Pagamento de dividendos (reapresentação);2026-12-04;RE - Reapresentação;333;2;https://exemplo/333v2",
    # empresa fora da lista
    "00.000.000/0001-00;OUTRA EMPRESA S.A.;1;2026-12-01;Fato Relevante;;;Qualquer;2026-12-04;AP;444;1;https://exemplo/444",
    # categoria não monitorada
    "17.155.730/0001-64;CIA ENERGETICA DE MINAS GERAIS - CEMIG;2453;2026-12-01;Assembleia;;;"
    "Ata;2026-12-04;AP;555;1;https://exemplo/555",
    # antiga demais
    "17.155.730/0001-64;CIA ENERGETICA DE MINAS GERAIS - CEMIG;2453;2026-11-01;Fato Relevante;;;"
    "Antigo;2026-11-02;AP;666;1;https://exemplo/666",
]


@pytest.fixture
def zip_ipe() -> bytes:
    csv_texto = "\n".join([CABECALHO, *LINHAS]) + "\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("ipe_cia_aberta_2026.csv", csv_texto.encode("latin-1"))
    return buffer.getvalue()


@pytest.fixture
def config() -> ConfigRadar:
    return ConfigRadar(
        empresas=[
            Empresa(ticker="CMIG4", setor="Energia", busca=["ENERGETICA DE MINAS GERAIS"]),
            Empresa(ticker="ITUB4", setor="Bancos", busca=["itau unibanco holding"]),
        ],
        categorias=["Fato Relevante", "Comunicado ao Mercado", "Aviso aos Acionistas"],
        sempre_resumir=["Fato Relevante"],
    )


@dataclass
class ProvedorFalso(ProvedorLLM):
    """Devolve respostas prontas e guarda os prompts recebidos."""

    respostas: dict | None = None

    def __post_init__(self):
        self.recebidos = []

    def _gerar_json(self, sistema, usuario, schema, nome_schema):
        self.recebidos.append((nome_schema, usuario))
        resposta = (self.respostas or {}).get(nome_schema)
        if callable(resposta):
            resposta = resposta(usuario)
        return resposta, 100, 20


@pytest.fixture
def resumo_padrao() -> dict:
    return {
        "titulo": "Companhia anuncia proventos",
        "tipo_evento": "proventos",
        "resumo": "A companhia aprovou o pagamento de proventos.",
        "pontos_chave": ["Pagamento em janeiro"],
        "proventos": [
            {"tipo": "JCP", "valor_por_acao": "R$ 0,20", "data_com": "10/12/2026", "data_pagamento": "15/01/2027"}
        ],
        "numeros_citados": ["R$ 0,20 por ação"],
        "impacto": "positivo",
        "justificativa_impacto": "Aumenta a renda do acionista.",
    }
