# enso_g3_enso_data_clean

El proyecto prepara datos de precios y clima mediante una arquitectura medallón,
entrena modelos a partir de Oro y expone predicciones mediante un paquete Flask
separado. La base SQLite y los archivos de modelos conectan esos procesos.

El [registro de decisiones de arquitectura](docs/adr/README.md) documenta mercados,
productos, empaques, conversiones y recuperación temporal de pesos.

## Publicar la API en Render

Para actualizar el servicio local después de regenerar la SQLite, ejecuta desde la raíz con las dependencias de `.[api]` instaladas y reinicia Flask con el código actualizado.

```cmd
python scripts/prepare_render.py --local
enso-api run
```

El modo local lee la ruta de `config/modeling.ini`. El catálogo y las predicciones correctas devuelven la cabecera `X-Database-SHA256`. Compara su valor con la huella del archivo publicado para comprobar qué versión utiliza cada entorno. Al cambiar la base, vuelve a preparar los cortes que quieras consultar. Los modelos anteriores quedan aislados y la API responde 409 si falta el modelo de la nueva versión.

Para el dashboard, `dom_dim_time` incluye los 240 meses posteriores al último mes con un precio observado. El horizonte se configura en `[calendar] forecast_years` de `config/sipa.ini` y avanza al cargar nuevos precios. Los modelos toman sus observaciones de `dom_market_prices` y mantienen su horizonte de pronóstico mensual.

`GET /api/v1/products` lista todos los productos de la tabla Oro `dom_market_prices`. Usa el nombre devuelto en el parámetro `product` de predicción. El entrenamiento recorre las combinaciones de cantón y producto observadas. Si hay varios mercados o presentaciones, elige la serie con el precio positivo más reciente hasta el corte y, en caso de empate, la que cubra más meses. La respuesta indica el mercado seleccionado y expresa el precio en USD/kg. La disponibilidad depende del historial de cada serie y variante.

1. Sube a GitHub la rama con `render.yaml`, `scripts/prepare_render.py`, la configuración y el código del servicio y de entrenamiento.
2. En el panel de Render, selecciona **New → Blueprint**, conecta el repositorio, elige esa rama y aplica el Blueprint. El servicio `enso-predicciones` usa el plan gratuito.
3. Cuando el despliegue indique **Live**, abre `/healthz` en la URL asignada. Debe responder `{"status":"ok"}`.

En cada build, Render descarga la base de GitHub Releases y verifica su SHA-256. Examina los meses observados desde el más reciente y prepara el primer corte que permite entrenar y pronosticar el mes siguiente para alguna serie sin ENSO. Antes de arrancar Gunicorn, exige una predicción HTTP válida para ese corte. El log indica la fecha objetivo, el cantón y el producto que puedes consultar en `GET /api/v1/predictions/without-enso`. La variante con ENSO requiere historial climático suficiente. La API devuelve HTTP 409 cuando falta el modelo para el corte solicitado.

Para usar una nueva publicación de la base, inicia un nuevo despliegue después de que termine el flujo de GitHub Actions. Para fijar una publicación concreta, cambia `DATABASE_RELEASE_URL` en el Blueprint a la ruta `https://github.com/ChrisJavier/enso_g3_enso_data_clean/releases/download/<tag>`.

## Estructura

```text
src/
├── enso_g3_enso_data_clean/
│   ├── medallion/
│   │   ├── pipeline.py                 # Orquesta SIPA, INEC y NOAA
│   │   ├── bronze/                     # Entidades de archivo y registro; adaptadores de fuentes y SQLite
│   │   ├── silver/infrastructure/       # Proyección por fuente en tablas tool_*
│   │   ├── gold/
│   │   │   ├── domain/                 # Precios, geografía y reglas ENSO
│   │   │   ├── application/            # Normalización y diagnóstico de precios
│   │   │   ├── infrastructure/         # Hechos, dimensiones y lectura analítica
│   │   │   └── preprocessing/          # Perfilado, limpieza y atípicos
│   │   └── interfaces/                 # CLI de perfilado y limpieza analítica
│   ├── domain/                         # Series, predictores y referencias de pronóstico
│   ├── application/                    # Puertos, entrenamiento y evaluación
│   ├── infrastructure/modeling/        # Regresores, SQLite y persistencia de modelos
│   └── interfaces/                     # CLI del modelado y entradas de compatibilidad
└── enso_prediction_service/
    ├── api.py                          # Rutas Flask y respuestas HTTP
    ├── predictions.py                  # Validación de la solicitud e inferencia
    └── prediction_registry.py          # Preparación y carga de modelos por corte
```

## Flujo y dependencias

| Etapa | Entrada | Salida |
|---|---|---|
| Bronce (raw) | Archivos originales SIPA, INEC y NOAA | Metadatos y registros en `raw_files` y `raw_records` |
| Plata (tool) | Registros de Bronce | Tablas por fuente `tool_*` |
| Oro (domain) | Tablas de Plata y catálogos | `dom_market_prices`, dimensiones `dom_dim_*` y vista de detalle |
| Preparación analítica | Precios y dimensiones de Oro | CSV de precios, atípicos e informe de calidad |
| Modelado | Series de Oro | Modelos y métricas por corte |
| Servicio Flask | Modelos guardados e histórico de Oro en modo lectura | Predicciones HTTP |

