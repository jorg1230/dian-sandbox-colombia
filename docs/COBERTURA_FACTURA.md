# Cobertura de las reglas de factura, nota crédito y nota débito

Generado por `tools/coverage.py` desde `sandbox/official/rules.json` (anexo técnico 1.9, Resolución 000165 de 2023) y el registro de `sandbox/official/invoice.py`. No editar a mano.

Identificadores: `F*` factura, `C*` nota crédito, `D*` nota débito; `CTG01`, `VLR01`, `CDG01` y `RUT01` son generales. Las reglas `DC*`, `Z*` y la numeración de eventos (`A*`, `LGC*`) las cubren otros módulos.

## Resumen

| Documento | Efecto | Reglas | Implementadas | No implementadas |
|---|---|---:|---:|---:|
| Factura | Rechazo | 257 | 205 | 52 |
| Factura | Notificación | 211 | 95 | 116 |
| Nota crédito | Rechazo | 186 | 154 | 32 |
| Nota crédito | Notificación | 185 | 105 | 80 |
| Nota débito | Rechazo | 187 | 152 | 35 |
| Nota débito | Notificación | 177 | 101 | 76 |
| General | Rechazo | 4 | 2 | 2 |

Total: 634 reglas de rechazo (R), 513 implementadas; 573 de notificación (N), 301 implementadas.

## Lo que el anexo 1.9 ya no trae

Las listas de códigos (moneda, país, municipio, unidades, tributos, formas y medios de pago, responsabilidades fiscales…) salieron del anexo y viven en la caja de herramientas de la DIAN. `tools/extract_toolbox.py` las copia a `sandbox/official/toolbox.json` y `sandbox/official/lists.py` las aplica.

## Implementadas

