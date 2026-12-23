# Desarrollo incremental

La automatización local de Codex está configurada para revisar Runledger cada 12 horas durante aproximadamente una semana desde el 23 de diciembre de 2026. El dispositivo debe estar disponible para ejecutar las tareas. La programación tiene 14 iteraciones y el límite de trabajo es el 30 de diciembre de 2026.

En cada iteración se revisan el estado de Git, las pruebas y la hoja de ruta. Se elige una mejora concreta, se implementa y se comprueba con

```sh
python3 -m unittest discover -s tests -v
```

Cada avance verificado se publica en un commit pequeño. La publicación utiliza la rama principal del repositorio personal. Si hay cambios ajenos o divergencias, se conservan y se revisan antes de publicar. No se fuerza el historial.

La integración de GitHub Actions se inicia manualmente y requiere ejecutores disponibles. La matriz incluye Linux, macOS y Windows. Las pruebas locales se pueden ejecutar sin Actions.
