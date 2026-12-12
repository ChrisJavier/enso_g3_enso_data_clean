# Extracción de los boletines mayoristas del SIPA

**Ejecución del 12 de diciembre de 2026.** Boletines mensuales de enero de 2016 a octubre de 2026. Productos evaluados: limón sutil, papa superchola, arroz pilado natural grano largo y pimiento. Provincias: Azuay, Guayas y Pichincha.

## Resultados

| Indicador | Resultado |
|---|---:|
| PDF cotejados contra los ZIP por ruta y SHA-256 | 130/130 |
| Páginas en Bronce / páginas originales | 534/534 |
| Páginas con lectura nativa / con enriquecimiento OCR | 270 / 264 |
| Filas recuperadas una sola vez en su página y panel | 3204/3204 (100,00 %) |
| Filas completas en las tablas impresas | 3195/3204 (99,72 %) |
| Filas completas con período de tabla compatible con el boletín | 3156/3204 (98,50 %) |
| Menor completitud individual | 91,67 % |
| PDF que alcanzan el 90 % de filas completas | 130/130 |
| PDF que alcanzan el 90 % de filas completas y con período coherente | 126/130 |
| PDF con al menos 90 % de filas y 90 % de precios correctos en la muestra | 128/130 |
| Filas de referencia con producto, ubicación, página y período correctos | 532/540 (98,52 %) |
| Precios numéricos exactos en las filas de referencia | 1033/1048 (98,57 %) |
| Guiones de referencia recuperados en su contexto | 31/32 (96,88 %) |
| Filas de referencia con los dos valores transcritos tal como aparecen en su página | 540/540 (100,00 %) |
| Filas de referencia exactas en contexto y en ambas columnas de precio | 532/540 (98,52 %) |

## Desglose por archivo ZIP

| ZIP | PDF | Páginas | Filas completas / esperadas | Precios exactos en la muestra | PDF que aprueban la muestra |
|---|---:|---:|---:|---:|---:|
| sipa_pdf_16-19.zip | 48 | 206 | 1234/1236 (99,84 %) | 369/376 (98,14 %) | 47/48 |
| sipa_pdf_19-24.zip | 60 | 240 | 1434/1440 (99,58 %) | 456/464 (98,28 %) | 59/60 |
| sipa_pdf_24-26.zip | 22 | 88 | 527/528 (99,81 %) | 208/208 (100,00 %) | 22/22 |

## Cobertura por producto

| Producto | Filas localizadas | Filas completas | Posiciones esperadas |
|---|---:|---:|---:|
| Limón | 801 | 799 | 801 |
| Papa | 801 | 797 | 801 |
| Arroz | 801 | 798 | 801 |
| Pimiento | 801 | 801 | 801 |

## Qué se midió

La ejecución del pipeline reutilizó los 130 PDF registrados, completó el OCR de las 116 páginas pendientes y terminó correctamente. La captura de Bronce se cotejó con las páginas originales, incluidas la numeración, el texto nativo y las coordenadas. Las tablas de imagen se leyeron con OCR en español. Se conservan tanto el PDF de origen como la lectura inicial de las celdas que requirieron una segunda lectura.

Se verificaron 267 boletines quincenales impresos. Cada boletín aporta cuatro productos en tres paneles provinciales, con dos columnas de precio por fila. El denominador físico es 3.204 filas y 6.408 posiciones de precio. Abril de 2016 contiene reimpresiones que aportan 84 filas. Al contar una sola observación por período, provincia y producto, el catálogo esperado comprende 3.120 observaciones.

Una fila completa exige una única coincidencia en su posición, una presentación y dos celdas legibles como importe a dos decimales o como guion impreso, sin una discrepancia numérica pendiente. Los guiones expresan ausencia de cotización. La coherencia entre el encabezado de la tabla y el mes o la quincena de portada se mide por separado.

La referencia visual cubre los cuatro productos de Azuay en el primer boletín impreso de 129 PDF. En octubre de 2026 cubre las dos quincenas y las tres provincias. La muestra es dirigida. Su exactitud describe esas celdas; la cobertura estructural se midió en las 3.204 posiciones. La exactitud de presentaciones, gráficos, comentarios y demás productos carece de una verificación exhaustiva.

## Control adicional en Guayas y Pichincha

Se seleccionó una fila por PDF en el segundo boletín impreso, balanceando las ocho combinaciones de provincia y producto por bloques de ocho documentos (semilla 731014). La referencia se transcribió directamente de los PDF. Incluye 65 observaciones por provincia. En total, 129 filas amplían el control anterior y una coincide con su referencia de octubre de 2026.

Coincidieron 130/130 (100,00 %) pares completos, 241/241 (100,00 %) precios numéricos y 19/19 (100,00 %) guiones en su posición impresa.

## Archivos que requieren atención

Se incluyen los archivos que quedan por debajo del 90 % en completitud, coherencia del período, control de muestra o filas de muestra exactas en ambas columnas.

| PDF | Filas completas | Completas con período coherente | Filas exactas en la muestra | Precios exactos en la muestra |
|---|---:|---:|---:|---:|
| 2017 · 11_noviembre.pdf | 24/24 | 12/24 | 0/4 | 0/7 |
| 2020 · 04_abril.pdf | 24/24 | 12/24 | 0/4 | 0/8 |
| 2024 · 05_mayo.pdf | 24/24 | 21/24 | 4/4 | 8/8 |
| 2025 · 10_octubre.pdf | 24/24 | 12/24 | 4/4 | 8/8 |

Hay 39 filas con desacuerdo de período, 3 con formato de precio pendiente y 6 con lecturas numéricas pendientes de conciliación. Estos grupos pueden solaparse. Las filas conservan sus fuentes y marcas de revisión.

En noviembre de 2017 la portada indica segunda quincena y la columna impresa indica Q1. En abril de 2020 hay tablas de febrero/marzo en el boletín de segunda quincena. En mayo de 2024 y octubre de 2025 hay tablas del mes anterior en boletines de primera quincena. Cada fila conserva el período del boletín y los rótulos impresos.

## Control adicional sobre otros productos

El piloto genérico contrasta las primeras cinco filas de tres paneles de la primera página en seis PDF. En esa muestra obtuvo 86/90 (95,56 %) filas y 164/178 (92,13 %) precios exactos. Aprobaron ambos mínimos 4 de 6 archivos. El control genérico de los otros 124 carece de referencia.

## Verificación de las lecturas dudosas

Durante la revisión se cotejaron visualmente 14 celdas señaladas por formato o discrepancia. En la salida automática final, 7 de estas 14 coinciden con el impreso. Este control dirigido se conserva por separado de las métricas generales. [Conciliación por celda](../data/raw/interim/sipa_pdf/conciliacion_final.csv)

## Archivos de la ejecución

- [Resultados individuales de los 130 PDF](reporte-extraccion-sipa-pdf.csv)
- [Diferencias frente a los valores de referencia](../data/raw/interim/sipa_pdf/cobertura_productos.json)
- [Filas extraídas con su procedencia](../data/raw/interim/sipa_pdf/productos_prioritarios.jsonl)
- [Control genérico por boletín](../data/raw/interim/sipa_pdf/calidad.json)
