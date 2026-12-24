<div align="center">
  <h1>Runledger</h1>
  <h3>Repite el flujo. Ejecuta solo lo que cambió.</h3>
  <p>Conecta tus scripts locales en un flujo reproducible. Runledger comprueba qué sigue siendo válido, reutiliza esos resultados y te deja ver exactamente qué pasó.</p>
  <p>
    <a href="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml"><img src="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml/badge.svg?branch=main" alt="Estado de las pruebas"></a>
    &nbsp; <code>Python 3.11+</code> &nbsp; <code>CLI + panel local</code> &nbsp; <a href="LICENSE">Licencia MIT</a>
  </p>
  <p><a href="#pruébalo-en-un-minuto">Abre la demo</a> &nbsp;·&nbsp; <a href="#qué-resuelve-runledger">Qué resuelve</a> &nbsp;·&nbsp; <a href="docs/usage.md">Ver todos los comandos</a></p>
</div>

![Panel de Runledger con un flujo de cuatro tareas, sus estados, una salida seleccionada y el historial de ejecuciones](docs/screenshots/overview.jpg)

*Una sola vista para saber qué se ejecutó, dónde terminó cada paso y qué archivo produjo.*

## ¿Qué resuelve Runledger?

Si un informe depende de varios scripts, una pequeña corrección puede obligarte a repetir todo el proceso y buscar a mano qué resultado quedó desactualizado. Runledger convierte esos comandos en un flujo local: declaras las tareas, sus dependencias y los archivos que usan; después ejecutas el flujo con un solo comando.

En cada pasada comprueba las entradas y salidas declaradas. Cuando el comando, el entorno y los archivos siguen coincidiendo, reutiliza el resultado verificado. Si algo cambió, vuelve a ejecutar las tareas afectadas y conserva el historial para que puedas revisar la decisión.

**En la práctica:** menos esperas, menos pasos manuales y una respuesta clara cuando algo falla.

## Lo que ganas al usarlo

- **Deja de recalcular lo que no cambió.** La caché evita repetir tareas con entradas y resultados todavía válidos.
- **Localiza el problema enseguida.** El panel muestra dependencias, estado, duración, archivos de salida y el historial de cada intento.
- **Retoma el trabajo con contexto.** Consulta stdout y stderr en el panel o la terminal, reanuda tareas válidas y restaura artefactos guardados.
- **Entiende cada decisión.** Compara ejecuciones, verifica archivos actuales, audita el historial y exporta informes Markdown.
- **Anticipa el impacto de un cambio.** Usa `impact --git` para consultar qué tareas dependen de tus cambios locales antes de ejecutar el flujo.
- **Aprovecha el trabajo independiente.** Con la opción keep-going, las ramas que no dependen de una tarea fallida pueden terminar.

## Mira la diferencia en la siguiente pasada

En esta demo, el primer recorrido ejecuta cuatro tareas en 559 ms. En el siguiente, Runledger confirma que los cuatro resultados siguen válidos y termina en 8 ms.

![Panel de Runledger después de reutilizar desde caché los resultados de las cuatro tareas](docs/screenshots/cache.jpg)

*Ejemplo local: 4 resultados reutilizados, 8 ms en total. El ahorro de cada flujo depende del tiempo que tardan sus propios comandos.*

## Pruébalo en un minuto

Necesitas Python 3.11 o posterior. El núcleo usa la biblioteca estándar. Clona el proyecto, activa un entorno virtual y abre la demo interactiva:

En macOS o Linux:

```sh
git clone https://github.com/jjlmoya/runledger.git
cd runledger
python3.11 -m venv .venv
. .venv/bin/activate
python -m runledger dashboard
```

En Windows PowerShell:

```powershell
git clone https://github.com/jjlmoya/runledger.git
cd runledger
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m runledger dashboard
```

La demo se abre en el navegador con datos de ejemplo. Pulsa **Ejecutar flujo** para ver el recorrido y activa **Ignorar caché** para comparar una ejecución completa con otra que reutiliza resultados. Al cerrar el panel con Ctrl+C se eliminan los archivos temporales de la demo.

### Comprueba la caché desde la terminal

Con el entorno virtual activado, ejecuta el mismo flujo dos veces:

```sh
# Primera pasada: genera y guarda los resultados.
python -m runledger run examples/basic/workflow.json report --explain

# Segunda pasada: reutiliza las tareas que siguen verificadas.
python -m runledger run examples/basic/workflow.json report --explain

# Revisa las ejecuciones guardadas.
python -m runledger history --root examples/basic
```

## Conecta tus propios comandos

Define qué ejecuta cada tarea, qué archivos necesita y qué produce. Las dependencias indican el orden del flujo:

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

Runledger encaja bien en procesos de datos, informes recurrentes, compilaciones y experimentos con varios pasos. Los comandos se ejecutan en tu equipo; el historial y la caché quedan dentro del directorio del proyecto.

## Sigue explorando

- [Guía de comandos y opciones](docs/usage.md)
- [Flujo de ejemplo listo para ejecutar](examples/basic/workflow.json)
- [Esquema JSON](runledger/workflow.schema.json)
- [Hoja de ruta](ROADMAP.md)
- [Guía de desarrollo](DEVELOPMENT.md)

Runledger es software libre bajo la [licencia MIT](LICENSE).
