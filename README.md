<div align="center">
  <h1>Runledger</h1>
  <h3>Deja de repetir trabajo. Conserva el control.</h3>
  <p>Conecta tus comandos locales, reutiliza resultados que siguen siendo válidos y entiende cada ejecución de un vistazo.</p>
  <p>
    <a href="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml"><img src="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml/badge.svg?branch=main" alt="Pruebas automatizadas"></a>
    &nbsp; <code>Python 3.11+</code> &nbsp; <code>CLI + panel local</code> &nbsp; <a href="LICENSE">MIT</a>
  </p>
  <p><a href="#pruébalo-en-un-minuto">Pruébalo en un minuto</a> &nbsp;·&nbsp; <a href="#por-qué-usar-runledger">Por qué usarlo</a> &nbsp;·&nbsp; <a href="docs/usage.md">Guía completa</a></p>
</div>

<p align="center">
  <img src="https://raw.githubusercontent.com/jjlmoya/runledger/main/docs/screenshots/overview.jpg" alt="Captura real del panel de Runledger: grafo del flujo, resultado de cada tarea e historial de ejecuciones" width="100%">
</p>
<p align="center"><em>Un vistazo al flujo completo: qué se ejecutó, cómo terminó y qué archivo produjo cada tarea.</em></p>

## Tus scripts ya funcionan. Runledger hace que trabajen juntos.

Leer datos, comprobar su calidad, calcular resultados y publicar un informe suelen ser comandos separados. Al encadenarlos a mano, cada cambio trae las mismas preguntas: ¿qué tengo que volver a ejecutar?, ¿qué resultado sigue vigente?, ¿en qué paso falló?

**Runledger convierte esos comandos en un flujo local que puedes repetir y explicar.** Declaras las tareas y sus dependencias una vez. Runledger las ordena, comprueba sus entradas y salidas y conserva el historial de cada intento.

El proyecto encaja en procesos de datos, compilaciones, generación de informes y experimentos con varios pasos. Tus flujos y sus registros viven en tu equipo.

## Por qué usar Runledger

- **Termina antes.** Si las entradas, el comando, el entorno y las salidas coinciden, Runledger reutiliza el resultado verificado en caché.
- **Encuentra el paso exacto.** El panel muestra el grafo, el estado, la duración y los archivos de salida de cada tarea.
- **Recupérate con contexto.** Consulta la salida de una tarea con `logs`, reanuda resultados válidos después de un fallo y restaura artefactos guardados.
- **Sigue avanzando.** Con `--keep-going`, las ramas independientes pueden terminar aunque otra tarea falle; las tareas bloqueadas quedan identificadas.
- **Comprueba antes de compartir.** Compara ejecuciones, verifica archivos actuales, audita el historial y exporta un informe Markdown.

## En la siguiente pasada, trabaja solo lo necesario

<p align="center">
  <img src="https://raw.githubusercontent.com/jjlmoya/runledger/main/docs/screenshots/cache.jpg" alt="Captura de Runledger con cuatro resultados reutilizados desde la caché" width="100%">
</p>
<p align="center"><em>Las cuatro tareas conservan resultados válidos: el ejemplo queda listo en 8 ms.</em></p>

## Pruébalo en un minuto

Necesitas Python 3.11 o posterior. En macOS o Linux, crea un entorno aislado y actívalo:

```sh
git clone https://github.com/jjlmoya/runledger.git
cd runledger
python3.11 -m venv .venv
. .venv/bin/activate
python -m runledger dashboard
```

En Windows PowerShell, usa estos dos comandos para crear y activar el entorno:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
```

Después, desde la carpeta del proyecto, ejecuta `python -m runledger dashboard`. Se abrirá una demostración interactiva en el navegador. Pulsa **Ejecutar flujo**, activa **Ignorar caché** para repetir todos los pasos y selecciona cualquier tarea para inspeccionarla. La demo usa archivos temporales y los elimina al cerrar el panel con Ctrl+C.

### Comprueba la caché desde la terminal

Con el entorno virtual activado, ejecuta el mismo flujo dos veces:

```sh
# Primera pasada: genera y guarda los resultados.
python -m runledger run examples/basic/workflow.json report --explain

# Segunda pasada: reutiliza las tareas que siguen verificadas.
python -m runledger run examples/basic/workflow.json report --explain

python -m runledger history --root examples/basic
```

El historial te da un identificador de ejecución. Úsalo para revisar sus detalles o comparar las salidas actuales:

```sh
python -m runledger show ID --root examples/basic
python -m runledger verify ID --root examples/basic
```

## Conecta tu proyecto

Define cada comando, sus dependencias y los archivos que lee o produce. Por ejemplo, este flujo calcula un resumen y después publica un informe:

```json
{
  "tasks": {
    "summary": {
      "argv": ["python", "process.py", "summarize"],
      "inputs": ["process.py", "measurements.csv"],
      "outputs": ["build/summary.json"],
      "cache": true
    },
    "report": {
      "argv": ["python", "process.py", "report"],
      "depends_on": ["summary"],
      "inputs": ["process.py", "build/summary.json"],
      "outputs": ["build/report.md"],
      "cache": true
    }
  }
}
```

```sh
python -m runledger run workflow.json report
python -m runledger dashboard --root .
```

Cada tarea se ejecuta en el directorio del flujo. Declara todas sus entradas para que Runledger pueda detectar cambios y usar la caché con criterio. El panel de un proyecto existente es de solo lectura y enseña las 30 ejecuciones más recientes.

## Todo lo que necesitas para seguir

- [Referencia de comandos y opciones](docs/usage.md)
- [Ejemplo completo](examples/basic/workflow.json)
- [Esquema JSON](runledger/workflow.schema.json)
- [Hoja de ruta](ROADMAP.md)
- [Guía de desarrollo](DEVELOPMENT.md)

Runledger se distribuye bajo la [licencia MIT](LICENSE).
