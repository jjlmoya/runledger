# Referencia de uso de Runledger

[English guide](usage.en.md)

Runledger ejecuta flujos de tareas en tu equipo y conserva un historial consultable. Está pensado para pequeños procesos de datos, compilaciones y experimentos en los que importa saber qué se ejecutó y qué archivos cambiaron.

Requiere Python 3.11 o posterior. El núcleo utiliza la biblioteca estándar.

## Preparar el entorno

En macOS o Linux, crea y activa un entorno virtual con Python 3.11:

```sh
python3.11 -m venv .venv
. .venv/bin/activate
```

En Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

Los comandos de esta guía usan `python` del entorno virtual activo.

## Panel local de demostración

Ejecuta `python -m runledger dashboard` desde el repositorio para abrir una demostración interactiva. El panel utiliza un proyecto temporal con tareas reales y elimina sus archivos al cerrar el servidor con Ctrl+C. Se abre en inglés y el selector de idioma permite cambiar a español. La preferencia se guarda en el navegador cuando el almacenamiento local está disponible. Los registros de los comandos conservan su idioma original. Usa `--no-browser` para mostrar únicamente la dirección y `--port 8765` para elegir un puerto.

Para consultar el historial de un proyecto existente en modo de solo lectura

```sh
python -m runledger dashboard --root DIRECTORIO
```

Para habilitar también la consulta de impacto, indica el archivo del flujo. El directorio del archivo se usa como proyecto.

```sh
python -m runledger dashboard --workflow examples/basic/workflow.json
```

Si usas `--root` junto con `--workflow`, ambos deben señalar el mismo directorio de proyecto. El panel es de solo lectura por defecto.

Para ejecutar un flujo de confianza desde el panel, añade `--allow-run`.

```sh
python -m runledger dashboard --workflow examples/basic/workflow.json --allow-run
```

Pulsa **Ejecutar flujo** para ejecutar el flujo configurado con un trabajador. **Ignorar caché** fuerza una ejecución nueva. Mientras el panel ejecuta el flujo, el historial se actualiza automáticamente. Pulsa **Cancelar ejecución** para solicitar la cancelación y conservar el registro interrumpido. El botón solo cancela la ejecución iniciada por esa solicitud. Al cerrar el servidor también se solicita cancelar su ejecución activa. El servidor vuelve a leer el flujo antes de cada ejecución. Los comandos se ejecutan localmente con tus permisos. `--allow-run` requiere un archivo de flujo.

Elige una **Tarea final** para ejecutar esa tarea y todas sus dependencias. **Todas las tareas** ejecuta el flujo completo. Usa **Actualizar** para recargar las tareas después de editar el flujo. Si una tarea desaparece, debes elegir otra opción antes de ejecutar.

Pulsa **Previsualizar plan** para consultar las tareas seleccionadas, sus dependencias y las decisiones previstas de caché. **Ignorar caché** adapta la previsión a una ejecución nueva. La vista está disponible con `--workflow` en modo de solo lectura y no ejecuta tareas ni crea estado. Las decisiones dependen de los archivos actuales. Las tareas con dependencias pendientes se muestran en espera.

Selecciona una ejecución fallida o interrumpida en **Historial** y pulsa **Previsualizar reanudación** para consultar qué resultados se reutilizarían. Con `--allow-run`, **Reanudar ejecución seleccionada** inicia una ejecución nueva con los objetivos originales. Se comprueban las huellas y salidas actuales antes de reutilizar tareas. La ejecución debe pertenecer al flujo configurado. Las dependencias nuevas pueden añadir tareas al plan. Los controles de caché y tarea final no se aplican a la reanudación.

Indica de 1 a 16 **Trabajadores** para ejecutar o reanudar. La demo usa 2 por defecto y los proyectos usan 1. Ambas vistas previas muestran rondas posibles que respetan las dependencias y los recursos exclusivos. Las rondas omiten las decisiones de caché y las duraciones reales. El motor puede iniciar una tarea en cuanto estén disponibles un trabajador y sus recursos.

Con `--allow-run`, consulta **Impacto de cambios** mediante rutas, cambios de Git o una referencia Git y pulsa **Ejecutar tareas afectadas**. El panel recalcula la selección antes de ejecutar y pide otra consulta si cambió el flujo o la selección. El historial conserva las rutas y tareas afectadas. Si no hay tareas afectadas, no se crea una ejecución. La tarea final no se aplica a esta selección. Los trabajadores y la caché sí se aplican.

Tras consultar el impacto, pulsa **Previsualizar plan afectado** para ver las tareas, sus requisitos, las decisiones previstas de caché y las rondas posibles según los recursos. La vista está disponible en modo de solo lectura. Si cambian las rutas, el flujo o la selección de Git, vuelve a consultar el impacto.

En la vista previa de un plan, elige una **Ejecución de referencia** y pulsa **Explicar cambios del plan** para consultar las huellas y rutas de entrada que cambiaron. La comparación conserva las opciones del plan y funciona en modo de solo lectura. El selector mantiene la referencia elegida al cambiar de página del historial.

Pulsa **Comprobar requisitos** en **Preparación del flujo** para revisar ejecutables, variables de entorno, archivos y directorios de trabajo. Los problemas incluyen sugerencias. La comprobación vuelve a leer el flujo sin ejecutar tareas.

Selecciona una ejecución correcta con tareas ejecutadas sin caché. En **Estimar planificación**, elige el número de trabajadores y pulsa **Estimar tiempos**. Los intervalos simulados respetan las dependencias y los recursos exclusivos. Si cambió el flujo o se reutilizaron tareas, la estimación no estará disponible.

Pulsa **Comparar 1–16 trabajadores** en el mismo panel para ver las duraciones estimadas en barras proporcionales, la aceleración y el tiempo ahorrado respecto al número anterior. La comparación usa la ejecución seleccionada sin ejecutar tareas.

El panel muestra las ejecuciones de más a menos recientes, hasta 30 por página. Usa el filtro de estado y los controles de página para consultar ejecuciones antiguas. Selecciona una ejecución en **Comparar ejecuciones** antes de cambiar de página para conservarla y compararla con otra página. Las ejecuciones activas y la limpieza del historial pueden cambiar el contenido entre consultas. Usa «Actualizar» para incorporar ejecuciones realizadas desde la terminal. El servidor escucha únicamente en la interfaz local. Ejecutar flujos del proyecto requiere `--allow-run`.

Activa **Actualizar automáticamente** para consultar el historial y la salida de la tarea seleccionada en curso cada tres segundos mientras la pestaña esté visible. La selección se conserva cuando sigue disponible. Los registros siguen el final de la salida si estás al final y mantienen tu posición si estás leyendo líneas anteriores. Desactívalo para detener las consultas. También puedes actualizar la salida manualmente desde la sección de registros.

Selecciona una ejecución en el historial y pulsa **Verificar archivos** para comparar sus entradas y salidas con los archivos actuales. El panel indica cuáles cambiaron, faltan o no pudieron leerse. La comprobación es de solo lectura y puede tardar según el tamaño de los archivos.

Si hay un flujo configurado, pulsa **Comprobar reproducibilidad** para comparar también la ejecución con el flujo y el entorno actuales. El panel muestra las tareas y los campos afectados. Esta comprobación no ejecuta comandos del proyecto.

Al seleccionar una tarea puedes consultar su salida estándar y de error desde el panel. Para mantener la respuesta ligera, si un registro supera 64 KB se muestran sus últimos 64 KB. Las tareas reutilizadas desde caché no generan registros nuevos. La salida puede contener datos sensibles; revísala antes de compartirla.

En Comparar ejecuciones, elige una ejecución anterior y otra posterior. El panel muestra las tareas que cambiaron, sus estados y las rutas afectadas. Los valores del entorno y los comandos quedan fuera de la comparación.

## Primer flujo

Para crear un proyecto de ejemplo en una carpeta nueva o existente

```sh
python -m runledger init mi-proyecto
python -m runledger run mi-proyecto/workflow.json report --explain
```

El comando crea `workflow.json`, `tasks.py` y `sales.csv`, además de un README con instrucciones y un `.gitignore` si no existen. Conserva los README y archivos de exclusión existentes. Si alguno de los tres archivos del ejemplo ya existe, el comando se detiene sin sobrescribirlo. El flujo usa `python` del entorno activo, por lo que conviene activar el entorno virtual antes de ejecutarlo. Cambia `sales.csv` y repite la ejecución para comprobar la invalidación de caché.

Para renombrar una tarea y actualizar las referencias de sus dependientes, previsualiza el cambio

```sh
runledger task rename workflow.json run collect --dry-run
runledger task rename workflow.json run collect
```

El comando valida el flujo completo antes de guardarlo. El historial conserva los nombres originales. Usa `--json` para consultar los dependientes directos actualizados.

Para crear una tarea a partir de un módulo local, usa `--module` con `init` o `task add`

```sh
runledger init . --module sales.report --output build/report.md --language en
runledger task add workflow.json publish --module sales.publish --input build/report.md --output build/published.md --depends-on run
```

El módulo debe existir en la raíz o en `src/` de forma inequívoca. Para `src/`, la tarea generada configura `PYTHONPATH=src`. Usa `--module sales` para un paquete con `sales/__main__.py`.

Añade `--dry-run` a `task add` para validar el flujo y ver la definición de la tarea sin modificar el archivo. Usa `--json` para obtener el resultado en JSON y omite `--dry-run` para guardar.

Para quitar una tarea llamada `publish` de un flujo existente, revisa primero el cambio

```sh
runledger task remove workflow.json publish --dry-run
runledger task remove workflow.json publish
```

Si otras tareas dependen de ella, usa `--cascade --dry-run` para ver qué tareas se quitarían y omite `--dry-run` para aplicar el cambio. Debe quedar al menos una tarea. Solo se modifican las definiciones del flujo. Los scripts, las salidas y el historial se conservan. `--json` devuelve el resultado en JSON.

