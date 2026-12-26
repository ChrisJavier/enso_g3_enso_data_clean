# Decisiones de arquitectura de Domain

Estos cinco ADR registran cómo se pasa de las etiquetas originales de Tool a las series de precios de Oro. El orden refleja las dependencias entre decisiones.

| ADR | Decisión | Estado |
|---|---|---|
| [0001](0001-mercados.md) | Identificar mercados dentro de su provincia | Aceptada |
| [0002](0002-productos.md) | Unificar productos antes del promedio mensual | Aceptada |
| [0003](0003-empaques.md) | Separar los empaques de los precios | Aceptada, ampliada por 0004 |
| [0004](0004-conversiones.md) | Registrar presentaciones y equivalencias en la dimensión de empaques | Aceptada |
| [0005](0005-recuperacion-pesos.md) | Recuperar pesos con evidencia disponible hasta cada mes | Aceptada |

Las reglas se ejecutan en el [pipeline](../../src/enso_g3_enso_data_clean/medallion/pipeline.py). Para validar una construcción completa, usa una ruta libre con `enso-clean --new-database data/db/validacion/prueba.sqlite`. Compara las tablas Tool, los precios por fuente y el resultado de `PRAGMA foreign_key_check` con la versión anterior.
