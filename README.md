# enso_g3_enso_data_clean

El proyecto prepara datos de precios y clima mediante una arquitectura medallón,
entrena modelos a partir de Oro y expone predicciones mediante un paquete Flask
separado. La base SQLite y los archivos de modelos conectan esos procesos.

## Publicar la API en Render

Para el dashboard, `dom_dim_time` incluye los 240 meses posteriores al último mes con un precio observado. El horizonte se configura en `[calendar] forecast_years` de `config/sipa.ini` y avanza al cargar nuevos precios. Los modelos toman sus observaciones de `dom_market_prices` y mantienen su horizonte de pronóstico mensual.

`GET /api/v1/products` lista todos los productos de la tabla Oro `dom_market_prices`. Usa el nombre devuelto en el parámetro `product` de predicción. El entrenamiento recorre las combinaciones de cantón y producto observadas. Si hay varios mercados o presentaciones, elige la serie con el precio positivo más reciente hasta el corte y, en caso de empate, la que cubra más meses. La respuesta indica el mercado seleccionado y expresa el precio en USD/kg. La disponibilidad depende del historial de cada serie y variante.

1. Sube a GitHub la rama con `render.yaml`, `scripts/prepare_render.py`, la configuración y el código del servicio y de entrenamiento.
2. En el panel de Render, selecciona **New → Blueprint**, conecta el repositorio, elige esa rama y aplica el Blueprint. El servicio `enso-predicciones` usa el plan gratuito.
3. Cuando el despliegue indique **Live**, abre `/healthz` en la URL asignada. Debe responder `{"status":"ok"}`.

En cada build, Render descarga la base de GitHub Releases, verifica su SHA-256 y entrena los modelos para el mes siguiente al último precio disponible entre los productos con cantón en Oro. Antes de arrancar Gunicorn, el build exige una predicción válida. El log indica la fecha objetivo, el cantón y el producto que puedes consultar en `GET /api/v1/predictions/without-enso`. La variante con ENSO requiere historial climático suficiente. La API devuelve HTTP 409 cuando falta el modelo para el corte solicitado.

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

El punto de entrada es `enso_g3_enso_data_clean.medallion.pipeline`. Registra en la tupla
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
`[model:random_forest]` y `[model:xgboost]`. Guarda en `model/api/` los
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

El perfil `paired` necesita observaciones versionadas de Niño 1+2 y Niño 3.4
con fechas de disponibilidad. Solo usa observaciones cuya ventana terminó y
que se publicaron antes del corte o ese mismo día. Ante la falta de cobertura
reporta los cortes omitidos. La base actual contiene RONI y aún requiere cargar
los dos índices mensuales del anteproyecto.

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

´cmd´
set "PYTHONPATH=src"
set "PYTHON_SIPA=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"

cd /d "%USERPROFILE%\Downloads\Repositories\enso_g3_enso_data_clean"
set "PYTHON_SIPA=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"

"%PYTHON_SIPA%" -m pip install -e .
"%PYTHON_SIPA%" -m enso_g3_enso_data_clean.medallion.pipeline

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
