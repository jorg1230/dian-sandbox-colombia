"""Exigencias propias de nómina (CNX-NOM). Datos inventados; cada regla con un caso que pasa y uno que se rechaza."""
import pytest
from lxml import etree

from sandbox import cnx_nomina, ubl
from tests.conftest import sample, zip_b64
from tests.test_service import all_text, post, val

NS = "dian:gov:co:facturaelectronica:NominaIndividual"
NS_ADJ = "dian:gov:co:facturaelectronica:NominaIndividualDeAjuste"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
SMMLV, AUX = 1750905, 249095


def body(wage=2000000, days=30, integral=False, worker="01", subtype="00", transport=None, earnings="", deductions=None,
         start="2026-09-01", end="2026-09-30", entry="2026-01-01", method="45", form="1", base=None, fsp="", total=None):
    """Contenido de una nómina bien liquidada salvo lo que se pida cambiar."""
    basic = round(wage * days / 30)
    if transport is None:
        transport = "" if integral or wage > 2 * SMMLV or worker != "01" else round(AUX * days / 30)
    ibc = base if base is not None else max(basic * (0.7 if integral else 1), SMMLV * days / 30)
    if deductions is None:
        pension = "" if subtype != "00" else f'<FondoPension Porcentaje="4.00" Deduccion="{ibc * 0.04:.0f}"/>'
        deductions = f'<Salud Porcentaje="4.00" Deduccion="{ibc * 0.04:.0f}"/>{pension}{fsp}'
    aid = f'<Transporte AuxilioTransporte="{transport}"/>' if transport != "" else ""
    return (
        f'<Periodo FechaIngreso="{entry}" FechaLiquidacionInicio="{start}" FechaLiquidacionFin="{end}"/>'
        '<InformacionGeneral PeriodoNomina="5" TipoMoneda="COP"/>'
        f'<Trabajador TipoTrabajador="{worker}" SubTipoTrabajador="{subtype}" NumeroDocumento="999000111" '
        f'SalarioIntegral="{"true" if integral else "false"}" Sueldo="{wage}.00"/>'
        f'<Pago Forma="{form}" Metodo="{method}"/>'
        f'<Devengados><Basico DiasTrabajados="{days}" SueldoTrabajado="{basic}"/>{aid}{earnings}</Devengados>'
        f'<Deducciones>{deductions}</Deducciones>'
        + (f'<DevengadosTotal>{total}.00</DevengadosTotal>' if total is not None else ''))


def xml(content, ns=NS, root="NominaIndividual", order=("xs", "xsi")):
    spaces = " ".join(f'xmlns:{p}="{XSI}"' for p in order)
    return (f'<{root} xmlns="{ns}" {spaces} xsi:schemaLocation="{ns} esquema.xsd">{content}</{root}>').encode()


def adjust(pred, inner, tag):
    predecessor = "ReemplazandoPredecesor" if tag == "Reemplazar" else "EliminandoPredecesor"
    return xml(f'<TipoNota>1</TipoNota><{tag}><{predecessor} NumeroPred="{pred}"/>{inner}</{tag}>',
               NS_ADJ, "NominaIndividualDeAjuste")


def run(data: bytes, accepted=(), kind=None):
    root = etree.fromstring(data)
    kind = kind or ("payroll_adjustment" if root.tag.endswith("DeAjuste") else "payroll")
    findings, info = cnx_nomina.check(ubl.Parsed(kind=kind, environment="2"), root, data, list(accepted))
    return {f.code for f in findings}, findings, info


def codes(**changes):
    return run(xml(body(**changes)))[0]


def rejected(rule, found, findings):
    assert f"CNX-NOM-{rule}" in found, found
    message = next(f for f in findings if f.code == f"CNX-NOM-{rule}")
    assert message.severity == "error" and message.message.startswith(cnx_nomina.RULES[rule] + ". ")


def bad(rule, **changes):
    found, findings, _ = run(xml(body(**changes)))
    rejected(rule, found, findings)


def test_a_correct_payroll_has_no_findings():
    assert codes() == set()
    assert codes(wage=20000000, fsp='<FondoSP Porcentaje="1.00" DeduccionSP="200000" PorcentajeSub="0.00" DeduccionSub="0"/>') == set()
    assert codes(days=15, entry="2026-09-16") == set()


def test_01_namespace_order():
    for order in (("xsi", "xs"),):
        found, findings, _ = run(xml(body(), order=order))
        rejected("01", found, findings)


def test_02_delete_uses_the_short_schema():
    accepted = [("NE1", {"worker": "999000111", "month": "2026-09", "env": "2"})]
    assert run(adjust("NE1", "", "Eliminar"), accepted)[0] == set()
    found, findings, _ = run(adjust("NE1", '<Trabajador NumeroDocumento="999000111"/>', "Eliminar"), accepted)
    rejected("02", found, findings)


