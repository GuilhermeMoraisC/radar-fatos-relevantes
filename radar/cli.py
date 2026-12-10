"""Linha de comando do radar.

Exemplos:
    python -m radar buscar-empresa "cemig"
    python -m radar executar --dias 3 --seco
    python -m radar executar --dias 7
    python -m radar relatorio --dias 7
    python -m radar testar-llm --provedor ollama
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta

from radar import cvm
from radar.banco import Banco
from radar.config import carregar_config, carregar_env, env
from radar.llm import ErroLLM, criar_provedor


def _desde(args) -> date:
    if getattr(args, "desde", None):
        return date.fromisoformat(args.desde)
    return date.today() - timedelta(days=args.dias)


def _linhas_ipe(desde: date) -> list[dict[str, str]]:
    """Lê o IPE do(s) ano(s) que cobrem o período (na virada do ano, lê os dois)."""
    linhas = []
    for ano in range(desde.year, date.today().year + 1):
        print(f"Baixando IPE {ano} da CVM...", file=sys.stderr)
        linhas += cvm.ler_ipe(cvm.baixar_ipe(ano))
    return linhas


def cmd_buscar_empresa(args) -> int:
    linhas = cvm.ler_ipe(cvm.baixar_ipe(args.ano))
    achadas = cvm.buscar_empresas(linhas, args.termo)
    if not achadas:
        print("Nenhuma companhia encontrada.")
        return 1
    for nome, cnpj, codigo in achadas:
        print(f"{nome}  |  CNPJ {cnpj}  |  código CVM {codigo}")
    return 0


def cmd_executar(args) -> int:
    from radar.documentos import obter_texto
    from radar.pipeline import processar
    from radar.relatorio import montar_relatorio, salvar_relatorio

    config = carregar_config()
    desde = _desde(args)
    documentos = cvm.filtrar_documentos(_linhas_ipe(desde), config, desde)
    if args.limite:
        documentos = documentos[-args.limite :]
    print(f"{len(documentos)} documento(s) das empresas monitoradas desde {desde:%d/%m/%Y}.")

    if args.seco:
        for doc in documentos:
            print(f"  {doc.data_entrega:%d/%m} {doc.ticker:7} {doc.categoria:28} {doc.assunto[:70]}")
        return 0

    nome_triagem = (args.triagem or env("RADAR_PROVEDOR_TRIAGEM", "ollama")).lower()
    nome_resumo = (args.resumo or env("RADAR_PROVEDOR_RESUMO", "anthropic")).lower()
    try:
        provedor_resumo = criar_provedor(nome_resumo)
        provedor_triagem = None if nome_triagem == "nenhum" else criar_provedor(nome_triagem)
    except ErroLLM as exc:
        print(f"Erro de configuração: {exc}", file=sys.stderr)
        return 2

    banco = Banco()
    resultado = processar(
        documentos, config, banco, provedor_resumo, provedor_triagem, obter_texto,
        max_caracteres=int(env("RADAR_MAX_CARACTERES", "200000")),
    )

    print(
        f"\nResumidos: {resultado.resumidos} | descartados na triagem: {resultado.descartados} | "
        f"já processados: {resultado.ja_processados} | erros: {resultado.erros}"
    )
    for provedor in filter(None, [provedor_triagem, provedor_resumo]):
        u = provedor.uso
        if u.chamadas:
            print(
                f"  {provedor.rotulo}: {u.chamadas} chamada(s), {u.tokens_entrada} tokens de entrada, "
                f"{u.tokens_saida} de saída, {u.segundos:.1f}s"
            )
    for msg in resultado.mensagens_erro[:10]:
        print(f"  ! {msg}", file=sys.stderr)

    caminho = salvar_relatorio(montar_relatorio(banco, desde))
    print(f"\nRelatório salvo em {caminho}")
    # 0 = tudo certo | 1 = algum documento falhou | 2 = falhou tudo (provável problema no provedor)
    if resultado.falhou_tudo:
        print("Nenhum documento foi processado: verifique a chave e o modelo do provedor.", file=sys.stderr)
        return 2
    return 0 if resultado.erros == 0 else 1


def cmd_relatorio(args) -> int:
    from radar.relatorio import montar_relatorio, salvar_relatorio

    conteudo = montar_relatorio(Banco(), _desde(args))
    print(conteudo)
    if args.salvar:
        print(f"\nSalvo em {salvar_relatorio(conteudo)}", file=sys.stderr)
    return 0


def cmd_testar_llm(args) -> int:
    from radar.modelos import SCHEMA_TRIAGEM

    try:
        provedor = criar_provedor(args.provedor)
        dados = provedor.gerar_json(
            "Classifique o documento.",
            "Assunto: Pagamento de juros sobre capital próprio de R$ 0,20 por ação.",
            SCHEMA_TRIAGEM,
            "registrar_triagem",
        )
    except ErroLLM as exc:
        print(f"Falhou: {exc}", file=sys.stderr)
        return 1
    u = provedor.uso
    print(f"{provedor.rotulo} respondeu em {u.segundos:.1f}s: {dados}")
    return 0


def main(argv: list[str] | None = None) -> int:
    carregar_env()
    parser = argparse.ArgumentParser(prog="radar", description="Radar de fatos relevantes da CVM")
    parser.add_argument("-v", "--verboso", action="store_true", help="mostra o log de cada documento")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("buscar-empresa", help="procura o nome exato de uma companhia na CVM")
    p.add_argument("termo")
    p.add_argument("--ano", type=int, default=date.today().year)
    p.set_defaults(func=cmd_buscar_empresa)

    for nome, func, ajuda in [
        ("executar", cmd_executar, "coleta, faz a triagem, resume e gera o relatório"),
        ("relatorio", cmd_relatorio, "mostra o relatório a partir do histórico"),
    ]:
        p = sub.add_parser(nome, help=ajuda)
        p.add_argument("--dias", type=int, default=1, help="olhar documentos dos últimos N dias (padrão 1)")
        p.add_argument("--desde", help="data inicial AAAA-MM-DD (substitui --dias)")
        p.set_defaults(func=func)
        if nome == "executar":
            p.add_argument("--seco", action="store_true", help="só lista os documentos, sem usar LLM")
            p.add_argument("--limite", type=int, help="processa no máximo N documentos (os mais recentes)")
            p.add_argument("--triagem", help="anthropic | gemini | ollama | nenhum")
            p.add_argument("--resumo", help="anthropic | gemini | ollama")
        else:
            p.add_argument("--salvar", action="store_true", help="salva também em relatorios/")

    p = sub.add_parser("testar-llm", help="faz uma chamada de teste a um provedor")
    p.add_argument("--provedor", required=True, help="anthropic | gemini | ollama")
    p.set_defaults(func=cmd_testar_llm)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verboso else logging.WARNING,
        format="%(message)s",
    )
    return args.func(args)