| Regla base | Identificadores | Alcance |
|---|---|---|
| `AA02` | FAA02, CAA02, DAA02 | completa |
| `AB03` | FAB03, CAB03, DAB03 | completa |
| `AB05a` | FAB05a | completa |
| `AB07a` | FAB07a | completa |
| `AB08a` | FAB08a | completa |
| `AB10a` | FAB10a | completa |
| `AB11a` | FAB11a | completa |
| `AB12a` | FAB12a | completa |
| `AB14` | FAB14, CAB14, DAB14 | completa |
| `AB15` | FAB15, CAB15, DAB15 | completa |
| `AB16` | FAB16, CAB16, DAB16 | completa |
| `AB17` | FAB17, CAB17, DAB17 | completa |
| `AB19a` | FAB19a, CAB19a, DAB19a | completa |
| `AB22a` | FAB22a, CAB22a, DAB22a | completa |
| `AB22b` | FAB22b, CAB22b, DAB22b | completa |
| `AB23` | FAB23, CAB23, DAB23 | completa |
| `AB24a` | FAB24a, CAB24a, DAB24a | completa |
| `AB25` | FAB25, CAB25, DAB25 | completa |
| `AB26` | FAB26, CAB26, DAB26 | completa |
| `AB27a` | FAB27a, CAB27a, DAB27a | completa |
| `AB27b` | FAB27b, CAB27b, DAB27b | solo si el simulador conoce el PIN del software (settings.software_pin) |
| `AB28` | FAB28, CAB28, DAB28 | completa |
| `AB29` | FAB29, CAB29, DAB29 | completa |
| `AB31` | FAB31, CAB31, DAB31 | completa |
| `AB32` | FAB32, CAB32, DAB32 | completa |
| `AB33` | FAB33, CAB33, DAB33 | completa |
| `AB34` | FAB34, CAB34, DAB34 | completa |
| `AB35` | FAB35, CAB35, DAB35 | completa |
| `AB36` | FAB36, CAB36, DAB36 | completa |
| `AC03` | FAC03, CAC03, DAC03 | completa |
| `AD01` | FAD01, CAD01, DAD01 | completa |
| `AD02` | FAD02, CAD02, DAD02 | completa |
| `AD03` | FAD03, CAD03, DAD03 | completa |
| `AD04` | FAD04, CAD04, DAD04 | completa |
| `AD05a` | FAD05a | completa |
| `AD05b` | FAD05b | completa |
| `AD05c` | FAD05c | completa |
| `AD05d` | FAD05d | completa |
| `AD06` | FAD06, CAD06, DAD06 | solo si el simulador conoce la clave técnica (factura) o el PIN (notas, contingencia 03) |
| `AD07` | FAD07, CAD07, DAD07 | completa |
| `AD08` | FAD08, CAD08, DAD08 | completa |
| `AD09a` | FAD09a | completa |
| `AD09b` | FAD09b | completa |
| `AD09e` | FAD09e, CAD09e, DAD09e | compara con SigningTime convertido a UTC-5; el anexo no dice en qué zona se compara |
| `AD10` | FAD10, CAD10, DAD10 | completa |
| `AD12a` | FAD12a, CAD12a | solo para factura (01, 02, 03, 04, numerales 6.1.3 y 12); la lista de la nota está en la caja de herramientas |
| `AD15a` | FAD15a, CAD15a, DAD15a | completa |
| `AD15b` | FAD15b, CAD15b, DAD15b | completa |
| `AD16` | FAD16, CAD16, DAD16 | completa |
| `AE02` | FAE02, CAE02, DAE02 | completa |
| `AE03` | FAE03, CAE03, DAE03 | completa |
| `AE04` | FAE04, CAE04, DAE04 | completa |
| `AE05` | FAE05, CAE05, DAE05 | completa |
| `AI01` | FAI01 | completa |
| `AI02` | FAI02 | completa |
| `AI03` | FAI03 | completa |
| `AI04` | FAI04 | completa |
| `AI05` | FAI05 | completa |
| `AJ01` | FAJ01, CAJ01, DAJ01 | completa |
| `AJ02a` | FAJ02a, CAJ02a, DAJ02a | completa |
| `AJ02b` | FAJ02b, CAJ02b, DAJ02b | completa |
| `AJ03` | FAJ03, CAJ03, DAJ03 | completa |
| `AJ08` | FAJ08, CAJ08, DAJ08 | completa |
| `AJ09` | FAJ09, CAJ09, DAJ09 | completa |
| `AJ10` | FAJ10, CAJ10, DAJ10 | completa |
| `AJ11` | FAJ11, CAJ11, DAJ11 | completa |
| `AJ12` | FAJ12, CAJ12, DAJ12 | completa |
| `AJ15` | FAJ15, CAJ15, DAJ15 | completa |
| `AJ16` | FAJ16, CAJ16, DAJ16 | completa |
| `AJ17` | FAJ17, CAJ17, DAJ17 | completa |
| `AJ18` | FAJ18, CAJ18, DAJ18 | completa |
| `AJ19` | FAJ19, CAJ19, DAJ19 | completa |
| `AJ20` | FAJ20, CAJ20, DAJ20 | completa |
| `AJ22` | FAJ22, CAJ22, DAJ22 | completa |
| `AJ23` | FAJ23, CAJ23, DAJ23 | completa |
| `AJ24a` | FAJ24a, CAJ24a, DAJ24a | completa |
| `AJ24b` | FAJ24b, CAJ24b, DAJ24b | completa |
| `AJ25` | FAJ25, CAJ25, DAJ25 | completa |
| `AJ26` | FAJ26, CAJ26, DAJ26 | completa |
| `AJ28` | FAJ28, CAJ28, DAJ28 | completa |
| `AJ29` | FAJ29, CAJ29, DAJ29 | completa |
| `AJ30` | FAJ30, CAJ30, DAJ30 | completa |
| `AJ31` | FAJ31, CAJ31, DAJ31 | completa |
| `AJ32` | FAJ32, CAJ32, DAJ32 | completa |
| `AJ35` | FAJ35, CAJ35, DAJ35 | completa |
| `AJ36` | FAJ36, CAJ36, DAJ36 | completa |
| `AJ37` | FAJ37, CAJ37, DAJ37 | completa |
| `AJ38` | FAJ38, CAJ38, DAJ38 | completa |
| `AJ39` | FAJ39, CAJ39, DAJ39 | completa |
| `AJ40` | FAJ40, CAJ40, DAJ40 | completa |
| `AJ41` | FAJ41, CAJ41, DAJ41 | completa |
| `AJ42` | FAJ42, CAJ42, DAJ42 | completa |
| `AJ43a` | FAJ43a, CAJ43, DAJ43 | completa |
| `AJ45` | FAJ45, CAJ45, DAJ45 | completa |
| `AJ46` | FAJ46, CAJ46, DAJ46 | completa |
| `AJ47` | FAJ47, CAJ47, DAJ47 | completa |
| `AJ48` | FAJ48, CAJ48, DAJ48 | completa |
| `AJ61` | FAJ61, CAJ61, DAJ61 | completa |
| `AJ62` | FAJ62, CAJ62, DAJ62 | completa |
| `AJ65` | FAJ65, CAJ65, DAJ65 | completa |
| `AJ66` | FAJ66, CAJ66, DAJ66 | completa |
| `AJ73` | FAJ73, CAJ73, DAJ73 | completa |
| `AJ74` | FAJ74, CAJ74, DAJ74 | completa |
| `AK01` | FAK01, CAK01, DAK01 | completa |
| `AK02` | FAK02, CAK02, DAK02 | completa |
| `AK03` | FAK03, CAK03, DAK03 | completa |
| `AK08` | FAK08, CAK08, DAK08 | completa |
| `AK09` | FAK09, CAK09, DAK09 | completa |
| `AK10` | FAK10, CAK10, DAK10 | completa |
| `AK11` | FAK11, CAK11, DAK11 | completa |
| `AK12` | FAK12, CAK12, DAK12 | completa |
| `AK15` | FAK15, CAK15, DAK15 | completa |
| `AK16` | FAK16, CAK16, DAK16 | completa |
| `AK17` | FAK17, CAK17, DAK17 | completa |
| `AK18` | FAK18, CAK18, DAK18 | completa |
| `AK20` | FAK20, CAK20, DAK20 | completa |
| `AK21` | FAK21, CAK21, DAK21 | completa |
| `AK22` | FAK22, CAK22, DAK22 | completa |
| `AK23` | FAK23, CAK23, DAK23 | completa |
| `AK24` | FAK24, CAK24, DAK24 | completa |
| `AK25` | FAK25, CAK25, DAK25 | completa |
| `AK26` | FAK26, CAK26, DAK26 | completa |
| `AK28` | FAK28, CAK28, DAK28 | completa |
| `AK29` | FAK29, CAK29, DAK29 | completa |
| `AK30` | FAK30, CAK30, DAK30 | completa |
| `AK31` | FAK31, CAK31, DAK31 | completa |
| `AK32` | FAK32, CAK32, DAK32 | completa |
| `AK35` | FAK35, CAK35, DAK35 | completa |
| `AK36` | FAK36, CAK36, DAK36 | completa |
| `AK37` | FAK37, CAK37, DAK37 | completa |
| `AK38` | FAK38, CAK38, DAK38 | completa |
| `AK39` | FAK39, CAK39, DAK39 | completa |
| `AK40` | FAK40, CAK40, DAK40 | completa |
| `AK41` | FAK41, CAK41, DAK41 | completa |
| `AK42` | FAK42, CAK42, DAK42 | completa |
| `AK43` | FAK43, CAK43, DAK43 | completa |
| `AK44` | FAK44, CAK44, DAK44 | completa |
| `AK45` | FAK45, CAK45, DAK45 | completa |
| `AK46` | FAK46, CAK46, DAK46 | completa |
| `AK47` | FAK47, CAK47, DAK47 | completa |
| `AK48` | FAK48, CAK48, DAK48 | completa |
| `AK57` | FAK57, CAK57, DAK57 | completa |
| `AK58` | FAK58, CAK58, DAK58 | completa |
| `AK61` | FAK61 | completa |
| `AK62` | FAK62 | completa |
| `AK63` | FAK63 | completa |
| `AL06` | FAL06, CAL06, DAL06 | completa |
| `AM05` | FAM05, CAM05, DAM05 | completa |
| `AM06` | FAM06, CAM06, DAM06 | completa |
| `AM07` | FAM07, CAM07, DAM07 | completa |
| `AM08` | FAM08, CAM08, DAM08 | completa |
| `AM09` | FAM09, CAM09, DAM09 | completa |
| `AM10` | FAM10, CAM10, DAM10 | completa |
| `AM11` | FAM11, CAM11, DAM11 | completa |
| `AM12` | FAM12, CAM12, DAM12 | completa |
| `AM13` | FAM13, CAM13, DAM13 | completa |
| `AM20` | FAM20, CAM20, DAM20 | completa |
| `AM21` | FAM21, CAM21, DAM21 | completa |
| `AM22` | FAM22, CAM22, DAM22 | completa |
| `AM23` | FAM23, CAM23, DAM23 | completa |
| `AM26` | FAM26, CAM26, DAM26 | completa |
| `AM27` | FAM27, CAM27, DAM27 | completa |
| `AM28` | FAM28, CAM28, DAM28 | completa |
| `AM36` | FAM36, CAM36, DAM36 | completa |
| `AM37` | FAM37, CAM37, DAM37 | completa |
| `AM40` | FAM40, CAM40, DAM40 | completa |
| `AM41` | FAM41, CAM41, DAM41 | completa |
| `AM42` | FAM42, CAM42, DAM42 | completa |
| `AM43` | FAM43, CAM43, DAM43 | completa |
| `AM46` | FAM46, CAM46, DAM46 | completa |
| `AM47` | FAM47, CAM47, DAM47 | completa |
| `AM48` | FAM48, CAM48, DAM48 | completa |
| `AM51` | FAM51, CAM51, DAM51 | completa |
| `AM52` | FAM52, CAM52, DAM52 | completa |
| `AM59` | FAM59, CAM59, DAM59 | completa |
| `AM68` | FAM68, CAM68, DAM68 | completa |
| `AM69` | FAM69, CAM69, DAM69 | completa |
| `AM70` | FAM70, CAM70 | completa |
| `AN01` | FAN01, CAN01, DAN01 | completa |
| `AN02` | FAN02, CAN02, DAN02 | completa |
| `AN03` | FAN03 | completa |
| `AN04` | FAN04, CAN04, DAN04 | completa |
| `AQ03` | FAQ03, CAQ03, DAQ03 | completa |
| `AQ04` | FAQ04, CAQ04, DAQ04 | completa |
| `AQ05` | FAQ05, CAQ05, DAQ05 | completa |
| `AQ06` | FAQ06, CAQ06, DAQ06 | completa |
| `AQ07` | FAQ07, CAQ07, DAQ07 | completa |
| `AQ08` | FAQ08, CAQ08, DAQ08 | completa |
| `AQ10` | FAQ10, CAQ10, DAQ10 | completa |
| `AR01` | FAR01, DAR01 | completa |
| `AR02` | FAR02, CAR02, DAR02 | completa |
| `AR03` | FAR03, CAR03, DAR03 | completa |
| `AR04` | FAR04, CAR04, DAR04 | completa |
| `AR05` | FAR05, CAR05, DAR05 | completa |
| `AR06` | FAR06, CAR06, DAR06 | completa |
| `AR07` | FAR07, CAR07, DAR07 | completa |
| `AS01a` | FAS01a, CAS01a, DAS01a | duplicados del mismo tributo y tributos de línea sin total en la cabecera |
| `AS01b` | FAS01b, CAS01b, DAS01b | completa |
| `AS02` | FAS02, CAS02, DAS02 | completa |
| `AS03` | FAS03, CAS03, DAS03 | completa |
| `AS04` | FAS04, CAS04, DAS04 | completa |
| `AS05` | FAS05, CAS05, DAS05 | completa |
| `AS06` | FAS06, CAS06, DAS06 | completa |
| `AS07` | FAS07, CAS07, DAS07 | completa |
| `AS08` | FAS08, CAS08, DAS08 | completa |
| `AS09` | FAS09, CAS09, DAS09 | completa |
| `AS11` | FAS11, CAS11, DAS11 | completa |
| `AS12` | FAS12, CAS12, DAS12 | completa |
| `AS13` | FAS13, CAS13, DAS13 | completa |
| `AS14` | FAS14, CAS14, DAS14 | solo IVA, INC, ReteIVA y ReteRenta; las demás tarifas son nominales o cambian cada año |
| `AS15` | FAS15, CAS15, DAS15 | completa |
| `AS16` | FAS16, CAS16, DAS16 | completa |
| `AS17` | FAS17, CAS17, DAS17 | completa |
| `AT01` | FAT01 | solo que no se repita el mismo tributo; el resto del texto depende de las retenciones a nivel de línea |
| `AT02` | FAT02 | completa |
| `AT03` | FAT03 | completa |
| `AT05` | FAT05 | completa |
| `AT06` | FAT06 | completa |
| `AT07` | FAT07 | completa |
| `AT08` | FAT08 | completa |
| `AT10` | FAT10 | solo IVA, INC, ReteIVA y ReteRenta; las demás tarifas son nominales o cambian cada año |
| `AT11` | FAT11 | completa |
| `AT12` | FAT12 | completa |
| `AT13` | FAT13 | completa |
| `AU01` | FAU01, CAU01, DAU01 | completa |
| `AU02` | FAU02, CAU02, DAU02 | completa |
| `AU03` | FAU03, CAU03, DAU03 | completa |
| `AU04` | FAU04, CAU04, DAU04 | completa |
| `AU05` | FAU05, CAU05, DAU05 | completa |
| `AU06` | FAU06, CAU06, DAU06 | completa |
| `AU07` | FAU07, CAU07, DAU07 | completa |
| `AU08` | FAU08, CAU08, DAU08 | completa |
| `AU09` | FAU09, CAU09, DAU09 | completa |
| `AU10` | FAU10, CAU10, DAU10 | completa |
| `AU11` | FAU11, CAU11, DAU11 | completa |
| `AU12` | FAU12, DAU12 | completa |
| `AU13` | FAU13, CAU13, DAU13 | completa |
| `AU14` | FAU14, CAU14, DAU14 | no se evalúa con anticipos: el anexo define $PrepaidAmount pero no lo resta en la fórmula |
| `AU15` | FAU15, CAU15, DAU15 | completa |
| `AV01` | FAV01, CAV01, DAV01 | completa |
| `AV02a` | FAV02a, CAV02a, DAV02a | completa |
| `AV02b` | FAV02b, CAV02b, DAV02b | completa |
| `AV04a` | FAV04a, CAV04a, DAV04a | completa |
| `AV04b` | FAV04b, CAV04b, DAV04b | completa |
| `AV05` | FAV05, CAV05, DAV05 | completa |
| `AV06` | FAV06, CAV06, DAV06 | completa |
| `AV07` | FAV07, CAV07, DAV07 | completa |
| `AW03` | FAW03, CAW03, DAW03 | completa |
| `AW04` | FAW04, CAW04, DAW04 | completa |
| `AW05` | FAW05, CAW05, DAW05 | completa |
| `AX01` | FAX01, CAX01, DAX01 | solo que no se repita el mismo tributo en una línea |
| `AX02` | CAX02, DAX02 | completa |
| `AX03` | FAX03, CAX03, DAX03 | completa |
| `AX05` | FAX05, CAX05, DAX05 | completa |
| `AX06` | FAX06, CAX06, DAX06 | completa |
| `AX07` | FAX07, CAX07, DAX07 | completa |
| `AX08` | FAX08, CAX08, DAX08 | completa |
| `AX10` | FAX10, CAX10, DAX10 | completa |
| `AX12` | FAX12, CAX12, DAX12 | completa |
| `AX13` | FAX13, CAX13, DAX13 | completa |
| `AX14` | FAX14, CAX14, DAX14 | solo IVA, INC, ReteIVA y ReteRenta; las demás tarifas son nominales o cambian cada año |
| `AX15` | FAX15, CAX15, DAX15 | completa |
| `AX16` | FAX16, CAX16, DAX16 | completa |
| `AX17` | FAX17, CAX17, DAX17 | completa |
| `AX19` | FAX19 | completa |
| `AY02` | FAY02 | completa |
| `AY03` | FAY03 | completa |
| `AY04` | FAY04 | completa |
| `AY05` | FAY05 | completa |
| `AY06` | FAY06 | completa |
| `AY07` | FAY07 | completa |
| `AY08` | FAY08 | completa |
| `AY09` | FAY09 | completa |
| `AY10` | FAY10 | solo IVA, INC, ReteIVA y ReteRenta; las demás tarifas son nominales o cambian cada año |
| `AY11` | FAY11 | completa |
| `AY12` | FAY12 | completa |
| `AY13` | FAY13 | completa |
| `AZ01` | FAZ01, CAZ01, DAZ01 | completa |
| `AZ02` | FAZ02, CAZ02, DAZ02 | completa |
| `AZ09` | FAZ09, CAZ09, DAZ09 | completa |
| `AZ10` | FAZ10, CAZ10, DAZ10 | completa |
| `AZ11` | FAZ11, CAZ11, DAZ11 | completa |
| `AZ12` | FAZ12, CAZ12, DAZ12 | completa |
| `AZ14@F` | FAZ14 | completa |
| `BA08` | FBA08, CBA08, DBA08 | completa |
| `BB01` | FBB01, CBB01, DBB01 | completa |
| `BB02` | FBB02, CBB02 | completa |
| `BB03` | FBB03, CBB03 | completa |
| `BB04` | FBB04, CBB04 | completa |
| `BB05` | FBB05, CBB05 | completa |
| `BC04` | FBC04, CBC04 | completa |
| `BD02@F` | FBD02 | completa |
| `BD03@F` | FBD03 | completa |
| `BD04@F` | FBD04 | completa |
| `BD05@F` | FBD05 | completa |
| `BE03` | FBE03, CBE03, DBE03 | completa |
| `BE05` | FBE05, CBE05, DBE05 | completa |
| `BE06` | FBE06, CBE06, DBE06 | completa |
| `BE07` | FBE07, CBE07, DBE07 | completa |
| `BE09` | FBE09, CBE09, DBE09 | completa |
| `BF01@CD` | CBF01, DBF01 | completa |
| `BF02@CD` | CBF02, DBF02 | completa |
| `BF03@CD` | CBF03, DBF03 | completa |
| `BF03a@CD` | CBF03a, DBF03 | solo CustomizationID 22 con ResponseCode 2 |
| `BF04@CD` | CBF04, DBF04 | solo que se informe; que corresponda a la lista de conceptos está en la caja de herramientas |
| `BF05` | FBF05 | completa |
| `BG01@CD` | CBG01, DBG01 | completa |
| `BG02@CD` | CBG02, DBG02 | completa |
| `BG03@CD` | CBG03, DBG03 | completa |
| `BG04@CD` | CBG04, DBG04 | solo que el CUFE/CUDE referenciado esté informado; que exista en la DIAN no se puede saber |
| `BG05@CD` | CBG05, DBG05 | completa |
| `BG06@CD` | CBG06, DBG06 | completa |
| `CDG01` | CDG01 | completa |
| `VLR01` | VLR01 | completa |

