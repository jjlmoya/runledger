<div align="center">
  <h1>Runledger</h1>
  <h3>Repite tus flujos. Recupera resultados. Entiende cada ejecución.</h3>
  <p>Un ejecutor local para procesos de datos, compilaciones y experimentos con varios pasos.</p>
  <p><a href="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml"><img src="https://github.com/jjlmoya/runledger/actions/workflows/tests.yml/badge.svg?branch=main" alt="Pruebas automatizadas"></a></p>
  <p><code>Python 3.11+</code> &nbsp;·&nbsp; <code>CLI + panel local</code> &nbsp;·&nbsp; <a href="LICENSE">MIT</a></p>
  <p><a href="#pruébalo-en-local">Pruébalo en local</a> &nbsp;·&nbsp; <a href="#por-qué-runledger">Por qué usarlo</a> &nbsp;·&nbsp; <a href="docs/usage.md">Referencia</a></p>
  <img src="docs/screenshots/overview.jpg" alt="Panel de Runledger con el grafo de cuatro tareas, sus detalles y el historial de ejecuciones" width="100%">
  <p><sub>Panel real del flujo de demostración. Selecciona una tarea o una ejecución para inspeccionarla.</sub></p>
</div>

---

## ¿Qué hace?

Imagina que cada mañana lees un CSV, calculas métricas, compruebas la calidad y generas un informe. Si cambian los datos, quieres actualizar el informe. Si nada cambió, quieres reutilizar el resultado. Si algo falla, necesitas encontrar el paso y saber qué ocurrió.

**Runledger organiza esos pasos, los ejecuta en el orden correcto y guarda un historial verificable.** Tú defines los comandos y sus archivos. Runledger calcula las dependencias, registra las huellas y puede reutilizar resultados válidos.

## Por qué Runledger

| Tu necesidad | Lo que puedes hacer |
| --- | --- |
| Evitar repetir trabajo | Reutilizar tareas cuando sus entradas, comando, entorno y salidas siguen coincidiendo. |
| Entender un fallo | Consultar tareas, estados y registros de cada ejecución. |
| Continuar después de un error | Reanudar las tareas cuyos resultados se pueden verificar. |
| Seguir con las tareas útiles | Usar `run --keep-going` para completar ramas independientes y dejar constancia de las que bloqueó el fallo. |
| Recuperar un resultado | Restaurar archivos desde el almacén local de artefactos. |
| Comparar dos resultados | Ver qué cambió entre ejecuciones y verificar las salidas actuales. |
| Detectar daños en el historial | Auditar registros, referencias de caché y huellas de artefactos con `audit`. |
| Compartir una ejecución | Exportar un informe Markdown con `report`, sin argumentos ni salidas de consola. |

## Mira la caché en acción

<div align="center">
  <img src="docs/screenshots/cache.jpg" alt="Panel de Runledger mostrando cuatro tareas reutilizadas desde la caché y el detalle del informe" width="100%">
  <p><sub>La misma demostración con cuatro resultados reutilizados. La duración mostrada corresponde a esa ejecución de ejemplo.</sub></p>
</div>

Runledger compara las huellas de las entradas y comprueba las salidas antes de reutilizarlas. Si una tarea necesita ejecutarse de nuevo, sus dependientes se evalúan con los resultados actualizados.

## Pruébalo en local

Necesitas Python 3.11 o posterior. El núcleo usa la biblioteca estándar.

```sh
git clone https://github.com/jjlmoya/runledger.git
cd runledger
python3 -m runledger dashboard
```

El comando abre una demostración interactiva en el navegador. Pulsa **Ejecutar flujo**, marca **Ignorar caché** para repetir todos los pasos y selecciona cualquier tarea del grafo. Los archivos de la demostración son temporales y se eliminan al cerrar el servidor con Ctrl+C.

### Ejecuta el ejemplo desde la terminal

```sh
python3 -m runledger run examples/basic/workflow.json report --explain
python3 -m runledger run examples/basic/workflow.json report --explain
python3 -m runledger history --root examples/basic
```

La primera ejecución genera el informe. La segunda puede reutilizar las salidas. Sustituye `ID` por un identificador del historial para consultar o verificar una ejecución.

```sh
python3 -m runledger show ID --root examples/basic
python3 -m runledger verify ID --root examples/basic
```

### Conecta tu proyecto

Define tus tareas en un archivo JSON. Cada comando se ejecuta en el directorio del flujo.

```json
{
  "tasks": {
    "summary": {
      "argv": ["python3", "process.py", "summarize"],
      "inputs": ["process.py", "measurements.csv"],
      "outputs": ["build/summary.json"],
      "cache": true
    },
    "report": {
      "argv": ["python3", "process.py", "report"],
      "depends_on": ["summary"],
      "inputs": ["process.py", "build/summary.json"],
      "outputs": ["build/report.md"],
      "cache": true
    }
  }
}
```

```sh
python3 -m runledger run workflow.json report
python3 -m runledger dashboard --root .
```

El panel de un proyecto existente es de solo lectura y muestra sus 30 ejecuciones más recientes. Usa **Actualizar** para ver los nuevos registros de la terminal. Declara todas las entradas relevantes para que la caché detecte cambios y ejecuta únicamente flujos de confianza.

## Más información

- [Referencia de comandos y opciones](docs/usage.md)
- [Ejemplo completo](examples/basic/workflow.json)
- [Esquema JSON](runledger/workflow.schema.json)
- [Hoja de ruta](ROADMAP.md)
- [Guía de desarrollo](DEVELOPMENT.md)

Runledger se distribuye bajo la [licencia MIT](LICENSE).