@pytest.mark.parametrize("changes", [{"method": "47"}, {"method": "46"}, {"form": "2"}])
def test_03_payment(changes):
    bad("03", **changes)


def test_04_one_document_per_worker_and_month():
    _, _, info = run(xml(body()))
    accepted = [("NE1", info)]
    found, findings, _ = run(xml(body()), accepted)
    rejected("04", found, findings)
    assert run(xml(body(start="2026-10-01", end="2026-10-31")), accepted)[0] == set()          # otro mes
    assert run(adjust("NE1", body(), "Reemplazar"), accepted)[0] == set()
    found, findings, _ = run(adjust("NE9", body(), "Reemplazar"), accepted)                    # sobre uno que no está aceptado
    rejected("04", found, findings)
    deleted = accepted + [("NA1", run(adjust("NE1", "", "Eliminar"), accepted)[2])]
    assert run(xml(body()), deleted)[0] == set()                                               # eliminado: se puede volver a emitir
    found, findings, _ = run(adjust("NE1", body(), "Reemplazar"), deleted)
    rejected("04", found, findings)


def test_04_adjustments_only_over_the_same_payroll():
    info = run(xml(body()))[2]
    accepted = [("NE1", info)]
    other_month = body(start="2026-10-01", end="2026-10-31")
    rejected("04", *run(adjust("NE1", other_month, "Reemplazar"), accepted)[:2])
    rejected("04", *run(adjust("NE1", body().replace("999000111", "999000222"), "Reemplazar"), accepted)[:2])
    note = ("NA1", run(adjust("NE1", "", "Eliminar"), accepted)[2])                  # la nota de eliminación no se ajusta
    rejected("04", *run(adjust("NA1", body(), "Reemplazar"), accepted + [note])[:2])
    rejected("04", *run(adjust("NA1", "", "Eliminar"), accepted + [note])[:2])
    fixed = ("NA2", run(adjust("NE1", body(), "Reemplazar"), accepted)[2])           # la de reemplazo sí
    assert run(adjust("NA2", body(), "Reemplazar"), accepted + [fixed])[0] == set()


def test_05_days_fit_in_the_period_and_the_contract():
    assert codes(start="2026-02-01", end="2026-02-28") == set()
    bad("05", earnings='<Incapacidades><Incapacidad Tipo="1" Cantidad="3" Pago="200000"/></Incapacidades>')
    bad("05", days=30, entry="2026-09-16")


