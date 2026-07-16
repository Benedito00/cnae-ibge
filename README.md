# cnae-ibge

Todas as **1.332 subclasses CNAE** (nível de 7 dígitos, o usado no CNPJ) com
descrição, hierarquia completa e observações — coletadas da **API oficial do
IBGE**, fonte autoritativa da CNAE.

## Os dados

**[`output/cnae_raw.jsonl`](output/cnae_raw.jsonl)** — 1 linha JSON por
subclasse, ordenado por `codigo_raw`:

```json
{"codigo": "4929-9/02",
 "codigo_raw": "4929902",
 "descricao": "TRANSPORTE RODOVIÁRIO COLETIVO DE PASSAGEIROS, ...",
 "secao_id": "H",    "secao": "TRANSPORTE, ARMAZENAGEM E CORREIO",
 "divisao_id": "49", "divisao": "TRANSPORTE TERRESTRE",
 "grupo_id": "492",  "grupo": "TRANSPORTE RODOVIÁRIO DE PASSAGEIROS",
 "classe_id": "49299", "classe": "TRANSPORTE RODOVIÁRIO COLETIVO DE PASSAGEIROS, ...",
 "atividades": ["exemplos de atividades da subclasse..."],
 "observacoes": ["Esta subclasse compreende... / NÃO compreende..."],
 "observacoes_classe": ["Esta classe compreende..."]}
```

| Campo | Conteúdo |
|---|---|
| `codigo` | Código da subclasse no formato oficial `NNNN-N/NN` |
| `codigo_raw` | Os 7 dígitos sem formatação (id na API do IBGE) |
| `descricao` | Descrição oficial da subclasse (caixa alta, como o IBGE publica) |
| `secao_id` / `secao` | Seção (letra) e descrição |
| `divisao_id` / `divisao` | Divisão (2 dígitos) e descrição |
| `grupo_id` / `grupo` | Grupo (3 dígitos) e descrição |
| `classe_id` / `classe` | Classe (5 dígitos) e descrição |
| `atividades` | Exemplos de atividades compreendidas na subclasse |
| `observacoes` | O que a subclasse compreende / não compreende |
| `observacoes_classe` | O que a classe compreende / não compreende |

## Regimes (Simples Nacional / MEI)

**[`output/cnae_enriquecido.jsonl`](output/cnae_enriquecido.jsonl)** — tudo do
`cnae_raw.jsonl` + 4 campos por subclasse, cruzados dos anexos oficiais da
[Resolução CGSN nº 140/2018](https://normas.receita.fazenda.gov.br/sijut2consulta/link.action?idAto=92278):

| Campo | Conteúdo | Fonte |
|---|---|---|
| `simples` | `"permitido"`, `"impeditivo"` ou `"ambiguo"` (ambíguo = o código abrange atividade impeditiva E permitida; depende da atividade exercida) | Anexos VI e VII |
| `mei` | `true` se o código tem ocupação permitida ao MEI | Anexo XI, Tabela A |
| `mei_ocupacoes` | Ocupações do código: `[{"ocupacao", "iss", "icms"}]` (booleans; tributação da ocupação) | Anexo XI, Tabela A |
| `mei_transporte` | `true` se permitido ao MEI transportador autônomo de cargas | Anexo XI, Tabela B |

> **Nota:** `mei` e `mei_transporte` são **independentes** (vêm de tabelas
> distintas do Anexo XI): um código pode ter os dois `true` — e `4930-2/03`,
> por exemplo, tem só `mei_transporte`. Elegibilidade MEI plena =
> `mei OR mei_transporte`.

Proveniência (data da coleta, URLs, contagens):
[`output/cnae_enriquecido.meta.json`](output/cnae_enriquecido.meta.json).

**Avisos:**
- O **anexo de tributação** do Simples (I a V) fica de fora de propósito: não é
  determinístico por CNAE (depende da atividade exercida e do fator R).
- As URLs dos Anexos VI/VII são **versionadas** pela Receita; se uma resolução
  nova alterá-los, é preciso atualizar os ids em `cnae_regimes.py` (o Anexo XI
  tem URL estável). O script falha com erro claro se o conteúdo não bater.
- Dado **informativo** — enquadramento legal deve ser confirmado com
  contador/Receita Federal.

## Fonte

`GET https://servicodados.ibge.gov.br/api/v2/cnae/subclasses` — API REST
pública do IBGE, sem autenticação. Um único GET devolve tudo já aninhado
(nada de scraping de HTML).

## Como atualizar

O IBGE é quem define a CNAE, então a API sempre reflete a versão vigente.
Para atualizar os dados:

```bash
pip install -r requirements.txt
python cnae_fetch.py            # 1) IBGE -> output/cnae_raw.jsonl
python cnae_regimes.py          # 2) anexos CGSN -> output/cnae_enriquecido.jsonl
```

O script falha (sem tocar no arquivo anterior) se a API devolver menos de
1.300 subclasses válidas.

## Testes

```bash
python -m pytest tests/ -v
```

As funções de parsing (`flatten_doc` etc.) são puras — testadas sem rede.

## Licença dos dados

Os dados são públicos, produzidos e publicados pelo
[IBGE/CONCLA](https://cnae.ibge.gov.br/). Este repositório apenas os
redistribui em formato conveniente (JSONL).
