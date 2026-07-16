# Enriquecimento de regimes (Simples/MEI) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Criar `cnae_regimes.py`, que baixa os Anexos VI/VII/XI da Resolução CGSN 140/2018 (PDFs oficiais), extrai os códigos e gera `output/cnae_enriquecido.jsonl` (raw + campos `simples`, `mei`, `mei_ocupacoes`, `mei_transporte`) e `output/cnae_enriquecido.meta.json`.

**Architecture:** Script único no repo cnae-ibge, mesmo padrão do `cnae_fetch.py`: funções de parsing puras (recebem tabelas já extraídas, sem rede/disco) + camada de rede/orquestração. PDFs parseados em memória com pdfplumber; escrita atômica; validações fatais ANTES de gravar. Reusa `write_jsonl` e `USER_AGENT` de `cnae_fetch.py`.

**Tech Stack:** Python 3.12, httpx, pdfplumber, pytest. Spec: `docs/superpowers/specs/2026-07-16-cnae-regimes-design.md`.

## Global Constraints

- `simples` é enum de string: `"permitido" | "impeditivo" | "ambiguo"` (campo único, nunca dois booleanos).
- `mei_ocupacoes`: lista de `{"ocupacao": str, "iss": bool, "icms": bool}`; `S` → `true`, `N` → `false`; lista vazia quando `mei=false`.
- Validações (falha SEM gravar nada): Anexo VI ≥ 90 códigos; VII ≥ 15; XI Tabela A ≥ 300 CNAEs distintos; XI Tabela B ≥ 3.
- Cross-check: código de PDF ausente do raw → warning com a lista; > 10% de um anexo fora do raw → erro fatal.
- Total de linhas do enriquecido == total do raw (1.332), mesma ordem do raw.
- Escrita atômica (`.tmp` + `os.replace`) para o JSONL e o meta.json.
- UTF-8 em tudo; `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` no `main()`; console Windows é cp1252 — verificações gravam em arquivo UTF-8, não em print de conteúdo acentuado.
- Artefatos gerados (`cnae_enriquecido.jsonl` + `.meta.json`) são commitados de propósito.
- Commits terminam com `Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>`.

---

### Task 1: Funções puras `parse_codigos`, `parse_mei`, `enrich` (TDD)

**Files:**
- Create: `tests/test_cnae_regimes.py`
- Create: `cnae_regimes.py`
- Modify: `requirements.txt` (adicionar pdfplumber)

**Interfaces:**
- Consumes: nada de tasks anteriores.
- Produces (Task 2 depende):
  - `parse_codigos(tables: list[list[list]]) -> set[str]` — extrai códigos `NNNN-N/NN` da 1ª coluna (Anexos VI/VII).
  - `parse_mei(tables: list[list[list]]) -> tuple[dict[str, list[dict]], set[str]]` — Anexo XI: `(ocupacoes_por_codigo, codigos_tabela_b)`. Rastreia em qual tabela está pelos marcadores "TABELA A"/"TABELA B".
  - `enrich(rec: dict, impeditivos: set, ambiguos: set, mei_ocup: dict, mei_transp: set) -> dict` — registro do raw + 4 campos novos.
  - Constantes: `CODIGO_RE`, `MIN_ANEXO6 = 90`, `MIN_ANEXO7 = 15`, `MIN_MEI_A = 300`, `MIN_MEI_B = 3`, `MAX_MISMATCH = 0.10`, `URL_ANEXO6`, `URL_ANEXO7`, `URL_ANEXO11`, `RAW_PATH`, `OUT_PATH`, `META_PATH`.

- [ ] **Step 1: Adicionar pdfplumber ao requirements.txt e instalar**

`requirements.txt` passa a ser:

```
httpx>=0.27
pdfplumber>=0.11
pytest>=8
```

Run: `pip install -r requirements.txt` → Expected: pdfplumber instalado.

- [ ] **Step 2: Escrever os testes (falhando)**

Criar `tests/test_cnae_regimes.py`:

