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

# Sanidade (valores vigentes em 2026-07: VI=101, VII=21, XI-A~350, XI-B~4)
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
