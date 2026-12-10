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
    D --> E{Fato Relevante?}
    E -- sim --> G
    E -- não --> F[Triagem<br/>modelo local · Ollama]
    F -- burocracia --> H[(descartado)]
    F -- relevante --> G[Resumo estruturado<br/>Claude · JSON Schema]
    G --> I[(histórico)]
    I --> J[Relatório Markdown<br/>por setor + tabela de proventos]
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
- **Contra alucinação.** O prompt proíbe inventar números e pede valores e datas copiados
  do documento, e o relatório sempre traz o link para o original na CVM.
- **Cache de prompt.** O prompt de sistema é marcado com `cache_control`, o que barateia
  chamadas repetidas ao Claude.

## Empresas monitoradas

Configuradas em [`config/empresas.yaml`](config/empresas.yaml), por setor: bancos, energia,
telecomunicações, seguros, saneamento e holdings. Para incluir uma empresa, descubra o nome
exato dela na CVM:

```bash
python -m radar buscar-empresa "sanepar"
```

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
GEMINI_MODEL=gemini-flash-latest
```

`gemini-flash-latest` sempre aponta para o Flash mais recente. Para comparar provedores de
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
a sexta às 19h (horário de Brasília), com o Gemini no resumo e sem triagem (o runner não
tem Ollama). Ele olha os últimos 3 dias, então fim de semana e execuções perdidas são
cobertos, e o histórico evita resumir o mesmo documento duas vezes.

Para ativar:

1. No GitHub, vá em **Settings → Secrets and variables → Actions** e crie o secret
   `GEMINI_API_KEY` com a sua chave.
2. (Opcional) Na aba **Variables**, crie `GEMINI_MODEL` para fixar um modelo. O padrão é
   `gemini-flash-latest`.
3. Na aba **Actions**, abra "radar diário" e clique em **Run workflow** para testar.

O histórico (`data/radar.db`) e os relatórios ficam no branch **`dados`**, criado na primeira
execução. O relatório do dia também aparece na página de cada execução. Se algum documento
falhar, a execução mostra um aviso e o documento é tentado de novo no dia seguinte. Se a
configuração estiver errada ou **todos** os documentos falharem (chave ausente ou inválida,
modelo aposentado, cota estourada), a execução fica vermelha e o GitHub avisa por e-mail.

Códigos de saída de `python -m radar executar`: **0** tudo certo, **1** algum documento
falhou, **2** configuração inválida ou nenhum documento processado com sucesso.

## Testes

```bash
pytest
```

Os testes usam provedores falsos, então rodam sem internet e sem chave de API. A CI no
GitHub Actions roda a suíte a cada push.

## Estrutura

```
radar/
├── cli.py               # comandos: executar, relatorio, buscar-empresa, testar-llm
├── cvm.py               # download e leitura do IPE (Dados Abertos CVM)
├── documentos.py        # download do PDF e extração de texto
├── pipeline.py          # orquestra triagem → resumo → histórico
├── analise.py           # prompts de triagem e resumo
├── modelos.py           # schemas JSON e validação Pydantic
├── banco.py             # histórico em SQLite
├── relatorio.py         # relatório em Markdown
└── llm/
    ├── base.py              # interface comum e contagem de tokens
    ├── anthropic_provider.py# Claude (tool use)
    ├── openai_compat.py     # Gemini e Ollama (API compatível com OpenAI)
    └── fabrica.py           # escolhe o provedor pelo nome
```

## Resultados

> Em construção: comparação de qualidade, custo e tempo entre Claude, Gemini e o modelo
> local, medida sobre os mesmos documentos.

## Próximos passos

- [ ] Comparativo entre provedores (qualidade, custo e latência) sobre um conjunto fixo de documentos
- [ ] Envio do relatório por e-mail ou Telegram
- [x] Agendamento diário (GitHub Actions)
- [ ] OCR para PDFs escaneados
- [ ] Incluir releases de resultado (ITR/DFP) e histórico de proventos por empresa
- [ ] Painel web com o histórico

## Aviso

Projeto de estudo. Os resumos são gerados automaticamente a partir de documentos públicos
da CVM e podem conter erros: confira sempre o documento original. Não é recomendação de
investimento.

---

Feito por **Guilherme Morais Custódio**, Analista de Sistemas e estudante de ADS, com
interesse em engenharia de LLMs e mercado de capitais.
