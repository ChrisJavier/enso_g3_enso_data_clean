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
