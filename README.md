# DIAN Sandbox Colombia

> ⚠️ **Simulador SOLO para desarrollo y pruebas.** No es la DIAN, no usa sus sistemas y **no tiene validez legal ni tributaria**.
> Aplica las reglas oficiales de los anexos técnicos (con los códigos de la DIAN) en la medida de [docs/COBERTURA.md](docs/COBERTURA.md), más reglas
> propias (`SBX-`, `CNX-`). Sirve para ensayar la integración de un software contable antes de enfrentar el filtro real; la habilitación con la DIAN se
> hace siempre en su portal.

Servidor que imita el servicio web de **habilitación** de la facturación electrónica de la DIAN (WCF/SOAP) y trae una interfaz gráfica.
Genera sus propias credenciales de prueba (NIT, Software ID, PIN, TestSetId, clave técnica, rango de numeración y un certificado `.p12`),
así que se conecta en minutos, por ejemplo con **Odoo**.

*English summary: a local mock of Colombia's DIAN e-invoicing SOAP service (test/habilitación environment) with a web UI, generated test credentials and
test certificate, XAdES signature + CUFE/CUDE/CUNE verification, and a rule pack for invoices, credit/debit notes, support documents, electronic payroll and RADIAN events. Dev/testing only, not official.*

## Qué hace

| Servicio SOAP | Qué simula |
|---|---|
| `SendTestSetAsync` | Recibe un zip con el XML, lo valida y devuelve un `ZipKey`; el resultado se consulta después |
| `GetStatusZip` / `GetStatus` | Devuelve `StatusCode` `00` (aceptado) o `99` (rechazado) con la lista de errores |
| `SendBillSync` / `SendBillAsync` / `SendNominaSync` | Envío directo, para documentos sueltos |
| `SendEventUpdateStatus` | Eventos RADIAN (acuse, reclamo, recibo, aceptación…) |
| `GetNumberingRange` | Devuelve los rangos de numeración con su clave técnica |

**Contraseña (opcional).** Con `SANDBOX_PASSWORD=...` la interfaz pide entrar y la API (`/api/*`) acepta la sesión o HTTP Basic (cualquier usuario y esa
clave, por ejemplo `curl -u x:CLAVE .../api/credentials`). El servicio SOAP y `/health` quedan abiertos, porque el software contable no puede enviar una clave.
Cinco intentos fallidos bloquean la dirección 10 minutos. Si se publica fuera del equipo, póngale TLS delante: sin él la clave viaja en claro.
`SANDBOX_PUBLIC_URL` fija la URL que muestran la pantalla *Conectar* y `/api/credentials` (útil detrás de un proxy o de Docker) y
`SANDBOX_BEHIND_PROXY=1` toma la dirección y el esquema reales del proxy.

Con la **habilitación estricta** (por omisión) el simulador exige un software por modo, su set de pruebas, el estado «habilitado» antes de producción y
numeración autorizada y asociada: ver [docs/HABILITACION.md](docs/HABILITACION.md). Hay un segundo servicio en `/prod/WcfDianCustomerServices.svc`.
| `?wsdl` | WSDL simplificado para generar clientes |

**Documentos:** factura electrónica, nota crédito, nota débito, documento soporte, nómina electrónica (individual y de ajuste) y eventos RADIAN.

**Validaciones reales** (no son un «siempre aceptado»): XML bien formado y tipo de documento, **firma XAdES verificada criptográficamente**
(resúmenes y `SignatureValue`, certificado y vigencia), **CUFE / CUDE / CUNE recalculados con SHA-384**, NIT y dígito de verificación, SoftwareID y
código de seguridad, rango de numeración y vigencia, totales, notas con concepto de corrección y documento referenciado, duplicados, y un paquete
de reglas «filtro DIAN» (partes, impuestos, formas de pago, fechas, QR, moneda, ítems, nómina). Cada regla tiene su prueba automática.

**Interfaz:** resumen del set de pruebas (cuántas facturas y notas van aceptadas), *Conectar* (credenciales y certificado para copiar), *Preparación*
(lista de lo que tu software ya demostró), documentos con sus hallazgos y XML, subida manual de XML y configuración.

## Inicio rápido

```bash
python -m venv .venv && . .venv/bin/activate          # en Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m sandbox.app                                  # http://127.0.0.1:8099
```

Con Docker: `docker compose up --build` (puerto 8099).

1. Abre <http://127.0.0.1:8099/connect>: ahí están la URL SOAP, el NIT, Software ID, PIN, TestSetId, clave técnica, la resolución de prueba y el **certificado `.p12`** (contraseña incluida).
2. Configura tu software con esos datos y envía documentos. Mira el resultado en **Documentos** y el avance en **Resumen** / **Preparación**.
3. Sin software a mano: <http://127.0.0.1:8099/upload> valida un XML o zip, o usa `python tools/send_samples.py --align` para enviar los de `samples/` (ajusta el simulador a los datos con que se firmaron).

