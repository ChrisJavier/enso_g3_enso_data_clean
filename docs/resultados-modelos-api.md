# Resultados de los modelos de predicción de la API

**Corte de octubre de 2026, objetivo noviembre de 2026.** El registro contiene
12 estimadores sin ENSO para Papa superchola mayorista (quintal de 100 libras):
un Random Forest y un XGBoost por mercado. Ambos usan 100 árboles, semilla 42
y siete variables de precios y estacionalidad. Los cuatro insumos climáticos
de la variante con ENSO requieren historial mensual de Niño 1+2 y Niño 3.4
con disponibilidad fechada. El registro real tiene cero estimadores climáticos
para este corte. La API devuelve `409 model_not_available_for_cutoff` al consultarlos.

## Entrenamiento y pronósticos del corte

Las filas utilizables son los meses con precio objetivo y con todas las variables
construibles desde el mes anterior. Se verificaron los precios consultando la ruta
`GET /api/v1/predictions/without-enso` con ambos algoritmos. Los importes se expresan en USD/kg.

| Provincia y mercado | Provincia / cantón INEC | Meses observados | Filas utilizables por algoritmo | Pronóstico RF | Pronóstico XGBoost |
|---|---|---:|---:|---:|---:|
| Pichincha · Quito | 17 / 1701 | 177 | 165 | 0,561 | 0,537 |
| Azuay · Cuenca | 01 / 0101 | 175 | 163 | 0,598 | 0,551 |
| Guayas · Guayaquil | 09 / 0901 | 173 | 158 | — | — |
| Chimborazo · Riobamba | 06 / 0601 | 124 | 106 | 0,530 | 0,455 |
| Imbabura · Ibarra | 10 / 1001 | 98 | 86 | 0,542 | 0,564 |
| Tungurahua · Ambato | 18 / 1801 | 124 | 106 | 0,553 | 0,569 |

En Guayaquil los dos estimadores están entrenados. La ausencia de agosto de 2026 impide
construir la ventana de seis meses para noviembre. Ambas consultas devuelven
`409 insufficient_history`.

## Evaluación retrospectiva a un mes

Se reprodujo la configuración del registro para cada corte mensual entre
noviembre de 2024 y octubre de 2026. Cada algoritmo se ajustó usando únicamente
los precios disponibles hasta el origen. El último precio local se evaluó en
los mismos meses mediante el protocolo de cortes comparables del piloto. El MAE
y el RMSE están en USD/kg. El MASE usa una escala estacional de 12 meses calculada
en el historial anterior a cada pronóstico. Estos resultados corresponden a
los estimadores locales de la API. El bosque compartido tiene una evaluación propia.

| Mercado | Meses evaluados | MAE último precio | MAE RF | MAE XGBoost | RMSE RF | RMSE XGBoost | MASE RF | MASE XGBoost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Quito | 24 | 0,06017 | 0,06206 | 0,06666 | 0,07549 | 0,07973 | 0,44010 | 0,47244 |
| Cuenca | 24 | 0,05887 | 0,05469 | 0,05945 | 0,06949 | 0,07805 | 0,37594 | 0,40751 |
| Guayaquil | 21 | 0,07819 | 0,07759 | 0,07903 | 0,09399 | 0,09450 | 0,54546 | 0,55550 |
| Riobamba | 24 | 0,04796 | 0,04189 | 0,04744 | 0,05406 | 0,05875 | 0,29357 | 0,33047 |
| Ibarra | 24 | 0,05125 | 0,05221 | 0,06490 | 0,06836 | 0,08225 | 0,30227 | 0,37523 |
| Ambato | 24 | 0,06879 | 0,06480 | 0,07418 | 0,07855 | 0,08774 | 0,41123 | 0,47025 |

Random Forest tuvo menor MAE que XGBoost en los seis mercados y mejoró el último
precio local en cuatro. La comparación con las cuatro fuentes pendientes requerirá
volver a evaluar la cobertura y los errores por mercado.