`enso-clean` construye el medallón. `enso-profile` y `enso-clean-prices`
leen Oro para preparar los datos analíticos. Las reglas de calidad están
separadas de las consultas SQLite. El servicio se ejecuta con el extra
opcional `api`; el pipeline de datos se puede instalar y ejecutar por separado.

## Convenciones para los datos

- Mantener `data/raw/` inmutable; cada ejecución debe producir salidas en
  `interim/` o `processed/`.
- Los datos de ejecución, las credenciales y la configuración local quedan
  fuera de Git. El catálogo público del INEC se fija como insumo de referencia
  en `config/reference/`.
- Escribir pruebas unitarias para las reglas y casos de uso, e integración para
  los adaptadores. Usar datos pequeños y sintéticos en las pruebas.

## Desarrollo

El paquete usa el layout `src`. Instálalo en modo editable para importarlo desde
el entorno local:

```bash
python -m pip install -e .
```

Para añadir una fuente, ubica sus adaptadores de ingesta en Bronce, su tabla
por fuente en Plata y sus reglas de normalización e integración en Oro.

## Orquestador

En SQLite, `dom_market_prices` referencia las dimensiones de tiempo, provincia
y cantón mediante claves foráneas. La vista `dom_market_prices_detail` expone el
año, el mes y los nombres de ubicación para consultas.

El punto de entrada es `enso_g3_enso_data_clean.medallion.pipeline`. Registra en la lista
`steps` de `main()` las funciones de los casos de uso que deban ejecutarse y
colócalas en el orden requerido. Cada paso debe ser una función sin argumentos;
los casos de uso pueden coordinarse con sus puertos para acceder a archivos o
servicios.

Después de instalar el paquete en modo editable, ejecuta el orquestador con:

```bash
enso-clean
```

También se puede ejecutar como módulo:

```bash
python -m enso_g3_enso_data_clean.medallion.pipeline
```

## Modelado de precios

El flujo de datos se ejecuta con `enso-clean` y publica la base de Oro.
`enso-model` consume esa base en modo de solo lectura, incluida una copia
descargada de GitHub Releases mediante `--database`.

- `domain/forecasting.py` define la identidad de una serie comercial, el corte
  del pronóstico y los dos modelos de referencia.
- `application/ports/forecasting.py` define los contratos para datos y modelos.
- `application/use_cases/modeling/training/` entrena cada regresor en su corte.
- `application/use_cases/modeling/evaluation/` prueba los modelos sobre los
  mismos meses y calcula sus métricas.
- `domain/forecast_features.py` construye rezagos, medias móviles, estacionalidad
  y variables climáticas disponibles al cierre del corte.
- `infrastructure/modeling/sqlite.py` lee Oro en modo de solo lectura y
  `infrastructure/modeling/creation/` crea referencias y regresores.
  `interfaces/modeling.py` conecta esos componentes con `config/modeling.ini`.

En `config/modeling.ini`, `[profiles]` indica qué modelos ejecuta cada perfil.
Cada sección `[model:<nombre>]` define el algoritmo y, para Random Forest y
XGBoost, su propia semilla y cantidad de árboles.

Las reglas de tratamiento de datos del modelo se organizan en
`medallion/gold/preprocessing/`: `profiling/` para diagnóstico,
`cleaning/` para limpieza y faltantes, y `outliers/` para valores atípicos.

Para diagnosticar la base de Oro con pandas:

```cmd
python -m pip install -e ".[analysis]"
enso-profile
```

El diagnóstico reúne precios, tiempo, provincia, cantón y el índice de
`config/enso.ini` en un DataFrame con una fila por precio. La dimensión de
parroquias se resume por cantón. El comando muestra cobertura, nulos,
duplicados y distribución de precios en JSON.

La versión del anteproyecto del Grupo 3 plantea Random Forest y XGBoost para
precios mayoristas de papa, arroz, pimiento y limón. El objetivo es el precio
publicado en USD/kg. El piloto configura papa Superchola en Quito y Guayaquil,
quintal de 100 libras, con horizonte de un mes y hasta 24 meses de prueba.
Las demás series pueden declararse en `config/modeling.ini` por mercado,
producto y presentación.

El backtest reporta MAE, RMSE y MASE. La escala del MASE se calcula con
diferencias estacionales de 12 meses conocidas en cada corte. Los cortes se
hacen al cerrar el mes de origen y los precios se consideran observados en
su mes. La comparación con y sin ENSO usa los mismos registros de
entrenamiento y los mismos cortes de evaluación.

```cmd
python -m pip install -e ".[modeling]"
enso-model --profile baseline
enso-model --profile pilot
enso-model --profile without-enso --series quito
enso-model --profile paired
```

