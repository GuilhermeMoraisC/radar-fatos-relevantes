"""Linha de comando do radar.

Exemplos:
    python -m radar buscar-empresa "cemig"
    python -m radar executar --dias 3 --seco
    python -m radar executar --dias 7
    python -m radar executar --fii --dias 3
    python -m radar buscar-fii "kinea"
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
from radar.mercados import ACOES, FII, Mercado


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


def _mercado(args) -> Mercado:
    return FII if getattr(args, "fii", False) else ACOES


def _documentos_monitorados(mercado: Mercado, config, desde: date) -> list:
    if mercado is FII:
        from radar import fundosnet

        print("Buscando documentos no Fundos.NET (B3)...", file=sys.stderr)
        return fundosnet.filtrar_documentos(fundosnet.buscar(desde), config, desde)
    return cvm.filtrar_documentos(_linhas_ipe(desde), config, desde)


def cmd_buscar_fii(args) -> int:
    from radar import fundosnet

    registros = fundosnet.buscar(date.today() - timedelta(days=args.dias))
    achados = fundosnet.buscar_fundos(registros, args.termo)
    if not achados:
        print("Nenhum fundo encontrado no período (tente --dias maior).")
        return 1
    for nome, quantidade in achados:
        print(f"{nome}  |  {quantidade} documento(s)")
    return 0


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
    from radar.relatorio import montar_relatorio, salvar_relatorio, separar

    mercado = _mercado(args)
    config = carregar_config(mercado.arquivo_config)
    desde = _desde(args)
    try:
        documentos = _documentos_monitorados(mercado, config, desde)
    except Exception as exc:  # fonte fora do ar: a execução não pode seguir
        print(f"Erro ao buscar documentos: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.limite:
        documentos = documentos[-args.limite :]
    monitorados = "dos fundos monitorados" if mercado is FII else "das empresas monitoradas"
    print(f"{len(documentos)} documento(s) {monitorados} desde {desde:%d/%m/%Y}.")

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

    banco = Banco(mercado.arquivo_banco)
    resultado = processar(
        documentos, config, banco, provedor_resumo, provedor_triagem, obter_texto,
        max_caracteres=int(env("RADAR_MAX_CARACTERES", "200000")), mercado=mercado,
    )

    print(
        f"\nResumidos: {resultado.resumidos} | descartados na triagem: {resultado.descartados} | "
        f"repetidos (mesmo texto): {resultado.duplicados} | repetições de assunto: {resultado.repeticoes} | "
        f"em inglês (pulados): {resultado.em_ingles} | "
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

    # Relatório do dia: tudo o que foi resumido hoje (se o radar rodar duas vezes, junta as duas).
    # E-mail: só o que foi resumido nesta execução, para nada chegar duas vezes.
    hoje = date.today()
    secoes = [("", "Notícias"), ("-resultados", "Resultados")]
    do_dia = separar(banco.resumidos_processados_em(hoje), config)
    desta_execucao = separar(banco.resumidos_por_protocolo(resultado.protocolos_resumidos), config)

    for (sufixo, nome), linhas in zip(secoes, do_dia):
        if linhas:
            conteudo = montar_relatorio(linhas, f"{mercado.titulo} — {nome}", rotulo_valor=mercado.rotulo_valor)
            print(f"Relatório salvo em {salvar_relatorio(conteudo, pasta=mercado.pasta_relatorios, sufixo=sufixo)}")

    if args.email:
        from radar.email_relatorio import ErroEmail, enviar_relatorio

        enviados = 0
        for (_, nome), linhas in zip(secoes, desta_execucao):
            if not linhas:
                continue
            titulo = f"{mercado.titulo} — {nome}"
            conteudo = montar_relatorio(linhas, titulo, rotulo_valor=mercado.rotulo_valor)
            try:
                para = enviar_relatorio(conteudo, f"{titulo} — {hoje:%d/%m/%Y}")
                print(f"E-mail de {nome.lower()} enviado para {', '.join(para)}")
                enviados += 1
            except ErroEmail as exc:
                print(f"Erro ao enviar e-mail: {exc}", file=sys.stderr)
                return 2
        if not enviados:
            print("Nada novo para mandar por e-mail hoje.")
    # 0 = tudo certo | 1 = algum documento falhou | 2 = falhou tudo (provável problema no provedor)
    if resultado.falhou_tudo:
        print("Nenhum documento foi processado: verifique a chave e o modelo do provedor.", file=sys.stderr)
        return 2
    return 0 if resultado.erros == 0 else 1


def cmd_relatorio(args) -> int:
    from radar.relatorio import introducao_periodo, montar_relatorio, salvar_relatorio

    mercado = _mercado(args)
    banco, desde = Banco(mercado.arquivo_banco), _desde(args)
    conteudo = montar_relatorio(
        banco.resumidos_desde(desde), mercado.titulo, rotulo_valor=mercado.rotulo_valor,
        introducao=introducao_periodo(banco, desde),
    )
    print(conteudo)
    if args.salvar:
        print(f"\nSalvo em {salvar_relatorio(conteudo, pasta=mercado.pasta_relatorios)}", file=sys.stderr)
    return 0


def cmd_comparar(args) -> int:
    from radar import comparativo
    from radar.documentos import obter_texto

    try:
        provedores = [criar_provedor(nome) for nome in args.provedores.split(",") if nome.strip()]
    except ErroLLM as exc:
        print(f"Erro de configuração: {exc}", file=sys.stderr)
        return 2

    desde = _desde(args)
    ate = date.fromisoformat(args.ate) if args.ate else date.today()
    documentos = [
        d for d in cvm.filtrar_documentos(_linhas_ipe(desde), carregar_config(), desde) if d.data_entrega <= ate
    ]
    if args.limite:
        documentos = documentos[-args.limite :]
    print(f"{len(documentos)} documento(s) de {desde:%d/%m/%Y} a {ate:%d/%m/%Y} × {len(provedores)} provedor(es).")

    def progresso(ex):
        situacao = "ok " if ex.ok else "erro"
        print(f"  {situacao} {ex.provedor:32} {ex.ticker:7} {ex.segundos:5.1f}s  {ex.erro or ''}")

    execucoes = comparativo.comparar(
        documentos, provedores, obter_texto,
        max_caracteres=int(env("RADAR_MAX_CARACTERES", "200000")),
        pausa=args.pausa, ao_terminar=progresso,
    )
    md, bruto = comparativo.salvar(execucoes)
    print("\n" + md.read_text(encoding="utf-8"))
    print(f"Tabela salva em {md}\nRespostas completas em {bruto}")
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
        p.add_argument("--fii", action="store_true", help="radar de FIIs (Fundos.NET, config/fiis.yaml)")
        p.set_defaults(func=func)
        if nome == "executar":
            p.add_argument("--seco", action="store_true", help="só lista os documentos, sem usar LLM")
            p.add_argument("--limite", type=int, help="processa no máximo N documentos (os mais recentes)")
            p.add_argument("--triagem", help="anthropic | gemini | ollama | nenhum")
            p.add_argument("--resumo", help="anthropic | gemini | ollama")
            p.add_argument("--email", action="store_true", help="envia o relatório por e-mail (veja RADAR_EMAIL_* no .env)")
        else:
            p.add_argument("--salvar", action="store_true", help="salva também em relatorios/")

    p = sub.add_parser("buscar-fii", help="procura o nome exato de um FII no Fundos.NET")
    p.add_argument("termo")
    p.add_argument("--dias", type=int, default=45, help="período pesquisado (padrão 45 dias)")
    p.set_defaults(func=cmd_buscar_fii)

    p = sub.add_parser("comparar", help="compara provedores resumindo os mesmos documentos")
    p.add_argument(
        "--provedores", required=True,
        help="lista separada por vírgula, ex.: gemini:gemini-flash-latest,ollama:phi3",
    )
    p.add_argument("--dias", type=int, default=7, help="olhar documentos dos últimos N dias (padrão 7)")
    p.add_argument("--desde", help="data inicial AAAA-MM-DD (substitui --dias)")
    p.add_argument("--ate", help="data final AAAA-MM-DD, para fixar o conjunto de documentos")
    p.add_argument("--limite", type=int, help="usa no máximo N documentos (os mais recentes)")
    p.add_argument("--pausa", type=float, default=0.0, help="segundos entre chamadas (limite do plano gratuito)")
    p.set_defaults(func=cmd_comparar)

    p = sub.add_parser("testar-llm", help="faz uma chamada de teste a um provedor")
    p.add_argument("--provedor", required=True, help="anthropic | gemini | ollama")
    p.set_defaults(func=cmd_testar_llm)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verboso else logging.WARNING,
        format="%(message)s",
    )
    return args.func(args)
