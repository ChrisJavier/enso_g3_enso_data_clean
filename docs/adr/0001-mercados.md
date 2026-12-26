# ADR 0001 · Identidad de los mercados

**Estado** Aceptada

## Contexto

Una provincia puede albergar varios mercados. Las fuentes usan nombres completos, abreviaturas y siglas. Agrupar por texto fragmentaba la serie y asignar un mercado único por provincia mezclaba establecimientos.

## Decisión

Resolver cada etiqueta mediante el [catálogo de mercados](../../src/enso_g3_enso_data_clean/medallion/gold/domain/markets.py). Guardar nombre completo en mayúsculas, siglas y referencia provincial en `dom_dim_market`. Los precios guardan `market_id`. Una etiqueta desconocida requiere revisión. Una cotización provincial sin establecimiento conserva la clave nula.

Por decisión del proyecto, el encabezado «Mercado: Bolivar» de INEC 2014 y la etiqueta «Bolívar-Carchi» de SIPA identifican el mismo mercado. El catálogo geográfico resuelve la provincia de Carchi y el cantón Bolívar para ambas fuentes. Esta regla se aplica únicamente a esa identidad comercial y conserva el mercado de Guaranda en la provincia de Bolívar.

## Consecuencias

El dashboard puede consultar `dom_dim_province.wholesale_market_id` cuando existe un mayorista con más observaciones y sin empate. Esta referencia no se utiliza para completar los precios provinciales. La vista `dom_market_prices_detail` resuelve el nombre para análisis.