```python
"""Testes das funções puras de cnae_regimes (sem rede/PDF)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cnae_regimes import enrich, parse_codigos, parse_mei

# Tabelas como pdfplumber devolve: lista de tabelas -> linhas -> células.
ANEXO6_TABLES = [[
    ["Subclasse", "DENOMINAÇÃO"],
    ["1220-4/01", "FABRICAÇÃO DE CIGARROS"],
    ["2550-1/01", "FABRICAÇÃO DE EQUIPAMENTO BÉLICO PESADO,\nEXCETO VEÍCULOS"],
    ["", None],
]]

MEI_TABLES = [[
    ["TABELA A", None, None, None, None],
    ["OCUPAÇÃO", "CNAE", "DESCRIÇÃO SUBCLASSE CNAE", "ISS", "ICMS"],
    ["AÇOUGUEIRO(A) INDEPENDENTE", "4722-9/01", "COMÉRCIO VAREJISTA DE CARNES - AÇOUGUES", "N", "S"],
    ["ABATEDOR(A) DE AVES\nINDEPENDENTE", "4724-5/00", "COMÉRCIO VAREJISTA DE HORTIFRUTIGRANJEIROS", "N", "S"],
    ["OUTRA OCUPAÇÃO QUALQUER", "4722-9/01", "COMÉRCIO VAREJISTA DE CARNES", "S", "N"],
], [
    ["TABELA B", None, None, None, None],
    ["OCUPAÇÃO", "CNAE", "DESCRIÇÃO SUBCLASSE CNAE", "ISS", "ICMS"],
    ["TRANSPORTADOR AUTÔNOMO DE CARGA - MUNICIPAL", "4930-2/01", "TRANSPORTE RODOVIÁRIO DE CARGA", "S", "N"],
]]


def test_parse_codigos_ignora_cabecalho_e_vazios():
    assert parse_codigos(ANEXO6_TABLES) == {"1220-4/01", "2550-1/01"}


def test_parse_mei_tabela_a_agrupa_por_codigo():
    ocup, transp = parse_mei(MEI_TABLES)
    assert set(ocup) == {"4722-9/01", "4724-5/00"}
    assert len(ocup["4722-9/01"]) == 2
    assert ocup["4722-9/01"][0] == {
        "ocupacao": "AÇOUGUEIRO(A) INDEPENDENTE", "iss": False, "icms": True}
    assert ocup["4722-9/01"][1] == {
        "ocupacao": "OUTRA OCUPAÇÃO QUALQUER", "iss": True, "icms": False}


def test_parse_mei_normaliza_quebra_de_linha_na_ocupacao():
    ocup, _ = parse_mei(MEI_TABLES)
    assert ocup["4724-5/00"][0]["ocupacao"] == "ABATEDOR(A) DE AVES INDEPENDENTE"


def test_parse_mei_tabela_b_separada():
    ocup, transp = parse_mei(MEI_TABLES)
    assert transp == {"4930-2/01"}
    assert "4930-2/01" not in ocup


def test_enrich_simples_e_mei():
    rec = {"codigo": "1220-4/01", "descricao": "X"}
    out = enrich(rec, {"1220-4/01"}, {"4929-9/02"}, {}, set())
    assert out["simples"] == "impeditivo"
    assert out["mei"] is False and out["mei_ocupacoes"] == [] and out["mei_transporte"] is False
    assert rec == {"codigo": "1220-4/01", "descricao": "X"}  # não muta o original

    out2 = enrich({"codigo": "4929-9/02"}, {"1220-4/01"}, {"4929-9/02"}, {}, set())
    assert out2["simples"] == "ambiguo"

    ocup = {"4722-9/01": [{"ocupacao": "AÇOUGUEIRO(A)", "iss": False, "icms": True}]}
    out3 = enrich({"codigo": "4722-9/01"}, set(), set(), ocup, {"4930-2/01"})
    assert out3["simples"] == "permitido"
    assert out3["mei"] is True and out3["mei_ocupacoes"] == ocup["4722-9/01"]
    assert out3["mei_transporte"] is False

    out4 = enrich({"codigo": "4930-2/01"}, set(), set(), ocup, {"4930-2/01"})
    assert out4["mei"] is False and out4["mei_transporte"] is True
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `python -m pytest tests/test_cnae_regimes.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'cnae_regimes'`.

- [ ] **Step 4: Implementar as funções puras**

Criar `cnae_regimes.py`:

```python
"""
Enriquecimento de regimes (Simples Nacional / MEI) para as subclasses CNAE.

Baixa os anexos oficiais da Resolução CGSN nº 140/2018 (PDFs da Receita
Federal), extrai os códigos e cruza com output/cnae_raw.jsonl:

- Anexo VI  -> CNAEs impeditivos ao Simples Nacional
- Anexo VII -> CNAEs ambíguos (atividade impeditiva E permitida; depende da
               atividade exercida)
- Anexo XI  -> ocupações permitidas ao MEI (Tabela A) e ao MEI transportador
               autônomo de cargas (Tabela B)

Fora de escopo: anexo de tributação do Simples (I a V) — não é determinístico
por CNAE (depende da atividade e do fator R).

Uso:
    python cnae_fetch.py && python cnae_regimes.py

Saída: output/cnae_enriquecido.jsonl (raw + simples/mei/mei_ocupacoes/
mei_transporte) e output/cnae_enriquecido.meta.json (proveniência).
Spec: docs/superpowers/specs/2026-07-16-cnae-regimes-design.md
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
from datetime import date

import httpx
import pdfplumber

from cnae_fetch import USER_AGENT, write_jsonl

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
# ⚠️ URLs dos Anexos VI/VII são VERSIONADAS (idArquivoBinario muda quando uma
# resolução CGSN nova altera o anexo). Se a validação de contagem falhar,
# procurar o id novo na página da Resolução CGSN 140/2018:
# https://normas.receita.fazenda.gov.br/sijut2consulta/link.action?idAto=92278
URL_ANEXO6 = "https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=50966"
URL_ANEXO7 = "https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=54769"
# URL estável (portal do Simples Nacional atualiza o arquivo no mesmo caminho)
URL_ANEXO11 = "https://www8.receita.fazenda.gov.br/SimplesNacional/Arquivos/manual/Anexo_XI.pdf"

RAW_PATH = os.path.join("output", "cnae_raw.jsonl")
OUT_PATH = os.path.join("output", "cnae_enriquecido.jsonl")
META_PATH = os.path.join("output", "cnae_enriquecido.meta.json")

DEFAULT_TIMEOUT = 90.0
DEFAULT_RETRIES = 3

# Sanidade (valores vigentes em 2026-07: VI=101, VII=21, XI-A~350, XI-B~5)
MIN_ANEXO6 = 90
MIN_ANEXO7 = 15
MIN_MEI_A = 300
MIN_MEI_B = 3
MAX_MISMATCH = 0.10  # >10% dos códigos de um anexo fora do raw = fatal

CODIGO_RE = re.compile(r"^\d{4}-\d/\d{2}$")


# ---------------------------------------------------------------------------
# Parsing (puro, sem rede/disco — testável isoladamente)
# ---------------------------------------------------------------------------
def _norm_cell(cell) -> str:
    """Célula do pdfplumber -> string sem quebras de linha nem espaços extras."""
    return re.sub(r"\s+", " ", str(cell if cell is not None else "")).strip()


def parse_codigos(tables: list) -> set[str]:
    """Anexos VI/VII: extrai códigos NNNN-N/NN da 1ª coluna (Subclasse)."""
    codigos: set[str] = set()
    for table in tables:
        for row in table:
            first = _norm_cell(row[0] if row else "")
            if CODIGO_RE.match(first):
                codigos.add(first)
    return codigos


def parse_mei(tables: list) -> tuple[dict[str, list[dict]], set[str]]:
    """Anexo XI: (Tabela A: codigo -> ocupações, Tabela B: códigos transporte).

    As linhas vêm na ordem do PDF; marcadores "TABELA A"/"TABELA B" trocam o
    destino. Linhas de cabeçalho/partidas são ignoradas (coluna CNAE não casa
    com CODIGO_RE).
    """
    ocupacoes: dict[str, list[dict]] = {}
    transporte: set[str] = set()
    tabela = ""
    for table in tables:
        for row in table:
            cells = [_norm_cell(c) for c in (row or [])]
            marcador = " ".join(cells).strip()
            if marcador.startswith("TABELA A"):
                tabela = "A"
                continue
            if marcador.startswith("TABELA B"):
                tabela = "B"
                continue
            if len(cells) < 5 or not tabela:
                continue
            ocupacao, codigo, _descricao, iss, icms = cells[:5]
            if not CODIGO_RE.match(codigo):
                continue
            if tabela == "A":
                ocupacoes.setdefault(codigo, []).append({
                    "ocupacao": ocupacao,
                    "iss": iss.upper() == "S",
                    "icms": icms.upper() == "S",
                })
            else:
                transporte.add(codigo)
    return ocupacoes, transporte


def enrich(rec: dict, impeditivos: set, ambiguos: set,
           mei_ocup: dict, mei_transp: set) -> dict:
    """Registro do raw + campos de regime. Não muta o original."""
    codigo = rec["codigo"]
    if codigo in impeditivos:
        simples = "impeditivo"
    elif codigo in ambiguos:
        simples = "ambiguo"
    else:
        simples = "permitido"
    out = dict(rec)
    out["simples"] = simples
    out["mei"] = codigo in mei_ocup
    out["mei_ocupacoes"] = list(mei_ocup.get(codigo, []))
    out["mei_transporte"] = codigo in mei_transp
    return out
```

- [ ] **Step 5: Rodar e ver passar**

Run: `python -m pytest tests/test_cnae_regimes.py -v`
Expected: 5 passed. (O import de `pdfplumber`/`httpx` acontece no módulo — se falhar, é dependência faltando, não bug.)

- [ ] **Step 6: Rodar a suíte completa (regressão)**

Run: `python -m pytest tests/ -v`
Expected: 10 passed (5 novas + 5 do cnae_fetch).

- [ ] **Step 7: Commit**

```bash
git add tests/test_cnae_regimes.py cnae_regimes.py requirements.txt
git commit -m "feat: parsing puro dos anexos CGSN (Simples/MEI)

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Rede + orquestração + coleta real

**Files:**
- Modify: `cnae_regimes.py` (acrescentar ao final)
- Test: verificação manual pelo artefato real (padrão do repo; a pureza fica nas funções da Task 1)

**Interfaces:**
- Consumes (Task 1): `parse_codigos`, `parse_mei`, `enrich`, constantes; de `cnae_fetch.py`: `write_jsonl(records, out_path)`, `USER_AGENT`.
- Produces:
  - `fetch_pdf(url: str, timeout: float, retries: int) -> bytes` — levanta `RuntimeError` após esgotar retries; valida magic `%PDF`.
  - `extract_tables_pdf(pdf_bytes: bytes) -> list` — todas as tabelas de todas as páginas, na ordem.
  - CLI: `python cnae_regimes.py [--raw PATH] [--out PATH] [--timeout S] [--retries N]`.
  - Artefatos: `output/cnae_enriquecido.jsonl` (1.332 linhas) + `output/cnae_enriquecido.meta.json`.

- [ ] **Step 1: Implementar rede + orquestração**

Acrescentar ao final de `cnae_regimes.py`:

```python
# ---------------------------------------------------------------------------
# Rede + orquestração
# ---------------------------------------------------------------------------
def fetch_pdf(url: str, timeout: float = DEFAULT_TIMEOUT,
              retries: int = DEFAULT_RETRIES) -> bytes:
    """Baixa um PDF. Levanta RuntimeError após esgotar retries."""
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            r = httpx.get(url, timeout=timeout,
                          headers={"User-Agent": USER_AGENT},
                          follow_redirects=True)
            r.raise_for_status()
            if not r.content.startswith(b"%PDF"):
                raise ValueError("resposta não é um PDF")
            return r.content
        except (httpx.HTTPError, ValueError) as e:
            last_exc = e
            print(f"  ! tentativa {attempt}/{retries} falhou ({url}): {e}",
                  file=sys.stderr)
            if attempt < retries:
                time.sleep(2.0 * attempt)
    raise RuntimeError(f"download falhou após {retries} tentativas: {url}: {last_exc}")


def extract_tables_pdf(pdf_bytes: bytes) -> list:
    """Todas as tabelas de todas as páginas, na ordem do PDF."""
    tables: list = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            tables.extend(page.extract_tables() or [])
    return tables


def _write_json_atomic(obj: dict, out_path: str) -> None:
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp_path, out_path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Enriquece o dataset CNAE com regimes (Simples/MEI) — anexos CGSN 140/2018")
    ap.add_argument("--raw", default=RAW_PATH, help="cnae_raw.jsonl de entrada")
    ap.add_argument("--out", default=OUT_PATH, help="JSONL enriquecido de saída")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                    help="timeout por download (s)")
    ap.add_argument("--retries", type=int, default=DEFAULT_RETRIES,
                    help="tentativas por download")
    args = ap.parse_args(argv)
    if args.retries < 1:
        ap.error("--retries deve ser >= 1")
    return args


def main(argv: list[str] | None = None) -> None:
    # Console do Windows costuma ser cp1252; garante saída UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parse_args(argv)

    raw = [json.loads(line) for line in open(args.raw, encoding="utf-8")]
    raw_codigos = {r["codigo"] for r in raw}
    print(f"{len(raw)} subclasses lidas de {args.raw}")

    print("Baixando anexos da Resolução CGSN 140/2018 ...")
    try:
        anexos = {
            "VI": extract_tables_pdf(fetch_pdf(URL_ANEXO6, args.timeout, args.retries)),
            "VII": extract_tables_pdf(fetch_pdf(URL_ANEXO7, args.timeout, args.retries)),
            "XI": extract_tables_pdf(fetch_pdf(URL_ANEXO11, args.timeout, args.retries)),
        }
    except RuntimeError as e:
        sys.exit(f"ERRO: {e}")

    impeditivos = parse_codigos(anexos["VI"])
    ambiguos = parse_codigos(anexos["VII"])
    mei_ocup, mei_transp = parse_mei(anexos["XI"])
    print(f"Anexo VI: {len(impeditivos)} impeditivos | Anexo VII: {len(ambiguos)} ambíguos | "
          f"Anexo XI: {len(mei_ocup)} CNAEs MEI (A), {len(mei_transp)} transporte (B)")

    # validações de sanidade — nada é gravado se falhar
    for nome, n, minimo in [("Anexo VI", len(impeditivos), MIN_ANEXO6),
                            ("Anexo VII", len(ambiguos), MIN_ANEXO7),
                            ("Anexo XI Tabela A", len(mei_ocup), MIN_MEI_A),
                            ("Anexo XI Tabela B", len(mei_transp), MIN_MEI_B)]:
        if n < minimo:
            sys.exit(f"ERRO: {nome} rendeu só {n} códigos (esperado >= {minimo}). "
                     f"PDF pode ter mudado de formato ou de URL. Nada gravado.")

    # cross-check com o raw
    for nome, cods in [("Anexo VI", impeditivos), ("Anexo VII", ambiguos),
                       ("Anexo XI-A", set(mei_ocup)), ("Anexo XI-B", mei_transp)]:
        fora = sorted(cods - raw_codigos)
        if fora:
            print(f"  ! {nome}: {len(fora)}/{len(cods)} códigos não existem no raw: "
                  f"{', '.join(fora)}", file=sys.stderr)
            if len(fora) / len(cods) > MAX_MISMATCH:
                sys.exit(f"ERRO: {nome} com {len(fora)}/{len(cods)} códigos fora do raw "
                         f"(> {MAX_MISMATCH:.0%}) — possível versão CNAE incompatível. Nada gravado.")

    enriched = [enrich(r, impeditivos, ambiguos, mei_ocup, mei_transp) for r in raw]
    assert len(enriched) == len(raw)
    write_jsonl(enriched, args.out)

    meta = {
        "gerado_em": date.today().isoformat(),
        "resolucao_base": "Resolução CGSN nº 140, de 22 de maio de 2018",
        "fontes": {"anexo_vi": URL_ANEXO6, "anexo_vii": URL_ANEXO7, "anexo_xi": URL_ANEXO11},
        "contagens": {
            "subclasses": len(enriched),
            "simples_impeditivo": sum(1 for r in enriched if r["simples"] == "impeditivo"),
            "simples_ambiguo": sum(1 for r in enriched if r["simples"] == "ambiguo"),
            "mei": sum(1 for r in enriched if r["mei"]),
            "mei_transporte": sum(1 for r in enriched if r["mei_transporte"]),
        },
        "avisos": [
            "Anexo de tributação do Simples (I a V) fora de escopo: não é determinístico por CNAE.",
            "URLs dos Anexos VI/VII são versionadas; ver comentário no topo de cnae_regimes.py.",
            "Dado informativo — enquadramento legal deve ser confirmado com contador/Receita.",
        ],
    }
    _write_json_atomic(meta, META_PATH)
    print(f"Concluído. {len(enriched)} linhas em {args.out} + {META_PATH}")
    print(f"  simples: impeditivo={meta['contagens']['simples_impeditivo']} "
          f"ambiguo={meta['contagens']['simples_ambiguo']} | "
          f"mei={meta['contagens']['mei']} mei_transporte={meta['contagens']['mei_transporte']}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Testes continuam verdes**

Run: `python -m pytest tests/ -v`
Expected: 10 passed.

- [ ] **Step 3: Rodar a coleta real**

Run: `python cnae_regimes.py`
Expected (aproximado):

```
1332 subclasses lidas de output\cnae_raw.jsonl
Baixando anexos da Resolução CGSN 140/2018 ...
Anexo VI: 101 impeditivos | Anexo VII: 21 ambíguos | Anexo XI: ~350 CNAEs MEI (A), ~5 transporte (B)
Concluído. 1332 linhas em output\cnae_enriquecido.jsonl + output\cnae_enriquecido.meta.json
```

Warnings de cross-check (códigos fora do raw) são aceitáveis se ≤ 10% por anexo — anotar no report quais apareceram.

- [ ] **Step 4: Verificar o artefato**

```bash
python -X utf8 -c "
import json
recs = [json.loads(l) for l in open('output/cnae_enriquecido.jsonl', encoding='utf-8')]
raw = [json.loads(l) for l in open('output/cnae_raw.jsonl', encoding='utf-8')]
assert len(recs) == len(raw) == 1332, (len(recs), len(raw))
assert [r['codigo'] for r in recs] == [r['codigo'] for r in raw]  # mesma ordem
por = {r['codigo']: r for r in recs}
assert por['1220-4/01']['simples'] == 'impeditivo'
assert por['4929-9/02']['simples'] == 'ambiguo'
assert por['4722-9/01']['mei'] is True and por['4722-9/01']['mei_ocupacoes']
assert por['4930-2/01']['mei_transporte'] is True
assert all(set(r) >= {'simples','mei','mei_ocupacoes','mei_transporte'} for r in recs)
meta = json.load(open('output/cnae_enriquecido.meta.json', encoding='utf-8'))
assert meta['contagens']['subclasses'] == 1332
with open('output/_verifica_regimes.txt','w',encoding='utf-8') as f:
    f.write(json.dumps(meta['contagens'], ensure_ascii=False, indent=1) + '\n')
    f.write(json.dumps(por['4722-9/01'], ensure_ascii=False, indent=1)[:1200])
print('OK')
"
```

Expected: `OK`. Conferir `output/_verifica_regimes.txt` (via Read) e apagar depois.

- [ ] **Step 5: Commit (código + dados)**

```bash
git add cnae_regimes.py output/cnae_enriquecido.jsonl output/cnae_enriquecido.meta.json
git commit -m "feat: dataset enriquecido com regimes Simples/MEI (CGSN 140/2018)

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: README — seção de regimes

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: nomes de campos/arquivos das Tasks 1-2.
- Produces: documentação pública do dataset enriquecido.

- [ ] **Step 1: Inserir a seção nova após a seção "## Os dados" (antes de "## Fonte")**

```markdown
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
```

- [ ] **Step 2: Atualizar a seção "## Como atualizar"**

Trocar o bloco de comandos existente por:

```markdown
```bash
pip install -r requirements.txt
python cnae_fetch.py            # 1) IBGE -> output/cnae_raw.jsonl
python cnae_regimes.py          # 2) anexos CGSN -> output/cnae_enriquecido.jsonl
```
```

(mantendo o parágrafo em volta como está).

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: documenta o dataset enriquecido (regimes Simples/MEI)

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```
