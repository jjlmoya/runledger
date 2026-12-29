# Hoja de ruta

Las prioridades pueden cambiar cuando las pruebas o el uso del ejemplo revelen un problema. Cada avance debe poder revisarse y verificarse por separado.

## Próximas mejoras

- [x] Ejecutar los ejemplos incluidos sin requerir un comando `python` en `PATH`.
- [x] Permitir usar el intérprete actual con `{python}` y generar proyectos iniciales sin depender de un comando `python` en PATH.
- [x] Mostrar resúmenes de ejecución en inglés desde la terminal con `run --language en`.
- [x] Identificar ejecutables no disponibles al verificar reproducibilidad sin mostrar sus rutas completas.
- [x] Distinguir entradas ausentes, rutas que no son archivos y directorios de trabajo no disponibles al verificar reproducibilidad.
- [x] Explicar qué dependencias cambiaron o no pudieron verificarse en las comprobaciones locales.
- [x] Identificar variables de entorno ausentes en las comprobaciones y diagnósticos locales sin revelar sus valores.
- [x] Explicar en el diagnóstico las interrupciones del cierre aunque todas las tareas hayan terminado.
- [x] Mostrar rutas de entrada modificadas o ausentes al comprobar las huellas finales.
- [x] Comprobar las huellas de las tareas al cerrar el flujo para detectar entradas modificadas después de usarse.
- [x] Comprobar las salidas de todas las tareas antes de registrar el éxito del flujo.
- [x] Identificar las salidas modificadas de dependencias en el diagnóstico local.
- [x] Mostrar las rutas de entrada modificadas durante una tarea en el diagnóstico local.
- [x] Interrumpir ejecuciones si cambia el archivo del flujo y conservar el motivo en los informes.
- [x] Explicar desde el panel las diferencias entre un plan y una ejecución guardada.
- [x] Explicar cambios frente a una ejecución cuando se prevé restaurar artefactos verificados.
- [x] Reconocer ejecutables y directorios de trabajo generados por dependencias en `doctor`.
- [x] Predecir la reutilización de tareas posteriores a una restauración mediante huellas verificadas, incluidas entradas por patrones.
- [x] Recuperar entradas temporales intactas tras una limpieza interrumpida, con vista previa y comprobación de orígenes.

- [x] Diagnosticar fallos y seguir las dependencias bloqueadas hasta sus causas registradas.

