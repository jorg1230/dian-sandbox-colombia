"""El ajuste de nómina del anexo técnico lleva su contenido dentro de «Reemplazar» o «Eliminar»; el simulador debe leerlo ahí."""
import os

import pytest

from sandbox import dian_rules, ubl

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.mark.parametrize("name, adjust_type, worker", [("payroll_adjust_replace.xml", "reemplazar", "1047000111"),
                                                       ("payroll_adjust_delete.xml", "eliminar", "0")])
def test_adjustment_inside_replace_or_delete_is_read(name, adjust_type, worker):
    parsed, root, _ = ubl.parse(open(os.path.join(FIXTURES, name), "rb").read())
    assert parsed.kind == "payroll_adjustment" and parsed.number.startswith("NA")
    assert (parsed.type_code, parsed.environment) == ("103", "2")
    assert parsed.issue_date and parsed.issue_time and parsed.issuer_nit and parsed.software_id and parsed.uuid
    assert parsed.customer_id == worker and parsed.extra["adjust_type"] == adjust_type          # «Eliminar»: DocEmp = 0
    codes = {f.code for f in dian_rules.validate_payroll(parsed, root)}
    assert not codes & {"SBX-NOM-003", "SBX-NOM-004", "SBX-NOM-005", "SBX-NOM-006", "SBX-NOM-007", "SBX-NOM-009"}, codes
