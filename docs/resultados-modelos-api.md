# Resultados de los modelos de predicción de la API

## Configuración regularizada del catálogo

Los estimadores del catálogo aprenden el cambio del precio respecto al último precio conocido. El pronóstico suma al último precio el 50 % de la variación estimada. El peso se fijó antes de evaluar el ajuste. Random Forest usa 100 árboles de profundidad máxima 3 y un mínimo de 5 ejemplos por hoja. XGBoost usa 30 árboles de profundidad máxima 2 y una tasa de aprendizaje de 0,05. La media móvil de tres meses se eliminó porque se obtiene directamente de los tres precios que ya recibe el modelo. La configuración se encuentra en `config/modeling.ini`.

### Validación temporal sin ENSO

En cada año se ajustó un modelo por serie con los precios hasta abril. Se mantuvieron los parámetros fijos para pronosticar de mayo a octubre, actualizando los rezagos antes de cada pronóstico mensual. Los tres métodos se compararon en las mismas observaciones. Para comparar entrenamiento y prueba se ponderó el MAE de entrenamiento de cada serie por su número de pronósticos evaluables. Todos los errores se expresan en USD/kg.

| Período de prueba | Series | Pronósticos | Último precio, prueba | RF, entrenamiento | RF, prueba | XGBoost, entrenamiento | XGBoost, prueba |
|---|---:|---:|---:|---:|---:|---:|---:|
| Mayo–octubre de 2025 | 384 | 2.241 | 0,08420 | 0,06624 | 0,07987 | 0,06756 | 0,08040 |
| Mayo–octubre de 2026 | 387 | 1.994 | 0,07543 | 0,06842 | 0,07357 | 0,07049 | 0,07363 |

El período de 2026 también se usó en el diagnóstico original. En esas mismas observaciones, antes del ajuste, el MAE de entrenamiento y prueba fue 0,03013 y 0,08840 para Random Forest, y 0,00062 y 0,10225 para XGBoost. La evaluación de 2025 aporta un contraste temporal adicional. El resultado agregado deja abierta la evaluación por producto y la validación de las variantes con ENSO.

### Elección del método por producto y cantón con reentrenamiento mensual

Para reproducir la comparación desde la raíz, con las dependencias de modelado instaladas:

```sh
python scripts/evaluate_catalog.py --end 202610 --workers 4
```

El comando genera los dos CSV en `data/modeling/evaluation/`. El archivo `comparacion_por_serie.csv` contiene los MAE en USD/kg y los meses ganados por cada método en validación y prueba. Una victoria requiere un error estrictamente menor que el de ambos competidores. El archivo `pronosticos_mensuales.csv` identifica el mercado y la presentación elegidos con la información disponible al cierre del mes anterior. Cada mes se reentrenan los modelos sin ENSO con precios hasta ese cierre y se comparan los tres métodos sobre idénticas observaciones, usando la precisión de tres decimales de la API.

Para el corte de octubre de 2026, la selección usa mayo de 2025 a abril de 2026. Con al menos ocho meses comparables se elige el método con el menor MAE. En empate se prioriza el último precio, seguido de Random Forest. Esa elección se evalúa de mayo a octubre de 2026. El estado `evaluable` requiere, además, cuatro meses comparables en prueba. Estos mínimos son criterios de cobertura. La columna `mejora_mae_prueba` es el MAE del último precio menos el MAE del método elegido. Un valor positivo indica una reducción del error. La elección se utiliza para el análisis y el cliente de la API sigue seleccionando el algoritmo de cada solicitud.

De 646 combinaciones de 101 productos y 23 cantones, 264 alcanzaron ambos mínimos y 382 quedaron con evidencia insuficiente. En las 264 evaluables, la validación eligió Random Forest para 121, XGBoost para 62 y el último precio para 81. La selección mejoró el MAE de prueba en 108 series, lo igualó en 83 y lo empeoró en 73.

| Método en las 264 series evaluables | MAE sobre los mismos 1.582 precios de prueba (USD/kg) |
|---|---:|
| Último precio | 0,07300 |
| Random Forest | 0,07184 |
| XGBoost | 0,07173 |
| Método elegido por serie en validación | 0,07148 |

Cada precio mensual evaluable tiene el mismo peso en estos promedios. El período de prueba ya se examinó durante el diagnóstico de regularización. Queda pendiente contrastar la regla con meses de precios nuevos.

## Piloto original de Papa superchola

**Corte de octubre de 2026, objetivo noviembre de 2026.** El piloto original generó
12 estimadores sin ENSO para Papa superchola mayorista (quintal de 100 libras):
un Random Forest y un XGBoost por mercado. Ambos usan 100 árboles, semilla 42
y siete variables de precios y estacionalidad. Los cuatro insumos climáticos
de la variante con ENSO requieren historial mensual de Niño 1+2 y Niño 3.4
con disponibilidad fechada. El piloto generó cero estimadores climáticos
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
