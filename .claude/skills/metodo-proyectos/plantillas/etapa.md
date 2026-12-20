# <NN>_<nombre> — <qué hace esta etapa, en una línea>

Un solo trabajo: <verbo + objeto>. Se copia como `CONTEXT.md` dentro de la carpeta de la etapa.

## Entradas
| Tipo | Ruta exacta | Sección | Por qué |
|---|---|---|---|
| de esta corrida | `<NN-1>_<etapa>/output/<archivo>` | todo | lo que se trabaja |
| fija (siempre) | `references/<regla>.md` o `_config/<archivo>` | §<n> | lo que limita |

## Proceso
1. <paso; si es código, el paso es el comando: `python3 scripts/<x>.py <entrada> <salida>`>
2. <paso>

## Salidas
| Entrega | Ruta | Formato |
|---|---|---|
| <qué> | `output/<archivo>` | <md, json, mp4…> |

## Chequeo
<quién lo revisa: el coach, un script o un modelo chico, y qué mira>.
Si no es el coach, escribe `output/check.md`: primera línea `pass` o `fail: <por qué>`.
Con `fail` la cadena se detiene aquí. Contrato + entradas: menos de ~8.000 tokens.
