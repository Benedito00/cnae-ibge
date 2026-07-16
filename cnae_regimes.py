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