## No implementadas, por motivo

### pendiente: sin impedimento conocido, no se alcanzó en esta entrega (209)

CAB24c(R), CAD02a(R), CAJ06(N), CAJ07(N), CAJ13(N), CAJ14(R), CAJ33(N), CAJ34(R), CAJ50(R), CAJ58(N), CAJ59(N), CAJ67(N), CAJ71(N), CAK05(N), CAK06(N), CAK07(N), CAK13(N), CAK14(N), CAK33(N), CAK34(N), CAK49(N), CAK55(R), CAL04(N), CAL05(N), CAM01(N), CAM04(N), CAM24(N), CAM25(N), CAM33(N), CAM34(N), CAM44(N), CAM45(N), CAM56(N), CAM57(N), CAN03b(R), CAQ01(N), CAW01(R), CAW02(R), CAX04(N), CAZ06(N), CAZ07(N), CAZ08(N), CAZ14(N), CAZ15(N), CAZ16(N), CBA02(R), CBA03(R), CBA06(R), CBA07(R), CBC01(N), CBC02(N), CBC05(N), CBE01(N), CBE02(N), CBE04(N), CBE08(N), DAB19b(R), DAJ06(N), DAJ13(N), DAJ14(N), DAJ33(N), DAJ34(N), DAJ50(R), DAJ58(N), DAJ59(N), DAJ67(N), DAJ71(N), DAK05(N), DAK06(N), DAK07(N), DAK13(N), DAK14(N), DAK33(N), DAK34(N), DAK49(N), DAK55(R), DAL04(N), DAL05(N), DAM01(N), DAM04(N), DAM24(N), DAM25(N), DAM33(N), DAM34(N), DAM44(N), DAM45(N), DAM56(N), DAM57(N), DAM61(N), DAN03b(R), DAQ01(N), DAW01(R), DAW02(R), DAX04(N), DAZ06(N), DAZ07(N), DAZ08(N), DAZ14(N), DAZ15(N), DAZ16(N), DAZ18(N), DBA02(R), DBA03(R), DBA04(R), DBA06(R), DBA07(R), DBD01(N), DBD02(N), DBD05(N), DBE01(N), DBE02(N), DBE04(R), DBE08(R), FAB10b(R), FAB24c(R), FAF02(N), FAF03(N), FAG02(N), FAG03(N), FAH02(N), FAH03(N), FAI06(N), FAJ06(N), FAJ07(N), FAJ13(N), FAJ14(N), FAJ33(N), FAJ34(N), FAJ50(N), FAJ58(N), FAJ59(N), FAJ67(N), FAJ68(N), FAJ69(N), FAJ70(N), FAJ71(R), FAJ72(N), FAK05(N), FAK06(N), FAK07(N), FAK13(N), FAK14(N), FAK33(N), FAK34(N), FAK49(N), FAK50(N), FAK52(N), FAK53(N), FAK54(N), FAK55(R), FAK56(N), FAK59(N), FAK60(N), FAL04(N), FAL05(N), FAM02(N), FAM03(N), FAM04(N), FAM14(N), FAM24(N), FAM25(N), FAM33(N), FAM34(N), FAM44(N), FAM45(N), FAM56(N), FAM57(N), FAM61(N), FAM63(N), FAM64(N), FAM65(N), FAM66(N), FAN05(N), FAQ01(N), FAV08b(R), FAV08c(N), FAV08d(N), FAY01(N), FAZ06(N), FAZ07(N), FAZ08(N), FAZ13(R), FAZ15(N), FBA02(R), FBA03(R), FBA06(N), FBA07(R), FBC01(N), FBC02(N), FBC05(N), FBD01(N), FBD06(N), FBD07(N), FBD08(N), FBE01(R), FBE02(N), FBE04(N), FBE08(R), FBF01(N), FBF03(N), FBH01(N), FBH02(N), FBH06(N), FBI01(N), FBI02(R), FBI06(R), FGB03(N), FGB05(N), FGB07(N)

