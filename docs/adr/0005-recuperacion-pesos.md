# ADR 0005 · Recuperación temporal y trazable de pesos

**Estado** Aceptada

## Contexto

Completar un peso con información posterior al período observado introduciría información futura en la serie. Además, compartir una etiqueta de empaque no garantiza que dos mercados vendan la misma cantidad. Solo se utilizan las cinco fuentes integradas en el proyecto.

## Decisión

Tras cargar los precios mensuales, [el paso de recuperación](../../src/enso_g3_enso_data_clean/medallion/gold/infrastructure/weight_recovery.py) respeta los pesos existentes y aplica esta secuencia.

1. Para una cotización directa del INEC en USD/kg sin precio por empaque ni presentación, registrar VENTA POR PESO con base 1 KG y método `DIRECT_PRICE_PER_KG`. Esta base representa la unidad cotizada.
2. Buscar observaciones mensuales declaradas del mismo producto, mercado, catálogo geográfico, provincia, cantón y empaque, hasta el mes evaluado inclusive. Excluir pesos aproximados e imputados. Conservar sin completar los conteos sin peso.
3. Probar primero la misma fuente (`HISTORICAL_MATCH`). Si falla, evaluar aparte las demás fuentes (`CROSS_SOURCE_MATCH`). En cada muestra, comparar masas en kg. Exigir al menos 10 observaciones, moda con frecuencia mínima del 90 %, coincidencia con la mediana y coeficiente de variación poblacional máximo del 5 %. Los umbrales se configuran en [sipa.ini](../../config/sipa.ini).
4. Conservar la cantidad y unidad originales de la referencia modal más reciente. Marcar el peso estimado como aproximado. Si ningún grupo cumple los criterios, conservar la ausencia.

## Trazabilidad y límites

La evidencia depende del producto, mercado y mes. Por eso `dom_market_prices` guarda la presentación previa en `source_packaging_id`, las fuentes en `reference_source`, el total de observaciones en `reference_count` y su último mes en `reference_last_month`. El campo `confidence_score` mide la proporción modal entre 0 y 1. No estima la probabilidad de acierto ni la vigencia de la referencia. Para cotizaciones directas queda nulo, con cero referencias.

El proceso reevalúa las imputaciones en cada ejecución y puede retirarlas al cambiar la evidencia. No genera precios por kg, no agrega observaciones de entrenamiento ni incorpora catálogos externos. El corte es mensual y no verifica la fecha de publicación dentro del mes.

## Validación de la carga

De 256 registros sin masa se identificaron 37 cotizaciones directas del INEC y 15 estimaciones para Ambato basadas en SIPA. Quedaron 81 registros con conteo y 123 sin peso. Los cuatro casos de Quito disponían de 6 a 9 referencias al corte. Las tres estimaciones de melón usan 12 observaciones de 2012. No se fijó una edad máxima, por lo que conviene revisar su vigencia antes de calcular nuevos precios.

```sql
SELECT prefix, prod_name, time_id, packaging, quantity, unit_of_measure,
       conversion_method, confidence_score, reference_count,
       reference_source, reference_last_month
FROM dom_market_prices_detail
WHERE source_packaging_id IS NOT NULL
ORDER BY prefix, prod_name, time_id;
```