La salida JSON incluye los pronósticos por período y las métricas por modelo.
El perfil `pilot` reproduce por ciudad la decisión provisional de SIPA y sus
cortes fijos de validación y prueba. Consulta el [alcance y los resultados](docs/alcance-validacion-papa-superchola.md).

Para ajustar los modelos al histórico disponible y consultar el pronóstico del
mes siguiente desde CMD, ejecuta los siguientes comandos desde la raíz.

```cmd
python -m pip install -e ".[modeling]"
enso-fit train
enso-fit predict
```

Los archivos se guardan en `model/ultimo_precio/`, `model/random_forest/` y
`model/xgboost/`. Cada carpeta contiene `quito.pkl` y `guayaquil.pkl`.
Ambos comandos aceptan
`--series quito` o `--series guayaquil`. La consulta carga el archivo creado
por el entrenamiento en el mismo entorno de Python. Si se actualizan los
precios en SQLite, vuelve a ejecutar `enso-fit train` para actualizar el corte.
La salida identifica el mes de origen, el objetivo, el modelo seleccionado y
los pronósticos disponibles en USD/kg. Un hueco en la ventana de precios
puede dejar los pronósticos de los árboles en `null` aun con el modelo ajustado.

### Modelo compartido entre mercados

El Random Forest compartido usa precios SIPA de Papa superchola en los seis
mercados de `[shared_markets]` en `config/modeling.ini`. Cada predicción
corresponde al mercado de referencia de su provincia. El entrenamiento combina
rezagos y medias locales, estacionalidad e indicadores de mercado. Para cada
corte de evaluación usa únicamente etiquetas de meses anteriores en todos los
mercados. El informe compara el bosque y el último precio local en los mismos
meses mediante MAE, RMSE y MASE. El ajuste final usa todo el historial y se
guarda en `model/random_forest/mercados_compartidos.pkl`.

```cmd
python -m pip install -e ".[modeling]"
enso-shared train
enso-shared report
enso-shared predict
```

### Contrato de la API de predicción

El [contrato OpenAPI del servicio Flask](docs/openapi.json) incluye la comprobación de estado, el catálogo y tres operaciones de predicción.

| Método y ruta | Selección de variante |
|---|---|
| `GET /api/v1/products` | Devuelve los productos de la base, sin parámetros. |
| `GET /api/v1/predictions/without-enso` | Precios históricos del mercado. La ruta rechaza el parámetro `enso`. |
| `GET /api/v1/predictions/with-enso` | Precios y clima. Requiere `enso` como objeto JSON codificado en la consulta. |
| `POST /api/v1/predictions` | Selección por presencia de `enso` en el cuerpo JSON. |

Las tres operaciones de predicción requieren la fecha del mes objetivo, los códigos INEC
de provincia y cantón como texto y el nombre canónico del producto.
`algorithm` admite `random_forest` (predeterminado) o `xgboost`.
Los GET reciben los campos en la URL. Ejemplo de cuerpo para el POST:

```json
{
  "target_date": "2026-11-01",
  "province_code": "17",
  "canton_code": "1701",
  "product": "Papa superchola",
  "algorithm": "random_forest"
}
```

Omitir `enso` selecciona la variante `without_enso`. Para consultar
`with_enso`, añade el siguiente campo al mismo cuerpo. Los números y fechas
de publicación de este ejemplo son ilustrativos.

```json
{
  "enso": {
    "lag_1": {"month": "2026-09", "nino_1_2_c": 0.4, "nino_3_4_c": 0.2, "available_on": "2026-10-15"},
    "lag_2": {"month": "2026-08", "nino_1_2_c": 0.3, "nino_3_4_c": 0.1, "available_on": "2026-09-15"}
  }
}
```

Para noviembre, el origen es el cierre de octubre. Una consulta histórica
requiere una versión entrenada con datos admisibles en ese corte. La respuesta
identifica el mes de entrenamiento, el mercado, el algoritmo y la variante,
y devuelve el precio pronosticado junto al observado si ya se conoce.
El servicio debe rechazar los datos ENSO incompletos o posteriores al corte
con `422`. Si falta una versión válida para la fecha y variante pedidas,
corresponde `409 model_not_available_for_cutoff`.

### Consulta mediante GET en Flask

Desde CMD en la raíz del proyecto, instala el extra de API, prepara el mes
objetivo y ejecuta Flask.

```cmd
python -m pip install -e ".[api]"
enso-api-models --target-date 2026-11-01
enso-api run
```

En otra ventana de CMD, consulta cualquiera de las variantes:

```cmd
curl.exe -G "http://127.0.0.1:5000/api/v1/predictions/without-enso" --data-urlencode "target_date=2026-11-01" --data-urlencode "province_code=17" --data-urlencode "canton_code=1701" --data-urlencode "product=Papa superchola" --data-urlencode "algorithm=random_forest"
curl.exe -G "http://127.0.0.1:5000/api/v1/predictions/with-enso" --data-urlencode "target_date=2026-11-01" --data-urlencode "province_code=17" --data-urlencode "canton_code=1701" --data-urlencode "product=Papa superchola" --data-urlencode "algorithm=random_forest" --data-urlencode "enso@enso.json"
```