### sector, operación o modalidad particular (mandatos, transporte, salud, consorcio, divisas, exportación, AIU) sin ejemplo ni fórmula completos (83)

CAJ53(N), CAJ54(N), CAJ55(N), CAJ56(N), CAJ60(N), CAJ64(R), CAM15(N), CAM16(N), CAM17(N), CAM18(N), CAM19(N), CAM30(R), CAM31(N), CAM32(R), CAM35(R), CAM39(N), CAM50(N), CAM53(N), CAM55(R), CAM58(R), CAM60(N), CAZ04(N), CAZ05(N), CAZ17(N), CBA01(R), CBA04(N), CBA05(R), DAJ52(R), DAJ53(R), DAJ54(R), DAJ55(R), DAJ56(N), DAJ60(R), DAJ64(N), DAM15(N), DAM16(N), DAM17(N), DAM18(N), DAM19(N), DAM30(R), DAM31(N), DAM32(R), DAM35(R), DAM39(N), DAM50(N), DAM53(R), DAM55(R), DAM58(R), DAM60(R), DAZ04(N), DAZ05(N), DAZ17(N), DBA01(R), DBA05(R), FAJ52(N), FAJ53(R), FAJ54(R), FAJ55(R), FAJ56(N), FAJ60(R), FAJ64(N), FAM16(N), FAM17(N), FAM18(N), FAM19(R), FAM30(R), FAM31(N), FAM32(R), FAM35(R), FAM38(R), FAM39(N), FAM50(N), FAM55(R), FAM58(R), FAM60(N), FAM62(N), FAZ04(N), FAZ05(N), FBA01(R), FBA04(N), FBA05(R), FBF04(N), FGB06(N)

