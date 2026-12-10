# Comparativo de provedores — 10/12/2026

3 documento(s): SBSP3, ITUB4, TAEE11.

| Provedor | Formato válido | Números conferidos | Tempo/doc | Tokens entrada | Tokens saída |
|---|---|---|---|---|---|
| `gemini:gemini-flash-latest` | 67% (2/3) | 100% (17/17) | 157,9s | 2.770 | 939 |
| `gemini:gemini-flash-lite-latest` | 100% (3/3) | 100% (22/22) | 3,7s | 3.699 | 1.322 |
| `ollama:phi3` | 67% (2/3) | 100% (9/9) | 19,0s | 4.485 | 1.141 |

## Impacto atribuído por documento

| Documento | `gemini:gemini-flash-latest` | `gemini:gemini-flash-lite-latest` | `ollama:phi3` |
|---|---|---|---|
| SBSP3 | neutro | neutro | erro |
| ITUB4 | erro | neutro | positivo |
| TAEE11 | positivo | positivo | positivo |

## Erros

- `gemini:gemini-flash-latest` · ITUB4: Falha ao chamar gemini (https://generativelanguage.googleapis.com/v1beta/openai/): Error code: 503
- `ollama:phi3` · SBSP3: Resumo fora do formato: 1 validation error for Resumo tipo_evento Input should be 'proventos', 'resultado', 'operacional', 'fusao_aquisicao', 'governanca', 'guidance', 'regulatorio', 'captacao_divida' or 'outro' [type=literal_error, input_value='outros comunicados não ...erados fatos relevantes',