Desde el directorio del repositorio ejecuta

```sh
python -m runledger plan examples/basic/workflow.json report
python -m runledger run examples/basic/workflow.json report
python -m runledger run examples/basic/workflow.json report
python -m runledger history --root examples/basic
```

Para ver una planificación por rondas sin ejecutar comandos ni crear estado local, usa

```sh
python -m runledger plan examples/basic/workflow.json report --schedule --jobs 2 --json
```

Cada ronda respeta las dependencias, el límite de tareas simultáneas y los recursos exclusivos. La planificación agrupa tareas suponiendo que cada ronda termina antes de la siguiente. La ejecución real puede iniciar una tarea antes si sus dependencias y recursos ya están disponibles. El plan no estima duraciones ni decisiones de caché.

Para estimar la duración con un número de trabajadores a partir de una ejecución anterior, usa

```sh
python -m runledger run examples/basic/workflow.json report --no-cache
python -m runledger plan examples/basic/workflow.json report --estimate-from RUN_ID --jobs 2 --json
```

La estimación respeta las dependencias y los recursos y usa las duraciones registradas. Las tareas seleccionadas deben haberse ejecutado sin caché en la referencia. Si cambia el flujo o faltan mediciones, el comando termina con código 1. La carga del equipo y los servicios externos pueden afectar a la duración real.

El resultado incluye la duración secuencial, la aceleración estimada, la ruta crítica y el tiempo total de uso de cada recurso exclusivo. Estas cifras ayudan a explicar los límites del paralelismo y excluyen el coste de planificación.

Para comparar números de trabajadores con la misma referencia, usa

```sh
python -m runledger plan examples/basic/workflow.json report --estimate-from RUN_ID --scale-to 6 --json
```

La comparación incluye de 1 a 6 trabajadores y muestra la duración estimada, la aceleración y los segundos ahorrados respecto al número anterior. El primer valor no tiene ahorro anterior. El límite debe estar entre 1 y 64. Usa `--scale-to` con `--estimate-from` y sin `--jobs` ni `--schedule`. Se aplican los mismos requisitos de la referencia. Las estimaciones pueden variar de forma no monótona porque el planificador prioriza las tareas según el orden del flujo.

Para exportar las tareas seleccionadas y sus dependencias en formato Graphviz DOT, ejecuta

```sh
python -m runledger plan examples/basic/workflow.json report --dot > workflow.dot
```

El grafo incluye nombres de recursos y omite comandos y variables de entorno. Con Graphviz instalado, usa `dot -Tsvg workflow.dot -o workflow.svg` para ver el resultado.

Para un diagrama que se renderice en GitHub Markdown, usa Mermaid

```sh
python -m runledger plan examples/monorepo/workflow.json --mermaid
```

Pega la salida en un bloque de código `mermaid`. Ambos formatos aceptan tareas finales e incluyen sus dependencias. La exportación de grafos es incompatible con `--json`, `--schedule`, `--estimate-from`, `--scale-to` y `--jobs`.

La primera ejecución genera `examples/basic/build/summary.json` y `report.md`. La segunda reutiliza ambos resultados si las entradas y salidas siguen coincidiendo. Consulta una ejecución con `python -m runledger show ID --root examples/basic`. El identificador admite un prefijo único. Usa `python -m runledger verify ID --root examples/basic` para comprobar los archivos actuales frente a las huellas y los permisos guardados. Los registros antiguos pueden contener solo huellas.

Para identificar la cadena de dependencias más larga según las duraciones registradas, ejecuta

```sh
python -m runledger timing ID --root examples/basic --json
```

El resultado incluye el tiempo total, la suma de las duraciones medidas y la ruta crítica. La ruta considera las dependencias y el tiempo de cada tarea, incluidas las comprobaciones de caché. Los recursos compartidos y el límite de tareas simultáneas pueden aumentar el tiempo total. Si faltan datos de dependencias o duraciones, se omite la ruta crítica. Un registro marcado como correcto también se considera incompleto si alguna tarea tiene un resultado fallido o desconocido. La lista JSON `invalid_outcomes` identifica esas tareas.

Usa `python -m runledger timeline ID --root DIRECTORIO` para dibujar los intervalos de las tareas en una escala común. Añade `--json` para obtener los segundos desde el inicio, el máximo de tareas activas y los tiempos ocupado e inactivo. Los intervalos usan las fechas de los eventos e incluyen el tiempo de planificación. Las tareas omitidas no tienen intervalo. Si falta el evento final de una tarea iniciada, las métricas de solapamiento quedan sin calcular. Las ejecuciones antiguas sin historial de eventos no se pueden dibujar.

Para exportar una línea temporal completa a un visor del formato Chrome Trace Event, como Perfetto, usa

```sh
python -m runledger timeline ID --root DIRECTORIO --trace > trace.json
```

Abre el JSON en el visor. Los intervalos usan microsegundos desde el inicio de la ejecución. Los carriles muestran el solapamiento y no identifican hilos del sistema operativo. Las tareas omitidas se excluyen y las líneas temporales incompletas no se pueden exportar.

En el panel, selecciona una ejecución terminada y pulsa **Ver línea temporal**. Selecciona el nombre de una tarea en el gráfico para abrir sus detalles. El panel carga la línea temporal cuando la solicitas.

En las ejecuciones completadas con datos suficientes, el panel muestra también la ruta crítica sobre el grafo y resalta sus tareas en dorado.

Para comparar una ejecución con una referencia, usa

```sh
python -m runledger timing DESPUES_ID --baseline ANTES_ID --root PROJECT_DIR --json
```

La comparación incluye los cambios en tiempo total, suma de tareas, ruta crítica y duración por tarea. Un valor positivo indica que la ejecución posterior tardó más. Las tareas sin una medición comparable no tienen diferencia calculada. La caché, la carga del equipo y los cambios del flujo pueden influir en los tiempos.

Añade `--max-regression 2` a la comparación para permitir hasta dos segundos adicionales de tiempo total. El código de salida es 0 dentro del presupuesto, 1 si se supera y 2 si faltan datos comparables o los argumentos no son válidos. El JSON incluye el objeto `budget`. Ambas ejecuciones deben tener mediciones completas, los mismos nombres y estados de tarea y las mismas opciones de ejecución y trabajadores. Así una ejecución en caché no oculta una regresión de una ejecución completa. La carga del equipo puede influir en los resultados.

En el panel, compara dos ejecuciones, indica el aumento máximo por tarea y pulsa **Comprobar presupuesto**. El resultado muestra las diferencias y destaca las tareas que superan el límite. La comprobación no ejecuta tareas y aplica las mismas reglas de comparabilidad que la CLI.

Usa `--max-task-regression 0.5` para detectar cualquier tarea que tarde más de 0,5 segundos adicionales. Se puede combinar con `--max-regression` y también funciona con `bundle timing`. El objeto JSON `task_budget` incluye la diferencia de cada tarea y si supera el límite. Se aplican las mismas reglas de comparabilidad y códigos de salida.

Con `--baseline-pinned`, Runledger elige la ejecución fijada anterior más reciente que tenga mediciones comparables. Excluye la ejecución actual y las posteriores. El JSON incluye `baseline_selection` con el ID elegido. Si no hay una referencia comparable, devuelve el código 2 y el motivo `no_comparable_pinned_run`. Para presupuestos de tiempo total también se requiere una medición de ese tiempo.

~~~sh
runledger pin BEFORE_ID --root DIRECTORIO
runledger timing AFTER_ID --baseline-pinned --root DIRECTORIO --max-task-regression 0.5 --json
~~~

Elige `--baseline-pinned` o `--baseline` en cada consulta.

Para comparar con una mediana, usa `--baseline-history N` y, opcionalmente, `--min-samples M`.

~~~sh
runledger timing AFTER_ID --baseline-history 10 --min-samples 5 --root DIRECTORIO --max-task-regression 0.5 --json
~~~

Se seleccionan ejecuciones anteriores comparables de la definición de flujo coincidente más reciente, hasta N muestras. Se calcula la mediana por separado para el tiempo total, la ruta crítica y cada tarea. Los IDs aparecen en `baseline_selection.run_ids`. El mínimo predeterminado es tres o N si N es menor. Si faltan muestras, el código de salida es 2 y el motivo es `insufficient_comparable_history`. Elige una sola opción de referencia.

El historial incluye ejecuciones del flujo correctas aunque una comprobación posterior del presupuesto haya fallado. Una demora persistente puede incorporarse a la mediana con el tiempo. Usa una referencia fijada para conservar una referencia de versión estable.

Ambos presupuestos requieren el mismo nombre de archivo del flujo. La definición puede cambiar si coinciden el grafo de tareas y las condiciones de ejecución. Los registros sin nombre de archivo no sirven para aplicar un presupuesto.

Para resumir el historial usa `python -m runledger stats --root DIRECTORIO --limit 50 --json`. Agrupa ejecuciones correctas con mediciones completas según el flujo, los estados de las tareas, los trabajadores y las opciones de caché. Cada grupo incluye mínimo, mediana, percentil 95 por rango más próximo y máximo del tiempo total, la ruta crítica y cada tarea. El límite cuenta los registros recientes examinados, incluidos los omitidos. Consulta el número de muestras al interpretar percentiles.

Añade `--inputs` para comprobar también las entradas de cada tarea frente a sus huellas y permisos registrados. Por ejemplo, `python -m runledger verify ID --root examples/basic --inputs --json` devuelve las comprobaciones separadas en `files` y `inputs`. Si faltan datos de entradas en un registro antiguo, el estado será `unverifiable` y `unavailable_inputs` indicará las tareas afectadas.

