<div align="center">
  <h1>Runledger</h1>
  <p><strong>Ejecuta tus flujos. Recupera resultados. Entiende cada ejecución.</strong></p>
  <p>Un ejecutor local de tareas reproducibles con historial, caché y trazabilidad.</p>
  <p><code>PYTHON 3.11+</code> &nbsp;·&nbsp; <code>LOCAL</code> &nbsp;·&nbsp; <code>CLI + PANEL</code></p>
  <p>
    <a href="#prueba-el-panel">Probar el panel</a> &nbsp;·&nbsp;
    <a href="#por-qué-usarlo">Por qué usarlo</a> &nbsp;·&nbsp;
    <a href="docs/usage.md">Referencia de uso</a>
  </p>
</div>

---

Imagina un proceso que lee datos, calcula métricas y genera un informe. Cuando algo cambia, quieres saber **qué se ejecutó, qué se pudo reutilizar y dónde falló**. Runledger organiza esas tareas y guarda un registro consultable de cada ejecución.

## Prueba el panel

Desde el repositorio, con Python 3.11 o posterior

```sh
python3 -m runledger dashboard
```

Se abre un panel local con un flujo real de demostración. Puedes ejecutar el flujo, ignorar la caché, seleccionar una tarea en el grafo y consultar las ejecuciones anteriores. La demostración trabaja en un directorio temporal que se elimina al cerrar el servidor con Ctrl+C.

Para consultar el historial de tu propio proyecto en modo de solo lectura

```sh
python3 -m runledger dashboard --root DIRECTORIO
```

## Por qué usarlo

| Cuando necesitas… | Runledger te ayuda a… |
| --- | --- |
| Repetir un proceso con varios pasos | Ordenar las tareas según sus dependencias. |
| Evitar trabajo repetido | Reutilizar resultados cuando entradas, comando y salidas coinciden. |
| Investigar un fallo | Consultar estados, registros y diferencias entre ejecuciones. |
| Continuar tras un error | Reanudar tareas cuyos resultados siguen siendo verificables. |
| Recuperar un archivo | Restaurar salidas guardadas en el almacén local. |

## Así funciona

```mermaid
flowchart LR
    A["Leer datos"] --> B["Agregar métricas"]
    A --> C["Validar calidad"]
    B --> D["Publicar informe"]
    C --> D
    classDef task fill:#e4f3e7,stroke:#397759,color:#173126,stroke-width:1.5px
    class A,B,C,D task
```

Defines tareas y archivos en un JSON. Runledger calcula el orden, ejecuta las tareas independientes en paralelo si lo indicas y registra las huellas de entradas y salidas. En una ejecución posterior puede reutilizar resultados que siguen coincidiendo.

## Ejecuta tu primer flujo

```sh
python3 -m runledger run examples/basic/workflow.json report --explain
python3 -m runledger run examples/basic/workflow.json report --explain
python3 -m runledger history --root examples/basic
```

La primera ejecución genera el informe. La siguiente puede mostrar tareas **en caché**. Usa el identificador del historial para inspeccionar o verificar sus archivos.

```sh
python3 -m runledger show ID --root examples/basic
python3 -m runledger verify ID --root examples/basic
```

También puedes instalar el comando en un entorno virtual con `python3 -m pip install .`. El núcleo utiliza la biblioteca estándar.

## Un flujo en JSON

```json
{
  "tasks": {
    "build": {
      "argv": ["python3", "build.py"],
      "inputs": ["build.py", "source.csv"],
      "outputs": ["result.json"],
      "cache": true
    }
  }
}
```

Declara todas las entradas relevantes para que la caché pueda detectar cambios. Ejecuta únicamente flujos de confianza. Los comandos tienen los permisos de tu usuario.

## Sigue explorando

- [Referencia de comandos y opciones](docs/usage.md)
- [Ejemplo completo](examples/basic/workflow.json)
- [Esquema JSON](runledger/workflow.schema.json)
- [Hoja de ruta](ROADMAP.md)
- [Guía de desarrollo](DEVELOPMENT.md)
