# CLAUDE.md — Video marketing

Índice, no enciclopedia. Método de trabajo: skill `metodo-proyectos` (rutas en `.claude/metodo.json`;
el hook de arranque muestra estado, tareas y lecciones).

## Qué es
Distribución de los videos de Video-factory (base armada el 2026-11-07 a pedido del coach; objetivo por confirmar con él): variantes
para probar ganchos (trial reels), calendario y registro de resultados. Publica el coach a mano; nada
se publica solo ni se guardan llaves de redes. Plataformas: por confirmar.

## Dónde está cada cosa
| Necesito | Abrir |
|---|---|
| Estado vigente | `ESTADO.md` (leer primero; reemplazar, no acumular) |
| Tareas | `TAREAS/ACTIVE`, `TAREAS/BLOCKED` |
| Decisiones | `DECISIONS/` |
| Lecciones | `LECCIONES.md` |
| Resultados por publicación | `registro.csv` (una fila por variante y plataforma; `Video-factory/videos/ledger.csv` sigue siendo una fila por video) · `python3 scripts/registro.py agregar · medir · resumen` |
| Variantes de un video | `variantes/<id_video>.md` (plantilla `variantes/_plantilla.md`) |
| Qué se publica y cuándo | `CALENDARIO.md` |

## Fuente de verdad
código → tests → configuración → docs → historial de git → conversación. Lo que no se puede verificar: **DESCONOCIDO**.

## Reglas que no se rompen
- El coach decide; el agente organiza, ejecuta y pregunta en las decisiones de criterio.
- `git add` con rutas explícitas; sin credenciales en archivos; nada de merge/reset/force-push sin pedirlo.

## Verificar
`python3 -m unittest discover -s tests`

## Pruebas: si GitHub las corre, aquí no (regla del coach, 2026-12-21, para todos sus repos)
- **Si GitHub corre las pruebas y pasan, la sesión no las vuelve a correr.** Se sube la rama (o el PR) y se mira el resultado:
  `gh pr checks <n>` o `gh run list --branch <rama>`, y `gh workflow run <archivo> --ref <rama>` si el workflow tiene `workflow_dispatch`.
  Verde = probado. Rojo = `gh run view <id> --log-failed`: se lee, se arregla y se vuelve a subir. Si el rojo parece de tiempo, se relanza
  una vez (`gh run rerun <id> --failed`) antes de tocar código.
- **Si GitHub no las corre** (no hay CI, el workflow no cubre esas pruebas o GitHub no responde), **se corren aquí**, como diga este archivo.
- Al reportar se dice siempre dónde corrieron (GitHub con el número de corrida, o aquí) y el resultado.
- Este repo **no** tiene CI en GitHub (sin `.github/workflows/`): las pruebas se corren aquí, en la sesión, hasta que se agregue uno.
