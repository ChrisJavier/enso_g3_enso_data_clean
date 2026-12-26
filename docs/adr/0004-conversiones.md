# ADR 0004 · Cantidad y conversión dentro de la presentación

**Estado** Aceptada

## Contexto

Los empaques pueden contener un peso explícito, una aproximación o un número de unidades. Una equivalencia fija por tipo de envase ocultaría diferencias comerciales.

## Decisión

Conservar en `dom_dim_packaging` la combinación de empaque, cantidad, unidad, conteo, método y marca de aproximación. La dimensión existente resuelve las conversiones. Solo se admiten KG y LIBRA como unidades de masa. El [cálculo](../../src/enso_g3_enso_data_clean/medallion/gold/domain/packaging.py) usa 0,45359237 kg por libra y redondea al final a tres decimales.

El peso declarado tiene prioridad. SACO APROX. 45 LB conserva 45 libras como aproximación. El quintal nominal de 100 libras se aplica únicamente al convenio existente de SIPA PDF. Una cubeta de 30 unidades conserva el conteo sin inferir masa.

## Consecuencias

Dos presentaciones del mismo empaque pueden tener claves distintas. Los consumidores obtienen cantidad, unidad, pesos, conteo y método desde la vista de detalle. El cálculo de masa conserva los precios publicados. El [ADR 0005](0005-recuperacion-pesos.md) trata las ausencias restantes.
