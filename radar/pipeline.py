"""Orquestra o fluxo: coleta → filtro → texto → triagem → resumo → histórico."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from radar import fichas
from radar.analise import resumir, triar
from radar.banco import Banco
from radar.config import ConfigRadar
from radar.cvm import DocumentoCVM
from radar.documentos import DocumentoIndisponivel
from radar.idioma import parece_ingles
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.mercados import ACOES, Mercado
from radar.similaridade import assinatura, semelhanca

log = logging.getLogger("radar")

# Acima disso o texto é o mesmo documento reentregue (Fato Relevante repetido como
# Comunicado, reapresentação dias depois). Medido nos dados reais: reentregas deram
# 0,77 a 1,00; avisos mensais de rendimento do mesmo fundo, 0,30 a 0,53.
LIMIAR_DUPLICADO = 0.7
MINIMO_SEQUENCIAS = 20  # texto curto demais (PDF escaneado, aviso de uma linha) não é comparado
JANELA_DUPLICADO_DIAS = 30
JANELA_CONTEXTO_DIAS = 15  # resumos recentes que o LLM vê para classificar a novidade
MAXIMO_ANTERIORES = 6  # cobre uma semana movimentada (VALE3 teve 6) sem pesar no Gemini
CARACTERES_POR_ANTERIOR = 400  # o resumo tem 2 a 4 frases; o título sozinho é pouco


@dataclass
class ResultadoExecucao:
    encontrados: int = 0
    ja_processados: int = 0
    resumidos: int = 0
    descartados: int = 0
    em_ingles: int = 0
    duplicados: int = 0
    repeticoes: int = 0
    erros: int = 0
    protocolos_resumidos: list[str] = field(default_factory=list)
    mensagens_erro: list[str] = field(default_factory=list)

    @property
    def falhou_tudo(self) -> bool:
        """Houve erros e nenhum documento foi processado com sucesso.

        Indica problema no provedor (chave inválida, modelo aposentado, cota),
        e não num documento isolado, que seria tentado de novo na próxima execução.
        """
        return self.erros > 0 and (
            self.resumidos == self.descartados == self.em_ingles == self.duplicados == self.repeticoes == 0
        )


def _texto_repetido(banco: Banco, doc: DocumentoCVM, digital: list[int]):
    """O documento recente da mesma empresa com o mesmo texto, se houver."""
    if len(digital) < MINIMO_SEQUENCIAS:
        return None
    for anterior in banco.recentes_do_ticker(
        doc.ticker, doc.data_entrega, JANELA_DUPLICADO_DIAS, excluir=doc.protocolo
    ):
        if anterior["assinatura"] and semelhanca(digital, json.loads(anterior["assinatura"])) >= LIMIAR_DUPLICADO:
            return anterior
    return None


def _contexto_anteriores(anteriores: list) -> str:
    """Texto que o LLM recebe sobre os resumos recentes da mesma empresa ou fundo.

    `anteriores` são linhas da tabela documentos (status 'resumido'), da mais recente para
    a mais antiga, com as colunas data_entrega, categoria, assunto e resumo_json (JSON com
    titulo, resumo, pontos_chave, numeros_citados, proventos...).
    Devolve "" quando não há nada a mostrar.
    """
    linhas = []
    for linha in anteriores[:MAXIMO_ANTERIORES]:
        resumo = json.loads(linha["resumo_json"] or "{}")
        texto = (resumo.get("resumo") or "")[:CARACTERES_POR_ANTERIOR]
        numeros = "; ".join(resumo.get("numeros_citados", [])[:5])
        entrega = date.fromisoformat(linha["data_entrega"])
        item = f"- {entrega:%d/%m/%Y} · {linha['categoria']} · {resumo.get('titulo', linha['assunto'])}: {texto}"
        linhas.append(f"{item} (números: {numeros})" if numeros else item)
    return "\n".join(linhas)


def processar(
    documentos: list[DocumentoCVM],
    config: ConfigRadar,
    banco: Banco,
    provedor_resumo: ProvedorLLM,
    provedor_triagem: ProvedorLLM | None,
    obter_texto: Callable[[str], str],
    max_caracteres: int = 200_000,
    mercado: Mercado = ACOES,
) -> ResultadoExecucao:
    resultado = ResultadoExecucao(encontrados=len(documentos))

    # no mesmo dia, o Fato Relevante vem antes: se a empresa repetir o texto num
    # Comunicado, é o Comunicado que fica de fora
    documentos = sorted(documentos, key=lambda d: (d.data_entrega, d.categoria != "Fato Relevante"))

    for doc in documentos:
        if banco.ja_processado(doc.protocolo, doc.versao):
            resultado.ja_processados += 1
            continue

        rotulo = f"{doc.ticker} · {doc.categoria} · {doc.assunto[:60]}"
        try:
            texto = obter_texto(doc.link)

            # versão em inglês de um documento que também sai em português: não gasta LLM
            if parece_ingles(texto):
                banco.salvar(doc, "descartado", relevante=False, motivo_triagem="versão em inglês")
                resultado.em_ingles += 1
                log.info("em inglês   %s", rotulo)
                continue

            # mesmo texto já entregue pela empresa (outra categoria ou reapresentação)
            digital = assinatura(texto)
            anterior = _texto_repetido(banco, doc, digital)
            if anterior is not None:
                motivo = f"mesmo texto de {anterior['categoria']} de {anterior['data_entrega']}"
                banco.salvar(doc, "descartado", relevante=False, motivo_triagem=motivo, assinatura=digital)
                resultado.duplicados += 1
                log.info("repetido    %s — %s", rotulo, motivo)
                continue

            # relatório gerencial de FII: ficha mensal no roteiro da planilha, sem triagem
            if mercado.fichas and config.e_resultado(doc.categoria):
                segmento = fichas.segmento_de(doc.setor)
                anterior = banco.ficha_anterior(doc.ticker, doc.data_entrega, excluir=doc.protocolo)
                ficha = fichas.analisar_relatorio(provedor_resumo, doc, texto, max_caracteres, segmento)
                banco.salvar(
                    doc, "resumido", relevante=True, tipo_evento="resultado",
                    motivo_triagem="relatório periódico", resumo=fichas.para_resumo(ficha, segmento, anterior),
                    provedor_resumo=provedor_resumo.rotulo, assinatura=digital,
                )
                resultado.resumidos += 1
                resultado.protocolos_resumidos.append(doc.protocolo)
                log.info("ficha       %s", rotulo)
                continue

            triagem = None
            if provedor_triagem is not None and not config.dispensa_triagem(doc.categoria):
                try:
                    triagem = triar(provedor_triagem, doc, texto, mercado)
                except ErroLLM as exc:
                    # se a triagem falhar (ex.: Ollama desligado), na dúvida o documento segue
                    log.warning("triagem falhou, seguindo para o resumo: %s — %s", rotulo, exc)
                if triagem is not None and not triagem.relevante:
                    banco.salvar(
                        doc, "descartado", relevante=False, tipo_evento=triagem.tipo_evento,
                        motivo_triagem=triagem.motivo, provedor_triagem=provedor_triagem.rotulo,
                        assinatura=digital,
                    )
                    resultado.descartados += 1
                    log.info("descartado  %s — %s", rotulo, triagem.motivo)
                    continue

            anteriores = [
                linha for linha in banco.recentes_do_ticker(
                    doc.ticker, doc.data_entrega, JANELA_CONTEXTO_DIAS, excluir=doc.protocolo
                )
                if linha["status"] == "resumido"
            ]
            resumo = resumir(
                provedor_resumo, doc, texto, max_caracteres, mercado,
                anteriores=_contexto_anteriores(anteriores),
            )
            if resumo.novidade == "repeticao":
                # guarda o resumo (para conferência), mas fora do relatório e do e-mail
                banco.salvar(
                    doc, "descartado", relevante=False, tipo_evento=resumo.tipo_evento,
                    motivo_triagem=f"repete documento recente: {resumo.o_que_mudou}"[:500],
                    resumo=resumo.model_dump(), provedor_resumo=provedor_resumo.rotulo, assinatura=digital,
                )
                resultado.repeticoes += 1
                log.info("repetição   %s — %s", rotulo, resumo.o_que_mudou)
                continue
            banco.salvar(
                doc, "resumido", relevante=True, tipo_evento=resumo.tipo_evento,
                motivo_triagem=triagem.motivo if triagem else "triagem dispensada",
                provedor_triagem=provedor_triagem.rotulo if (triagem and provedor_triagem) else None,
                resumo=resumo.model_dump(), provedor_resumo=provedor_resumo.rotulo,
                assinatura=digital,
            )
            resultado.resumidos += 1
            resultado.protocolos_resumidos.append(doc.protocolo)
            log.info("resumido    %s", rotulo)

        except (DocumentoIndisponivel, ErroLLM, OSError) as exc:
            banco.salvar(doc, "erro", erro=str(exc)[:1000])
            resultado.erros += 1
            resultado.mensagens_erro.append(f"{rotulo}: {exc}")
            log.warning("erro        %s — %s", rotulo, exc)
        except Exception as exc:  # erro de rede do requests etc.
            banco.salvar(doc, "erro", erro=f"{type(exc).__name__}: {exc}"[:1000])
            resultado.erros += 1
            resultado.mensagens_erro.append(f"{rotulo}: {type(exc).__name__}: {exc}")
            log.warning("erro        %s — %s", rotulo, exc)

    return resultado