Las credenciales son aleatorias en cada instalación y se guardan en `data/sandbox.db`. Se cambian en **Configuración**.

## Conectar Odoo 19 (localización OCA)

Funciona con los módulos OCA `l10n_co_electronic_invoice` y `l10n_co_electronic_invoice_self`. Pasos completos en [docs/CONECTAR_ODOO.md](docs/CONECTAR_ODOO.md):

```bash
# 1) con Odoo detenido, instala el addon conector (carpeta odoo_connector/) y arráncalo con la URL del simulador
export DIAN_SANDBOX_URL=http://127.0.0.1:8099/WcfDianCustomerServices.svc
# 2) configura compañía, diario, certificado, impuestos, cliente y producto de prueba en una base de PRUEBAS
python tools/provision_odoo.py --sandbox http://127.0.0.1:8099 --odoo http://localhost:8069 --db MI_BASE_DE_PRUEBAS
# 3) genera una factura, notas crédito y débito y envíalas
python tools/odoo_flow.py --sandbox http://127.0.0.1:8099 --odoo http://localhost:8069 --db MI_BASE_DE_PRUEBAS
```

## Pruebas

```bash
pip install -r requirements-dev.txt
pytest
```

Los documentos de `samples/` se generaron con Odoo 19 y los módulos OCA citados, usando datos **ficticios** (NIT 900000001, «Empresa Demo SAS»…).
Las pruebas toman un documento válido y lo alteran para comprobar que cada regla se dispara.

## Exigencias propias de nómina (CNX-NOM)

Además de las reglas de la DIAN, toda nómina pasa por 17 exigencias que **no son de la DIAN** (`sandbox/cnx_nomina.py`). Incumplir una
rechaza el documento y el mensaje dice cuál y por qué. La lista está en la pantalla «Reglas».

- **Un solo 102 por trabajador y mes.** Para repetir una prueba con los mismos datos, borre antes los documentos del simulador o anule con un 103.
- **Criterios pendientes del contador** (arriba en el archivo): tope del auxilio de transporte (`TRANSPORT_CAP_*`, CNX-NOM-08) y límite del
  40 % de pagos no salariales (`NONSALARY_*`, CNX-NOM-10).
- **Parámetros por año** (`YEARS`): solo está 2026. Sin salario mínimo y auxilio del año, el periodo se rechaza (CNX-NOM-16).
- **Se aceptan los dos criterios** donde la compañía elige: fondo de solidaridad con el umbral proporcional a los días o sin proporcionar
  (CNX-NOM-07), y pagos no salariales que cuentan para el 40 %: solo retributivos o todos (CNX-NOM-06).
- **Auxilio de transporte parcial** con sueldo sobre el tope: se admite como aumento a mitad de mes (el documento solo trae el sueldo final),
  salvo que el historial muestre ese mismo sueldo el mes anterior.
- El XML no trae la base de cotización: con vacaciones, incapacidades o licencias los aportes se comprueban por límites. No se comprueba la
  retención en la fuente, ni los aportes de tipos de trabajador distintos de 01, 22, 30 y 47.

## Límites (léelos)

- **No es la DIAN.** Aceptar aquí no garantiza que la DIAN acepte; las reglas oficiales cambian y esto no se mantiene al día con ellas.
- El simulador **no valida la cadena de confianza** del certificado (que lo emita una entidad certificadora autorizada) ni consulta RUT, listas de responsables ni numeración real.
- No cubre contingencia, facturación por cuenta de terceros (mandato), exportación completa, documento equivalente electrónico ni el resto de eventos RADIAN (endoso, mandato, limitación…).
- Los documentos de `samples/` no pasan todas las reglas oficiales (por ejemplo, la nómina no trae `SegundoApellido` y el certificado es de prueba).
- El valor de la UVT y otros parámetros de las reglas son configurables y **hay que actualizarlos**.
- Detalle en [docs/COBERTURA.md](docs/COBERTURA.md) y marco legal de referencia en [docs/MARCO_NORMATIVO.md](docs/MARCO_NORMATIVO.md).

## Seguridad y datos

Úsalo solo con datos ficticios o de pruebas. **No cargues certificados ni claves reales**, ni NIT de terceros. Ver [SECURITY.md](SECURITY.md).

## Licencia

MIT (ver `LICENSE`). El addon de `odoo_connector/` declara `LGPL-3` en su manifiesto por la convención de Odoo. Los XML de `samples/` son salida de
módulos OCA (AGPL-3) con datos ficticios.
