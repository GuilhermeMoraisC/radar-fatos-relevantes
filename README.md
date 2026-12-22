# 📡 Radar de Fatos Relevantes

Monitora os documentos que as companhias abertas entregam à **CVM** (fatos relevantes,
comunicados ao mercado, avisos aos acionistas) e gera um relatório diário com resumos
feitos por LLM, com os **proventos anunciados** (valor por ação, data-com, pagamento)
e uma avaliação do impacto para o acionista.

O projeto combina engenharia de LLMs e análise de investimentos. Ele usa uma
**arquitetura de roteamento de modelos**: um modelo **local** (rodando na GPU, custo
zero) faz a triagem, e só os documentos relevantes seguem para um modelo **na nuvem**
(Claude), que faz o resumo estruturado.

## Como funciona

```mermaid
flowchart LR
    A[Portal de Dados Abertos da CVM<br/>IPE do ano] --> B[Filtro<br/>empresas e categorias]
    B --> C{Já processado?<br/>SQLite}
    C -- sim --> X[ignora]
    C -- não --> D[Baixa o PDF<br/>e extrai o texto]
    D --> R{Mesmo texto já<br/>entregue? 30 dias}
    R -- sim --> H
    R -- não --> E{Fato Relevante?}
    E -- sim --> G
    E -- não --> F[Triagem<br/>modelo local · Ollama]
    F -- burocracia --> H[(descartado)]
    F -- relevante --> G[Resumo estruturado<br/>Claude · JSON Schema]
    G -- repetição de assunto --> H
    G -- novo ou atualização --> I[(histórico)]
    I --> J[E-mails de notícias e de resultados<br/>só com o que é novo]
```

**Decisões de projeto**

- **Provedores intercambiáveis.** Claude, Gemini e Ollama implementam a mesma interface
  (`ProvedorLLM.gerar_json`). Qual modelo faz cada etapa é configuração (`.env`), não código.
- **Saída estruturada e validada.** O Claude responde via *tool use* com `tool_choice`
  forçado, então o resumo chega como JSON no formato do schema. Gemini e Ollama usam
  `response_format=json_object`. Tudo passa por validação com **Pydantic** antes de ser salvo.
- **Triagem barata, resumo caro.** Documentos de rotina (mudança de endereço, correção de
  formulário) são descartados pelo modelo local antes de gastar tokens na nuvem. Fatos
  relevantes pulam a triagem e vão direto para o resumo.
- **Falha segura.** Se o modelo local estiver desligado, a triagem é pulada e o documento
  segue para o resumo (na dúvida, não se perde informação). Documentos com erro são
  tentados de novo na próxima execução.
- **Idempotência.** O histórico em SQLite guarda o protocolo e a versão de cada documento,
  então nada é resumido (nem cobrado) duas vezes. Reapresentações são reprocessadas.
- **Sem repetição.** Três camadas: o e-mail leva só o que foi resumido naquela execução;
  um documento com o mesmo texto de outro da mesma empresa nos últimos 30 dias (Fato
  Relevante repetido como Comunicado, reapresentação) é descartado antes do LLM, por uma
  impressão digital do texto ([`radar/similaridade.py`](radar/similaridade.py)); e o
  resumo recebe os resumos recentes da empresa e classifica o documento como **novo**,
  **atualização** (o e-mail mostra só o que mudou, com 🔄) ou **repetição** (fica fora do e-mail).
- **Contra alucinação.** O prompt proíbe inventar números e pede valores e datas copiados
  do documento, e o relatório sempre traz o link para o original na CVM.
- **Cache de prompt.** O prompt de sistema é marcado com `cache_control`, o que barateia
  chamadas repetidas ao Claude.

## Empresas monitoradas

São 35 empresas configuradas em [`config/empresas.yaml`](config/empresas.yaml), por setor:
bancos, energia, petróleo e gás, mineração, telecomunicações, seguros, saneamento, papel e
celulose, bebidas e holdings. Para incluir uma empresa, descubra o nome e o CNPJ dela na CVM:

```bash
python -m radar buscar-empresa "sanepar"
```

Prefira casar pelo `cnpj` em vez de `busca`: trechos de nome erram fácil. "TIM S.A" também casa
com o "BANCO VOTORANTIM S.A.", "VALE" pega outras empresas com Vale no nome e "BCO BRASIL" não
casa com nada, porque a CVM escreve "BANCO DO BRASIL".

A chave `tipos` limita uma categoria a certos tipos de documento. Hoje, de "Dados
Econômico-Financeiros" só entram os releases de resultados (`Press-release`). Balanços
completos, relatórios de agente fiduciário e de rating ficam de fora. Isso derrubou o pior dia
do ano de 132 para 27 documentos, o que mantém o radar folgado no plano gratuito do Gemini.

Versões em inglês de documentos que também saem em português são puladas antes de chamar o
LLM ([`radar/idioma.py`](radar/idioma.py)). O idioma é detectado pelo texto, não pelo
assunto, porque "Earnings Release - Português" é português e "Earnings 4T25" pode ser o único
release do dia. Documentos bilíngues e textos curtos demais para julgar são sempre resumidos.

## FIIs (radar separado)

Os fundos imobiliários não entram no IPE da CVM: eles publicam no **Fundos.NET** da B3. O
radar de FIIs usa o mesmo pipeline (resumo, filtro de inglês, histórico e e-mail), mas tudo
fica separado do radar de ações:

| | Ações | FIIs |
|---|---|---|
| Fonte | IPE da CVM ([`radar/cvm.py`](radar/cvm.py)) | Fundos.NET da B3 ([`radar/fundosnet.py`](radar/fundosnet.py)) |
| Lista | [`config/empresas.yaml`](config/empresas.yaml) | [`config/fiis.yaml`](config/fiis.yaml) |
| Histórico | `data/radar.db` | `data/radar-fii.db` |
| Relatórios | `relatorios/AAAA-MM-DD.md` e `AAAA-MM-DD-resultados.md` | o mesmo em `relatorios/fii/` |
| E-mail de notícias | "Radar de fatos relevantes — Notícias — data" | "Radar de FIIs — Notícias — data" |
| E-mail de resultados | releases de resultado (Dados Econômico-Financeiros) | relatórios gerenciais |

```bash
python -m radar executar --fii --dias 7 --seco   # lista os documentos dos FIIs
python -m radar executar --fii --dias 7          # resume e gera o relatório
python -m radar buscar-fii "kinea"               # nome exato de um fundo no Fundos.NET
```

São 15 FIIs (papel, tijolo e híbrido). Entram fatos relevantes, comunicados, avisos de
rendimentos e relatórios gerenciais; os informes estruturados (mensal, trimestral e anual)
ficam de fora. De setembro a novembro de 2026 foram 114 documentos, cerca de 1,8 por dia útil.
O pior dia é o último dia útil do mês, com um aviso de rendimento curto por fundo.

### Ficha mensal dos relatórios gerenciais

Os relatórios gerenciais não viram um resumo livre: viram uma **ficha** no roteiro de análise
de FIIs, com um template para **tijolo** (vacância física e financeira, contratos típicos e
atípicos, vencimentos, inquilinos, carência...) e outro para **papel** (indexadores, taxa
média, duration, LTV, garantias, devedores...). O template sai do `setor` em `fiis.yaml`
(híbrido usa o de tijolo). Tudo fica em [`radar/fichas.py`](radar/fichas.py), em três camadas:

1. **O que sai do relatório.** O LLM responde cada pergunta num JSON fixo; o que o
   relatório não traz vira "não informado" e fica fora do e-mail.
2. **O que se calcula com o histórico.** Cada ficha é comparada com a do mês anterior
   (tabela "este mês × mês anterior") e a sustentabilidade do rendimento é calculada em
   Python: cobertura (resultado ÷ rendimento), reserva formada ou consumida e por quantos
   meses a reserva cobre a diferença. Estratégia, gestão e taxas só aparecem quando mudam.
