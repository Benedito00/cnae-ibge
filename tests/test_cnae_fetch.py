"""Testes das funções puras de cnae_fetch (sem rede)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cnae_fetch import _clean_obs, flatten_doc, format_codigo

# Doc realista, no formato exato da API v2 do IBGE (/api/v2/cnae/subclasses)
SAMPLE_DOC = {
    "id": "4929902",
    "descricao": "TRANSPORTE RODOVIÁRIO COLETIVO DE PASSAGEIROS, SOB REGIME DE FRETAMENTO, INTERMUNICIPAL, INTERESTADUAL E INTERNACIONAL",
    "classe": {
        "id": "49299",
        "descricao": "TRANSPORTE RODOVIÁRIO COLETIVO DE PASSAGEIROS, SOB REGIME DE FRETAMENTO, E OUTROS TRANSPORTES RODOVIÁRIOS NÃO ESPECIFICADOS ANTERIORMENTE",
        "grupo": {
            "id": "492",
            "descricao": "TRANSPORTE RODOVIÁRIO DE PASSAGEIROS",
            "divisao": {
                "id": "49",
                "descricao": "TRANSPORTE TERRESTRE",
                "secao": {"id": "H", "descricao": "TRANSPORTE, ARMAZENAGEM E CORREIO"},
            },
        },
        "observacoes": [
            "Esta classe compreende - o transporte rodoviário coletivo\r\nsob regime de fretamento",
            "Esta classe NÃO compreende - táxis",
        ],
    },
    "atividades": ["  TRANSPORTE POR FRETAMENTO \r\n", ""],
    "observacoes": ["Esta subclasse compreende...\r\n- fretamento", "   "],
}


def test_format_codigo():
    assert format_codigo("4929902") == "4929-9/02"
    assert format_codigo("0111301") == "0111-3/01"


def test_clean_obs_normaliza_e_descarta_vazias():
    assert _clean_obs(["  a\r\nb ", "", "   ", None]) == ["a\nb"]
    assert _clean_obs(None) == []


def test_flatten_doc_completo():
    rec = flatten_doc(SAMPLE_DOC)
    assert rec is not None
    assert rec["codigo"] == "4929-9/02"
    assert rec["codigo_raw"] == "4929902"
    assert rec["descricao"].startswith("TRANSPORTE RODOVIÁRIO COLETIVO")
    assert rec["secao_id"] == "H"
    assert rec["secao"] == "TRANSPORTE, ARMAZENAGEM E CORREIO"
    assert rec["divisao_id"] == "49"
    assert rec["divisao"] == "TRANSPORTE TERRESTRE"
    assert rec["grupo_id"] == "492"
    assert rec["grupo"] == "TRANSPORTE RODOVIÁRIO DE PASSAGEIROS"
    assert rec["classe_id"] == "49299"
    assert rec["classe"].startswith("TRANSPORTE RODOVIÁRIO COLETIVO")
    assert rec["atividades"] == ["TRANSPORTE POR FRETAMENTO"]
    assert rec["observacoes"] == ["Esta subclasse compreende...\n- fretamento"]
    assert len(rec["observacoes_classe"]) == 2
    assert "\r" not in rec["observacoes_classe"][0]
    # esquema completo e nada além dele
    assert set(rec) == {
        "codigo", "codigo_raw", "descricao",
        "secao_id", "secao", "divisao_id", "divisao",
        "grupo_id", "grupo", "classe_id", "classe",
        "atividades", "observacoes", "observacoes_classe",
    }


def test_flatten_doc_invalido():
    assert flatten_doc({}) is None
    assert flatten_doc({"id": "123", "descricao": "X"}) is None          # id curto
    assert flatten_doc({"id": "ABCDEFG", "descricao": "X"}) is None      # id não numérico
    assert flatten_doc({"id": "4929902", "descricao": "  "}) is None     # sem descrição


def test_flatten_doc_hierarquia_ausente_nao_quebra():
    rec = flatten_doc({"id": "4929902", "descricao": "X"})
    assert rec is not None
    assert rec["secao_id"] == ""
    assert rec["classe"] == ""
    assert rec["atividades"] == []
