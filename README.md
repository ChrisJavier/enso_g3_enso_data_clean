# enso_g3_enso_data_clean

Base para construir un proceso de limpieza de datos con arquitectura limpia.
El repositorio no presupone un formato de entrada ni reglas de negocio: esas
decisiones se incorporan en el dominio y los casos de uso cuando se definan.

## Estructura

```text
.
├── config/                         # Configuración no sensible del proyecto
├── data/
│   ├── raw/                        # Entradas originales; no se modifican
│   ├── interim/                    # Resultados intermedios
│   └── processed/                  # Resultados limpios
├── src/enso_g3_enso_data_clean/
│   ├── main.py                     # Punto de entrada y orden del pipeline
│   ├── domain/                     # Entidades, value objects y reglas de negocio
│   ├── application/
│   │   ├── ports/                  # Contratos que necesita la aplicación
│   │   └── use_cases/              # Flujos de limpieza
│   ├── infrastructure/             # Adaptadores concretos: archivos, BD, librerías
│   │   ├── raw/                    # Bronce: extracción y almacenamiento de fuentes
│   │   ├── tool/                   # Plata: lectura de Bronce y carga tabular
│   │   └── domain/                 # Oro: adaptadores de entrada y salida de dominio
│   └── interfaces/                 # Entradas al sistema: CLI, API, etc.
└── tests/
    ├── unit/                       # Dominio y casos de uso aislados
    └── integration/                # Adaptadores y flujos integrados
```

## Dependencias entre capas

- `domain` no depende de otras capas ni de librerías de entrada/salida.
- `application` coordina el dominio y define los puertos que necesita.
- `infrastructure` implementa esos puertos y depende de `application`/`domain`.
- `interfaces` recibe solicitudes y ejecuta casos de uso; no contiene reglas de
  limpieza.
- Las dependencias apuntan hacia el núcleo (`interfaces`/`infrastructure` →
  `application` → `domain`). Los detalles de persistencia y formatos se pueden
  cambiar sin trasladar reglas de negocio.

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

Cuando se agreguen reglas de limpieza, ubica cada flujo en
`application/use_cases/`, sus reglas en `domain/` y los accesos a archivos,
formatos o servicios en `infrastructure/`.

## Orquestador

En SQLite, `dom_market_prices` referencia las dimensiones de tiempo, provincia
y cantón mediante claves foráneas. La vista `dom_market_prices_detail` expone el
año, el mes y los nombres de ubicación para consultas.

El punto de entrada es `enso_g3_enso_data_clean.main`. Registra en la tupla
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
python -m enso_g3_enso_data_clean.main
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
`domain/modeling/preprocessing/`: `profiling/` para diagnóstico,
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
enso-model --profile without-enso --series quito
enso-model --profile paired
```

La salida JSON incluye los pronósticos por período y las métricas por modelo.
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
"%PYTHON_SIPA%" -m enso_g3_enso_data_clean.main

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