3. **O que fica com o investidor.** FFO × DY, liquidez e comparação com o IFIX precisam de
   dados de mercado; risco, oportunidade e conclusão são decisão sua. O LLM só lista riscos
   e pontos de atenção, sempre com o número.

**Conferência dos números.** Toda ficha é comparada com o texto do relatório, sem LLM: número que
não está lá aparece no e-mail com "⚠ não localizado no relatório" (em geral, conta feita pelo
modelo). Isso garante que o número existe no documento, não que está no campo certo. Para a
reserva há uma checagem a mais: valor igual à diferença entre rendimento e resultado é o
movimento do mês, não o saldo, e não entra na conta de quantos meses ela dura.

O primeiro relatório de cada fundo sai sem comparação; a partir do segundo mês, com.

O Fundos.NET identifica o fundo pelo **nome**, não pelo ticker, então `fiis.yaml` usa o nome
até "FUNDO". Cuidado com nomes parecidos ("KINEA RENDA IMOBILIARIA" é o KNRI11; "KINEA
RENDIMENTOS" é o KNCR11) e com fundos que mudam de nome ao trocar de gestor (o HGLG11 hoje é
"PATRIA LOG"). Os avisos de rendimento vêm em XML, que é convertido em linhas "Campo: valor"
antes de ir ao LLM.

No GitHub Actions, o radar de FIIs roda logo depois do de ações, no mesmo job, para os dois
não disputarem a cota do Gemini ao mesmo tempo.

## Como rodar

