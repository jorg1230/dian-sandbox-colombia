# Habilitación estricta

Con `strict_habilitation` activo (por omisión) el simulador exige el recorrido que la DIAN pide a un facturador, no solo que el XML sea válido.
Apagado (casilla en **Configuración**), se comporta como antes.

> Es un modelo propio del proceso público (registro del software, set de pruebas, habilitado, solicitud de numeración y asociación de
> prefijos), no las reglas oficiales. La habilitación real se hace siempre en el portal de la DIAN.

## Un software por modo
Facturación electrónica, documento soporte y nómina electrónica tienen cada uno **Software ID, PIN y TestSetId** y su propio set de pruebas
(cantidades configurables; 0 = no se exige). Si el de documento soporte o nómina está vacío, usa el de facturación.

| Estado | Significa |
|---|---|
| Registrado | Software dado de alta, sin documentos de prueba aceptados |
| En pruebas | Hay documentos del set aceptados, falta completarlo |
| Habilitado | Set completo (se guarda la fecha) o modo sin documentos exigidos |

- `SendTestSetAsync` valida el TestSetId **del modo** de cada documento y solo existe en el servicio de habilitación.
- La **nómina** no entra al set de pruebas hasta que la facturación esté habilitada (`SBX-HAB-001`).
- Reiniciar los documentos (`/reset`) borra también la habilitación.

## Dos servicios
| Servicio | URL | Ambiente del documento |
|---|---|---|
| Habilitación | `/WcfDianCustomerServices.svc` | 2 |
| Producción | `/prod/WcfDianCustomerServices.svc` | 1 |

Un documento de ambiente distinto al del servicio se rechaza (`SBX-ENV-001`). A producción solo envía un modo habilitado (`SBX-HAB-002`).

## Numeración
- Factura y documento soporte necesitan numeración **autorizada del ambiente** (`SBX-NUM-001`); notas y nómina llevan numeración propia.
- En producción el rango se **solicita** (Configuración o `POST /api/ranges/request`, solo con el modo habilitado): el simulador genera resolución,
  vigencia y clave técnica (facturas). Queda sin asociar hasta **asociar el prefijo** (`POST /api/ranges/<id>/associate`); usarlo antes falla con `SBX-NUM-003`.
- Prefijo de 1 a 4 letras o números, `0 < desde < hasta`, vigencia ordenada, resolución obligatoria en producción y clave técnica en facturas.

## `GetNumberingRange`
Responde como el servicio real: `100` con los rangos del ambiente, el tipo del software y ya asociados; `301` sin rangos para el NIT;
`302` con rangos autorizados pero sin prefijos asociados al software; `303` si el software no corresponde al proveedor; `401` si el NIT del
proveedor no está autorizado a consultar ese NIT.

## API
`GET /api/credentials` entrega ahora `software` (ID, PIN y TestSetId por modo), `habilitation` (estado por modo), `soap_url_production` y
`strict_habilitation`; los campos anteriores se conservan.
