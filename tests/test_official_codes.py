"""sandbox/official/codes.json: solo lo que el anexo 1.9 trae en el PDF; las tablas del numeral 13 están en la caja de herramientas."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

from sandbox.official import HERE, invoice

CODES = json.loads((HERE / "codes.json").read_text(encoding="utf-8"))
TOOL = Path(__file__).resolve().parent.parent / "tools" / "extract_codes.py"


def test_tables_written_in_the_pdf():
    assert CODES["13.1.1 Ambiente de Destino del Documento"] == {"1": "Producción", "2": "Prueba"}
    assert CODES["13.2.2 Algoritmo de CUFE"] == {"CUFE-SHA384": "Algoritmo de CUFE"}
    assert CODES["13.2.3 Algoritmo de CUDE"] == {"CUDE-SHA384": "Algoritmo de CUDE"}
    assert CODES["13.1.5.1 Tipos de operación"] == {"10": "Estándar", "09": "AIU", "11": "Mandatos", "12": "Transporte"}


def test_literals_used_by_the_rules_come_from_the_tables():
    algorithms = set(CODES["13.2.2 Algoritmo de CUFE"]) | set(CODES["13.2.3 Algoritmo de CUDE"])
    used = {arg for kind, base, _e, _r, arg, _c in invoice.SPECS if base == "AD08" for arg in arg.values()}
    assert used == algorithms
    assert tuple(CODES["13.1.1 Ambiente de Destino del Documento"]) == ("1", "2")        # AD04 / AD07


def test_missing_tables_are_listed_not_invented():
    meta = CODES["_meta"]
    for number in ("13.2.1", "13.2.2", "13.3.3", "13.3.6", "13.4.1", "13.4.3", "13.1.5.2", "13.1.5.3"):
        assert number in meta["ausentes"], number
    assert set(meta["parciales"]) <= set(CODES)
    assert not any(k.startswith("13.3.3") or k.startswith("13.4") for k in CODES)       # moneda, país, municipio: no vienen en el PDF


@pytest.mark.skipif(not os.environ.get("DIAN_ANNEX_PDF"), reason="DIAN_ANNEX_PDF no apunta al PDF del anexo técnico 1.9")
def test_extraction_is_reproducible(tmp_path):
    spec = importlib.util.spec_from_file_location("extract_codes", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    tool.OUT = tmp_path / "codes.json"
    tool.main(os.environ["DIAN_ANNEX_PDF"])
    assert json.loads(tool.OUT.read_text(encoding="utf-8")) == CODES
