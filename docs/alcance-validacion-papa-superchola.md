# Alcance de la validación piloto de Papa superchola

El piloto evalúa el pronóstico mensual del precio mayorista de Papa superchola en Quito y Guayaquil. Esta etapa cubre la verificación de los precios atípicos y la definición del protocolo de comparación para los modelos que usan el historial de precios.

## Series y objetivo

Se evalúa cada ciudad por separado. Ambas series usan la fuente `SIPA`, el tipo de mercado `MAYORISTA`, el producto `Papa superchola` y la presentación `QUINTAL` de 100 `LIBRA`. La variable objetivo es `avg_price_usd_per_kg`, en USD/kg. El horizonte es de un mes. Los filtros completos están en [la configuración de modelos](../config/modeling.ini).

| Ciudad | Mercado SIPA | Código de cantón |
|---|---|---|
| Quito | QUITO MMQ-EP | `1701` |
| Guayaquil | GUAYAQUIL - TTV | `0901` |

## Verificación de los precios atípicos

Para cada serie y mes se calcularon los cuartiles Q1 y Q3 sobre los 24 meses calendario anteriores, con un mínimo de 12 meses observados. Con un rango intercuartílico positivo (RIC = Q3 − Q1), se marcó como bajo todo precio inferior a Q1 − 1,5 × RIC y como alto todo precio superior a Q3 + 1,5 × RIC.

Los seis casos señalados coinciden con la hoja `Precios Mercados12-26` del archivo SIPA importado. Se contrastaron mes, mercado, producto, presentación y ambos precios, con la precisión de tres decimales de la capa Domain. Las filas corresponden a la versión local del [libro de SIPA](../data/raw/src/sipa/xls_sipa_price.xlsx). Su dirección de descarga figura en [la configuración de la fuente](../config/sipa.ini).

| Mercado | Periodo | Fila de Excel | USD/quintal | USD/kg | Señal |
|---|---|---:|---:|---:|---|
| Guayaquil | 2014-10 | 7855 | 32,804 | 0,716 | Alto |
| Guayaquil | 2014-11 | 8023 | 33,092 | 0,725 | Alto |
| Guayaquil | 2017-06 | 13063 | 15,308 | 0,334 | Bajo |
| Guayaquil | 2019-10 | 19860 | 36,476 | 0,800 | Alto |
| Quito | 2019-10 | 19938 | 27,962 | 0,610 | Alto |
| Guayaquil | 2021-12 | 31473 | 30,402 | 0,664 | Alto |

**Decisión:** conservar los seis precios originales y sus marcas de revisión. La comprobación acredita que la base reproduce los valores de SIPA. En octubre de 2019, el límite superior fue de 0,6065 USD/kg en Quito y 0,6545 USD/kg en Guayaquil.

## Protocolo de comparación

1. **Validación cronológica.** Recorrer los meses objetivo de noviembre de 2022 a octubre de 2024. Para pronosticar cada mes, usar únicamente las observaciones disponibles hasta el mes anterior.
2. **Referencias y modelos.** Comparar el último precio observado y el precio del mismo mes del año anterior con Random Forest y XGBoost. El último precio observado es la referencia principal.
3. **Meses comparables.** Usar el mismo conjunto de meses para todos los métodos dentro de cada ciudad. Se requiere precio real del mes objetivo, historial para ambas referencias y las variables temporales del modelo, y al menos 24 ejemplos de entrenamiento utilizables.
4. **Métricas.** Usar el MAE en USD/kg como criterio principal. Reportar por ciudad el RMSE en USD/kg, el MASE y la cantidad de meses evaluados. Para el MASE, calcular en cada corte la media de las diferencias absolutas entre precios separados por 12 meses, usando solo el historial disponible en ese corte.
5. **Evaluación final.** Reservar noviembre de 2024 a octubre de 2026 para evaluar una vez la configuración elegida. La selección de parámetros y las decisiones sobre el tratamiento de extremos se realizan con los meses previos.

| Ciudad | Meses previstos para validación | Meses comparables |
|---|---:|---:|
| Quito | 24 | 17 |
| Guayaquil | 24 | 24 |

En Quito falta el precio de octubre de 2022. Ese hueco afecta la ventana histórica de seis meses para los pronósticos de noviembre de 2022 a abril de 2023, y la referencia estacional para octubre de 2023. Son siete meses objetivo distintos. Guayaquil dispone de los datos necesarios para los 24 cortes.

## Selección provisional con precios SIPA

Para ambas ciudades se eligió `ultimo_precio`: al cerrar el mes, se utiliza su precio observado como pronóstico del mes siguiente. El método carece de hiperparámetros de entrenamiento. En la validación, el MAE del último precio fue inferior al de la mejor configuración ensayada de cada familia.

| Ciudad | MAE último precio | MAE mejor Random Forest | MAE mejor XGBoost |
|---|---:|---:|---:|
| Quito | 0,04541 | 0,06516 | 0,06327 |
| Guayaquil | 0,06117 | 0,06706 | 0,06814 |

Todos los MAE se expresan en USD/kg. Entre las configuraciones de Random Forest probadas, el menor MAE correspondió a profundidad 3 y mínimo de 5 observaciones por hoja en Quito, y a profundidad 5 y mínimo de 3 en Guayaquil, con 100 árboles. Para XGBoost fueron profundidad 2 y 30 árboles en ambas ciudades. Se usó semilla 42.

| Evaluación final del último precio | Meses | MAE (USD/kg) | RMSE (USD/kg) | MASE |
|---|---:|---:|---:|---:|
| Quito | 24 | 0,06017 | 0,08141 | 0,42707 |
| Guayaquil | 21 | 0,07819 | 0,09880 | 0,55014 |

En Guayaquil, la ausencia del precio de agosto de 2026 excluye agosto, septiembre y octubre según el protocolo común. Para reproducir ambas etapas desde la raíz, ejecutar `enso-model --profile pilot`. Para una sola ciudad, añadir `--series quito` o `--series guayaquil`. El JSON identifica el modelo configurado por serie, los cortes omitidos, los pronósticos y las métricas recalculadas.

### Prueba exploratoria con ENSO y revisión pendiente

La comparación retrospectiva en memoria con Niño 1+2 y Niño 3.4 de NOAA usó un subconjunto con cobertura climática. En la evaluación final, el MAE del último precio fue 0,06167 en Quito (21 meses) y 0,08200 en Guayaquil (18 meses). Incorporar ENSO redujo ligeramente el MAE de ambos modelos de árboles en Quito y lo aumentó en Guayaquil. Estos resultados proceden de los boletines archivados y su disponibilidad estimada al cierre del mes de modificación. El perfil `pilot` reproduce la evaluación basada en precios SIPA.

Quedan cuatro fuentes por procesar. Cuando se integren, se revisarán la cobertura, las fechas de disponibilidad y la selección por ciudad usando los mismos meses para todos los métodos que se comparen.
