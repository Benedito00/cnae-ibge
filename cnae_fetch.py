"""
Coletor de CNAEs via API oficial do IBGE.

Um único GET a /api/v2/cnae/subclasses devolve as 1.332 subclasses (nível de
7 dígitos, o usado no CNPJ) já com a hierarquia aninhada (classe -> grupo ->
divisão -> seção), observações da subclasse e da classe, e exemplos de
atividades. Fonte autoritativa: quem publica a CNAE é o próprio IBGE, então
"atualizar" = rodar este script de novo (sobrescreve a saída).

Uso:
    python cnae_fetch.py                    # gera/atualiza output/cnae_raw.jsonl

Saída: output/cnae_raw.jsonl (uma subclasse por linha, ordenada por codigo_raw).
Spec: docs/superpowers/specs/2026-07-16-cnae-fetch-design.md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import httpx

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
API_URL = "https://servicodados.ibge.gov.br/api/v2/cnae/subclasses"
DEFAULT_OUT = os.path.join("output", "cnae_raw.jsonl")
DEFAULT_TIMEOUT = 60.0
DEFAULT_RETRIES = 3
MIN_EXPECTED = 1300  # sanidade: a CNAE 2.x tem ~1.332 subclasses

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# Parsing (sem rede — testável isoladamente)
# ---------------------------------------------------------------------------
def format_codigo(codigo_raw: str) -> str:
    """"4929902" -> "4929-9/02" (formato oficial NNNN-N/NN)."""
    return f"{codigo_raw[:4]}-{codigo_raw[4]}/{codigo_raw[5:7]}"


def _clean_obs(items: list | None) -> list[str]:
    """Normaliza quebras de linha, faz strip e descarta itens vazios."""
    out: list[str] = []
    for item in items or []:
        text = str(item or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if text:
            out.append(text)
    return out


def flatten_doc(doc: dict) -> dict | None:
    """Converte um doc da API no registro achatado. None se inválido."""
    codigo_raw = str(doc.get("id") or "").strip()
    descricao = str(doc.get("descricao") or "").strip()
    if len(codigo_raw) != 7 or not codigo_raw.isdigit() or not descricao:
        return None

    classe = doc.get("classe") or {}
    grupo = classe.get("grupo") or {}
    divisao = grupo.get("divisao") or {}
    secao = divisao.get("secao") or {}

    return {
        "codigo": format_codigo(codigo_raw),
        "codigo_raw": codigo_raw,
        "descricao": descricao,
        "secao_id": str(secao.get("id") or ""),
        "secao": str(secao.get("descricao") or ""),
        "divisao_id": str(divisao.get("id") or ""),
        "divisao": str(divisao.get("descricao") or ""),
        "grupo_id": str(grupo.get("id") or ""),
        "grupo": str(grupo.get("descricao") or ""),
        "classe_id": str(classe.get("id") or ""),
        "classe": str(classe.get("descricao") or ""),
        "atividades": _clean_obs(doc.get("atividades")),
        "observacoes": _clean_obs(doc.get("observacoes")),
        "observacoes_classe": _clean_obs(classe.get("observacoes")),
    }


# ---------------------------------------------------------------------------
# Rede + escrita
# ---------------------------------------------------------------------------
def fetch_subclasses(timeout: float = DEFAULT_TIMEOUT,
                     retries: int = DEFAULT_RETRIES) -> list[dict]:
    """Baixa todas as subclasses. Levanta RuntimeError após esgotar retries."""
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            r = httpx.get(API_URL, timeout=timeout,
                          headers={"User-Agent": USER_AGENT},
                          follow_redirects=True)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                raise ValueError(f"resposta não é uma lista: {type(data).__name__}")
            return data
        except (httpx.HTTPError, ValueError) as e:
            last_exc = e
            print(f"  ! tentativa {attempt}/{retries} falhou: {e}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2.0 * attempt)
    raise RuntimeError(f"API do IBGE falhou após {retries} tentativas: {last_exc}")


def write_jsonl(records: list[dict], out_path: str) -> None:
    """Escrita atômica: grava em .tmp e renomeia (nunca corrompe o anterior)."""
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp_path, out_path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Coletor de CNAEs (API oficial do IBGE)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="arquivo JSONL de saída")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                    help="timeout da requisição (s)")
    ap.add_argument("--retries", type=int, default=DEFAULT_RETRIES,
                    help="tentativas antes de desistir")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    # Console do Windows costuma ser cp1252; garante saída UTF-8 sem quebrar em acentos.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parse_args(argv)

    print(f"Buscando subclasses CNAE em {API_URL} ...")
    docs = fetch_subclasses(timeout=args.timeout, retries=args.retries)
    print(f"API retornou {len(docs)} docs")

    records = []
    descartados = 0
    for doc in docs:
        rec = flatten_doc(doc)
        if rec is None:
            descartados += 1
            continue
        records.append(rec)
    records.sort(key=lambda r: r["codigo_raw"])

    if len(records) < MIN_EXPECTED:
        sys.exit(f"ERRO: apenas {len(records)} subclasses válidas "
                 f"(esperado >= {MIN_EXPECTED}). Saída NÃO foi gravada.")

    write_jsonl(records, args.out)
    print(f"Concluído. {len(records)} subclasses gravadas em {args.out}"
          + (f" ({descartados} docs descartados)" if descartados else ""))


if __name__ == "__main__":
    main()
