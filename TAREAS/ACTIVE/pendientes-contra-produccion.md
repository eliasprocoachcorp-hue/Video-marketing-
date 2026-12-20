---
tarea: pendientes-contra-produccion
proyecto: video-marketing-
estado: activa
creada: 2026-12-19
actualizada: 2026-12-20
---

# Lo pendiente se comprueba contra producción

**Qué y para qué:** Regla del coach (2026-12-19), para todos sus repos. Antes de decir que algo está pendiente («espera el sí», «sin
mezclar», «falta que el coach…»), se comprueba contra producción: la rama principal en GitHub, con la historia completa, y lo que
está en vivo. No contra lo que dice el archivo de la tarea. Y al mezclar a la rama principal, la actualización del estado y de las
tareas llega en el mismo paso; no se queda en la rama de la sesión.

Por qué: en otro repo del coach la lista de pendientes mostraba 9 cosas como «esperando el sí del coach» cuando ya estaban publicadas, porque los
commits de estado de otras sesiones se quedaron en sus ramas. El coach: «Tienes que leer producción para saber eso» y «ahora no confío».

## Entradas
| Fuente | Archivo / lugar | Sección | Por qué |
|---|---|---|---|
| Estado | `ESTADO.md` | lo que da por pendiente | es lo que se comprueba |
| Tareas | `TAREAS/ACTIVE` y `BLOCKED` | «Siguiente paso» y «Estado» | ídem |
| Ejemplo | un script que lo revisa en los dos sentidos en otro repo del coach (`scripts/tareas-contra-main.mjs`) | todo | se puede adaptar a las rutas de `.claude/metodo.json` |

## Proceso
1. `git fetch origin` con la historia completa (`git fetch --unshallow origin` si el clon es superficial: si no, lo viejo
   parece fuera de la rama principal).
2. Cada línea de `ESTADO.md` y de `TAREAS/ACTIVE` y `BLOCKED` que diga que algo espera mezcla, publicación o el sí del coach: ver si
   ese trabajo ya está en `origin/main`. Si está, corregir la línea en ese momento.
3. Al revés: lo que diga «publicado» o «en main <commit>», comprobar que ese commit está de verdad en `origin/main`.
4. Lo que dependa de algo en vivo (sitio, secretos, ajustes de un servicio): mirarlo en vivo. Si desde la sesión no se puede, decirlo
   como «no comprobado», no darlo por hecho ni por pendiente.
5. Si el repo tiene lista de tareas que se genera o se muestra al coach, que no se arme sin esa revisión (ejemplo: un script que lo revisa en los dos sentidos en otro repo del coach (`scripts/tareas-contra-main.mjs`)).

## Salidas
| Entrega | Dónde | Formato |
|---|---|---|
| Estado y tareas al día contra producción | este repo | commit |

## Checkpoints (el coach decide)
- Ninguno: es una revisión. Al cerrar se le cuenta al coach qué estaba viejo.

## Estado
- 2026-12-19: creada a pedido del coach («eso se guarda en esta cuenta y en un pendiente en este repo y todos los repos de mi cuenta de GitHub»).
- 2026-12-20: instalado `metodo-proyectos` v5: la regla está en §2 (pasos 1 y 6) y `scripts/pendientes.py` la revisa en los dos sentidos (también corre al arrancar). Revisión con la historia completa: al día contra `origin/main` 7a33b127. Lo que depende de algo en vivo no se comprobó desde esa sesión. La bitácora en vivo queda apagada (`"en_vivo": false` en `.claude/metodo.json`) hasta que el coach diga. `auditar.py` da OK.
- 2026-12-20: con el sí del coach («Si»), la rama `claude/pendientes-contra-produccion` (tarea + método v5) pasa a `main`; la bitácora en vivo sigue apagada porque el repo es público.

## Depende de
- Nada.

## Siguiente paso
Revisar en vivo lo que el estado dé por publicado (si el repo tiene algo en vivo); si cuadra, mover la tarea a `COMPLETED/`.
