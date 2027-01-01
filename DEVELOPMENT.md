# Desarrollo incremental

The README cache comparison is generated from isolated runs of the basic CSV
example. Regenerate or verify the SVG after changing the example

```sh
python3 -m tools.build_cache_illustration
python3 -m tools.build_cache_illustration --check
```

La automatización local de Codex está configurada para revisar Runledger cada 12 horas durante aproximadamente una semana desde el 23 de diciembre de 2026. El dispositivo debe estar disponible para ejecutar las tareas. La programación incluye una auditoría final después del límite de desarrollo del 30 de diciembre de 2026. Esa auditoría comprueba la publicación y la CI sin introducir cambios.

Activa un entorno virtual con Python 3.11 o posterior antes de desarrollar. Los comandos de esta guía usan `python` del entorno activo; la creación del entorno está explicada en la [guía de uso](docs/usage.md).

En cada iteración se revisan el estado de Git, las pruebas y la hoja de ruta. Se elige una mejora concreta, se implementa y se comprueba con

```sh
python -m tools.profile_tests --top 15
```

También puedes ejecutar las comprobaciones con el propio Runledger y conservar sus registros en `.runledger/`. Instala `.[test]` en el entorno activo y asegúrate de tener Node.js disponible en `PATH`.

```sh
python -m pip install '.[test]'
python -m runledger run runledger.dev.json --jobs 2 --language en
python -m runledger history
```

El flujo ejecuta siempre las pruebas. Para ejecutar solo las del panel, añade `dashboard-tests` después del nombre del flujo. La suite de Python también incluye una comprobación del panel cuando Node.js está disponible.

Cada avance verificado se publica en un commit pequeño. La publicación utiliza la rama principal del repositorio personal. Si hay cambios ajenos o divergencias, se conservan y se revisan antes de publicar. No se fuerza el historial.

## Capturas del panel

Para regenerar las capturas del README, instala Chrome y usa Node.js 22 o posterior con Python 3.11 o posterior disponible. El script inicia una demo temporal y captura el panel y el informe HTML reales en inglés.

```sh
RUNLEDGER_PYTHON=python3.11 node tools/capture_dashboard.mjs
```

Puedes indicar la ruta de Chrome mediante `CHROME_BIN` y pasar un directorio de salida como primer argumento. El script captura la vista general, la caché, la comprobación de reproducibilidad, la línea temporal, la estimación, los tiempos históricos, el presupuesto por tarea y el informe HTML. Para el presupuesto usa el ejemplo de ventas con una demora simulada. Revisa las imágenes y actualiza las cifras de la demo en el README después de capturarlas. Las duraciones varían según el equipo.

Para regenerar la captura del ejemplo de módulos, construye el sitio y captura su informe HTML con Chrome en macOS

```sh
CAPTURE=$(mktemp -d)
python3 -m tools.build_website --output "$CAPTURE/site"
CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
"$CHROME_BIN" --headless=new --disable-gpu --hide-scrollbars --no-first-run \
  --user-data-dir="$CAPTURE/chrome" --window-size=1422,900 \
  --screenshot="$CAPTURE/report.png" "file://$CAPTURE/site/reports/module-report.html"
sips -s format jpeg "$CAPTURE/report.png" --out docs/screenshots/catalog-module-report.jpg
```

Para capturar el informe de exportaciones CSV, usa el mismo procedimiento con
`reports/csv-exports.html` y guarda la imagen en
`docs/screenshots/catalog-csv-exports.jpg`. El sitio genera el informe al
incorporar un tercer archivo al ejemplo.

El script comprueba también que el grafo muestre la ayuda de desplazamiento en una pantalla de 375 píxeles y se pueda desplazar con el teclado.

También captura el historial filtrado a una referencia fijada mediante la CLI y el diagnóstico del ejemplo de recuperación.

La captura `affected-plan.jpg` muestra la previsión de tareas afectadas, sus decisiones de caché y las rondas posibles en la demo.

GitHub Actions ejecuta las pruebas en cambios a main y en solicitudes de incorporación. También admite ejecución manual. La matriz incluye Linux, macOS y Windows y requiere ejecutores disponibles. Un cambio nuevo cancela las pruebas pendientes de la misma rama o solicitud para concentrar los recursos en la versión más reciente.

Los trabajos tienen límites de duración de entre 15 y 45 minutos para que una prueba colgada termine con un fallo visible. La matriz dispone de 45 minutos, incluidos los dos ciclos de Python en macOS.

El límite de un trabajo empieza cuando se le asigna un ejecutor. Si GitHub muestra `The job was not acquired by Runner of type hosted even after multiple attempts` y el trabajo no tiene ejecutor ni pasos, revisa la anotación y vuelve a ejecutar los trabajos fallidos con `gh run rerun RUN_ID --failed --repo jjlmoya/runledger`. Comprueba la identidad personal antes de usar `gh`. La falta de capacidad de GitHub puede repetirse en el reintento.