def test_06_health_and_pension():
    bad("06", deductions='<Salud Porcentaje="4.00" Deduccion="70000"/><FondoPension Porcentaje="4.00" Deduccion="80000"/>')
    bad("06", deductions='<Salud Porcentaje="12.50" Deduccion="80000"/><FondoPension Porcentaje="4.00" Deduccion="80000"/>')
    assert codes(wage=1000000, days=30) == set()                                             # piso de un salario mínimo
    bad("06", wage=1000000, base=1000000)
    fsp = '<FondoSP Porcentaje="1.00" DeduccionSP="%d" PorcentajeSub="1.00" DeduccionSub="%d"/>' % ((25 * SMMLV // 100,) * 2)
    assert "CNX-NOM-06" not in codes(wage=60000000, base=25 * SMMLV, fsp=fsp)                # tope de 25
    bad("06", wage=60000000, base=60000000)


def test_07_solidarity_fund():
    bad("07", wage=20000000)                                                                 # falta
    bad("07", wage=2000000, fsp='<FondoSP Porcentaje="1.00" DeduccionSP="20000"/>')          # sobra
    assert codes(wage=4 * SMMLV, fsp=f'<FondoSP Porcentaje="1.00" DeduccionSP="{4 * SMMLV // 100}"/>') == set()


def fsp(percent, amount):
    return f'<FondoSP Porcentaje="{percent}" DeduccionSP="{amount:.0f}" PorcentajeSub="0.00" DeduccionSub="0"/>'


@pytest.mark.parametrize("wage,days,extra", [
    (9000000, 10, {"entry": "2026-09-21"}),                  # ingreso el 21
    (8000000, 15, {"entry": "2026-09-16"}),                  # ingreso el 16
    (12000000, 10, {}),                                      # retiro el 10
])
def test_07_prorated_threshold_in_a_short_month(wage, days, extra):
    """La aplicación mide el umbral en proporción a los días (opción encendida de fábrica); la compañía puede apagarla."""
    base = wage * days / 30
    assert codes(wage=wage, days=days, fsp=fsp("1.00", base * 0.01), **extra) == set()
    assert "CNX-NOM-07" not in codes(wage=wage, days=days, fsp=fsp("1.00" if base >= 4 * SMMLV else "0.00",
                                                                      base * 0.01 if base >= 4 * SMMLV else 0), **extra)
    bad("07", wage=wage, days=days, fsp=fsp("2.00", base * 0.02), **extra)


def test_08_mid_month_raise_keeps_the_allowance_of_the_days_before():
    for wage in (4000000, 4200000):                          # venía de 3,2 y 3 millones: medio mes de auxilio
        assert "CNX-NOM-08" not in codes(wage=wage, transport=round(AUX / 2))
    previous = lambda wage: [("NE1", {"worker": "999000111", "month": "2026-08", "env": "2", "wage": f"{wage}.00"})]
    partial = xml(body(wage=4000000, transport=round(AUX / 2)))
    assert "CNX-NOM-08" not in run(partial, previous(3200000))[0]
    rejected("08", *run(partial, previous(4000000))[:2])      # ya ganaba eso el mes anterior: no hubo aumento


def non_salary(viatics, **extra):
    """Salario de 2 millones con viáticos no salariales, que la aplicación solo cuenta en el criterio «todos» (UGPP)."""
    return dict(earnings=f'<Transporte ViaticoManuAlojNS="{viatics}"/>', total=2000000 + AUX + viatics, **extra)


def test_06_every_non_salary_payment_may_count():
    ugpp = 4000000 + AUX - 0.4 * (2000000 + 4000000 + AUX)
    assert codes(**non_salary(4000000)) == set()                                     # criterio Consejo de Estado
    assert codes(**non_salary(4000000, base=2000000 + ugpp)) == set()                # criterio UGPP
    bad("06", **non_salary(4000000, base=2000000 + ugpp + 100000))
    bad("06", **non_salary(4000000, base=1900000))


def test_07_solidarity_fund_with_every_non_salary_payment():
    base = 2000000 + 20000000 + AUX - 0.4 * (22000000 + AUX)
    case = non_salary(20000000, base=base, fsp=fsp("1.00", base * 0.01))
    assert codes(**case) == set()


def test_08_transport_allowance():
    bad("08", wage=4000000, transport=AUX)
    bad("08", days=15, entry="2026-09-16", transport=AUX)
    bonus = '<Bonificaciones><Bonificacion BonificacionS="2000000"/></Bonificaciones>'
    bad("08", earnings=bonus, base=4000000)
    hours = '<HEDs><HED Cantidad="200" Porcentaje="25.00" Pago="2272728"/></HEDs>'           # las horas extra no quitan el auxilio
    assert "CNX-NOM-08" not in codes(earnings=hours, base=4272728)


def test_09_integral_salary():
    ok = dict(wage=23000000, integral=True)
    fsp = '<FondoSP Porcentaje="1.00" DeduccionSP="161000"/>'                                # 16,1 millones de base: 9,2 salarios
    assert codes(**ok, fsp=fsp) == set()
    bad("09", wage=10000000, integral=True, fsp=fsp)
    bad("09", **ok, transport=AUX)
    bad("09", **ok, earnings='<Primas Cantidad="180" Pago="23000000"/>')
    bad("09", **ok, earnings='<Cesantias Pago="100" Porcentaje="12.00" PagoIntereses="12"/>')


def test_10_non_salary_above_forty_percent():
    bonus = '<Bonificaciones><Bonificacion BonificacionNS="4000000"/></Bonificaciones>'
    # 2 de salario + 4 no salarial: el 40 % son 2,4 y el exceso 1,6 entra a la base (3,6)
    assert codes(transport="", earnings=bonus, base=3600000) == set()
    bad("10", transport="", earnings=bonus)


def test_11_pensioner():
    assert codes(subtype="01") == set()
    bad("11", subtype="01", deductions='<Salud Porcentaje="4.00" Deduccion="80000"/>'
                                       '<FondoPension Porcentaje="4.00" Deduccion="80000"/>')


def test_12_apprentice_in_lective_stage():
    assert codes(worker="12", wage=1313179, deductions="") == set()
    bad("12", worker="12", wage=1313179, days=15, deductions="",
        earnings='<Vacaciones><VacacionesComunes Cantidad="15" Pago="656590"/></Vacaciones>')


def test_13_incapacity():
    def sick(paid, kind="1", start="2026-09-01"):
        return dict(wage=6000000, days=20, earnings=f'<Incapacidades><Incapacidad Tipo="{kind}" FechaInicio="{start}" '
                    f'Cantidad="10" Pago="{paid}"/></Incapacidades>', deductions="")

    assert "CNX-NOM-13" not in codes(**sick(1000000))                                        # sin historial: mínimo 50 %
    bad("13", **sick(900000))
    bad("13", **sick(1900000, kind="3"))                                                     # laboral: 100 %
    assert "CNX-NOM-13" not in codes(**sick(2000000, kind="3"))
    bad("13", wage=1750905, days=20, deductions="",                                          # nunca bajo el mínimo diario
        earnings='<Incapacidades><Incapacidad Tipo="1" Cantidad="10" Pago="300000"/></Incapacidades>')
    healthy = [("NE1", {"worker": "999000111", "month": "2026-08", "env": "2", "sick": False})]
    found, findings, _ = run(xml(body(**sick(1000000))), healthy)                            # incapacidad nueva: 66,67 %
    rejected("13", found, findings)
    assert "CNX-NOM-13" not in run(xml(body(**sick(1333400))), healthy)[0]


@pytest.mark.parametrize("kind,percent,start,end,hours", [
    ("HED", "25.00", "2026-09-01", "2026-09-30", 210),
    ("HRDDF", "80.00", "2026-06-01", "2026-06-30", 220),
    ("HRDDF", "90.00", "2026-07-01", "2026-07-31", 220),
    ("HENDF", "165.00", "2026-09-01", "2026-09-30", 210),
])
def test_14_overtime_percent_and_divisor(kind, percent, start, end, hours):
    factor = float(percent) / 100 + (1 if kind in cnx_nomina.EXTRA_HOURS else 0)
    paid = round(2000000 / hours * factor * 8)

    def with_hours(pct, amount):
        return run(xml(body(start=start, end=end, base=2000000 + amount,
                            earnings=f'<{kind}s><{kind} Cantidad="8" Porcentaje="{pct}" Pago="{amount}"/></{kind}s>')))

    assert with_hours(percent, paid)[0] == set()
    rejected("14", *with_hours(percent, round(paid * 0.9))[:2])
    rejected("14", *with_hours("60.00", paid)[:2])


def test_14_old_divisor_after_july_is_rejected():
    amount = round(2000000 / 220 * 1.25 * 8)
    bad("14", base=2000000 + amount, earnings=f'<HEDs><HED Cantidad="8" Porcentaje="25.00" Pago="{amount}"/></HEDs>')


def test_15_cesantias_interest():
    def cesantias(percent):
        return f'<Cesantias Pago="1000000" Porcentaje="{percent}" PagoIntereses="120000"/>'

    assert codes(earnings=cesantias("12.00")) == set()
    bad("15", earnings=cesantias("1.00"))


def test_16_year_without_parameters():
    bad("16", start="2027-01-01", end="2027-01-31")


@pytest.mark.parametrize("value", ["1e999999999", "1e999999", "1e-999999999", "NaN", "Infinity"])
def test_17_absurd_figures_are_rejected_not_crashed(value):
    data = xml(body(earnings='<HEDs><HED Cantidad="8" Porcentaje="25.00" Pago="100"/></HEDs>')).replace(
        b'Sueldo="2000000.00"', f'Sueldo="{value}"'.encode())
    found, findings, _ = run(data)
    rejected("17", found, findings)
    assert all(len(f.message) < 500 for f in findings)


def test_every_rule_has_a_test_and_is_in_the_catalog(client):
    tested = {name.split("_")[1] for name in globals() if name.startswith("test_") and name.split("_")[1].isdigit()}
    assert tested == set(cnx_nomina.RULES)
    page = client.get("/rules").get_data(as_text=True)
    assert all(code in page for code in cnx_nomina.CATALOG)


# ------------------------------------------------------------------------------ por el servicio, como lo envía la aplicación
def test_the_service_rejects_with_the_rule_and_the_reason(client, store):
    store.set_settings({"hab_invoice": "2026-01-01T00:00:00+00:00", "verify_signature": "0", "verify_cufe": "0"})
    name, data = sample("payroll")

    def send(document):
        _, root = post(client, "SendBillSync", fileName="n.zip", contentFile=zip_b64(name, document))
        return val(root, "StatusCode"), all_text(root, "ErrorMessage")

    status, errors = send(data.replace(b'Deduccion="83905.00"', b'Deduccion="80000.00"'))
    assert status == "99" and "Regla: CNX-NOM-06, Rechazo:" in errors and "4 %" in errors
    assert send(data)[0] == "00"                                    # lo rechazado no cuenta como emitido
    assert store.accepted_payroll("900000001")[0][1]["month"] == "2026-09"
    status, errors = send(data.replace(b'Numero="ES2"', b'Numero="ES3"'))
    assert status == "99" and "CNX-NOM-04" in errors and "ES2" in errors
    for old in (b'Sueldo="2000000.00"', b'Pago="47619.00"', b'Deduccion="83905.00"'):        # rechaza, no se cae
        status, errors = send(data.replace(old, old.split(b"=")[0] + b'="1e999999999"'))
        assert status == "99" and "CNX-NOM-17" in errors, (old, errors)
    assert send(data.replace(b'NIT="900000001"', b'NIT="999999999999999999999999"'))[0] == "99"
