# Catálogo de casos de uso de Runledger

[Read in English](use-cases.md)

Runledger resulta útil cuando ejecutas varios comandos en orden y quieres saber qué pasos hay que repetir al cambiar un archivo. Los ejemplos incluidos se pueden probar desde la raíz del repositorio con Python 3.11 o posterior. En Windows, sustituye `python3` por `py -3`.

| Si necesitas… | Caso | Qué verás |
| --- | --- | --- |
| Generar informes periódicos | [Informes](#informes) | Los pasos sin cambios reutilizan sus resultados |
| Procesar nuevos CSV | [Inventario](#inventario) | Los nuevos recibos actualizan el stock |
| Compilar varios servicios | [Compilaciones](#compilaciones) | Los servicios independientes pueden ejecutarse en paralelo |
| Continuar tras un fallo | [Recuperación](#recuperación) | Los pasos válidos se recuperan al reanudar |
| Saber qué afecta un cambio | [Impacto](#impacto) | Se seleccionan los pasos afectados y sus dependencias |
| Detectar una ralentización | [Rendimiento](#rendimiento) | La comparación señala tareas que superan el límite |
| Compartir resultados | [Informes portátiles](#informes-portátiles) | Un informe se abre en el navegador |

Los comandos crean archivos locales y un historial `.runledger` en el ejemplo. Copia el directorio del ejemplo antes de editar sus archivos si quieres conservar intacto el repositorio.

## Informes

El ejemplo agrupa mediciones de latencia por servicio y genera un informe Markdown. Ejecuta dos veces el mismo comando y observa `cached` en la segunda ejecución.

```sh
python3 -m runledger run examples/basic/workflow.json report --explain --language en
python3 -m runledger run examples/basic/workflow.json report --explain --language en
```

En una copia del ejemplo, cambia una medición para ver cómo se regenera el informe.

## Inventario

El ejemplo suma los movimientos de los almacenes a partir de recibos CSV. Los archivos de `receipts/drafts/` quedan excluidos.

```sh
python3 -m runledger run examples/inventory/workflow.json report --explain --language en
python3 -m runledger preview examples/inventory/workflow.json report
```

Añade un CSV con columnas `warehouse,sku,units` en `receipts/` de tu copia y vuelve a ejecutar. Consulta la [guía del inventario](../examples/inventory/README.md).

## Compilaciones

La API y el worker se preparan en directorios distintos. Pueden ejecutarse en paralelo y el manifiesto final espera a ambos.

```sh
python3 -m runledger plan examples/monorepo/workflow.json deploy --schedule --jobs 2
python3 -m runledger run examples/monorepo/workflow.json deploy --jobs 2 --explain --language en
```

Consulta la [guía del monorepo](../examples/monorepo/README.md) para probar un cambio en un solo servicio.

## Recuperación

El [ejemplo de recuperación](../examples/failure-recovery/README.md) provoca un fallo de validación. Copia `examples/failure-recovery` a una carpeta nueva llamada `recovery-demo` y ejecuta

```sh
python3 -m runledger run recovery-demo/workflow.json --json
```

El fallo es intencionado. Sustituye `FAILED_ID` por el identificador obtenido y cambia `maximum_units` de 10 a 20 en `recovery-demo/rules.json`.

```sh
python3 -m runledger diagnose FAILED_ID --root recovery-demo --markdown --language en
python3 -m runledger run recovery-demo/workflow.json --resume FAILED_ID --explain --language en
```

La recopilación correcta se reutiliza si sigue siendo válida y se repite la validación.

## Impacto

Consulta qué tareas dependen de cambios en Git o selecciona un archivo concreto para prever su impacto.

```sh
python3 -m runledger impact examples/basic/workflow.json --git
python3 -m runledger preview examples/basic/workflow.json report --affected measurements.csv
```

Usa `run --git` para ejecutar las tareas afectadas. Consulta la [guía de cambios](usage.en.md#check-the-impact-of-changes).

## Rendimiento

La [guía de tiempos](../examples/timing-budget/README.md) muestra cómo simular una tarea más lenta y comparar dos ejecuciones sin caché con un límite de regresión.

```sh
python3 -m runledger run examples/timing-budget/workflow.json --no-cache --json
```

Sigue la guía para registrar la segunda ejecución y comparar sus identificadores.

## Informes portátiles

Genera un informe HTML para compartir el resultado de una ejecución. Sustituye `ID` por el identificador que devuelve el primer comando.

```sh
python3 -m runledger run examples/basic/workflow.json report --language en
python3 -m runledger report ID --root examples/basic --html --language en > report.html
python3 -m runledger bundle export ID run.zip --root examples/basic
python3 -m runledger bundle verify run.zip
```

Abre `report.html` en el navegador. Revisa los nombres de tareas y rutas antes de compartir el paquete.

Para empezar con tus propios comandos, ejecuta `python3 -m runledger init my-project --language en` y consulta la [guía de uso en español](usage.md).
