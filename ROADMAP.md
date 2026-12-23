# Hoja de ruta

Las prioridades pueden cambiar cuando las pruebas o el uso del ejemplo revelen un problema. Cada avance debe poder revisarse y verificarse por separado.

## Próximas mejoras

- [x] Consultar si los archivos actuales coinciden con las huellas guardadas en una ejecución.
- [x] Explicar por qué una tarea reutiliza o descarta su resultado en caché.
- [x] Añadir validación del flujo sin ejecutar comandos y diagnósticos útiles para herramientas externas.
- [x] Conservar artefactos en un almacén por contenido y permitir su restauración explícita.
- [ ] Añadir una limpieza explícita de artefactos sin referencias con vista previa.
- [ ] Ejecutar tareas independientes en paralelo con un límite configurable.
- [ ] Reanudar una ejecución fallida después de comprobar los resultados previos.
- [ ] Comprobar la instalación y las rutas en distintas plataformas.

## Criterios

Priorizar correcciones de comportamiento y seguridad antes de nuevas funciones. Incluir pruebas de casos normales y de error. Actualizar la documentación cuando cambie la interfaz. Publicar cada avance comprobado en un commit pequeño.