### depende de datos de la DIAN (RUT, rangos de numeración vigentes, software habilitado, existencia de documentos) (52)

CAB19b(R), CAB24b(R), CAJ05(N), CAJ21(R), CAJ44(R), CAJ57(N), CAL01(N), CAL02(N), CAL03(N), CAL07(N), CAM54(N), CAV03(N), CAX09(R), CAX11(N), DAB24b(R), DAJ05(N), DAJ21(R), DAJ44(R), DAJ57(N), DAL01(N), DAL02(N), DAL03(N), DAM54(N), DAV03(N), DAX09(R), DAX11(N), FAB05b(R), FAB07b(R), FAB08b(R), FAB11b(R), FAB12b(R), FAB19b(R), FAB24b(R), FAJ05(N), FAJ21(R), FAJ43b(R), FAJ44a(R), FAJ44b(R), FAJ57(N), FAL01(N), FAL02(N), FAL03(N), FAL07(N), FAM54(R), FAV03(N), FAX09(R), FAX11(N), FBH03(N), FBH04(R), FBI03(R), FBI04(R), RUT01(R)

### tabla fuera del anexo: el numeral 13 con las listas de códigos está en la caja de herramientas de la DIAN (xlsx), no en el PDF 1.9 (29)

CAM14(N), CAM29(N), CAM49(N), CAN03a(R), CAN05(N), CAS10(N), CAZ13(R), CAZ18(N), CBC03(N), DAL07(N), DAM14(N), DAM29(N), DAM49(N), DAN03a(R), DAN05(N), DAS10(N), DAZ13(N), DBD03(N), DBD04(N), FAK64(R), FAM29(N), FAM49(N), FAS10(R), FBC03(N), FBF02(N), FBH05(N), FBI05(N), FGB02(N), FGB04(N)