Para el segundo ejemplo, `enso.json` contiene directamente el objeto con
`lag_1` y `lag_2`. La consulta GET selecciona la variante según la ruta.
El POST acepta el mismo contrato anterior en el cuerpo JSON.

El preparador entrena modelos por mercado y algoritmo con los parámetros de
`[model:random_forest]` y `[model:xgboost]`. Guarda en `model/api/<sha256>/` los
modelos que tienen historial suficiente, separados por algoritmo, variante,
cantón, producto y mes de corte. Para consultar otro mes, prepara ese mes
objetivo. El GET solo carga el artefacto del corte solicitado. Ambas rutas
admiten los mercados de `[shared_markets]`; cada estimador de la API se ajusta
al historial de su mercado. La variante climática requiere observaciones
históricas de ambos índices con fechas de disponibilidad. Los valores enviados
en la consulta se usan exclusivamente para la predicción.

Consulta los [resultados de los modelos de la API](docs/resultados-modelos-api.md)
para ver la cobertura del corte, el error histórico por mercado y los precios
que devuelven los modelos guardados.

### Indicadores climáticos

El pipeline conserva RONI y descarga las [anomalías mensuales de NOAA CPC](https://www.cpc.ncep.noaa.gov/data/indices/sstoi.indices)
desde 1982. El archivo OISSTv2.1 usa el periodo de referencia 1991–2020. Bronce guarda las cuatro regiones,
`tool_noaa_sstoi` extrae ambas columnas de anomalía y `dom_dim_enso` registra una observación por región y mes.
El perfil `paired` y la API usan Niño 1+2 y Niño 3.4 con rezagos de uno y dos meses.
Configura la fuente en `config/enso.ini` y la selección de series en `config/modeling.ini`.
Para refrescar el archivo local, mueve `data/raw/src/noaa/sstoi.indices` fuera de la carpeta antes de ejecutar el pipeline.

NOAA [indica una actualización aproximada el día 10](https://www.cpc.ncep.noaa.gov/data/indices/Readme.index.shtml).
El archivo histórico omite las fechas de publicación y puede contener revisiones. Usamos el último día del mes
siguiente como disponibilidad estimada (`availability_method = ESTIMATED_NEXT_MONTH_END`).
Por ejemplo, para pronosticar noviembre con corte en octubre se usan septiembre y agosto.
Las pruebas históricas con estas series son retrospectivas. No garantizan reproducir la versión publicada en cada fecha.
La clasificación de fases se conserva únicamente para RONI.

# Ejecucion

## Base SQLite en GitHub Releases

El flujo **Publicar base SQLite** se ejecuta al actualizar el pipeline en
`main` o manualmente desde **Actions → Publicar base SQLite → Run workflow**.
Reconstruye la base con las fuentes configuradas, valida las tablas y sus
referencias, y publica el archivo SQLite con su suma SHA-256.

El paso geográfico usa una copia del [Clasificador Geográfico Estadístico 2025
del INEC](https://anda.inec.gob.ec/anda5/index.php/catalog/1314/download/27787).
La ruta y la suma SHA-256 de esa edición están en `config/inec_geography.ini`.

- [Descargar la última base SQLite](https://github.com/ChrisJavier/enso_g3_enso_data_clean/releases/latest/download/fp_pg3_medallon.sqlite)
- [Descargar la suma SHA-256](https://github.com/ChrisJavier/enso_g3_enso_data_clean/releases/latest/download/fp_pg3_medallon.sqlite.sha256)

## Ejecución local

Desde CMD, en la raíz del repositorio y con tu entorno Python activo, instala el proyecto. Para el OCR, coloca el modelo español en `.venv\tessdata\spa.traineddata` antes de la primera ejecución. [Descargar el modelo de Tesseract](https://github.com/tesseract-ocr/tessdata_best/raw/refs/heads/main/spa.traineddata)

```cmd
python -m pip install -e .
enso-clean
```

### Boletines diarios del Mercado Mayorista de Ambato en Bronce, Tool y Domain

`enso-clean` lee el ZIP y el manifiesto de `[ambato_pdf]` en `config/sipa.ini`. Verifica el inventario, el SHA-256 y el número de páginas de cada PDF. Registra los documentos bajo la fuente `mmamb` en `raw_files`. En `raw_records`, el método `pymupdf_native` conserva las páginas y `mmamb_price` identifica las filas impresas. Cada fila guarda fecha de registro, fecha del manifiesto, URL de origen, número de página y renglón, producto, presentación, peso en kilos y precio. Los ceros y las celdas vacías conservan sus valores de origen. La numeración continúa entre páginas y las presentaciones repetidas conservan su posición.

En la misma ejecución, `tool_mmamb_prices` recibe cada renglón de precios de todos los productos. El peso y el precio conservan el texto impreso y los valores ausentes. La clave `raw_record_id` permite consultar el PDF, página y posición de origen, y actualizar la misma fila si cambia la lectura en Bronce.

En Domain, `enso-clean` publica los promedios de `tool_mmamb_prices` en `dom_market_prices` con el prefijo `MMAMB`. Agrupa por mes, producto, presentación y peso, y resuelve la ubicación de `[ambato_pdf]` contra las dimensiones de provincia y cantón. Cada día observado con un precio positivo y lectura aceptada aporta el mismo peso. Una repetición idéntica cuenta una vez. Si el boletín publica dos precios distintos para la misma serie el mismo día, se omite ese día para esa serie y se registra el conflicto en el log.

El precio mensual por presentación se conserva también cuando falta el peso o el peso impreso es cero. En esos casos la cantidad, unidad de peso y precio por kg quedan en NULL. Para un peso positivo, el precio por kg es el promedio por presentación dividido por ese peso. Ambos importes se redondean a tres decimales al final del cálculo. Los mercados y las fuentes se distinguen por prefijo.

### Reportes de precios del INEC de 2014 en Bronce, Tool y Domain

La sección `[inec_price_reports]` de `config/sipa.ini` indica el ZIP y la fuente. Al ejecutar `enso-clean`, cada archivo SPSS del ZIP se registra en `raw_files` con su nombre y SHA-256. Cada caso se guarda en `raw_records` con su posición original desde 1. El JSON conserva las columnas en orden, los valores, el nombre del ZIP, la ruta del miembro, las etiquetas y los formatos SPSS. Las fechas numéricas conservan el valor SPSS y su formato. Las fechas de texto conservan la cadena de origen.

El mismo pipeline proyecta los tres reportes en `tool_inec_prices`. Cada fila conserva su `raw_record_id` y su `report_filename`. Las fechas numéricas SPSS y las fechas de texto tienen columnas independientes. Los precios por presentación, por unidad y por kg conservan sus campos de origen. Las columnas ausentes en un diseño quedan en NULL. Una corrección en Bronce actualiza la fila correspondiente en Tool.

Para consultar la carga por reporte en Tool:

```sql
SELECT report_filename, COUNT(*) AS casos
FROM tool_inec_prices
GROUP BY report_filename;
```

Después de preparar las dimensiones, `enso-clean` publica los precios mensuales en `dom_market_prices` con el prefijo `INEC_2014`. Usa la fecha de investigación y da igual peso a cada día con cotización positiva por mercado, producto y presentación. Una repetición idéntica aporta una sola cotización. Un día con lecturas contradictorias de la misma serie queda fuera del promedio. Los precios por presentación y por kg se calculan por separado.

El reporte organizado por bloques aporta USD/kg cuando la unidad impresa es kg. El mercado se toma del encabezado anterior dentro de la misma versión del archivo. La geografía se resuelve con el catálogo INEC y, para los bloques, con la correspondencia inequívoca del nombre de mercado en el reporte detallado. El reporte por toma permanece en Tool porque carece de fecha. El log identifica las filas utilizadas y los motivos de exclusión.

### Boletines PDF del SIPA en Bronce, Tool y Domain

El pipeline carga primero el Excel de mercados y después los boletines de los ZIP de `data/raw/src/sipa_pdf/` en la misma base SQLite. Con la sección `[sipa_pdf]` activa, `enso-clean` también carga `tool_sipa_pdf_prices` desde las filas de precios de Bronce. La tabla conserva ambos encabezados y precios como texto, los guiones y los estados de lectura y período. Cada `raw_record_id` identifica una fila de Bronce y permite consultar su PDF, página, posición y evidencia OCR. Una corrección en Bronce actualiza la misma fila de Tool en la siguiente carga.

En `config/sipa.ini`, la sección `[sipa_pdf]` define la carpeta y el patrón de los ZIP, el número de procesos y el directorio `tessdata`. Una ruta de `tessdata` activa el OCR para las tablas rasterizadas que detecte el extractor. Un valor vacío selecciona la extracción de texto nativo. Si se interrumpe la carga, vuelve a ejecutar `enso-clean` para completar las páginas pendientes.

Cada PDF queda identificado en `raw_files` con la fuente `sipa_pdf`, su nombre y SHA-256. Cada página tiene un registro en `raw_records` con el método `pymupdf_native`, su número desde 1, el ZIP, la ruta interna y el texto nativo. Las palabras conservan sus coordenadas, bloque, línea y posición. El campo `images` describe las imágenes del PDF. El estado `no_text` identifica las páginas sin texto nativo.

En la misma carga, `enso-clean` guarda en `raw_records` una fila con el método `sipa_pdf_price` por cada renglón extraído de limón, papa, arroz o pimiento. La fila referencia el PDF, la página y su posición dentro del panel provincial. El JSON conserva la variedad y presentación impresas, la quincena, los encabezados de las dos columnas, ambos precios y los guiones. Las lecturas dudosas conservan sus estados y la evidencia del OCR cuando está disponible. Al repetir la carga con los mismos datos se conservan los identificadores y fechas de extracción.

```sql
SELECT f.filename, r.page_number, json_extract(r.payload_json, '$.provincia') AS provincia,
       json_extract(r.payload_json, '$.producto') AS producto,
       json_extract(r.payload_json, '$.anterior') AS anterior,
       json_extract(r.payload_json, '$.actual') AS actual,
       r.extraction_status, json_extract(r.payload_json, '$.estado_periodo') AS estado_periodo
FROM raw_records AS r JOIN raw_files AS f USING (file_id)
WHERE r.extraction_method = 'sipa_pdf_price'
ORDER BY f.filename, r.page_number, provincia, r.row_number;
```

#### Precio mensual de los boletines en Domain

`enso-clean` lee `tool_sipa_pdf_prices` después de cargar el catálogo INEC. Publica en `dom_market_prices` una fila con prefijo `SIPA_PDF` por mes, provincia, variedad y presentación. El campo `avg_price_usd` expresa USD por la presentación indicada. El precio por kg, el cantón y el mercado específico quedan en NULL. La dimensión de empaques identifica los pesos aproximados y nominales.

1. Se considera la columna de precio actual de las filas con lectura `candidato`, período `coincide`, valor numérico positivo y presentación reconocida. La columna anterior sirve de referencia histórica. Los guiones indican ausencia de cotización.
2. Se normalizan las grafías del producto y del envase antes de agrupar. Los pesos distintos conservan series distintas. Las equivalencias OCR de quintales y mallas se contrastaron con renglones impresos de 2016, 2018 y 2024.
3. La columna rotulada con el mes completo en el boletín de segunda quincena se toma como cierre mensual. Por ejemplo, para la papa superchola de Azuay en enero de 2022, el avance fue 33,00 y el cierre fue 31,80. Febrero vuelve a mostrar 31,80 como precio anterior de enero.
4. Cuando falta un cierre y existen dos cotizaciones quincenales válidas, se calcula `(Q1 + Q2) / 2`, con igual peso y hasta tres decimales. La primera quincena admite el nombre del mes o el sufijo Q1. Para la segunda se requiere el sufijo Q2. Cada quincena aporta una observación aunque su precio coincida con el de la otra.
5. Las reimpresiones con igual valor en el mismo período se cuentan una vez. Si discrepan dos cierres, o dos lecturas de la misma quincena necesaria para el promedio, la serie queda pendiente. También queda pendiente si sólo hay una quincena válida. Bronce y Tool conservan las lecturas para revisión.

El log informa cierres, promedios de dos quincenas, reimpresiones y exclusiones. Una corrección en Tool actualiza el mismo registro mensual o lo retira si deja de cumplir la regla. La vista `dom_market_prices_detail` permite consultar los nombres y las fechas.

```sql
SELECT year, month, province, prod_name, packaging, avg_price_usd
FROM dom_market_prices_detail
WHERE prefix = 'SIPA_PDF'
ORDER BY year, month, province, prod_name, packaging;
```

#### Comparación con el Excel de mercados antes de entrenar

Desde la raíz del repositorio, `python scripts/compare_sipa_pdf_excel.py` genera `data/modeling/evaluation/conciliacion_pdf_excel.csv` con una fila por precio mensual del PDF. Cruza mes, provincia, variedad, envase, peso y unidad. El quintal del PDF corresponde a un quintal de 100 libras del Excel. Para los sacos y las mallas usa el peso indicado en el boletín.

La comparación usa USD por presentación y la precisión del Excel conservada en `tool_sipa_prices`. Clasifica como exacta la igualdad con al menos un precio del Excel y distingue la igualdad sólo al centavo (redondeo decimal de mitades hacia arriba), los precios diferentes y la falta de contraparte. El CSV incluye todos los mercados candidatos, sus importes e identificadores de Bronce, y una segunda clasificación restringida al canal mayorista.

Los modelos actuales entrenan con series de mercado y cantón en USD/kg. Los boletines aportan precios provinciales por presentación. Una coincidencia al centavo entre fuentes permite contrastar la cotización de un mercado con la de su provincia.

#### Control de calidad de la extracción PDF

El piloto compara el primer y el último boletín mensual de cada ZIP con una transcripción visual independiente de los valores. La muestra comprende las primeras cinco filas de la tabla de perecederos de Azuay, Guayas y Pichincha en la primera página de cada PDF. Para acreditar un precio deben coincidir producto, provincia, quincena, columna y valor con sus decimales. Las dos celdas impresas con guion se evalúan aparte.

El umbral se aplica por PDF y por métrica sobre las filas de referencia. Un archivo queda `aprobado` cuando alcanza al menos el 90 % tanto de filas recuperadas como de precios exactos. Un archivo medido que falla cualquiera de los mínimos queda en `revision`. Un archivo sin referencia suficiente queda `sin_evaluar`. El validador guarda el estado individual en `data/raw/interim/sipa_pdf/calidad.json` y devuelve un código distinto de cero mientras quede algún PDF en revisión o sin evaluar.

| Boletín | Filas recuperadas | Precios correctos |
|---|---:|---:|
| Enero de 2016 | 15/15 | 30/30 |
| Diciembre de 2019 | 14/15 | 27/30 |
| Enero de 2020 | 15/15 | 29/30 |
| Diciembre de 2024 | 13/15 | 24/30 |
| Enero de 2025 | 15/15 | 30/30 |
| Octubre de 2026 | 14/15 | 24/28 |
| **Total** | **86/90** | **164/178** |

Se utilizó PyMuPDF 1.28.2 con OCR parcial en español a 300 ppp. Bronce conserva las palabras nativas en `words` y añade `table_words` cuando se activa OCR por la presencia de una imagen extensa con poco texto nativo. Los resultados de la muestra corresponden a estos seis recortes. Diciembre de 2024 y octubre de 2026 quedan por debajo del umbral de precios por boletín.

Para reproducir el piloto desde CMD, guarda [el modelo español de Tesseract](https://github.com/tesseract-ocr/tessdata_best/blob/main/spa.traineddata) en `.venv\tessdata\spa.traineddata` (SHA-256 utilizado: `e2c1ffdad8b30f26c45d4017a9183d3a7f9aa69e59918be4f88b126fac99ab2c`):

```cmd
python scripts\validate_sipa_pdf.py --tessdata .venv\tessdata
```

#### Revisión de limón, papa, arroz y pimiento

El script de revisión lee las páginas disponibles en Bronce y genera `data/raw/interim/sipa_pdf/productos_prioritarios.jsonl`. Cada candidato conserva el archivo, página, provincia, quincena, variedad, presentación y las dos columnas de precio tal como se leyeron. El control visual de octubre de 2026 compara ambos precios por presentación y verifica los guiones por separado. El estado `candidato` indica un formato de precio reconocible. En Tool se pueden consultar las marcas de revisión en `reading_status` y `period_status`.

Para revisar los cuatro productos después de la carga, ejecuta por separado:

```cmd
python scripts\review_sipa_pdf_products.py --tessdata .venv\tessdata
```

La revisión genera también `data/raw/interim/sipa_pdf/cobertura_productos.json`. Por PDF detalla las páginas leídas por cada método, las filas por familia y los formatos pendientes. El control de Azuay contrasta las cuatro filas de las páginas 1 y 2 con una transcripción visual del primer boletín impreso. Para octubre de 2026 el control incluye ambas quincenas y las tres provincias. La aprobación de una muestra exige al menos 90 % de filas correctas y 90 % de precios numéricos correctos. Los guiones impresos se cuentan por separado.

### Limpieza de la tabla analítica

Desde la raíz del proyecto, instala el extra de análisis y ejecuta la limpieza.

```cmd
python -m pip install -e ".[analysis]"
enso-clean-prices
```

La ejecución lee Oro y escribe `market_prices.csv` y `quality.json` en
`data/modeling/cleaning/`. Puedes cambiar el destino con `--output-dir`.
Los códigos geográficos del CSV se deben leer como texto para conservar los ceros iniciales.
El informe cuenta celdas por columna, muestra los totales y registra el ID, el
patrón y el número de observaciones de apoyo para cada imputación.

La geografía se completa cuando al menos dos observaciones de la misma fuente,
tipo y nombre de mercado coinciden en una única ubicación completa y compatible.
Los campos de calendario y ENSO se contrastan por periodo, las parroquias por
catálogo y cantón, la presentación por mercado y producto, y los precios por
serie y mes exactos. Los identificadores y los nombres que carecen de una clave
fiable se revisan y conservan como faltantes si corresponde. La precisión y la
cobertura geográficas se calculan reservando el último 20 % de los meses con
geografía conocida. El CSV es un resultado exploratorio que usa el histórico
completo. Para evaluar pronósticos, los patrones se deben ajustar dentro de
cada corte de entrenamiento.

### Bronce del Mercado Mayorista de Quito

`enso-clean` lee el ZIP y el manifiesto de `[quito_pdf]` en `config/sipa.ini`. Verifica los nombres, el SHA-256 y la cantidad de páginas de cada boletín. La fuente en `raw_files` es `mmdmq`. En `raw_records`, `mmdmq_price` identifica los renglones de todos los productos y `pymupdf_native` conserva la evidencia de cada página.

Cada renglón conserva el archivo, la URL, la página, la posición y las celdas originales. Si el boletín publica una fecha en la cabecera, queda en `printed_date`. El nombre original y la carpeta de año y mes se conservan por separado. `price` contiene el precio del día y `previous_price` el anterior cuando existe esa columna. Un precio vacío permanece vacío. Las filas con columnas ambiguas o sin un precio legible quedan en `review`. Las páginas escaneadas utilizan el modelo español `spa.traineddata` de la ruta `tessdata` y sus filas quedan en `review_ocr`.

### Dimensión de empaques

En Oro, `dom_market_prices.packaging_id` identifica la presentación completa en `dom_dim_packaging`. La vista `dom_market_prices_detail` expone el empaque, la cantidad, la unidad y las conversiones. Las etiquetas originales permanecen en Tool.

La dimensión guarda `quantity` y `unit_of_measure` (KG o LIBRA) junto con `weight_kg` y `weight_lb`. El cálculo usa 0,45359237 kg por libra y redondea al final a tres decimales. Las etiquetas KG y LIBRA se agrupan en VENTA POR PESO. El campo `unit_count` registra el contenido de cubetas y cartones cuando se indica en el nombre.

| conversion_method | Origen del peso |
|---|---|
| DECLARED | Cantidad y unidad declaradas por la fuente |
| APPROX_LABEL | Peso aproximado extraído de la etiqueta |
| NOMINAL_SIPA | Referencia de 100 lb por quintal aplicada únicamente a SIPA PDF |
| COUNT_ONLY | Contenido en unidades sin peso |
| NO_WEIGHT | Presentación sin peso ni evidencia suficiente para completarlo |
| DIRECT_PRICE_PER_KG | Base de cotización de 1 kg del INEC, sin afirmar el peso físico del envase |
| HISTORICAL_MATCH | Peso estimado con la misma fuente y mercado |
| CROSS_SOURCE_MATCH | Peso estimado con otra fuente del mismo mercado |

Para seleccionar solo pesos declarados, filtra por `conversion_method = 'DECLARED'`. Las conversiones de masa conservan los precios publicados y dejan sin calcular los precios por kg ausentes. El [ADR 0005](docs/adr/0005-recuperacion-pesos.md) detalla los umbrales de `[weight_recovery]` y la auditoría por precio.

Antes de calcular promedios se unifican, entre otras, las etiquetas CAJAS con CAJA, GAVETAS con GAVETA y UNITARIO con UNIDAD. El contenido del envase y los pesos aproximados distinguen presentaciones. Por ejemplo, SACO APROX. 32.2 LB y SACO APROX. 32.21 LB conservan identificadores distintos. Si falta la presentación, la dimensión usa SIN ESPECIFICAR sin inferir un peso, un envase o un precio.

### Dimensión de productos

En Oro, `dom_market_prices.product_id` referencia `dom_dim_product.product_id`. Para consultar el nombre en mayúsculas usa `dom_market_prices_detail.prod_name`. Las tablas Tool conservan los nombres originales.

Antes de agrupar las cotizaciones mensuales, `medallion/gold/domain/products.py` normaliza espacios, guiones y tildes, conserva la Ñ y aplica equivalencias explícitas. Por ejemplo, «Papa súper chola» y «Papa superchola» comparten la clave de `PAPA SUPERCHOLA`. Se mantienen separados los tamaños, las variedades y los orígenes. Las nuevas equivalencias deben revisarse antes de añadirlas al catálogo de reglas.

Las equivalencias revisadas agrupan las variantes de `FREJOL BOLA ROJO GEMA`, `LIMON MAYER`, `PAPA PUTZA`, `PAPAYA CAMILA` y `CANTALOUP CHAUPI`. En limón Meyer y papaya Camila se omiten los calificativos de tamaño y forma registrados en las reglas. La presentación, el peso y la unidad siguen distinguiendo las series de precios.

Otras equivalencias aprobadas unifican 19 nombres de origen en nueve productos. Los nombres de destino son `ARVEJA QUANTUM`, `FREJOL CARGA BELLO`, `GUINEO SEDA`, `NARANJILLA PALORA`, `PAPA BOLONA`, `PAPA CECILIA`, `PAPA FRIPAPA`, `PAPA GABRIELA` y `PLATANO MAQUEÑO`. Las reglas se aplican al nombre completo para conservar las demás variedades.

Al cambiar las equivalencias, regenera la base y vuelve a entrenar los modelos para que las series y los artefactos utilicen los mismos nombres.

### Dimensión de mercados

En Oro, `dom_market_prices.market_id` referencia `dom_dim_market.market_id`. El catálogo contiene el nombre completo en mayúsculas, la sigla documentada (`market_acronym`) y la clave de provincia (`catalog_year`, `province_code`). Una provincia puede agrupar varios mercados. El dashboard puede consultar su mercado de referencia mediante `dom_dim_province.wholesale_market_id`. La vista `dom_market_prices_detail` resuelve el nombre para las consultas analíticas.

Las equivalencias de Tool se mantienen en `medallion/gold/domain/markets.py`. Una etiqueta nueva sin equivalencia requiere revisión antes de cargar esa fuente. Las observaciones provinciales cuyo boletín omite el mercado conservan `market_id` nulo.

El paso a Domain reconoce siglas registradas, abreviaturas, cambios de orden y erratas menores en palabras como «mayorista» cuando los demás términos identifican un único mercado. Para validar toda la construcción desde los archivos fuente, ejecuta `enso-clean --new-database data/db/validacion/prueba.sqlite`. El directorio se crea automáticamente y el comando exige que el archivo de destino sea nuevo.