Requisitos: Python 3.10+ e, para a triagem local, o [Ollama](https://ollama.com).

```bash
git clone https://github.com/GuilhermeMoraisC/radar-fatos-relevantes
cd radar-fatos-relevantes
python -m venv .venv
source .venv/bin/activate          # no Windows: .venv\Scripts\activate
pip install -e ".[dev]"

cp .env.example .env               # no Windows: copy .env.example .env
# edite o .env e coloque sua ANTHROPIC_API_KEY
# (ou use o Gemini, que tem plano gratuito: veja "Rodar sem custo" abaixo)

ollama pull qwen2.5:7b             # modelo local da triagem
```

Uso:

```bash
# 1. Ver o que chegou nos últimos 7 dias, sem gastar nada com LLM
python -m radar executar --dias 7 --seco

# 2. Testar cada provedor
python -m radar testar-llm --provedor ollama
python -m radar testar-llm --provedor anthropic
python -m radar testar-llm --provedor gemini

# 3. Rodar de verdade (comece com poucos documentos)
python -m radar -v executar --dias 7 --limite 5

# 4. Ver o relatório
python -m radar relatorio --dias 7
```

Os relatórios ficam em `relatorios/AAAA-MM-DD.md` e o histórico em `data/radar.db`.

Para trocar os provedores sem mexer no `.env`:

```bash
python -m radar executar --triagem nenhum --resumo gemini     # só Gemini, gratuito
python -m radar executar --triagem ollama --resumo ollama     # 100% local
```

### Rodar sem custo

A API da Anthropic é cobrada por token, à parte da assinatura do Claude. Para usar o
projeto sem gastar nada, gere uma chave gratuita no [Google AI Studio](https://aistudio.google.com)
e deixe o `.env` assim:

```ini
RADAR_PROVEDOR_TRIAGEM=nenhum      # ou ollama, se tiver o modelo local baixado
RADAR_PROVEDOR_RESUMO=gemini
GEMINI_API_KEY=sua-chave
GEMINI_MODEL=gemini-flash-lite-latest
```

`gemini-flash-lite-latest` sempre aponta para o Flash Lite mais recente, o mais rápido e estável no [comparativo](#resultados). Para comparar provedores de
forma reproduzível, fixe uma versão (ex.: `gemini-3.5-flash`).

### Problemas comuns

- **`Error code: 404` ao chamar o Gemini:** o modelo em `GEMINI_MODEL` foi aposentado pelo
  Google (aconteceu com o `gemini-2.5-flash`). Troque por um modelo atual da
  [lista oficial](https://ai.google.dev/gemini-api/docs/models). Os documentos com erro são
  tentados de novo na próxima execução.
- **Triagem sendo pulada:** o modelo do `OLLAMA_MODEL` não está baixado (`ollama list` mostra
  os disponíveis) ou o Ollama está desligado. Nesse caso tudo vai direto para o resumo.

## Execução diária (GitHub Actions)

O workflow [`radar-diario.yml`](.github/workflows/radar-diario.yml) roda o radar de segunda
a sexta por volta das 9h30 (horário de Brasília), com o Gemini no resumo e sem triagem (o
runner não tem Ollama). De manhã, o radar pega o que foi publicado depois do fechamento do
dia anterior, quando sai boa parte dos fatos relevantes. O horário fica fora da hora cheia
porque o GitHub atrasa ou descarta primeiro os agendamentos marcados em hh:00, e mesmo assim
não garante horário exato.

A janela é diferente em cada radar, e o histórico evita resumir o mesmo documento duas vezes:

- **Ações: 14 dias.** A CVM atualiza o arquivo do IPE **uma vez por semana**, em lote (em
  dezembro de 2026, o arquivo de domingo, 06/12, trazia documentos até 05/12). Com uma janela
  curta, os documentos do começo da semana ficariam de fora quando o lote chegasse. Na prática,
  o e-mail de ações vem com volume logo depois da atualização semanal.
- **FIIs: 3 dias.** O Fundos.NET é em tempo real; 3 dias cobrem fim de semana e execuções
  perdidas.

Para ativar:

1. No GitHub, vá em **Settings → Secrets and variables → Actions** e crie o secret
   `GEMINI_API_KEY` com a sua chave.
2. (Opcional) Na aba **Variables**, crie `GEMINI_MODEL` para fixar um modelo. O padrão é
   `gemini-flash-lite-latest`.
3. Na aba **Actions**, abra "radar diário" e clique em **Run workflow** para testar.

O histórico (`data/radar.db`) e os relatórios ficam no branch **`dados`**, criado na primeira
execução. O relatório do dia também aparece na página de cada execução. Se algum documento
falhar, a execução mostra um aviso e o documento é tentado de novo no dia seguinte. Se a
configuração estiver errada ou **todos** os documentos falharem (chave ausente ou inválida,
modelo aposentado, cota estourada), a execução fica vermelha e o GitHub avisa por e-mail.

Códigos de saída de `python -m radar executar`: **0** tudo certo, **1** algum documento
falhou, **2** configuração inválida ou nenhum documento processado com sucesso.

### Disparo pelo cron-job.org

O agendamento do próprio GitHub é "melhor esforço": neste repositório, ele não disparou nem
uma vez nos primeiros dias. Por isso o relógio de verdade é o [cron-job.org](https://cron-job.org)
(gratuito), que às 9h30 chama a API do GitHub e dispara o workflow como se fosse o botão
**Run workflow**. O agendamento do GitHub continua no arquivo como reserva. Se os dois
dispararem no mesmo dia, o segundo não acha nada novo e não manda e-mail repetido.

1. **Token no GitHub:** em *Settings → Developer settings → Fine-grained tokens*, crie um
   token com acesso **só a este repositório** e a permissão **Actions: Read and write**.
   Anote a data de validade: quando o token vencer, o disparo para de funcionar.
2. **Job no cron-job.org:**
   - URL: `https://api.github.com/repos/GuilhermeMoraisC/radar-fatos-relevantes/actions/workflows/radar-diario.yml/dispatches`
   - Agendamento: crontab `30 9 * * 1-5`, com fuso `America/Sao_Paulo`
   - Método: **POST** (com GET, a resposta é 404)
   - Cabeçalhos: `Accept: application/vnd.github+json`, `Authorization: Bearer <token>`,
     `X-GitHub-Api-Version: 2022-11-28` e `Content-Type: application/json`
   - Corpo: `{"ref":"main"}`, sem o campo `dias`, para usar a janela padrão de cada radar
   - Ative "notify me when execution fails"
3. Use **Test run**: a resposta esperada é **204 No Content**, e uma execução
   `workflow_dispatch` aparece na aba Actions.

| Resposta | Causa provável |
|---|---|
| 204 | Funcionou |
| 401 | Token inválido ou vencido, ou faltou `Bearer ` antes dele |
| 403 | O token não tem a permissão Actions: Read and write |
| 404 | Método GET em vez de POST, URL errada ou token sem acesso a este repositório |
| 422 | Corpo diferente de `{"ref":"main"}` ou faltou o `Content-Type` |

O token fica só no cron-job.org e no GitHub. Ele nunca vai para o repositório nem para o `.env`.

## Relatório por e-mail

Com `--email`, o relatório é enviado por SMTP (Gmail por padrão), em HTML e em texto puro:

```bash
python -m radar executar --dias 3 --email
```

Cada radar manda até dois e-mails: **notícias** (fato relevante, comunicado, avisos) e
**resultados** (as categorias listadas em `resultados:` no YAML: releases nas ações,
relatórios gerenciais nos FIIs). Separar os resultados prepara uma análise mais profunda
dos releases, por setor. O e-mail leva **só o que foi resumido naquela execução** e não sai
se não houver nada novo; o relatório salvo em `relatorios/` junta tudo o que foi resumido
no dia. Para ver um período inteiro, use `python -m radar relatorio --dias 7`.
Configure no `.env`:

```ini
RADAR_EMAIL_DE=voce@gmail.com
RADAR_EMAIL_SENHA=xxxx xxxx xxxx xxxx   # senha de app, não a senha da conta
RADAR_EMAIL_PARA=voce@gmail.com         # opcional; aceita vários, separados por vírgula
```

A senha de app é gerada em [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
(exige verificação em duas etapas). No GitHub Actions, crie os mesmos três nomes como
**secrets**: com `RADAR_EMAIL_DE` definido, o workflow diário passa a enviar o e-mail sozinho.
Se o envio falhar, a execução fica vermelha.

## Comparativo entre provedores

O comando `comparar` resume os mesmos documentos em vários modelos e mede cada um. Nada é
gravado no histórico do radar.

```bash
python -m radar comparar --desde 2026-12-02 --ate 2026-12-08 \
    --provedores gemini:gemini-flash-latest,gemini:gemini-flash-lite-latest,ollama:phi3 --pausa 4
```

- **Formato válido:** a resposta passou na validação do schema (Pydantic).
- **Números conferidos:** dos números que o modelo citou (valores, datas, proventos), quantos
  aparecem de fato no documento original. É um indicador automático de alucinação.
- **Tempo e tokens:** latência por documento e tokens de entrada/saída, base para estimar custo.

A tabela vai para `resultados/comparativo-AAAA-MM-DD.md` e as respostas completas para o
`.json` ao lado, para comparar a qualidade dos textos lado a lado.

## Testes

```bash
pytest
```

Os testes usam provedores falsos, então rodam sem internet e sem chave de API. A CI no
GitHub Actions roda a suíte a cada push.

## Estrutura

```
radar/
├── cli.py               # comandos: executar, relatorio, comparar, buscar-empresa, buscar-fii, testar-llm
├── cvm.py               # download e leitura do IPE (Dados Abertos CVM)
├── documentos.py        # download do PDF e extração de texto
├── pipeline.py          # orquestra triagem → resumo → histórico
├── analise.py           # prompts de triagem e resumo
├── modelos.py           # schemas JSON e validação Pydantic
├── banco.py             # histórico em SQLite
├── relatorio.py         # relatório em Markdown
├── email_relatorio.py   # envio do relatório por e-mail (SMTP)
├── comparativo.py       # comparativo entre provedores
├── fundosnet.py         # coleta de documentos de FIIs no Fundos.NET (B3)
├── mercados.py          # ações x FIIs: lista, banco, relatório e prompts de cada radar
├── idioma.py            # detecta a versão em inglês dos documentos
├── similaridade.py      # impressão digital do texto para achar documentos reentregues
├── fichas.py            # ficha mensal dos FIIs (templates tijolo e papel) a partir do relatório gerencial
└── llm/
    ├── base.py              # interface comum e contagem de tokens
    ├── anthropic_provider.py# Claude (tool use)
    ├── openai_compat.py     # Gemini e Ollama (API compatível com OpenAI)
    └── fabrica.py           # escolhe o provedor pelo nome
```

## Resultados

Primeira rodada (10/12/2026), sobre os 3 comunicados entregues entre 02 e 08/12/2026
(SBSP3, ITUB4, TAEE11), só com provedores gratuitos. Detalhes e respostas completas em
[`resultados/`](resultados/comparativo-2026-12-10.md).

| Modelo | Formato válido | Números conferidos | Tempo/doc | Tokens (entrada/saída) | Custo |
|---|---|---|---|---|---|
| `gemini-flash-latest` | 2/3 | 17/17 | 157,9 s | 2.770 / 939 | grátis |
| `gemini-flash-lite-latest` | **3/3** | 22/22 | **3,7 s** | 3.699 / 1.322 | grátis |
| `phi3` (Ollama, local) | 2/3 | 9/9 | 19,0 s | 4.485 / 1.141 | grátis |

O que deu para observar:

- **Nenhum número inventado**: todos os números citados pelos três modelos aparecem no
  documento original. Os documentos eram curtos; o teste fica mais exigente em fatos
  relevantes longos, com tabelas de proventos.
- **O Flash Lite foi o melhor custo-benefício**: acertou o formato em todos e foi ~40× mais
  rápido que o Flash, cuja latência veio alta por instabilidade do serviço (um erro 503 e
  chamadas de até 5 minutos). Os títulos do Flash, porém, foram os mais informativos
  (ex.: "Taesa conclui reforços da EATE com acréscimo de R$ 48,9 mi de RAP").
- **O phi3 local fica fora do schema às vezes**: inventou um `tipo_evento` fora da lista
  permitida, o que a validação com Pydantic barrou. Serve para triagem, não para o resumo.
- **Impacto divergiu em um caso** (ITUB4: "neutro" no Flash Lite, "positivo" no phi3), o que
  mostra que a avaliação de impacto é a parte mais subjetiva do resumo.

Amostra pequena: a ideia é repetir a rodada com mais documentos e com o Claude.

## Próximos passos

- [x] Comparativo entre provedores (qualidade, custo e latência) sobre um conjunto fixo de documentos
- [x] Envio do relatório por e-mail
- [ ] Incluir o Claude no comparativo (exige créditos na API)
- [ ] Envio por Telegram
- [x] Agendamento diário (GitHub Actions)
- [ ] OCR para PDFs escaneados
- [ ] Incluir releases de resultado (ITR/DFP) e histórico de proventos por empresa
- [x] Radar de FIIs (Fundos.NET), com relatório e e-mail separados
- [x] E-mails separados de notícias e resultados, sem documentos repetidos
- [x] Ficha mensal dos relatórios gerenciais de FIIs (tijolo e papel), comparada com o mês anterior
- [ ] Análise de releases de ações por setor (bancos, energia, saneamento...)
- [ ] Preço da cota para FFO × DY e liquidez nos FIIs
- [ ] Painel web com o histórico

## Aviso

Projeto de estudo. Os resumos são gerados automaticamente a partir de documentos públicos
da CVM e podem conter erros: confira sempre o documento original. Não é recomendação de
investimento.


