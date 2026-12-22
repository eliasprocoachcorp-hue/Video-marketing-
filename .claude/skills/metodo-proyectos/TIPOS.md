# Tipos de cosas

El método solo cuida lo que tiene nombre. Esta es la lista cerrada de lo que existe en el trabajo del coach: en qué
estados puede estar cada cosa, qué lo prueba y quién decide. La IA clasifica con esta tabla; con el tipo y el estado, el
paso siguiente ya está escrito. Si algo no encaja, la IA dice «no sé» y pregunta: no inventa un tipo ni un estado.

| Tipo | Qué es | Estados | Qué lo prueba | Quién decide |
|---|---|---|---|---|
| Proceso programado | Algo que corre solo, con horario, sin que nadie lo pida | sano · fallando · apagado · sin comprobar | la fecha de la última corrida buena | el código avisa |
| Tarea | Un trabajo con contrato y un siguiente paso | activa · bloqueada · cerrada | el commit en la rama principal | el coach o la IA (§2 de `SKILL.md`) |
| Decisión | Algo que se elige una vez y no se reabre sin evidencia nueva | abierta · tomada | las palabras del coach y la fecha | el coach |
| Lección | Lo que un error o un acierto enseñó | vista una vez · repetida · vuelta regla | los casos anotados, con fecha | el coach aprueba |

## Proceso programado

| Estado | Cuándo | Qué sigue |
|---|---|---|
| sano | la última corrida buena está dentro de su tope de horas | nada |
| fallando | se pasó del tope, o nunca salió bien | arreglarlo antes que lo demás de ese repo |
| apagado | alguien lo apagó a propósito y escribió la razón | nada, hasta que la razón deje de ser cierta |
| sin comprobar | desde aquí no se puede ver (falta una llave, el sitio está bloqueado, solo corre en la PC) | comprobarlo por la vía que dice el aviso; no se da por sano |

Una corrida que terminó en error, que se saltó o que no hizo su trabajo no cuenta como buena. Lo que se mira es la última
que sí, no la última.

**Dónde se declara:** en `procesos` de `.claude/metodo.json`, uno por proceso.

```json
{"nombre": "Respaldo de la base", "archivo": ".github/workflows/respaldo.yml", "tope_horas": 48,
 "prueba": {"tipo": "actions", "workflow": "respaldo.yml"}, "avisa": "GitHub, por correo"}
```

- `tope_horas`: cuánto puede pasar sin una corrida buena. Para uno diario, 48; para uno semanal, 192.
- `avisa`: quién se entera si falla sin que nadie abra una sesión. Si no hay nadie, se escribe `nadie`.
- `archivo`: el que tiene el horario, si está en el repo. Con eso el auditor sabe que ya tiene nombre.
- `apagado`: la razón, si está apagado a propósito.
- `prueba`, según dónde queda la huella:
  - `{"tipo": "actions", "workflow": "x.yml"}`: la última corrida buena en GitHub Actions, en la rama principal.
  - `{"tipo": "repo", "repo": "dueño/nombre"}`: el último commit del repo donde deja su copia.
  - `{"tipo": "url", "url": "https://…", "campo": "backup.ultima_ok_at", "encabezados": {"X-Llave": "$NOMBRE_DE_VARIABLE"}}`:
    una fecha que publica el propio servidor (en una lista, el nombre del elemento o su número: `importes.0.creado`). La llave va en una variable de entorno, nunca en el archivo.
  - `{"tipo": "manual", "como": "…"}`: no hay forma automática; dice dónde mirar. Siempre sale «sin comprobar».

`scripts/procesos.py` lista el estado de cada uno. `auditar.py` avisa de los que fallan y de cualquier horario del repo
(workflows, `wrangler.toml`, `render.yaml`) que nadie haya declarado. El arranque muestra los que fallan al abrir la sesión.

## Qué revisa hoy el auditor

| Tipo | Lo cumple el código | Todavía depende de que alguien lo lea |
|---|---|---|
| Proceso programado | el estado y los que faltan por declarar | lo que corre fuera del repo sin un archivo que lo diga: se declara a mano |
| Tarea | que la activa tenga siguiente paso y que lo pendiente cuadre con la rama principal | que no se cierre sin su commit |
| Decisión | que exista su carpeta | que tenga las palabras del coach y la fecha |
| Lección | que tenga evidencia | contar cuántas veces se repitió |

## Un tipo nuevo

Cuando algo no encaja, se anota como lección con su fecha. Con los casos que pide §4 de `SKILL.md`, la IA propone el tipo
con sus estados, su prueba y su dueño; el coach aprueba, y desde ahí lo cumple el código. Un tipo sin prueba no entra: no
habría cómo saber en qué estado está.
