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
    assert out2["mei"] is False and out2["mei_ocupacoes"] == [] and out2["mei_transporte"] is False

    ocup = {"4722-9/01": [{"ocupacao": "AÇOUGUEIRO(A)", "iss": False, "icms": True}]}
    out3 = enrich({"codigo": "4722-9/01"}, set(), set(), ocup, {"4930-2/01"})
    assert out3["simples"] == "permitido"
    assert out3["mei"] is True and out3["mei_ocupacoes"] == ocup["4722-9/01"]
    assert out3["mei_transporte"] is False

    out4 = enrich({"codigo": "4930-2/01"}, set(), set(), ocup, {"4930-2/01"})
    assert out4["mei"] is False and out4["mei_transporte"] is True


def test_enrich_impeditivo_tem_prioridade_sobre_ambiguo():
    out = enrich({"codigo": "1220-4/01"}, {"1220-4/01"}, {"1220-4/01"}, {}, set())
    assert out["simples"] == "impeditivo"
