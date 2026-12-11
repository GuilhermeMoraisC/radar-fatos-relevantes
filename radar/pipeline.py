"""Orquestra o fluxo: coleta → filtro → texto → triagem → resumo → histórico."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from radar.analise import resumir, triar
from radar.banco import Banco
from radar.config import ConfigRadar
from radar.cvm import DocumentoCVM
from radar.documentos import DocumentoIndisponivel
from radar.idioma import parece_ingles
from radar.llm.base import ErroLLM, ProvedorLLM
from radar.mercados import ACOES, Mercado

log = logging.getLogger("radar")


@dataclass
class ResultadoExecucao:
    encontrados: int = 0
    ja_processados: int = 0
    resumidos: int = 0
    descartados: int = 0
    em_ingles: int = 0
    erros: int = 0
    mensagens_erro: list[str] = field(default_factory=list)

    @property
    def falhou_tudo(self) -> bool:
        """Houve erros e nenhum documento foi processado com sucesso.

        Indica problema no provedor (chave inválida, modelo aposentado, cota),
        e não num documento isolado, que seria tentado de novo na próxima execução.
        """
        return self.erros > 0 and self.resumidos == self.descartados == self.em_ingles == 0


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
                    )
                    resultado.descartados += 1
                    log.info("descartado  %s — %s", rotulo, triagem.motivo)
                    continue

            resumo = resumir(provedor_resumo, doc, texto, max_caracteres, mercado)
            banco.salvar(
                doc, "resumido", relevante=True, tipo_evento=resumo.tipo_evento,
                motivo_triagem=triagem.motivo if triagem else "triagem dispensada",
                provedor_triagem=provedor_triagem.rotulo if (triagem and provedor_triagem) else None,
                resumo=resumo.model_dump(), provedor_resumo=provedor_resumo.rotulo,
            )
            resultado.resumidos += 1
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