### ambigua: la tabla la marca como rechazo, el campo es 0..1 y el mensaje habla de otro grupo (PartyLegalEntity) (3)

CAJ49(R), DAJ49(R), FAJ49(R)

### ambigua: el texto dice «Notificación» y la tabla «Rechazo», y depende de condiciones del adquirente (3)

CAK19(R), DAK19(R), FAK19(R)

### ambigua: la tabla la marca como rechazo y el campo es 0..1 (el adquirente sin correo ni teléfono no tiene contacto) (3)

CAK51(R), DAK51(R), FAK51(R)

### ambigua: el texto citado es el de la numeración de líneas, no el de los cargos globales (3)

CAQ02(N), DAQ02(N), FAQ02(R)

### ambigua: el texto mezcla rechazo y notificación y dos bases distintas (3)

CAQ09(N), DAQ09(N), FAQ09(R)

### tabla fuera del anexo (13.1.3 tipos de documento) (2)

CAD12b(R), FAD12b(R)

### depende de los períodos de contingencia que declara la DIAN (1)

CTG01(R)

### depende de datos de la DIAN (autorizaciones de numeración del emisor) (1)

FAD05e(R)

### tabla fuera del anexo (tipo de operación 11 y 13.3.13 mandatos) (1)

FAV08a(R)

## Mensajes degradados en rules.json

67 reglas de este alcance tienen el mensaje con letras separadas por la extracción del PDF (por ejemplo `DAJ08`). El simulador los devuelve tal cual están en `rules.json`; hay que mejorar `tools/extract_annex.py` (extracción por celda) para citarlos verbatim.

CAB03, CAB29, CAD04, CAD08, CAU14, CAV04a, CAX01, CAZ06, CAZ07, CAZ18, CBE02, CBE07, CBE09, DAB19b, DAB24a, DAB24b, DAB27a, DAB27b, DAB31, DAD07, DAD16, DAE02, DAE03, DAE04, DAE05, DAJ02b, DAJ03, DAJ08, DAJ17, DAJ32, DAJ53, DAJ56, DAK02, DAK03, DAK05, DAK16, DAK28, DAK30, DAK48, DAM06, DAM25, DAM36, DAM41, DAM47, DAQ05, DAQ08, DAQ10, DAR02, DAR03, DAS03, DAS11, DAS12, DAV04a, DAV04b, DAX14, DAZ06, DAZ07, DBA04, FAW05, FAX01, FAX14, FAY01, FAZ06, FAZ09, FAZ11, FBA07, FBF03
