"""Exigencias propias sobre la nómina electrónica (CNX-NOM-01 a 17). **No son reglas de la DIAN**: salen de correcciones hechas a la
nómina y de la norma laboral colombiana. Rechazan como las oficiales y el mensaje dice qué se incumple y por qué.

Cada regla rechaza solo lo que el documento demuestra. El XML no trae la base de cotización: con vacaciones, incapacidades, licencias,
compensaciones o apoyo de sostenimiento los aportes se comprueban por límites, no al peso. La retención en la fuente no se comprueba
(depende de datos que no viajan en el documento). Donde la norma admite dos criterios que la compañía elige (umbral del fondo de
solidaridad proporcional o no; qué pagos no salariales cuentan para el 40 %) se aceptan los dos.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .ubl import Finding

D = Decimal

# ---------------------------------------------------------------------------- parámetros
#: por año. Sin fila del año del periodo, CNX-NOM-16 rechaza. 2026: Decretos 1469 y 1470 de 2025.
YEARS = {2026: {"smmlv": D("1750905"), "transport": D("249095")}}

# PENDIENTE DE CONFIRMAR CON EL CONTADOR (CNX-NOM-08): criterio actual de la aplicación. Cambiar aquí.
TRANSPORT_CAP_SMMLV = 2
TRANSPORT_CAP_IGNORES_OVERTIME = True            # horas extra y recargos no quitan el derecho al auxilio
# PENDIENTE DE CONFIRMAR CON EL CONTADOR (CNX-NOM-10): Ley 1393 de 2010, art. 30, contando solo pagos retributivos. Cambiar aquí.
NONSALARY_LIMIT_PCT = D(40)                      # 0 apaga la regla
NONSALARY_COUNTED = (("Bonificacion", "BonificacionNS"), ("Auxilio", "AuxilioNS"), ("OtroConcepto", "ConceptoNS"),
                     ("BonoEPCTV", "PagoNS"), ("BonoEPCTV", "PagoAlimentacionNS"), ("PagoTercero", None))

# ---------------------------------------------------------------------------- tablas
OVERTIME = ("HED", "HEN", "HRN", "HEDDF", "HRDDF", "HENDF", "HRNDF")
EXTRA_HOURS = {"HED", "HEN", "HEDDF", "HENDF"}   # pagan la hora más el recargo; las demás, solo el recargo
#: (elemento, atributo); atributo None = el texto del elemento. Pagos que son salario y no son una ausencia.
SALARY_VARIABLE = (("Comision", None), ("Bonificacion", "BonificacionS"), ("Auxilio", "AuxilioS"), ("OtroConcepto", "ConceptoS"),
                   ("BonoEPCTV", "PagoS"), ("BonoEPCTV", "PagoAlimentacionS"), ("Transporte", "ViaticoManuAlojS"))
ABSENCE_PAY = ("VacacionesComunes", "Incapacidad", "LicenciaMP", "LicenciaR")
ABSENCE_DAYS = ("VacacionesComunes", "Incapacidad", "LicenciaMP", "LicenciaR", "LicenciaNR", "HuelgaLegal")
DEPENDENT_TYPES = {"01", "22", "30", "47"}       # a quienes se les comprueban los valores de aportes
NO_PENSION_SUBTYPES = {"01", "03", "04", "05", "06", "09", "12"}
FSP = ((D(20), D("2.0"), True), (D(19), D("1.8"), True), (D(18), D("1.6"), True), (D(17), D("1.4"), True),
       (D(16), D("1.2"), False), (D(4), D("1.0"), False))     # (salarios mínimos, %, «más de»). Ley 797 de 2003, art. 8
TOL = D(102)                                     # redondeo al 100 de otros programas

RULES = {
    "01": "Espacios de nombres en el orden que la DIAN puede verificar",
    "02": "El ajuste «Eliminar» usa el esquema corto",
    "03": "Forma y medio de pago válidos para nómina",
    "04": "Un documento 102 por trabajador y mes; el 103 solo sobre uno aceptado",
    "05": "Los días no pasan del periodo ni del contrato",
    "06": "Salud y pensión del 4 % sobre la base, con piso y tope",
    "07": "Fondo de solidaridad pensional según el tramo",
    "08": "Auxilio de transporte solo hasta el tope (criterio pendiente del contador)",
    "09": "Salario integral",
    "10": "Pagos no salariales que pasan del 40 % entran a la base (criterio pendiente del contador)",
    "11": "Pensionado sin pensión ni fondo de solidaridad",
    "12": "Aprendiz en etapa lectiva sin vacaciones",
    "13": "Pago mínimo de la incapacidad",
    "14": "Horas extra y recargos con el porcentaje y el divisor de su fecha",
    "15": "Intereses de cesantías al 12 % anual",
    "16": "Parámetros legales del año del periodo",
    "17": "Cifras que se puedan leer",
}
#: para la pantalla de reglas, con la misma forma que ``dian_rules.RULES``
CATALOG = {f"CNX-NOM-{n}": ("Nómina: exigencias propias (no son de la DIAN)", "error", text, "Norma laboral y correcciones de nómina")
           for n, text in RULES.items()}


# ---------------------------------------------------------------------------- lectura
def _local(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _num(value) -> Decimal:
    """``OverflowError`` con una cifra que ninguna nómina puede tener: operar o escribirla tumbaría el simulador (CNX-NOM-17)."""
    try:
        number = D(str(value or "0").strip())
    except InvalidOperation:
        return D(0)                              # el formato lo rechazan las reglas oficiales
    if not number.is_finite() or (number and not -12 <= number.adjusted() <= 15):
        raise OverflowError(str(value)[:40])
    return number if number else D(0)


def _date(value):
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def _money(value: Decimal) -> str:
    return f"$ {value:,.0f}".replace(",", ".")


class _Doc:
    """El contenido del documento: la raíz o, en un ajuste, ``Reemplazar`` / ``Eliminar``."""

    def __init__(self, root):
        children = {_local(c): c for c in root}
        self.root = root
        self.deleting = "Eliminar" in children
        self.base = children.get("Eliminar", children.get("Reemplazar", root))
        self.kids = {_local(c): c for c in self.base}
        self.pred = ""
        for holder in (self.base, root):
            for c in holder:
                if _local(c) in ("ReemplazandoPredecesor", "EliminandoPredecesor"):
                    self.pred = c.get("NumeroPred", "")
                    self.deleting = self.deleting or _local(c) == "EliminandoPredecesor"

    def attr(self, element: str, name: str) -> str:
        el = self.kids.get(element)
        return el.get(name, "") if el is not None else ""

    def items(self, group: str, element: str) -> list:
        box = self.kids.get(group)
        return [el for el in box.iter() if _local(el) == element] if box is not None else []

    def total(self, element: str, attr: str | None, group: str = "Devengados") -> Decimal:
        return sum((_num(el.text if attr is None else el.get(attr)) for el in self.items(group, element)), D(0))


# ---------------------------------------------------------------------------- reglas
class _Check:
    def __init__(self, root):
        self.d = _Doc(root)
        self.out: list[Finding] = []

    def fail(self, rule: str, why: str) -> None:
        self.out.append(Finding(f"CNX-NOM-{rule}", f"{RULES[rule]}. {why}", "error", "exigencia propia, no de la DIAN"))


def _namespaces(c: _Check, xml: bytes) -> None:
    text = xml.decode("utf-8", "replace")
    tag = re.search(r"<(?![?!])[^>]*>", re.sub(r"<!--.*?-->", "", text, flags=re.S))
    if not tag:
        return
    start = tag.group(0)
    uri = r"\s*=\s*[\"']http://www\.w3\.org/2001/XMLSchema-instance[\"']"
    xs, xsi = (re.search(rf"\sxmlns:{p}{uri}", start) for p in ("xs", "xsi"))
    if re.search(r"\sxs:schemaLocation\s*=", start) or (xs and xsi and xs.start() > xsi.start()):
        c.fail("01", "Declare «xmlns:xs» antes de «xmlns:xsi» y escriba «xsi:schemaLocation»: con otro orden la DIAN canonicaliza "
                     "otros bytes y rechaza la firma (ZE02).")


def _short_delete(c: _Check) -> None:
    if not c.d.deleting:
        return
    extra = [name for name, present in (
        ("CodigoTrabajador", c.d.attr("NumeroSecuenciaXML", "CodigoTrabajador")),
        ("PeriodoNomina", c.d.attr("InformacionGeneral", "PeriodoNomina")),
        ("TipoMoneda", c.d.attr("InformacionGeneral", "TipoMoneda")),
        ("Trabajador", "Trabajador" in c.d.kids)) if present]
    if extra:
        c.fail("02", f"Sobra: {', '.join(extra)}. La DIAN real rechaza un «Eliminar» con datos del trabajador, periodo o moneda.")


def _payment(c: _Check) -> None:
    method, form = c.d.attr("Pago", "Metodo"), c.d.attr("Pago", "Forma")
    if method in ("46", "47"):
        c.fail("03", f"El medio de pago {method} es una transferencia débito; una nómina se paga con transferencia crédito (45).")
    if form and form != "1":
        c.fail("03", f"La forma de pago {form} no aplica: la nómina es de contado (1).")


def _history(c: _Check, kind: str, info: dict, accepted: list) -> None:
    """``accepted``: ``[(número, datos)]`` de las nóminas ya aceptadas del mismo empleador."""
    numbers = {number for number, _ in accepted}
    replaced, deleted = {}, set()
    for number, data in accepted:
        if data.get("pred"):
            if data.get("deleting"):
                deleted.add(data["pred"])
            else:
                replaced[data["pred"]] = number

    def gone(number: str) -> bool:
        seen = set()
        while number not in seen:
            if number in deleted:
                return True
            seen.add(number)
            number = replaced.get(number, number)
        return False

    if kind == "payroll_adjustment":
        pred = c.d.pred
        if not pred:
            return                               # la falta de predecesor la informa SBX-NOM-009 o el anexo
        if pred not in numbers:
            c.fail("04", f"El ajuste apunta al documento {pred}, que no está aceptado: solo se ajusta una nómina aceptada.")
            return
        target = next(data for number, data in reversed(accepted) if number == pred)
        if target.get("deleting"):
            c.fail("04", f"El documento {pred} es una nota de eliminación: no admite ajuste.")
        elif gone(pred):
            c.fail("04", f"El documento {pred} ya fue eliminado: no admite otro ajuste.")
        elif any(info[k] and target.get(k) and info[k] != target[k] for k in ("worker", "month")):
            c.fail("04", f"El documento {pred} es del trabajador {target.get('worker')} en {target.get('month')} y el ajuste es de "
                         f"{info['worker']} en {info['month']}: solo corrige el mismo trabajador y mes.")
        return
    same = [number for number, data in accepted
            if not data.get("adjust") and not gone(number)
            and all(data.get(k) == info[k] for k in ("worker", "month", "env"))]
    if same:
        c.fail("04", f"El trabajador {info['worker']} ya tiene aceptado el documento {same[0]} de {info['month']}: se corrige con una "
                     "nota de ajuste (103), no con otro 102.")


def _days30(start: date, end: date) -> int:
    def day(d: date) -> int:
        return 30 if d.day == 31 or (d + timedelta(days=1)).month != d.month else d.day

    return (end.year - start.year) * 360 + (end.month - start.month) * 30 + day(end) - day(start) + 1


def _days(c: _Check) -> None:
    start, end = _date(c.d.attr("Periodo", "FechaLiquidacionInicio")), _date(c.d.attr("Periodo", "FechaLiquidacionFin"))
    if not start or not end:
        return
    entry, leaving = _date(c.d.attr("Periodo", "FechaIngreso")), _date(c.d.attr("Periodo", "FechaRetiro"))
    first, last = max(start, entry or start), min(end, leaving or end)
    worked = c.d.total("Basico", "DiasTrabajados")
    total = worked + sum((c.d.total(el, "Cantidad") for el in ABSENCE_DAYS), D(0))
    if last < first:
        if total > 0:
            c.fail("05", "El contrato no tiene ningún día dentro del periodo y el documento paga días.")
        return
    month = _days30(first, last)
    calendar = max(month, (last - first).days + 1)       # las ausencias pueden venir en días calendario
    if worked > month or total > calendar:
        c.fail("05", f"Se informan {worked:f} días trabajados y {total:f} en total; entre {first} y {last} caben {month}.")


class _Money:
    """Cifras del documento para las reglas de valores."""

    def __init__(self, c: _Check, year: dict):
        d = c.d
        self.smmlv, self.transport = year["smmlv"], year["transport"]
        self.wage = _num(d.attr("Trabajador", "Sueldo"))
        self.integral = d.attr("Trabajador", "SalarioIntegral") == "true"
        self.factor = D("0.7") if self.integral else D(1)
        self.worker_type = d.attr("Trabajador", "TipoTrabajador")
        self.subtype = d.attr("Trabajador", "SubTipoTrabajador")
        self.basic_days = d.total("Basico", "DiasTrabajados")
        self.overtime = sum((d.total(kind, "Pago") for kind in OVERTIME), D(0))
        self.variable = sum((d.total(el, attr) for el, attr in SALARY_VARIABLE), D(0))
        worked_salary = d.total("Basico", "SueldoTrabajado") + self.overtime + self.variable
        salary = worked_salary + sum((d.total(el, "Pago") for el in ABSENCE_PAY), D(0))
        counted = sum((d.total(el, attr) for el, attr in NONSALARY_COUNTED), D(0))
        # criterio «todos los no salariales» (UGPP): lo devengado que no es salario ni prestación social
        benefits = sum((d.total(el, attr) for el, attr in (("Primas", "Pago"), ("Primas", "PagoNS"), ("Cesantias", "Pago"),
                        ("Cesantias", "PagoIntereses"), ("VacacionesCompensadas", "Pago"), ("Indemnizacion", None))), D(0))
        earned = d.kids.get("DevengadosTotal")
        everything = max(counted, _num(earned.text if earned is not None else "0") - salary - benefits)

        def over_limit(non_salary: Decimal) -> Decimal:
            if not NONSALARY_LIMIT_PCT or self.integral:
                return D(0)
            return max(non_salary - NONSALARY_LIMIT_PCT / 100 * (salary + non_salary), D(0))

        excess = self.excess = over_limit(counted)              # lo mínimo que entra a la base
        days = min(self.basic_days + sum((d.total(el, "Cantidad") for el in ABSENCE_DAYS[:4]), D(0)), D(30))
        #: días cotizados del mes, con las ausencias sin pago: los del umbral proporcional del fondo de solidaridad
        self.quoted = min(self.basic_days + sum((d.total(el, "Cantidad") for el in ABSENCE_DAYS), D(0)), D(30))
        floor, cap = self.smmlv * days / 30, 25 * self.smmlv

        def bounded(value: Decimal) -> Decimal:
            return min(max(value, floor), cap) if days > 0 or value > 0 else D(0)

        #: la base se conoce al peso solo sin ausencias ni conceptos que no dicen cómo cotizan
        self.exact = not (any(d.items("Devengados", el) for el in ABSENCE_PAY)
                          or d.items("Devengados", "Compensacion") or d.items("Devengados", "ApoyoSost"))
        if self.exact:
            self.low = bounded(salary * self.factor + excess)
            self.high = bounded(salary * self.factor + over_limit(everything))
            self.low_without_excess = bounded(salary * self.factor)
        else:
            self.low, self.high = bounded(worked_salary * self.factor), cap
            self.low_without_excess = self.low


def _contributions(c: _Check, m: _Money) -> None:
    pensioner = m.subtype in NO_PENSION_SUBTYPES
    if m.worker_type not in DEPENDENT_TYPES:
        return
    expected = D("0.04")
    for element, label in (("Salud", "salud"), ("FondoPension", "pensión")):
        if element == "FondoPension" and pensioner:
            continue
        items = c.d.items("Deducciones", element)
        if not items:
            continue                             # la falta del elemento la rechaza SBX-NOM-008 o el anexo
        amount = sum((_num(el.get("Deduccion")) for el in items), D(0))
        percents = {_num(el.get("Porcentaje")) for el in items}
        if m.low > 0 and percents != {D(4)}:
            c.fail("06", f"El porcentaje de {label} del trabajador es 4,00 y llegó {', '.join(f'{p:f}' for p in sorted(percents))}.")
        elif m.exact and m.excess > 0 and abs(amount - expected * m.low_without_excess) <= TOL and expected * m.low - amount > TOL:
            c.fail("10", f"Lo no salarial pasa del {NONSALARY_LIMIT_PCT:f} % en {_money(m.excess)}: la base de {label} es "
                         f"{_money(m.low)} y el descuento debe ser {_money(expected * m.low)}, no {_money(amount)} (Ley 1393, art. 30).")
        elif amount < expected * m.low - TOL or amount > expected * m.high + TOL:
            want = _money(expected * m.low) if m.low == m.high else f"entre {_money(expected * m.low)} y {_money(expected * m.high)}"
            c.fail("06", f"El descuento de {label} es {_money(amount)} y debe ser {want}: 4 % de la base (salario"
                         f"{' al 70 %' if m.integral else ''}, mínimo un salario mínimo proporcional y máximo 25).")


def _fsp_percent(base: Decimal, smmlv: Decimal) -> Decimal:
    times = base / smmlv
    return next((pct for start, pct, over in FSP if times > start or (not over and times == start)), D(0))


def _solidarity(c: _Check, m: _Money) -> None:
    if m.worker_type not in DEPENDENT_TYPES or m.subtype in NO_PENSION_SUBTYPES:
        return
    items = c.d.items("Deducciones", "FondoSP")
    percent = sum((_num(el.get("Porcentaje")) + _num(el.get("PorcentajeSub")) for el in items), D(0))
    amount = sum((_num(el.get("DeduccionSP")) + _num(el.get("DeduccionSub")) for el in items), D(0))
    # con menos de 30 días el umbral puede medirse en proporción (base x 30 / días) o sobre la base sola, según la compañía
    scales = {D(1), D(30) / m.quoted} if 0 < m.quoted < 30 else {D(1)}
    bands = [(_fsp_percent(m.low * k * D("0.999"), m.smmlv), _fsp_percent(m.high * k * D("1.001"), m.smmlv)) for k in scales]
    least = min(low for low, _ in bands)
    if m.exact:
        wrong = (percent not in {D(0), *(pct for _, pct, _ in FSP)} or not any(low <= percent <= high for low, high in bands)
                 or not m.low * percent / 100 - 2 * TOL <= amount <= m.high * percent / 100 + 2 * TOL)
    else:
        wrong = percent < least or amount < m.low * least / 100 - 2 * TOL
    if wrong:
        due = " o ".join(f"{pct:f} %" for pct in sorted({_fsp_percent(m.low * k, m.smmlv) for k in scales}))
        c.fail("07", f"Con una base de {_money(m.low)} ({m.low / m.smmlv:.2f} salarios mínimos en {m.quoted:f} días) corresponde el "
                     f"{due} y llegó {percent:f} % por {_money(amount)}.")


def _transport(c: _Check, m: _Money, previous: Decimal) -> None:
    """``previous``: sueldo del mes anterior según el historial (0 si no hay)."""
    paid = c.d.total("Transporte", "AuxilioTransporte")
    if paid <= 0:
        return
    counted = m.wage + m.variable + (0 if TRANSPORT_CAP_IGNORES_OVERTIME else m.overtime)
    cap = TRANSPORT_CAP_SMMLV * m.smmlv
    # un aumento a mitad de mes deja el auxilio de los días anteriores: el documento solo trae el sueldo final
    partial = paid <= m.transport * (m.basic_days - 1) / 30 + 2 and not (m.wage > cap and previous == m.wage)
    if counted > cap and not partial:
        c.fail("08", f"El salario y los pagos salariales suman {_money(counted)}, más de {TRANSPORT_CAP_SMMLV} salarios mínimos "
                     f"({_money(cap)}): no hay auxilio por todo el periodo y se informan {_money(paid)}.")
    elif paid > m.transport * m.basic_days / 30 + 2:
        c.fail("08", f"Por {m.basic_days:f} días trabajados el auxilio es hasta {_money(m.transport * m.basic_days / 30)} y se "
                     f"informan {_money(paid)}.")


def _integral(c: _Check, m: _Money) -> None:
    if not m.integral:
        return
    found = []
    if m.wage < 13 * m.smmlv:
        found.append(f"el sueldo {_money(m.wage)} no llega a 13 salarios mínimos ({_money(13 * m.smmlv)})")
    if c.d.total("Transporte", "AuxilioTransporte") > 0:
        found.append("trae auxilio de transporte")
    if c.d.total("Primas", "Pago") > 0:
        found.append("trae prima de servicios")
    if c.d.total("Cesantias", "Pago") > 0 or c.d.total("Cesantias", "PagoIntereses") > 0:
        found.append("trae cesantías o sus intereses")
    if found:
        c.fail("09", f"Un salario integral ya incluye las prestaciones: {'; '.join(found)}.")


def _special_workers(c: _Check, m: _Money) -> None:
    if m.subtype in NO_PENSION_SUBTYPES:
        taken = sum((_num(el.get("Deduccion")) for el in c.d.items("Deducciones", "FondoPension")), D(0))
        taken += sum((_num(el.get("DeduccionSP")) + _num(el.get("DeduccionSub")) for el in c.d.items("Deducciones", "FondoSP")), D(0))
        if taken > 0:
            c.fail("11", f"El subtipo {m.subtype} no cotiza a pensión y se le descuentan {_money(taken)}.")
    if m.worker_type == "12" and (c.d.items("Devengados", "VacacionesComunes") or c.d.items("Devengados", "VacacionesCompensadas")):
        c.fail("12", "La etapa lectiva no causa vacaciones (CST art. 81) y el documento las paga.")


def _incapacity(c: _Check, m: _Money, wage: Decimal, new: bool) -> None:
    """``new``: el historial muestra al trabajador sin incapacidad el mes anterior, así que una que empieza en el periodo no lleva
    180 días acumulados y la común se paga al 66,67 %; sin ese dato solo se puede exigir el 50 %."""
    floor, daily = m.smmlv / 30, wage * m.factor / 30
    start = _date(c.d.attr("Periodo", "FechaLiquidacionInicio"))
    for el in c.d.items("Devengados", "Incapacidad"):
        days, paid, work = _num(el.get("Cantidad")), _num(el.get("Pago")), el.get("Tipo") in ("2", "3")
        began = _date(el.get("FechaInicio"))
        share, label = D(1), "de origen laboral (100 %)"
        if not work:
            early = new and began and start and began >= start
            share, label = (D("0.6667"), "común (66,67 %)") if early else (D("0.5"), "común (mínimo 50 %)")
        least = max(floor, daily * share) * days
        if paid < least - max(D(2), days):
            c.fail("13", f"Por {days:f} días de incapacidad {label} se deben al menos {_money(least)}, y nunca menos del mínimo diario; "
                         f"llegaron {_money(paid)}.")


def _legal_percent(kind: str, day: date) -> int:
    """Porcentaje legal en la fecha. Recargo dominical y festivo: 80 % y, desde el 1 de julio de 2026, 90 % (Ley 2466 de 2025)."""
    holiday = 90 if day >= date(2026, 7, 1) else 80
    return {"HED": 25, "HEN": 75, "HRN": 35, "HRDDF": holiday, "HEDDF": 25 + holiday, "HENDF": 75 + holiday,
            "HRNDF": 35 + holiday}[kind]


def _monthly_hours(day: date) -> int:
    return 210 if day >= date(2026, 7, 15) else 220       # Ley 2101 de 2021


def _hours(c: _Check, m: _Money, wages: set) -> None:
    start, end = _date(c.d.attr("Periodo", "FechaLiquidacionInicio")), _date(c.d.attr("Periodo", "FechaLiquidacionFin"))
    if not start or not end:
        return
    for kind in OVERTIME:
        for el in c.d.items("Devengados", kind):
            worked = _date(el.get("HoraInicio"))
            days = (worked,) if worked else (start, end)
            percent, quantity, paid = _num(el.get("Porcentaje")), _num(el.get("Cantidad")), _num(el.get("Pago"))
            # la de la fecha trabajada o la del cierre: pagar una hora atrasada con el recargo nuevo no perjudica a nadie
            legal = sorted({_legal_percent(kind, d) for d in (*days, end)} if worked else {_legal_percent(kind, d) for d in days})
            if percent not in legal:
                c.fail("14", f"{kind}: en la fecha del periodo el porcentaje es {' o '.join(map(str, legal))} y llegó {percent:f}.")
                continue
            factor = percent / 100 + (1 if kind in EXTRA_HOURS else 0)
            # solo el mínimo: una jornada menor que la máxima legal sube el valor de la hora y es válida
            least = min(w / _monthly_hours(d) * factor * quantity for w in wages for d in days)
            if paid < least - max(D(2), least * D("0.005")):
                c.fail("14", f"{kind}: {quantity:f} horas al {percent:f} % con sueldo {_money(m.wage)} y el divisor de la fecha valen "
                             f"al menos {_money(least)} y se informan {_money(paid)}.")


def _cesantias(c: _Check) -> None:
    for el in c.d.items("Devengados", "Cesantias"):
        if (_num(el.get("Pago")) > 0 or _num(el.get("PagoIntereses")) > 0) and _num(el.get("Porcentaje")) != 12:
            c.fail("15", f"El porcentaje de los intereses de cesantías es 12 (Ley 52 de 1975) y llegó {el.get('Porcentaje') or '(vacío)'}.")


def check(parsed, root, xml: bytes, accepted: list) -> tuple[list[Finding], dict]:
    """Hallazgos CNX de un documento de nómina y los datos que se guardan con él para las reglas de historial.

    ``accepted``: ``[(número, datos)]`` de las nóminas aceptadas antes por el mismo empleador (ver ``Store.accepted_payroll``)."""
    c = _Check(root)
    d = c.d
    end = _date(d.attr("Periodo", "FechaLiquidacionFin"))
    info = {"worker": d.attr("Trabajador", "NumeroDocumento"), "month": f"{end:%Y-%m}" if end else "",
            "env": parsed.environment, "wage": d.attr("Trabajador", "Sueldo"), "pred": d.pred, "deleting": d.deleting,
            "adjust": parsed.kind == "payroll_adjustment", "sick": bool(d.items("Devengados", "Incapacidad"))}
    _namespaces(c, xml)
    _short_delete(c)
    _history(c, parsed.kind, info, accepted)
    if d.deleting:                               # «Eliminar» solo identifica el documento que se retira
        return c.out, info
    try:
        _values(c, info, end, accepted)
    except OverflowError as error:
        c.fail("17", f"El documento trae una cifra imposible ({error}); corríjala para poder comprobar los valores.")
    return c.out, info


def _values(c: _Check, info: dict, end, accepted: list) -> None:
    d = c.d
    _payment(c)
    _days(c)
    _cesantias(c)
    year = YEARS.get(end.year) if end else None
    if not year:
        c.fail("16", f"El simulador no tiene salario mínimo ni auxilio de {end.year if end else 'ese periodo'}: cargue los parámetros "
                     "del año antes de liquidar; no se usan los de otro año.")
        return
    m = _Money(c, year)
    # tras un aumento, las ausencias y las horas de meses atrás se pagan sobre el sueldo anterior: se admite el último que se conoció
    mine = [data for _, data in accepted if data.get("worker") == info["worker"]]
    earlier = [data["wage"] for data in mine if data.get("wage")]
    wages = {w for w in (m.wage, _num(earlier[-1]) if earlier else m.wage) if w > 0}
    before = [data for data in mine if data.get("month") and data["month"] < info["month"]]
    last = max(before, key=lambda data: data["month"]) if before else {}
    new_sickness = bool(before) and not last.get("sick")
    _contributions(c, m)
    _solidarity(c, m)
    _transport(c, m, _num(last.get("wage")))
    _integral(c, m)
    _special_workers(c, m)
    if wages:
        _incapacity(c, m, min(wages), new_sickness)
        _hours(c, m, wages)