Para comprobar la reproducibilidad, pasa `--workflow examples/basic/workflow.json` junto a `--root examples/basic`. El archivo del flujo debe ser el registrado en la ejecución. Un archivo diferente se indica como modificado aunque tenga el mismo contenido. Los registros sin identidad del flujo no se pueden verificar. También se comprueban las entradas, el plan seleccionado, los comandos, las huellas de los ejecutables y el entorno actual frente al registro. Los cambios en una dependencia invalidan sus consumidores. El resultado `reproducibility` indica los campos afectados sin mostrar valores del entorno ni argumentos de comandos. No se ejecutan tareas. La comprobación se limita al proyecto y entorno locales y no garantiza resultados idénticos de servicios externos.

Una ejecución correcta con metadatos incoherentes de tareas, plan o salidas declaradas también se marca como `unverifiable`. El campo JSON `record_issues` identifica las incoherencias. Usa `audit` para comprobar el historial completo.

Para instalar el comando en un entorno virtual

```sh
python -m pip install -e .
python -m runledger --help
```

La ayuda aparece en inglés por defecto. Define `RUNLEDGER_HELP_LANGUAGE=es` en el entorno para mostrar las descripciones en español.

Exporta las estadísticas con `python -m runledger stats --root DIRECTORIO --markdown > tiempos.md`. El informe incluye identificadores y opciones de ejecución por grupo.

Los límites globales de tiempo distintos generan grupos separados. El informe y el panel muestran el límite configurado cuando existe.

Las ejecuciones con `--resume` forman un grupo separado aunque no reutilicen tareas. Los registros antiguos sin opciones de ejecución se omiten.

El panel ofrece **Tiempos históricos**. Pulsa **Consultar tiempos** para ver percentiles agrupados del tiempo total y la ruta crítica. Despliega **Tareas** para consultar cada tarea. Actualiza el panel después de nuevas ejecuciones.

## GitHub Actions

El parámetro opcional `base` selecciona tareas afectadas desde una referencia Git. Usa `fetch-depth: 0` en el checkout si la referencia no está disponible. Si ninguna tarea resulta afectada, `status` vale `no_tasks` y `run-id` queda vacío. La selección solo considera entradas, salidas y el archivo del flujo declarados. Ejecuta el flujo completo si otros archivos pueden influir en él.

Activa `review-workflow: 'true'` con `base` y `summary: 'true'` para añadir la comparación de definiciones al resumen. El archivo debe existir en la referencia base. La comparación omite argumentos y valores del entorno.

Para aplicar un presupuesto de tiempo total, indica `timing-baseline` con el ID de una ejecución guardada y `max-regression` con el aumento permitido en segundos. Puedes ejecutar primero la acción con `no-cache: 'true'` y pasar su `run-id` a un segundo paso con el mismo flujo y opciones. La referencia debe existir en el historial local del proyecto. Las salidas `timing-status` y `wall-delta-seconds` indican el resultado. Una regresión devuelve 1 y las mediciones no comparables devuelven 2. No combines el presupuesto con `base`.

Configura `run-timeout: '60'` para limitar el flujo completo a 60 segundos. Al agotarse el límite se interrumpen las tareas activas y el paso falla con código 124. La salida `interruption` indica `run_timeout`. Usa el mismo límite en la referencia temporal y la comparación.

Para limitar el aumento de cada tarea, usa `max-task-regression: '0.5'` con la misma referencia. Puedes combinarlo con `max-regression`. Las salidas `task-timing-status` y `max-task-delta-seconds` indican el resultado y la mayor diferencia entre tareas cuando hay datos comparables. El resumen incluye las tareas que superaron el límite. También funciona con referencias portátiles.

Para trabajos separados, exporta la referencia con `bundle-path`, transfiere el ZIP como artefacto y pasa su ruta como `timing-baseline-bundle` en lugar de `timing-baseline`. Usa `timing-baseline-sha256` obtenido de un canal de confianza para verificar el archivo. El paquete contiene dependencias y opciones de ejecución para comparar. Los paquetes antiguos sin ese contexto no sirven como referencia temporal. Usa equipos y sistemas operativos comparables para interpretar los tiempos.

En un espacio de trabajo persistente, usa `timing-baseline-pinned: 'true'` junto con un límite de regresión. La acción elige la referencia fijada anterior más reciente que sea comparable y publica `timing-baseline-id`. Fija la referencia con `runledger pin ID --root DIRECTORIO` antes de la acción. Las opciones de ID local, paquete y referencia fijada son excluyentes. Si no hay una referencia comparable, el paso termina con código 2. Los ejecutores alojados suelen empezar con un espacio limpio. Usa un paquete transferido cuando no haya historial.

Para usar una mediana en un espacio persistente, configura `timing-baseline-history: '10'` y `timing-min-samples: '5'` junto con un límite de regresión. La acción publica los IDs seleccionados en `timing-baseline-samples` y en el resumen del paso. Esta opción es excluyente con las demás referencias. Si faltan muestras comparables, el paso termina con código 2.

