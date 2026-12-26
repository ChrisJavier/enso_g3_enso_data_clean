# ADR 0003 · Catálogo de empaques

**Estado** Aceptada y ampliada por el [ADR 0004](0004-conversiones.md)

## Contexto

CAJAS y CAJA, GAVETAS y GAVETA, UNITARIO y UNIDAD se contabilizaban en grupos separados. Algunos precios por kg omitían la presentación física.

## Decisión

Normalizar las etiquetas en la entrada a Domain y resolverlas mediante `dom_dim_packaging`. El precio mantiene `packaging_id`. Identificar la ausencia de empaque como SIN ESPECIFICAR y conservar el dato original en Tool.

## Consecuencias

El consumidor consulta el nombre en `dom_market_prices_detail`. La primera versión identificaba cada presentación únicamente por nombre. El análisis de pesos reveló que, incluso dentro del mismo mercado, un saco puede venderse con varias cantidades. El ADR 0004 amplía la clave de presentación.
