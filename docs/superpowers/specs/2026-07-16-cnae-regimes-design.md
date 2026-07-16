# Enriquecimento de regimes (Simples Nacional / MEI) — Design

**Data:** 2026-07-16
**Status:** aprovado
**Repo:** cnae-ibge (público — github.com/Benedito00/cnae-ibge)

## Objetivo

Enriquecer o dataset de subclasses CNAE com a relação de cada código com os
regimes tributários: **Simples Nacional** (permitido / impeditivo / ambíguo) e
**MEI** (ocupações permitidas, incl. MEI transportador). O IBGE define a
classificação; quem define regime é o CGSN/Receita Federal — fontes distintas,
por isso o raw fica intocado e o enriquecido é um segundo arquivo.

**Fora de escopo:** o anexo de tributação do Simples (I a V) — depende da
atividade exercida (e fator R), não é determinístico por CNAE.

## Fontes de dados (oficiais)

| Anexo | Conteúdo | URL | Estabilidade |
|---|---|---|---|
| VI da Res. CGSN 140/2018 | 101 CNAEs **impeditivos** ao Simples | `https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=50966` | ⚠️ versionada (id muda se sair resolução nova) |
| VII da Res. CGSN 140/2018 | 21 CNAEs **ambíguos** (impeditiva E permitida ao mesmo tempo; depende da atividade) | `...anexoOutros.action?idArquivoBinario=54769` | ⚠️ versionada |
| XI da Res. CGSN 140/2018 | Ocupações permitidas ao **MEI** — Tabela A (geral, com ISS/ICMS) e Tabela B (transportador autônomo de cargas) | `https://www8.receita.fazenda.gov.br/SimplesNacional/Arquivos/manual/Anexo_XI.pdf` | ✅ URL estável (portal do Simples) |

Todos são PDFs com tabelas limpas, extraíveis via `pdfplumber`
(verificado ao vivo em 2026-07-16). Códigos no formato `NNNN-N/NN`,
idêntico ao campo `codigo` do raw.

## Componente novo: `cnae_regimes.py` (2º estágio)

Pipeline: `python cnae_fetch.py && python cnae_regimes.py`.

1. Baixa os 3 PDFs (httpx, retry/backoff como no `cnae_fetch.py`).
2. Extrai com `pdfplumber`:
   - Anexos VI/VII: coluna `Subclasse` → conjuntos de códigos.
   - Anexo XI: Tabela A → `codigo → [{ocupacao, iss, icms}]`; Tabela B →
     conjunto de códigos (MEI transporte).
3. Lê `output/cnae_raw.jsonl`, grava **`output/cnae_enriquecido.jsonl`**
   (escrita atômica via .tmp + os.replace; mesma ordenação por `codigo_raw`):
   todos os campos do raw + 4 novos:

```json
{"...campos do raw...",
 "simples": "permitido",
 "mei": true,
 "mei_ocupacoes": [{"ocupacao": "AÇOUGUEIRO(A) INDEPENDENTE", "iss": false, "icms": true}],
 "mei_transporte": false}
```

- `simples`: enum `"permitido" | "impeditivo" | "ambiguo"` (campo único de
  propósito — dois booleanos convidariam a ler `permitido` sem checar
  ambiguidade). Impeditivo = está no Anexo VI; ambíguo = Anexo VII; senão
  permitido.
- `mei`: true se o código aparece na Tabela A do Anexo XI.
- `mei_ocupacoes`: lista (vazia se `mei=false`); `iss`/`icms` booleanos
  (no PDF vêm como `S`/`N`: `S` → `true`, `N` → `false`).
- `mei_transporte`: true se o código aparece na Tabela B.

4. Grava **`output/cnae_enriquecido.meta.json`**: data da coleta, URLs-fonte,
   resolução base (CGSN 140/2018) e contagens por anexo — proveniência.

## Validações (falha SEM gravar nada)

- Anexo VI ≥ 90 códigos; Anexo VII ≥ 15; Anexo XI ≥ 300 CNAEs distintos na
  Tabela A e ≥ 3 na Tabela B.
- Cross-check: código extraído dos PDFs que não exista no raw → warning no
  console (lista completa); se > 10% dos códigos de um anexo não casarem,
  erro fatal (indica PDF de versão CNAE incompatível).
- Total de linhas do enriquecido == total do raw.

## Parsing puro / testes

- Funções puras sem rede/disco: `parse_codigos(tables) -> set[str]`
  (Anexos VI/VII) e `parse_mei(tables) -> tuple[dict, set]` (Anexo XI,
  Tabelas A/B), recebendo listas de linhas já extraídas dos PDFs;
  `enrich(rec, ...) -> dict` que aplica os campos a um registro.
- Testes com fixtures pequenas (linhas de tabela hardcoded, incluindo:
  célula com quebra de linha no meio da ocupação, S/N → bool, código
  repetido em múltiplas ocupações, linha de cabeçalho a ignorar).

## Regras herdadas do repo

- UTF-8 em tudo; `sys.stdout.reconfigure` no main; logar progresso;
  escrita atômica; saída ordenada; commitar os artefatos gerados
  (`cnae_enriquecido.jsonl` + `.meta.json`) — dado de referência público.
- Dependência nova: `pdfplumber` no `requirements.txt`.

## Documentação (README)

- Nova seção "Regimes (Simples Nacional / MEI)": os 4 campos, as fontes, e
  dois avisos: (a) anexo de tributação I–V fora de escopo; (b) URLs dos
  anexos VI/VII são versionadas — se sair resolução CGSN nova alterando-os,
  atualizar os ids no script (o XI atualiza sozinho pela URL estável).
- Aviso de não-aconselhamento: dado informativo; enquadramento legal deve
  ser confirmado com contador/Receita.