- [x] Consultar si los archivos actuales coinciden con las huellas guardadas en una ejecución.
- [x] Explicar por qué una tarea reutiliza o descarta su resultado en caché.
- [x] Añadir validación del flujo sin ejecutar comandos y diagnósticos útiles para herramientas externas.
- [x] Conservar artefactos en un almacén por contenido y permitir su restauración explícita.
- [x] Prever restauraciones y comprobar sus artefactos sin modificar archivos.
- [x] Añadir una limpieza explícita de artefactos sin referencias con vista previa.
- [x] Cancelar la limpieza cuando el historial o las referencias de caché son inconsistentes.
- [x] Ejecutar tareas independientes en paralelo con un límite configurable.
- [x] Continuar ramas independientes tras un fallo y registrar las tareas omitidas.
- [x] Reanudar una ejecución fallida después de comprobar los resultados previos.
- [x] Auditar la integridad del historial, las referencias de caché y los artefactos locales.
- [x] Exportar informes Markdown de ejecuciones con huellas y dependencias.
- [x] Consultar desde la terminal y el panel local la salida estándar y de error de una tarea, con protección frente a enlaces simbólicos.
- [x] Comparar dos ejecuciones desde el panel y mostrar las tareas y rutas que cambiaron.
- [x] Exportar comparaciones en Markdown desde la terminal y el panel.
- [x] Consultar el impacto potencial de archivos modificados y seguir sus dependencias sin ejecutar tareas.
- [x] Obtener las rutas modificadas desde Git para consultar el impacto.
- [x] Consultar el impacto desde el panel local con un flujo configurado en modo de solo lectura.
- [x] Comparar el impacto de cambios confirmados y locales con una referencia Git.
- [x] Comprobar la instalación y las rutas en distintas plataformas. La [matriz de pruebas](https://github.com/jjlmoya/runledger/actions/runs/51513637129) pasó en Linux, macOS y Windows con Python 3.11 y 3.13.
- [x] Permitir reintentos configurables y consultar cada intento en la terminal, el panel y los informes.
- [x] Configurar una pausa cancelable entre reintentos y comprobar las entradas antes de continuar.
- [x] Verificar opcionalmente las entradas actuales de una ejecución con `verify --inputs`.
- [x] Verificar entradas y salidas desde el panel local sin ejecutar tareas.
- [x] Ejecutar tareas afectadas por rutas o cambios de Git y registrar la selección.
- [x] Prever la misma selección de tareas sin ejecutar comandos ni crear estado local.
- [x] Limitar los reintentos a códigos de salida configurables.
- [x] Emitir JSON en UTF-8 de forma independiente de la codificación de la terminal.
- [x] Consultar los registros de salida de un intento concreto mediante `logs --attempt`.
- [x] Seleccionar los registros de un intento concreto en el panel local.
- [x] Solicitar la cancelación de una ejecución activa desde otra terminal y reanudar sus resultados verificados.
- [x] Actualizar automáticamente el historial del panel durante ejecuciones largas y conservar la selección.
- [x] Crear proyectos de ejemplo con `init` y proteger los archivos existentes.
- [x] Emitir eventos JSON por línea durante la ejecución de tareas.
- [x] Distribuir el esquema JSON de eventos para validar integraciones.
- [x] Guardar y consultar los eventos de cada ejecución, con comprobación de integridad en `audit`.
- [x] Exportar paquetes portátiles de ejecución y verificar sus huellas sin extraerlos.
- [x] Consultar el resumen de un paquete verificado sin abrir sus registros de consola.
- [x] Comparar dos paquetes verificados sin acceso al historial local.
- [x] Limitar el tiempo combinado de ejecución y reintentos de una tarea con `total_timeout`.
- [x] Coordinar tareas paralelas que requieren recursos exclusivos compartidos.
- [x] Mostrar una planificación por rondas que respeta dependencias, recursos y límite de tareas.
- [x] Ofrecer el panel en inglés y español con preferencia persistente.
- [x] Comprobar ejecutables y archivos requeridos antes de ejecutar un flujo con `doctor`.
- [x] Propagar los bloqueos de la vista previa a las tareas dependientes.
- [x] Exportar el grafo de dependencias seleccionado en formato Graphviz DOT.
- [x] Heredar variables de entorno seleccionadas con `pass_env` y comprobar su disponibilidad.
- [x] Analizar duraciones registradas y la ruta crítica de cada ejecución con `timing`.
- [x] Comparar duraciones de tareas y rutas críticas con una ejecución de referencia.
- [x] Comprobar un presupuesto de regresión de tiempo total desde la CLI para integraciones CI.
- [x] Seleccionar tareas afectadas desde la acción de GitHub mediante una referencia Git.
- [x] Resumir distribuciones históricas de duración sin mezclar condiciones de caché distintas.
- [x] Comparar definiciones de flujo y mostrar el impacto de cambios en ambas versiones.
- [x] Comprobar huellas SHA-256 de confianza al inspeccionar y comparar paquetes portátiles.
- [x] Leer el informe Markdown de un paquete verificado sin extraerlo.
- [x] Filtrar y paginar el historial por estado y tarea desde la terminal.
- [x] Comprobar la reproducibilidad de una ejecución frente al flujo y entorno actuales sin ejecutar tareas.
- [x] Limitar las entradas de caché y detectar limpiezas de almacenamiento interrumpidas.
- [x] Fijar ejecuciones importantes y conservar sus orígenes durante la limpieza del historial.
- [x] Elegir automáticamente la referencia fijada anterior más reciente que sea comparable para los presupuestos de tiempo.
- [x] Comparar presupuestos con la mediana de varias ejecuciones históricas comparables.
- [x] Exportar resultados de tareas a XML JUnit para integraciones de CI.
- [x] Combinar el mínimo de ejecuciones conservadas con un límite de antigüedad en la limpieza.

## Criterios

Priorizar correcciones de comportamiento y seguridad antes de nuevas funciones. Incluir pruebas de casos normales y de error. Actualizar la documentación cuando cambie la interfaz. Publicar cada avance comprobado en un commit pequeño.