Para los cambios en `main`, el flujo **Retry hosted runner allocation** reintenta una sola vez cuando todos los trabajos fallidos tienen esa anotación y ninguno recibió ejecutor. Los fallos de pruebas, las solicitudes de incorporación y los reintentos anteriores quedan fuera de esta automatización. El flujo usa únicamente la rama principal y permisos de escritura de Actions para solicitar el reintento.

El trabajo `dashboard-tests` ejecuta directamente las pruebas JavaScript en Ubuntu. Si Node.js no está disponible, el trabajo falla y queda visible en la ejecución de GitHub Actions.

La CI muestra las quince pruebas Python más lentas al terminar. Puedes obtener el mismo resumen localmente con `python -m tools.profile_tests --top 15`.
El comando devuelve un código de error si no descubre ninguna prueba o si falla el descubrimiento.

En macOS, ambas versiones de Python se prueban consecutivamente en el mismo ejecutor para reducir la demanda de capacidad. Linux y Windows mantienen un trabajo por versión.

La matriz de cada cambio usa `macos-latest`. El 30 de diciembre, dos intentos con Intel quedaron sin ejecutor y la [comprobación manual con ARM64](https://github.com/jjlmoya/runledger/actions/runs/52799643689) completó toda la matriz. Para comprobar Intel, ejecuta **Tests** manualmente desde GitHub Actions y selecciona `macos-15-intel` en `macos_runner`. Ambos ejecutores dependen de la capacidad de GitHub. Consulta las [etiquetas oficiales](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).


## Publicación en la cuenta personal

El destino es el repositorio público `jjlmoya/runledger`. Antes de publicar, comprueba la identidad de GitHub y la URL de `origin`. Si hay varias cuentas configuradas en `gh`, puedes limitar la credencial al proceso de publicación.

```sh
(
  set +x
  export GH_TOKEN="$(gh auth token --hostname github.com --user jjlmoya)"
  test -n "$GH_TOKEN" || exit 1
  test "$(gh api user --jq .login)" = jjlmoya || exit 1
  test "$(git remote get-url origin)" = https://github.com/jjlmoya/runledger.git || exit 1
  git -c credential.helper= -c credential.helper='!gh auth git-credential' push
)
```

La credencial se mantiene en el entorno del subshell. Evita imprimirla o activar el trazado de órdenes durante la publicación.

## Verificación de la instalación

Para comprobar la distribución de código fuente y el wheel, instala `build` y las dependencias de pruebas, y ejecuta

```sh
python -m pip install '.[test]' build
python -m build
python tools/check_distribution.py dist --test-source
```

La comprobación ejecuta las pruebas desde una copia temporal del paquete fuente. GitHub Actions también verifica ambas distribuciones.

Después de instalar el paquete en un entorno virtual con `python -m pip install .`, comprueba el ejecutable y los recursos instalados desde un directorio temporal.

La comprobación también ejecuta el proyecto inicial con un `PATH` sin Python y verifica el resumen en inglés.

```sh
python tools/check_install.py
```

La integración de GitHub ejecuta esta comprobación en cada sistema de su matriz.

## Preparar una versión

La versión del paquete se define en `runledger/__init__.py` y se usa también en los metadatos de Python. Actualiza `CHANGELOG.md` al preparar una versión. Construye el wheel y el paquete fuente con `python -m build` y comprueba ambos con `python tools/check_distribution.py dist --test-source`. La verificación compara las versiones y los metadatos, comprueba el ejecutable y ejecuta las pruebas desde el paquete fuente. Usa un directorio `dist` limpio para cada versión.

## Pruebas de estrés

El ensayo también restaura un manifiesto idéntico después de una edición inválida y comprueba que `watch` reintenta el flujo. Después modifica una entrada y compara las tareas seleccionadas con el grafo generado, además de verificar los resultados y sus entradas.

El 30 de diciembre de 2026, el commit `c65174c` superó las 100 semillas 16000–16099 en macOS con Python 3.11.10, seis trabajadores y hasta veinte tareas por flujo.

```sh
python -m tools.soak --cases 100 --seed 16000 --jobs 6 --max-tasks 20
```

El commit `f4c54f6` también superó las 100 semillas 17000–17099 con dos trabajadores y hasta veinte tareas por flujo en macOS con Python 3.11.10.

```sh
python -m tools.soak --cases 100 --seed 17000 --jobs 2 --max-tasks 20
```

El generador crea flujos temporales y compara los resultados con una referencia independiente. También comprueba la caché, la restauración y la invalidación tras cambiar entradas. Al modificar la configuración de una sola tarea, contrasta la selección de tareas afectadas con el grafo generado, comprueba la previsión sin escritura y verifica la ejecución parcial. También comprueba la planificación por rondas y ejecuta tareas con recursos exclusivos compartidos. Cada proceso adquiere archivos de bloqueo y registra sus tiempos para detectar solapamientos. En cada semilla ejecuta otra rama con un fallo deliberado y un reintento, confirma qué tareas se omiten, revisa la salida de cada intento, reanuda las ramas recuperables y audita la restauración.

Las tareas que comparten recursos se ejecutan desde directorios de trabajo distintos. El generador comprueba el directorio real de cada proceso y verifica sus entradas registradas.

El ensayo también modifica una entrada y una salida después de terminar las tareas, antes de cerrar la ejecución. Comprueba que Runledger detecta cada cambio, que la reanudación recupera los resultados y que el historial sigue siendo válido.

Cada caso exporta la ejecución recuperada con sus artefactos, verifica la huella del paquete y comprueba los archivos extraídos. También exporta una ejecución fallida y verifica que el diagnóstico conserva las causas y omite los detalles locales y los valores de entorno.

```sh
python -m tools.soak --cases 100 --seed 1000 --jobs 4 --max-tasks 10
```

Si falla un caso, el mensaje indica la semilla para repetirlo con `--cases 1`. Usa la misma versión de Python para reproducir la generación. Los archivos temporales se eliminan al terminar cada caso.


La ejecución de referencia en macOS con Python 3.11.10 superó las semillas 1000 a 1099 con cuatro tareas simultáneas y hasta diez tareas por flujo.


En el commit `c78c2d8` también pasaron 200 semillas, de 5000 a 5199, con seis tareas simultáneas y hasta veinte tareas por flujo en macOS.

```sh
python -m tools.soak --cases 200 --seed 5000 --jobs 6 --max-tasks 20
```

El 24 de diciembre de 2026, el commit `051f288` pasó de nuevo las 200 semillas 5000–5199 con Python 3.11.10 en macOS. El ensayo incluye ejecución en paralelo, invalidación de caché, restauración de artefactos y comprobación de sus huellas.

```sh
python -m tools.soak --cases 200 --seed 5000 --jobs 6 --max-tasks 20
```

Después de añadir casos de fallo, el commit `c06c95f` volvió a superar esas 200 semillas en Python 3.11.10. Cada caso también comprueba tareas omitidas, reanudación, previsión de restauración y auditoría del historial.

El commit `e7683a0` superó las 200 semillas 10000–10199 en macOS con Python 3.11.10, seis tareas simultáneas y hasta veinte tareas por flujo.

El 24 de diciembre de 2026, la versión ampliada superó las semillas 12000–12024 en macOS con Python 3.11.10. Cada caso incluyó selección por cambios, verificación de entradas y registros de reintentos.

```sh
python -m tools.soak --cases 25 --seed 12000 --jobs 6 --max-tasks 15
```

El 29 de diciembre de 2026, la versión con comprobaciones al cerrar la ejecución superó las 100 semillas 13000–13099 en macOS con Python 3.11.10, seis tareas simultáneas y hasta quince tareas por flujo.

```sh
python -m tools.soak --cases 100 --seed 13000 --jobs 6 --max-tasks 15
```

El 29 de diciembre de 2026, la versión con verificación de paquetes portátiles superó las 100 semillas 14000–14099 en macOS con Python 3.11.10, seis tareas simultáneas y hasta quince tareas por flujo.

```sh
python -m tools.soak --cases 100 --seed 14000 --jobs 6 --max-tasks 15
```

El 30 de diciembre de 2026, el commit `99fc4d0` superó las 100 semillas 18000–18099 en macOS con Python 3.11.10, seis trabajadores y hasta veinte tareas por flujo.

~~~sh
python -m tools.soak --cases 100 --seed 18000 --jobs 6 --max-tasks 20
~~~

El 30 de diciembre de 2026, el commit `60296eb` superó las 100 semillas 19000–19099 en macOS con Python 3.11.10, seis trabajadores y hasta veinte tareas. La ampliación del ensayo comprueba además las causas y la ausencia de detalles privados en los informes HTML locales y portátiles. Pasaron 25 semillas con esa comprobación antes del cambio de diagnóstico y otras 25 con la reutilización de causas activada.

~~~sh
python -m tools.soak --cases 25 --seed 19200 --jobs 6 --max-tasks 20
~~~

## First-run guide

The CI matrix builds a wheel and runs the platform's commands from
`website/get-started.html` in a temporary directory. The check installs the
wheel locally, runs the example twice, changes its CSV input and opens the
dashboard on a free local port without launching a browser.

To run the same check locally after building a wheel, use

~~~sh
python tools/check_first_run.py --wheel-dir dist
~~~

The check uses the Python interpreter running it in place of the guide's
default launcher. The guide's version guard is also tested with an older
interpreter on POSIX.

## Social preview

The README and website share a 1280 × 640 preview built from the checked-in
dashboard screenshot. Edit `tools/social-preview.html` and regenerate it with

```sh
python3 -m tools.build_social_preview
```

Chrome is required. Set `CHROME_BIN` to its executable if it is not found
automatically. Review the resulting PNG before committing it.
