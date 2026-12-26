# ADR 0002 · Identidad comercial del producto

**Estado** Aceptada

## Contexto

Grafías como PINA y PIÑA o SUPER CHOLA y SUPERCHOLA generaban series separadas. Una coincidencia aproximada sin revisión puede confundir variedades o tamaños.

## Decisión

Aplicar [equivalencias explícitas](../../src/enso_g3_enso_data_clean/medallion/gold/domain/products.py) antes de deduplicar y promediar cotizaciones. Normalizar mayúsculas, espacios, guiones y tildes, conservando la Ñ. Mantener calificativos salvo las excepciones aprobadas. Guardar el nombre único en `dom_dim_product` y referenciarlo mediante `product_id`.

## Consecuencias

Tool conserva la grafía publicada. Los agregados de series que convergen se reconstruyen desde las observaciones de origen. Los cambios de identidad requieren revisar la cobertura y volver a entrenar los modelos afectados. La API acepta las equivalencias registradas.