La acción compuesta incluida instala Runledger, ejecuta el flujo y añade un informe en inglés al resumen del trabajo. Consulta el [ejemplo de configuración](usage.en.md#github-actions) y fija un SHA completo para reproducir la versión utilizada.

La acción acepta `workflow`, `targets`, `jobs`, `no-cache`, `restore`, `keep-going` y `summary`. Devuelve `run-id` y `status`. Un flujo fallido hace fallar el paso. El resumen incluye nombres y rutas, pero omite argumentos, valores de entorno y salida de consola. Los ejecutores alojados son temporales y requieren guardar el estado explícitamente para reutilizarlo entre trabajos.

Antes de ejecutar, la acción valida el flujo y los nombres de las tareas. Si el flujo es inválido, muestra el código de diagnóstico y, cuando están disponibles, la ubicación JSON o la línea y columna. El diagnóstico omite argumentos y valores del entorno.

Indica en `force` nombres de tareas separados por espacios para repetirlas y conservar otros resultados válidos de la caché. Las tareas deben pertenecer al plan seleccionado. `force` no se puede combinar con `no-cache`.

Con `show-logs: 'true'` se muestran las últimas salidas de las tareas fallidas, hasta 16 KiB por flujo de salida y 64 KiB en total. Los registros pueden contener secretos. Activa esta opción solo si el registro del trabajo puede contener esa información.

Con `include-graph: 'true'` y `summary: 'true'`, el resumen incluye un grafo Mermaid con las tareas, dependencias y resultados registrados. El grafo omite comandos, valores de entorno y salida de consola. Si faltan dependencias válidas, se indica que el grafo no está disponible.

Indica `bundle-path` con una ruta ZIP nueva en un directorio existente para exportar evidencia portátil, incluso si falla la ejecución. La salida `bundle-path` contiene la ruta absoluta cuando se exporta correctamente. El paquete omite los registros de consola. Para conservarlo, usa un paso de carga de artefactos con `if: always() && steps.ledger.outputs.bundle-path != ''`. Una ejecución omitida no genera paquete. Nunca se sobrescriben archivos existentes.

Configura `junit-path: ${{ runner.temp }}/runledger.xml` para exportar resultados JUnit. La salida `junit-path` contiene la ruta absoluta. El archivo se crea también si la ejecución falla o se interrumpe, y el paso conserva su código de salida. Usa `if: always()` para cargarlo después de un fallo. La ruta debe ser nueva y su directorio debe existir. Una ejecución omitida por selección de cambios no genera informe.

Activa `bundle-include-artifacts: 'true'` junto con `bundle-path` para incluir el contenido de los archivos de salida. Estos archivos pueden contener datos sensibles. El valor predeterminado es `false`. Las salidas descargadas se recuperan con `runledger bundle unpack RUTA DIRECTORIO_NUEVO --sha256 HUELLA`.

Cuando se exporta un paquete, `bundle-sha256` contiene su huella SHA-256. Úsala con `runledger bundle verify RUTA --sha256 HUELLA` para verificar el archivo descargado. Conserva la huella en un canal de confianza separado del artefacto.

## Definir un flujo

La instalación también puede realizarse con `python -m pip install .` desde el repositorio.

El archivo JSON contiene un objeto `tasks`. Cada tarea requiere una lista `argv` con el programa y sus argumentos.

Usa `"{python}"` como primer elemento de `argv` para ejecutar el mismo intérprete de Python que usa Runledger, sin depender de un comando `python` en `PATH`. Solo se sustituye el ejecutable.

```json
{
  "tasks": {
    "build": {
      "argv": ["{python}", "build.py"],
      "inputs": ["build.py", "source.csv"],
      "outputs": ["result.json"],
      "cache": true,
      "timeout": 60,
      "retries": 2,
      "retry_delay": 3,
      "retry_codes": [75]
    }
  }
}
```

- `depends_on` enumera las tareas previas. Una entrada producida por otra tarea requiere una dependencia directa o transitiva.
- `cwd` selecciona un directorio de trabajo existente relativo al directorio del flujo, como `"services/api"`. Por defecto se usa el directorio del flujo. Las rutas relativas del ejecutable y de `PATH` se resuelven desde ese directorio. Las entradas, salidas y patrones siguen siendo relativos al directorio del flujo. Cambiar `cwd` o su destino simbólico invalida la caché.
- `inputs` y `outputs` contienen rutas de archivos normalizadas relativas al directorio del flujo. Usa `/` entre segmentos, como en `build/result.txt`. Se rechazan los separadores repetidos o finales, los segmentos `.` y `..`, las rutas fuera del proyecto y las del estado interno. Las mismas reglas se aplican a `cwd`, que también acepta `.` para el directorio del flujo.
- Cada archivo de salida debe tener una ruta distinta. Un archivo de salida no puede ser el directorio superior de otro archivo de salida.
- `input_globs` añade conjuntos de archivos, por ejemplo `["data/**/*.csv"]`. Los patrones son relativos a la raíz y distinguen mayúsculas. `*` coincide dentro de un segmento y `**` con cero o más directorios. Los archivos añadidos o eliminados invalidan la caché. Se permiten conjuntos vacíos. Se omiten directorios enlazados, `.git` y `.runledger`. Los archivos encontrados deben resolverse dentro del proyecto. Las salidas coincidentes requieren depender de su productor, aunque todavía no existan o se alcancen mediante un enlace de archivo. Usa `verify ID --inputs` para comprobar cambios en el conjunto.
- `input_excludes` elimina coincidencias de `input_globs`, por ejemplo `["data/tmp/**", "**/*.bak.csv"]`. Requiere `input_globs` y usa las mismas reglas. Los archivos declarados explícitamente en `inputs` siguen registrados aunque coincidan con una exclusión.
- Con `require_input_globs` en `true`, cada patrón debe encontrar al menos un archivo después de aplicar las exclusiones. Si faltan coincidencias, la tarea se bloquea antes de ejecutar el comando o reutilizar la caché. Los archivos de dependencias cuentan cuando están disponibles. El valor predeterminado es `false`. Usa `--require-input-globs` con `init --script` o `task add` para activarlo.
- Si un patrón obligatorio pierde sus coincidencias después de una ejecución correcta, `verify --workflow` marca la tarea y sus dependientes como modificados. El resultado muestra los patrones y las rutas previamente registradas cuando están disponibles.
- `cache` está desactivado por defecto y requiere al menos una salida. Se comprueban los hashes de las salidas existentes antes de reutilizarlas. Si faltan o han cambiado, la tarea vuelve a ejecutarse.
- En macOS y Windows se rechazan nombres de tareas o salidas que solo difieren en mayúsculas. En Windows se rechazan también los [nombres reservados y caracteres no válidos](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file).
- `env` añade variables de entorno explícitas. Solo se hereda `PATH` y, en Windows, `SYSTEMROOT`. La huella incluye el entorno utilizado, el ejecutable, las entradas y los resultados de las dependencias.
- `pass_env` indica las variables obligatorias que se heredan del proceso actual, por ejemplo `["API_TOKEN"]`. Define sus valores en la terminal o en tu gestor de secretos. Si faltan, la tarea queda bloqueada y `doctor` y `preview` lo indican. Los nombres deben ser únicos y no coincidir con los de `env`, sin distinguir mayúsculas. Los valores intervienen en la huella del entorno y se omiten de la procedencia registrada. Los comandos pueden imprimir secretos o escribirlos en archivos, así que revisa los registros y artefactos antes de compartirlos.
- `resources` enumera recursos exclusivos de la tarea, por ejemplo `["test_db", "browser"]`. Dos tareas que comparten un nombre esperan a que la otra termine, incluso durante reintentos y pausas. Los nombres distinguen mayúsculas y minúsculas. Los bloqueos se aplican dentro de una ejecución. Las tareas sin recursos compartidos pueden seguir ejecutándose en paralelo con `--jobs`.
- `timeout` indica el tiempo máximo de cada intento en segundos.
- `total_timeout` limita en segundos el tiempo combinado de los intentos y las pausas de una tarea. Es opcional y debe ser positivo. Se aplica al ejecutar el comando, después de comprobar la caché. Si se agota, la tarea falla y no se inicia otro intento. La terminación del proceso puede añadir tiempo de limpieza.
- `retries` permite entre 0 y 10 reintentos tras un código de salida distinto de cero o un tiempo límite agotado. El valor predeterminado es 0. Los errores al iniciar el proceso y las cancelaciones detienen la tarea. Cada intento queda registrado en `attempts` cuando se habilitan reintentos, y sus salidas se concatenan en los registros de la tarea. Puedes consultar los intentos en la terminal, el panel y el informe Markdown. Activa esta opción solo si repetir el comando es seguro, ya que un intento fallido puede haber producido efectos parciales.
- `retry_delay` indica la pausa fija entre intentos en segundos, de 0 a 3600. El valor predeterminado es 0. La pausa se puede interrumpir al cancelar una ejecución. Runledger vuelve a comprobar las entradas antes de lanzar el siguiente intento. La pausa cuenta para la duración total de la tarea y queda fuera de su `timeout`.
- `retry_codes` limita los reintentos a los códigos de salida indicados. Sin esta opción se reintenta cualquier código distinto de cero. Una lista vacía permite reintentar únicamente los tiempos límite agotados. Los códigos deben ser enteros distintos y no nulos. Los tiempos límite se reintentan mientras queden intentos disponibles.

La opción `run --jobs 2` permite ejecutar hasta dos tareas independientes a la vez. El valor predeterminado es 1. Si una tarea falla, no se inician más tareas y se espera a las que ya estaban en ejecución. Declara las dependencias de cualquier archivo compartido y evita efectos externos simultáneos. Al interrumpir o agotar el tiempo, Runledger termina el grupo de procesos de la tarea en POSIX. En Windows intenta terminar el árbol de procesos con la utilidad del sistema `taskkill` y, si hace falta, termina el proceso directo. Los procesos separados o que no se puedan terminar pueden seguir ejecutándose.

Añade `--keep-going` para completar las ramas independientes después de un fallo. Las tareas que dependen de una tarea fallida u omitida quedan como `skipped` y registran sus dependencias bloqueantes. La ejecución termina con código 1 si alguna tarea falla. La opción funciona también con `--jobs 1`.

Usa `run --run-timeout 60` para limitar toda la ejecución a 60 segundos, incluidos la planificación, las comprobaciones de caché y las pausas entre intentos. Al agotarse el límite se interrumpen las tareas activas y no se inician otras. El registro queda como `interrupted` con `interruption: "run_timeout"` y la CLI devuelve 124. Puedes reutilizar tareas completadas y verificadas con `--resume ID`. La limpieza de procesos puede añadir tiempo. El límite debe ser un número finito positivo.

Runledger comprueba el archivo del flujo antes de empezar y durante la ejecución. Si cambia su contenido, interrumpe las tareas activas y no inicia otras. El registro indica `interruption: "workflow_changed"` y la CLI devuelve 130. Vuelve a cargar el flujo antes de reanudarlo. Los cambios de formato también alteran la huella del archivo. Las comprobaciones son periódicas y se repiten antes de registrar una ejecución correcta.

Antes de registrar el éxito, Runledger vuelve a comprobar el contenido y los permisos de las salidas de las tareas completadas. Si una salida cambió o desapareció, la ejecución queda `interrupted` con `interruption: "outputs_changed"` y la CLI devuelve 130. El registro local incluye las tareas y rutas afectadas en `changed_outputs`. Al reanudar solo se reutilizan las salidas que coinciden.

Después comprueba las huellas de las tareas con las entradas, el ejecutable y el entorno actuales. Si una huella cambió o no se pudo comprobar, la ejecución queda `interrupted` con `interruption: "fingerprint_unverified"` y devuelve 130. El registro local incluye las tareas, los motivos y las rutas de entrada modificadas o ausentes en `fingerprint_checks`. El panel y `verify --workflow` también muestran estas rutas. Al reanudar se comprueban de nuevo las huellas.

El estado de la ejecución seleccionada en el panel y los informes locales Markdown y HTML muestran el motivo de las interrupciones conocidas, como cambios del flujo, límites agotados, cancelaciones y ejecuciones abandonadas.

Runledger busca el ejecutable en el `PATH` de la tarea y utiliza la ruta encontrada para calcular la huella y lanzar el proceso. Las rutas relativas del ejecutable y de `PATH` se interpretan desde el directorio de trabajo de la tarea. En Windows, `PATHEXT` puede configurarse en `env`. Los archivos `.bat` y `.cmd` requieren invocar explícitamente su intérprete. La resolución explícita evita diferencias de búsqueda descritas en la [documentación de subprocess](https://docs.python.org/3/library/subprocess.html#popen-constructor).

Los comandos se ejecutan sin intérprete de órdenes. Ejecuta únicamente flujos de confianza. Las tareas tienen los permisos de tu usuario y pueden modificar archivos o acceder a la red.

Para recuperar salidas desde el almacén local usa `--restore`.

```sh
python -m runledger run examples/basic/workflow.json report --restore --explain
```

La opción puede sobrescribir archivos de salida modificados. Antes de restaurar, Runledger verifica los artefactos y rechaza destinos con enlaces simbólicos. Si falta un artefacto o está dañado, vuelve a ejecutar la tarea. Los resultados nuevos de tareas con caché se guardan en `.runledger/objects/`. Los registros antiguos pueden requerir una ejecución con `--no-cache` para incorporar sus artefactos.

Runledger prepara todos los archivos antes de reemplazar las salidas. Si falla esa preparación, las salidas existentes quedan intactas. Si falla un reemplazo, intenta recuperar los archivos anteriores y eliminar las salidas nuevas. Si también falla la recuperación, el error identifica las copias `.runledger-backup-*` conservadas para recuperarlas manualmente. Una caída del proceso o del equipo puede interrumpir la operación.

Para consultar artefactos sin referencias usa `python -m runledger prune --root DIRECTORIO`. Añade `--apply` para eliminarlos. La limpieza conserva las huellas citadas por la caché y el historial, y se detiene si no puede comprobar los registros. `--json` ofrece una salida estructurada.

La limpieza también se detiene ante ejecuciones incompletas, salidas que contradicen su procedencia o entradas de caché sin una ejecución de origen coincidente. Usa `audit` para localizar incidencias antes de revisar el estado manualmente.

La reutilización comprueba que la huella, las salidas y los permisos guardados en la caché coincidan con su tarea de origen. Si la referencia es inválida, la tarea se ejecuta de nuevo. La auditoría y la limpieza también detectan permisos alterados.

Para comprobar la integridad del estado local usa `python -m runledger audit --root DIRECTORIO`. Revisa la estructura del historial, los archivos de salida estándar y error, las referencias de caché y las huellas de los artefactos almacenados. Añade `--json` para obtener los recuentos y las incidencias de forma estructurada. El comando devuelve 1 si encuentra incidencias y 2 si no puede acceder al estado o hay otra ejecución activa. Durante la comprobación reserva el bloqueo del proyecto y no modifica los registros. Para contrastar los archivos actuales del proyecto con una ejecución concreta, usa `verify ID`.

Para los reintentos registrados, la auditoría comprueba que los rangos de bytes estén ordenados y que quepan en los archivos stdout y stderr. Los rangos truncados o superpuestos se indican como `invalid_attempt_ranges`. Los intentos antiguos sin rangos siguen siendo legibles.

La auditoría también comprueba las tareas planificadas y el origen de los resultados reutilizados, restaurados o reanudados. Las referencias ausentes, incoherentes o cíclicas impiden limpiar el historial. La reanudación y su vista previa también comprueban la cadena de origen y rechazan referencias rotas antes de reutilizar un resultado.

### Buscar en el historial

```sh
runledger history --root DIRECTORIO --status failed --task build --limit 10 --json
runledger history --root DIRECTORIO --status failed --limit 10 --offset 10
```

Repite `--status` o `--task` para coincidir con cualquiera de sus valores. Los filtros de estado y tarea se combinan. Los nombres se comparan con las tareas registradas. Los resultados se ordenan del más reciente al más antiguo y se paginan después de filtrar. El historial puede cambiar entre consultas si hay ejecuciones activas.

### Eliminar ejecuciones antiguas

Consulta primero las ejecuciones seleccionadas con

```sh
python -m runledger prune-runs --root DIRECTORIO --keep 20
```

Añade `--apply` para borrar los directorios seleccionados y sus registros de salida. Se conservan las 20 ejecuciones más recientes, las fijadas, los orígenes de caché y las ejecuciones referenciadas por tareas conservadas en caché, restauradas o reanudadas. El total puede superar 20. Runledger comprueba antes la integridad del historial y rechaza directorios con archivos desconocidos. Las salidas del proyecto y los artefactos permanecen en disco. Usa `prune` por separado para consultar los artefactos sin referencias.

Añade `--older-than-days 30` para conservar también todas las ejecuciones iniciadas en los últimos 30 días. Solo se seleccionan ejecuciones anteriores al límite UTC y fuera de las `--keep` más recientes. Las marcas y referencias siguen protegiéndolas. La vista previa y el JSON muestran la fecha límite. La antigüedad debe ser un número entero positivo de días.

```sh
runledger prune-runs --root DIRECTORIO --keep 20 --older-than-days 30 --json
```

Fija una referencia o una investigación importante antes de limpiar el historial. Usa el ID completo o un prefijo único de al menos cuatro caracteres.

```sh
runledger pin ID --root DIRECTORIO --note "Referencia de versión"
runledger pins --root DIRECTORIO --json
runledger unpin ID --root DIRECTORIO
```

Las marcas también protegen los orígenes de resultados reutilizados o reanudados. Al quitar una marca, la ejecución puede eliminarse en una limpieza futura si ninguna otra regla la protege. Repetir `pin` conserva la nota original. `audit` detecta índices de marcas inválidos o ejecuciones fijadas ausentes y bloquea la limpieza.

En el panel, activa **Solo fijadas** para consultar las referencias y sus notas. El panel del proyecto es de solo lectura. Usa la CLI para añadir o quitar marcas.

Para liberar orígenes antiguos de caché, consulta `runledger prune-cache --root DIRECTORIO --keep 100` y añade `--apply` para eliminar las entradas seleccionadas. Se ordenan por la fecha de inicio de su ejecución de origen. `--keep 0` vacía la caché. Los registros y las salidas existentes se conservan. Después consulta `prune-runs` y `prune` para liberar el historial y los artefactos sin referencias. Cada paso requiere su propio `--apply` para borrar datos.

El borrado es permanente. Si se interrumpe la limpieza, `audit` detecta los directorios temporales y bloquea nuevas limpiezas. Previsualiza la recuperación y restaura las entradas intactas con

```sh
runledger recover-prune --root PROJECT_DIR --json
runledger recover-prune --root PROJECT_DIR --apply
runledger audit --root PROJECT_DIR
```

La recuperación comprueba registros y orígenes de caché, rechaza destinos existentes y elimina solo directorios temporales vacíos. No puede recuperar archivos ya borrados. Los archivos desconocidos y conflictos requieren revisión manual. El comando devuelve 1 si la auditoría posterior detecta incidencias.

Para prever la reutilización de caché sin ejecutar comandos usa

```sh
python -m runledger preview examples/basic/workflow.json report --json
python -m runledger preview examples/basic/workflow.json report --no-cache --json
```

La vista previa indica `cached`, `execute`, `deferred` o `blocked`. Una tarea queda pendiente de evaluar si alguna dependencia va a ejecutarse. Los archivos de entrada y ejecutables ausentes bloquean la tarea. Sus dependientes también quedan bloqueadas con el motivo `dependency_blocked` y los nombres de las dependencias que las bloquean. La previsión usa el estado actual y puede cambiar antes de ejecutar el flujo.

Usa `--no-cache` para prever una ejecución forzada. Las tareas con caché reciben el motivo `forced` y sus dependientes quedan pendientes. Esta opción no se puede combinar con `--restore` ni con `--resume`.

Para repetir una tarea concreta, añade `--force TAREA` a `run` o `preview`. Repite la opción para varias tareas. Por ejemplo, `runledger run workflow.json report --force summarize` vuelve a ejecutar `summarize` y reutiliza otros resultados si sus huellas coinciden. Las tareas forzadas también omiten la reanudación y la restauración. Deben pertenecer al plan seleccionado y `--force` no se puede combinar con `--no-cache`.

Si falta el directorio de trabajo o la ruta no es un directorio, `preview` bloquea la tarea e incluye la ruta y el motivo `working_directory_missing` o `working_directory_not_directory`. Las tareas dependientes quedan bloqueadas con el motivo `dependency_blocked`.

Para `unavailable_input`, la salida JSON incluye una lista `issues` con cada ruta y su código `input_missing` o `input_not_file`. La vista de texto también muestra esas rutas.

Añade `--restore` a `preview` para comprobar los artefactos que podría recuperar `run --restore`. El estado `restorable` indica una restauración viable sin escribir archivos. La vista previa usa las huellas y los permisos verificados para predecir la reutilización de tareas posteriores, incluidas las entradas por patrones. Las tareas cuyas dependencias deben ejecutarse quedan pendientes. Si falta un artefacto válido, la tarea se marca para ejecución.

Para ver las decisiones de caché durante una ejecución

```sh
python -m runledger run examples/basic/workflow.json report --explain
```

El historial y la salida de `run --json` incluyen `cache.reason` y `cache.paths` por tarea. Los motivos posibles son `hit`, `missing_entry`, `invalid_entry`, `unreadable_entry`, `missing_outputs`, `changed_outputs`, `unreadable_outputs`, `disabled`, `forced`, `restored` y `artifact_unavailable`. Un registro con `not_checked` indica que la tarea falló antes de consultar la caché. `missing_entry` puede indicar una huella nueva.

Al terminar un comando, Runledger vuelve a comprobar las entradas y el ejecutable. Si detecta cambios, marca la tarea como fallida y evita guardar su resultado en caché. Los archivos que el comando haya escrito permanecen disponibles para inspección. La comprobación compara los estados inicial y final.

Runledger repite la comprobación antes de aceptar un resultado de caché, restaurado o reanudado. Si las entradas cambian durante la restauración, los archivos restaurados pueden permanecer en disco y la tarea se marca como fallida.

### Explicar cambios antes de ejecutar

Usa `explain --against ID --restore` para comparar también las tareas que reutilizarían resultados después de restaurar artefactos verificados. La consulta no escribe archivos.

Compara el flujo actual con una ejecución guardada sin ejecutar comandos ni escribir estado.

```sh
python -m runledger explain examples/basic/workflow.json report --against ID
python -m runledger explain examples/basic/workflow.json report --against ID --json
```

La comparación muestra los campos de huella y las rutas de entrada que cambiaron. Omite los valores del entorno y los comandos. Una tarea dependiente queda pendiente si su predecesora se ejecutaría, porque aún se desconocen sus nuevas salidas. Las entradas ausentes y los registros antiguos sin procedencia pueden impedir la comparación. La referencia debe pertenecer al directorio del proyecto del flujo.

La caché depende de que declares todas las entradas relevantes. Las tareas que dependen de la hora, de servicios externos o de otros estados cambiantes suelen requerir `cache: false`. Usa `--no-cache` para forzar una ejecución.

## Comprobar requisitos locales

Antes de ejecutar un flujo, `doctor` comprueba los ejecutables y las rutas de las tareas seleccionadas y sus dependencias.

~~~sh
python -m runledger doctor examples/basic/workflow.json report --json
~~~

La comprobación usa el entorno de cada tarea y las mismas reglas para resolver ejecutables que la ejecución. Las entradas externas y los ejecutables ausentes se indican como incidencias. Una entrada que producirá otra tarea seleccionada se marca como `generated` si todavía no existe. También se detectan directorios donde se esperan archivos.

El comando no ejecuta tareas, lee contenidos de archivos ni crea estado local. El estado `ready` describe el sistema de archivos y la búsqueda de ejecutables actuales. Los ejecutables y directorios de trabajo suministrados por dependencias se identifican como generados en los detalles JSON. Su disponibilidad y sus permisos dependen del éxito de la tarea que los produce. Devuelve 0 si está preparado, 1 si hay incidencias y 2 si el flujo o la invocación son inválidos.

## Validación

Compara dos definiciones sin ejecutar comandos.

~~~sh
python -m runledger workflow-diff antes.json despues.json --json
python -m runledger workflow-diff --base origin/main workflow.json --markdown
~~~

Con `--base`, Runledger lee el flujo de esa referencia Git y lo compara con el archivo actual. La referencia debe existir localmente. El árbol de trabajo permanece intacto.

El resultado muestra tareas añadidas, eliminadas y modificadas, nombres de campos cambiados, planes y tareas dependientes afectadas en cada definición. Omite argumentos y valores del entorno. El formato del archivo puede cambiar su huella sin modificar las tareas.

Usa `--markdown` para exportar un informe. Con `--check` el código de salida es 1 si cambian las tareas o el plan y 0 si las definiciones son equivalentes. Un flujo inválido devuelve 2.

```sh
python -m runledger validate examples/basic/workflow.json --json
```

Para obtener el esquema usado por los editores ejecuta `python -m runledger schema`. El archivo también está disponible en [runledger/workflow.schema.json](../runledger/workflow.schema.json).

El esquema describe la estructura del documento. La validación de Runledger comprueba además las rutas, las dependencias y los ciclos.

La cadena opcional `$schema` permite que el editor encuentre el esquema. `init` incluye la URL pública. Para editar sin conexión, guarda la salida de `runledger schema` en un archivo y usa su ruta relativa en `$schema`. Runledger trata la referencia como metadatos y nunca la descarga.

Los archivos del flujo deben usar UTF-8 y las cadenas JSON deben contener caracteres Unicode válidos. La validación rechaza los sustitutos Unicode sin pareja antes de iniciar tareas.

La validación comprueba el documento, las rutas y las dependencias sin ejecutar comandos ni crear registros. Devuelve `valid`, `diagnostics` y, si el flujo es válido, `order`. Un diagnóstico incluye `code`, `message` y `location` como puntero JSON cuando se conoce. Los errores de sintaxis incluyen también `line` y `column`. Se informa del primer error y el proceso devuelve 2 si el documento no es válido.

## Recibir eventos de una ejecución

Usa `--events` para leer el progreso desde otro programa. Cada línea de la salida estándar contiene un objeto JSON UTF-8 y se envía al producirse el evento.

```sh
python -m runledger run examples/basic/workflow.json report --events
```

Todos los eventos incluyen `schema_version` con valor `1`, `event`, `run_id` y `timestamp` en UTC. `run_started` incluye `jobs` y la lista ordenada `tasks`. `task_started` incluye `task`. `task_finished` incluye `task`, `status`, `elapsed_seconds` y `returncode`. Una tarea omitida puede emitir solo `task_finished`. `run_finished` incluye `status` y se emite después de guardar el registro final. Las tareas paralelas pueden terminar en cualquier orden.

Si la selección por cambios no encuentra tareas, se emite `run_skipped` con `status: "no_tasks"` y `run_id: null`. Un fallo del proceso o una interrupción puede dejar la secuencia incompleta. La salida de los comandos se guarda en los registros de tareas. Consulta el código de salida del proceso para detectar errores de invocación o cancelación. `--events` y `--json` son incompatibles.

Para obtener el esquema JSON del evento y validarlo en otra herramienta

```sh
python -m runledger schema --events
```

El esquema usa JSON Schema Draft 2020-12. Valida cada línea por separado. El esquema del flujo sigue disponible con `python -m runledger schema`.

Para recuperar los eventos de una ejecución terminada

```sh
python -m runledger events ID --root DIRECTORIO
```

Los eventos se guardan en `.runledger/runs/ID/events.jsonl` aunque la ejecución no use `--events`. El comando comprueba la secuencia frente al registro antes de emitirla. `audit` también detecta archivos ausentes, dañados o incoherentes. La limpieza de artefactos se detiene si el historial de eventos es inconsistente. Las ejecuciones antiguas carecen de este historial. La comprobación de integridad detecta incoherencias locales y no ofrece una firma criptográfica.

## Compartir un paquete de ejecución

```sh
python -m runledger bundle export ID ejecucion.zip --root DIRECTORIO
python -m runledger bundle verify ejecucion.zip --json
python -m runledger bundle inspect ejecucion.zip --json
python -m runledger bundle diff anterior.zip posterior.zip --markdown
```

El ZIP contiene un resumen, un informe, un manifiesto de huellas y el historial de eventos cuando está disponible. Los comandos, las variables de entorno y el contenido de los archivos de salida quedan fuera por defecto. Las rutas y los nombres de tareas sí aparecen en el paquete. Añade `--include-logs` a `bundle export` únicamente si quieres compartir la salida de consola, que puede contener secretos.

Añade `--include-artifacts` para incluir el contenido de las salidas. Estos archivos pueden contener datos sensibles. El paquete guarda cada huella distinta en `artifacts/SHA256` y el resumen relaciona las rutas del proyecto con esas huellas. Runledger usa el almacén local o una salida actual que aún coincida con la huella registrada. La exportación falla si falta contenido o supera los límites del paquete. La verificación contrasta los artefactos con el manifiesto y el resumen. Los paquetes nunca se extraen automáticamente.

Para extraer las salidas verificadas en un directorio nuevo, usa

```sh
python -m runledger bundle unpack ejecucion.zip recuperado --sha256 HUELLA
```

El destino no debe existir y su directorio padre debe existir. Antes de escribir se comprueban los nombres portables y los conflictos de rutas. Los archivos reciben permisos solo para el propietario cuando el sistema lo permite. Añade `--preserve-modes` para aplicar los permisos registrados, incluidos los de ejecución. Solo se extraen archivos de salida. Usa una huella obtenida por un canal de confianza para verificar el paquete exacto.

La exportación muestra la huella SHA-256 del ZIP y la incluye en la salida `--json`. Comparte la huella por un canal de confianza y verifica el archivo exacto con `runledger bundle verify ejecucion.zip --sha256 HUELLA`. Sin una huella de confianza, las huellas internas detectan daños, pero no identifican al creador del paquete.

`bundle inspect` verifica el paquete y muestra el estado y las tareas. Con `--json` devuelve también las huellas de salida y los metadatos del resumen. Nunca muestra la salida de consola. `bundle diff` compara dos paquetes verificados y admite `--json` o `--markdown`. Compara estados, huellas y salidas registradas. La procedencia detallada y la configuración del flujo no se incluyen en los paquetes, por lo que algunas diferencias se indican como desconocidas.

Si ambos paquetes contienen contexto de tiempos, `bundle diff` muestra también cambios en el tiempo total, la ruta crítica y las duraciones de tareas. `timing_comparability` indica diferencias de flujo, dependencias, opciones o resultados. Si las condiciones no son comparables, las diferencias son solo orientativas. Los paquetes antiguos siguen siendo válidos para las demás comparaciones.

Usa `runledger bundle timing ejecucion.zip --sha256 HUELLA --json` para consultar tiempos y condiciones de ejecución sin extraer el archivo. Requiere un paquete con contexto de tiempos. Los paquetes antiguos siguen siendo verificables y consultables.

Los paquetes nuevos conservan los motivos de interrupción conocidos. El informe Markdown guardado y el HTML generado desde el paquete muestran el motivo. Los paquetes antiguos siguen siendo legibles y pueden carecer de ese dato.

Para abrir una ejecución compartida en un visor como Perfetto, exporta su historial de eventos verificado con

```sh
runledger bundle trace ejecucion.zip --sha256 HUELLA > trace.json
```

El comando requiere una línea temporal completa y fiable. Escribe JSON en el formato Chrome Trace Event y excluye los registros de consola.

Ambos comandos pueden comprobar huellas obtenidas por un canal de confianza antes de mostrar resultados.

```sh
runledger bundle inspect ejecucion.zip --sha256 HUELLA --json
runledger bundle diff antes.zip despues.zip --before-sha256 HUELLA_ANTES --after-sha256 HUELLA_DESPUES --markdown
```

Cada huella es opcional. Una huella incorrecta o mal formada devuelve el código de salida 1.

Para leer el informe Markdown original sin extraer el archivo ni acceder al proyecto, ejecuta

```sh
runledger bundle report ejecucion.zip --sha256 HUELLA
```

El comando verifica el paquete completo antes de escribir el informe en la salida estándar. Añade `--json` para obtener el informe y los metadatos de verificación en un objeto JSON. El informe conserva el idioma elegido al exportar.

Para exportar las dependencias en Mermaid sin extraer el paquete, usa

```sh
runledger bundle graph ejecucion.zip --sha256 HUELLA > grafo.mmd
```

El grafo incluye nombres, resultados y dependencias de tareas. Añade `--json` para obtener los metadatos de verificación y el texto del grafo. Los paquetes sin contexto de dependencias no permiten generar el grafo.

La verificación funciona sin el proyecto y sin extraer el ZIP. Comprueba las huellas, la estructura y la coherencia del historial. Los paquetes admiten hasta 16 MiB por archivo y 64 MiB en total. El destino debe ser un archivo nuevo. Las huellas detectan cambios accidentales y no acreditan quién creó el paquete.

## Cancelar una ejecución activa

Desde otra terminal, consulta el identificador con `python -m runledger history --root DIRECTORIO` y solicita la cancelación con

```sh
python -m runledger cancel ID --root DIRECTORIO
```

La solicitud solo se acepta para la ejecución que posee el bloqueo del proyecto. Runledger deja de iniciar tareas, interrumpe los procesos activos y guarda la ejecución como `interrupted`. El comando de ejecución termina con código 130. En POSIX se termina el grupo de procesos y en Windows se intenta terminar el árbol. Los procesos separados o que no se puedan terminar pueden seguir ejecutándose. Una solicitud que llega al finalizar puede no alcanzar a detener el flujo.

Puedes reanudar las tareas completadas con `run FLUJO --resume ID`. La solicitud queda registrada en el directorio de la ejecución.

## Reanudar una ejecución

Después de un fallo, usa `python -m runledger run FLUJO --resume ID`. Runledger reutiliza tareas completadas cuyos archivos y huellas siguen coincidiendo. Las tareas sin salidas verificables vuelven a ejecutarse. La opción admite `--jobs` y es incompatible con `--no-cache`.

El bloqueo del proyecto protege la selección de la ejecución de origen y las referencias nuevas frente a una limpieza simultánea del historial.

Para revisar qué tareas se reanudarían sin ejecutar comandos, usa `python -m runledger preview FLUJO --resume ID`. Puedes combinarlo con `--restore` y `--json`.

## Historial

### Diagnosticar una ejecución

~~~sh
python -m runledger diagnose ID --root PROJECT_DIR
python -m runledger diagnose ID --root PROJECT_DIR --language en
python -m runledger diagnose ID --root PROJECT_DIR --json
python -m runledger diagnose ID --root PROJECT_DIR --markdown --language es
~~~

El diagnóstico muestra tareas fallidas, interrumpidas, omitidas o sin registro. Para las tareas omitidas sigue las dependencias registradas hasta sus causas. `causes_unresolved` indica que faltan enlaces o existe un ciclo. `not_recorded` identifica tareas del plan sin registro. Los flujos antiguos sin plan guardado devuelven `plan_recorded: false`.

Si existe un plan guardado, las tareas sin registro también muestran `prerequisite_failures` al recorrer las dependencias registradas. Son requisitos previos fallidos o interrumpidos y no indican que la tarea se omitiera explícitamente. `prerequisites_unresolved` señala enlaces incompletos o ciclos. Los registros antiguos sin grafo omiten estos campos.

Usa `runledger bundle diagnose run.zip --sha256 HUELLA_ESPERADA --markdown` para diagnosticar un paquete verificado sin el historial local. Añade `--json` para obtener datos estructurados. Los paquetes nuevos incluyen categorías de fallo, reintentos y enlaces de bloqueo. Estos metadatos excluyen comandos, valores de entorno, excepciones y detalles locales. Los paquetes antiguos siguen siendo legibles con menos información.

El diagnóstico de una ejecución interrumpida muestra también el motivo general, aunque todas las tareas hayan terminado. El diagnóstico local puede incluir tareas y rutas afectadas por las comprobaciones finales. Markdown omite las rutas locales.

El diagnóstico local en texto y JSON muestra los nombres de variables ausentes, rutas no disponibles y campos modificados. Si cambian el contenido, los permisos o las coincidencias de patrones de entrada durante una tarea, incluye las rutas afectadas. Las salidas modificadas de dependencias aparecen con el nombre de la dependencia y la ruta. El panel también muestra estos detalles. Los informes Markdown omiten los detalles locales para facilitar su publicación.

Si falta el directorio de trabajo o la ruta no es un directorio, el diagnóstico local indica `unavailable_working_directory`, `directory_status` y la ruta relativa cuando está disponible. Comprueba `cwd` antes de reintentar. El diagnóstico portátil conserva solo la categoría del fallo.

El JSON de versión 1 incluye categorías de fallo y códigos de salida cuando están disponibles. Excluye argumentos, mensajes de error y registros de consola. Consulta `logs ID TASK --stream stderr` para ver la salida local. El comando devuelve éxito cuando puede leer el diagnóstico, aunque el flujo haya fallado.

Usa `--language en` para el diagnóstico de terminal o el informe Markdown en inglés. La salida local de terminal incluye detalles seguros y sugerencias cuando están disponibles. Los campos y códigos JSON se mantienen iguales.

El formato Markdown ofrece una tabla de causas y comprobaciones sugeridas para los fallos y las interrupciones registrados. Las sugerencias omiten rutas locales, nombres de variables y registros de consola. GitHub Actions incluye el informe en el resumen del trabajo si la ejecución falla o se interrumpe y `summary` está activado.

El texto y el JSON locales muestran los nombres de variables ausentes, rutas de archivos no disponibles y campos modificados cuando constan en el registro. El panel también muestra estos detalles. Los valores de entorno quedan excluidos. Markdown omite los detalles locales.

En el panel, selecciona una ejecución fallida o interrumpida y pulsa **Diagnosticar fallos**. Selecciona una tarea fallida en el resultado para abrir sus detalles y registros. Las tareas omitidas muestran sus causas registradas.

Los registros quedan en `.runledger/runs/` dentro del directorio del flujo. Cada registro incluye el estado, las huellas y las rutas de los archivos de salida estándar y error. Cada ejecución registra la huella del archivo del flujo y las opciones usadas. Cada tarea incluye sus argumentos, huellas y permisos de entrada, dependencias, plataforma y huella del entorno. Las variables de entorno se registran por nombre y huella conjunta, sin guardar sus valores.

Antes de usar una dependencia y después de terminar el comando, Runledger comprueba que las salidas registradas de la dependencia conservan sus huellas y permisos. Si cambiaron o desaparecieron, la tarea falla y su resultado no se guarda en caché. Declara también las entradas de archivos ajenos a esas salidas.

Los argumentos se guardan en la procedencia local. Evita incluir secretos en ellos y revisa los registros antes de compartirlos. Los mensajes de tiempo límite omiten los argumentos del comando.

Para leer `stdout` y `stderr` de una tarea concreta usa el identificador de ejecución y su nombre:

```sh
python -m runledger logs ID TAREA --root DIRECTORIO
python -m runledger logs ID TAREA --stream stderr --root DIRECTORIO
```

Por defecto se muestran ambos canales. Las tareas reutilizadas desde caché no tienen registros nuevos en esa ejecución. Los registros pueden contener datos sensibles; revísalos antes de compartirlos.

Si la tarea tenía reintentos configurados, añade `--attempt N` para leer solo los bytes de ese intento. Por ejemplo, `python -m runledger logs ID TAREA --attempt 1 --stream stderr --root DIRECTORIO`. Los registros anteriores que carezcan de rangos de intento siguen disponibles mediante `logs` sin `--attempt`. Esta opción es incompatible con `--follow`.

En el panel, el selector **Intento** permite consultar cada salida por separado. La vista muestra hasta los últimos 64 KB de cada canal de la selección.

También puedes consultar una tarea en curso con `logs ID TAREA`. La consulta muestra la salida disponible en ese momento. En el panel, selecciona la tarea y pulsa **Actualizar salida** para obtener otra instantánea.

Para seguir una salida en la terminal hasta que termine la tarea, usa `python -m runledger logs ID TAREA --stream stdout --follow --root DIRECTORIO`. También puedes seguir `stderr`. Pulsa Ctrl+C para dejar de seguirla. Si el registro quedó abierto tras una interrupción, puedes detener la consulta manualmente.

Usa `--changed-only` con `diff` o `bundle diff` para ocultar tareas sin cambios confirmados. Las tareas con información incompleta siguen visibles como desconocidas. JSON incluye el número omitido en `task_filter`. Los campos generales y los tiempos siguen describiendo la comparación completa.

Una tarea incluida en el plan sin registro de ejecución aparece como `not_recorded`. Puede ocurrir si una tarea anterior falló o se interrumpió la ejecución. Añadida y eliminada indican cambios en el plan cuando ambos planes están disponibles.

Cuando ambos paquetes usan el formato actual, `bundle diff` también compara códigos de salida, categorías de fallo, reintentos y enlaces de bloqueo. Los paquetes antiguos omiten estas comparaciones porque pueden carecer de esos datos.

Para comparar dos ejecuciones usa `python -m runledger diff ID_ANTERIOR ID_NUEVO --root DIRECTORIO`. Añade `--json` para consultar los campos y las rutas que cambiaron o `--markdown` para exportar un informe. Ambos formatos incluyen diferencias de duración para registros finalizados. Los valores positivos indican que la ejecución posterior tardó más. Las mediciones ausentes quedan sin calcular. Los registros antiguos pueden carecer de procedencia y se señalan como desconocidos. Usa `bundle diff` para comparar paquetes portátiles.

Las comparaciones locales muestran también los cambios en códigos de salida, categorías de fallo, campos modificados e intentos. Las duraciones de cada intento y la salida de consola quedan fuera de esta comparación. El panel muestra los mismos cambios.

## Vigilar archivos de entrada

Ejecuta el flujo seleccionado una vez y repite las tareas afectadas cuando cambien sus entradas de origen.

```sh
python -m runledger watch examples/inventory/workflow.json report --jobs 2
python -m runledger watch examples/inventory/workflow.json report --interval 0.5 --debounce 1 --json
```

El seguimiento consulta el contenido y los permisos de los archivos, incluidos los añadidos o eliminados de los patrones de entrada. Respeta las exclusiones. Los cambios del flujo recargan su definición y seleccionan todas las tareas solicitadas. Las salidas generadas se ignoran para evitar repeticiones continuas. Declara los archivos de origen como entradas para que se detecten. La primera ejecución empieza de inmediato y los cambios posteriores esperan el intervalo de estabilización. Las ejecuciones fallidas quedan en el historial y el seguimiento continúa. Los cambios no válidos del flujo se notifican y se vuelven a comprobar cuando el archivo cambia. Pulsa Ctrl+C para terminar.

El seguimiento acepta `--no-cache`, `--restore`, `--keep-going` y `--run-timeout SEGUNDOS` con el mismo significado que en `run`. El límite se aplica a cada ejecución por separado. Tras agotarse, el seguimiento espera otro cambio.

Si integras el seguimiento desde Python, activa su evento `stop` para interrumpir una tarea activa y terminar el seguimiento. La ejecución queda registrada como interrumpida y puede reanudarse. La API `run_workflow` también acepta un evento `cancel_event` de `threading`.

`--json` emite un objeto por línea con `watch_run_started`, `watch_run_finished` o `watch_error` en `event`. Los eventos de inicio incluyen `paths` y `targets`. Los de finalización incluyen `run_id` y `status`.

## Consultar el impacto de cambios

Los enlaces simbólicos ajenos al flujo que Git detecte y apunten fuera del proyecto aparecen entre las rutas sin coincidencias. Las rutas indicadas explícitamente deben seguir resolviéndose dentro del proyecto.

Para ver qué tareas podrían verse afectadas por archivos modificados, indica sus rutas relativas al directorio del flujo.

```sh
python -m runledger impact examples/basic/workflow.json measurements.csv
python -m runledger impact examples/basic/workflow.json process.py build/summary.json --target report --json
python -m runledger impact examples/basic/workflow.json --git
python -m runledger impact examples/basic/workflow.json --base origin/main
```

La consulta sigue las dependencias declaradas e incluye los productores de salidas modificadas. Repite `--target` para limitarla a varias tareas finales. Las rutas sin uso en el flujo seleccionado aparecen por separado. La consulta no ejecuta comandos ni crea estado local. El resultado indica impacto potencial y no comprueba el contenido actual de los archivos.

Si cambia el archivo JSON del flujo, la consulta incluye todas las tareas seleccionadas de forma preventiva. Revisa sus decisiones de caché al ejecutar el flujo para saber cuáles necesitan ejecutarse.

Con `--git` se incluyen los cambios preparados, sin preparar y los archivos nuevos sin ignorar del proyecto. Los renombrados incluyen la ruta anterior y la nueva. Se excluye el estado local de Runledger. Puedes combinar `--git` con rutas explícitas. Requiere Git y un proyecto dentro de un repositorio accesible.

Con `--base REFERENCIA` se compara el árbol de trabajo con un commit, rama o etiqueta de Git. Se incluyen los cambios ya confirmados desde esa referencia y los archivos nuevos sin ignorar. Puedes usar una referencia local como `main` si no existe `origin/main`.

Para ejecutar las tareas afectadas, usa las mismas rutas con `run --affected`, o selecciona los cambios de Git con `run --git` o `run --base REFERENCIA`.

```sh
python -m runledger run examples/basic/workflow.json report --affected process.py --explain
python -m runledger run examples/basic/workflow.json --git --explain
```

Puedes repetir `--affected` y combinarlo con Git. Los nombres de tareas anteriores a las opciones limitan el análisis a esos objetivos y sus dependencias. La ejecución incluye los requisitos previos de las tareas seleccionadas, que pueden ejecutarse si no tienen un resultado válido en caché. Si no hay tareas afectadas, el comando termina sin crear una ejecución. La selección y sus motivos quedan guardados en el historial cuando se ejecuta el flujo.

Para revisar esa misma selección sin ejecutar comandos ni crear estado local, usa `preview`.

~~~sh
python -m runledger preview examples/basic/workflow.json report --affected process.py
python -m runledger preview examples/basic/workflow.json --base origin/main --json
~~~

La vista previa incluye los requisitos previos. Una tarea puede aparecer como `deferred` si su resultado depende de una tarea que aún debe ejecutarse.

En el panel, **Impacto de cambios** permite consultar rutas manualmente o detectarlas con Git. En la demostración puedes probar rutas como `measurements.csv`.
En un proyecto configurado también puedes comparar con una referencia Git desde el panel.

Para compartir la comparación, añade `--markdown` o pulsa **Descargar comparación en Markdown** en el panel después de comparar. El informe incluye rutas y campos modificados, y omite los valores de comandos y variables de entorno.

El panel también muestra las diferencias de tiempo total, ruta crítica y duración de las tareas coincidentes cuando hay datos. Los valores positivos indican que la ejecución posterior tardó más.

```sh
python -m runledger diff ID_ANTERIOR ID_NUEVO --root DIRECTORIO --markdown > comparacion.md
```

Para exportar un resumen de una ejecución en Markdown

```sh
python -m runledger report ID --root DIRECTORIO > informe.md
python -m runledger report ID --root DIRECTORIO --language en > report-en.md
python -m runledger report ID --root DIRECTORIO --html --language en > informe.html
python -m runledger report ID --root DIRECTORIO --junit > junit.xml
python -m runledger diff ANTES DESPUÉS --root DIRECTORIO --markdown --language en
python -m runledger bundle export ID paquete.zip --root DIRECTORIO --language en
python -m runledger bundle diff antes.zip después.zip --markdown --language en
```

El XML JUnit representa cada tarea planificada como un caso de prueba. Los fallos, interrupciones y tareas omitidas se reflejan en el informe. Los resultados reutilizados cuentan como casos correctos. Incluye duraciones e ID de ejecución y excluye comandos, variables de entorno y registros de consola. Exporta cuando termine la ejecución. El comando de exportación termina correctamente si genera un informe válido, aunque el flujo haya fallado.

El informe incluye estados, decisiones de caché, dependencias, rutas declaradas y huellas guardadas. Omite los argumentos de los comandos, las variables de entorno y las salidas de consola. Revisa las rutas antes de compartir el archivo. El informe refleja el registro histórico. Usa `verify ID` para contrastarlo con los archivos actuales.

Añade `--graph` al informe Markdown para incluir un diagrama Mermaid con las dependencias y los resultados registrados. Por ejemplo, `python -m runledger report ID --root DIRECTORIO --graph`. Esta opción es incompatible con `--html` y `--junit`.

Cuando las duraciones están completas, el diagrama Mermaid resalta en dorado la ruta crítica medida. La opción `include-graph` de GitHub Actions y `bundle graph` usan el mismo resaltado. Las ejecuciones incompletas conservan los colores de estado sin resaltar una ruta crítica.

Los informes HTML de ejecuciones fallidas o interrumpidas incluyen las causas registradas y comprobaciones sugeridas. `bundle report --html` utiliza los datos de fallo disponibles en el paquete verificado.

Usa **Descargar informe HTML** en el panel o `report --html` para obtener un archivo autónomo con el grafo de dependencias, tiempos, línea temporal cuando esté disponible y huellas de salida. El grafo requiere dependencias registradas válidas y admite hasta 200 tareas y 1.000 enlaces. No requiere recursos externos ni scripts. Revisa los nombres de tareas y rutas antes de compartirlo.

Si hay duraciones completas, el grafo resalta en dorado la ruta crítica medida e indica su duración. Los recursos compartidos y los límites de trabajadores pueden aumentar el tiempo total.

Los registros pueden contener información sensible en las rutas locales, los argumentos o la salida de los comandos. Evita pasar secretos como argumentos.

Los comandos `plan`, `run`, `history` y `verify` aceptan `--json`. La verificación devuelve 1 si la ejecución está incompleta, carece de salidas, sus archivos ya no coinciden o faltan datos necesarios para la comprobación solicitada. El proceso devuelve 0 si termina correctamente, 1 si falla una tarea y 2 si el flujo o la invocación son inválidos.

La salida de `--json` se codifica en UTF-8, incluso cuando la terminal usa otra codificación. Configura tus herramientas de integración para leerla como UTF-8.

Solo se permite una ejecución activa por directorio. Tras una terminación abrupta puede quedar `.runledger/lock`. Inspecciónalo con `runledger unlock --root DIRECTORIO`. Si se confirma que el proceso local terminó, usa `runledger unlock --root DIRECTORIO --apply` para retirar el bloqueo. Añade `--json` para obtener el estado y el motivo.

Los bloqueos antiguos, de otros equipos o ilegibles y aquellos cuyo proceso no se puede comprobar se conservan. La identificación del equipo usa su nombre de host, por lo que los directorios compartidos y contenedores con nombres idénticos requieren revisión manual. El desbloqueo no repara registros interrumpidos. Ejecuta `audit` después. Si existe `unlock.lock`, `unlock` muestra también su estado y el PID cuando está disponible. Un bloqueo de recuperación abandonado o antiguo requiere revisión manual. Confirma que no haya ningún desbloqueo activo antes de retirarlo.

Después de confirmar que los procesos secundarios también terminaron, consulta la recuperación con `runledger recover ID --root DIRECTORIO`. Añade `--apply` para marcar la ejecución como `interrupted` y completar su historial de eventos validado. El comando rechaza historiales dañados y se puede repetir si la recuperación se interrumpió. Ejecuta `audit` después. Las tareas completadas siguen disponibles para `run --resume ID`. La hora de terminación original es desconocida, por lo que el tiempo total y la línea temporal no están disponibles para esa ejecución.

Si un fallo dejó incompleta la última línea JSON, usa `--discard-torn-tail` para prever la recuperación. El comando sigue rechazando líneas anteriores dañadas y eventos JSON válidos que incumplan la validación. Con `--apply`, conserva el historial original completo en `events.pre-recovery.jsonl` dentro del directorio de la ejecución y registra su SHA-256. Conserva la copia con la ejecución. `audit` comprueba su presencia y huella.

Si el registro ya tiene un estado final y el proceso terminó antes de escribir el último evento, `recover` puede cerrar el historial validado conservando el estado y la hora de finalización. La línea temporal no está disponible porque se reconstruyó el evento final. Una ejecución con el historial completo no necesita recuperación.

## Desarrollo

```sh
python -m tools.profile_tests --top 15
```

GitHub Actions ejecuta las pruebas en cambios a main, en solicitudes de incorporación y bajo demanda. Las pruebas locales funcionan sin ese servicio.

Para comprobar también el esquema JSON instala las dependencias opcionales con `python -m pip install -e '.[test]'`. El núcleo funciona sin ellas.

La hoja de ruta está en [ROADMAP.md](../ROADMAP.md). El ciclo de desarrollo se describe en [DEVELOPMENT.md](../DEVELOPMENT.md). Cada cambio debe incluir pruebas cuando corresponda.
