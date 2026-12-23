#!/usr/bin/env python3
"""Auditoría del método: revisa que el repo cumpla la estructura sin usar el modelo.

Comprueba que existan las rutas de `.claude/metodo.json`, el tamaño de `CLAUDE.md` y del estado,
que cada tarea activa diga su siguiente paso y que cada lección tenga evidencia. Además (desde v4, ideas de
icm-architect): que los links y rutas de los archivos de entrada existan, la prueba en frío (entrada + 2 lecturas,
un solo archivo de entrada con contenido), que cada contrato de etapa tenga entradas, salidas y chequeo y quepa
en ~8.000 tokens, y que ningún `check.md` esté en `fail`. Desde v5: la bitácora en vivo, lo pendiente contra la rama
principal (`pendientes.py`) y la carga de las skills al arrancar (puertas + biblioteca). Desde v6: los tipos de cosas
(`TIPOS.md`) y, primero, los procesos programados (`procesos.py`).
Imprime una línea por hallazgo. Sale con 1 solo si se pasa --estricto y hay avisos.
Uso: python3 .claude/skills/metodo-proyectos/scripts/auditar.py [raiz] [--estricto]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from enlaces import CATALOGO, contratos_de_etapa, enlaces_rotos, checks_en_fail, revisar_contrato

TOPE_CLAUDE_LINEAS = 200
TOPE_ESTADO_KB = 30
TOPE_PUNTERO_LINEAS = 10
TOPE_SKILLS_ARRANQUE = 6000  # nombre + descripción de todas las puertas (un repo bajó de 16.601 a 4.181 el 2026-12-19)
CAMPOS = ("proyecto", "estado", "lecciones")
COLUMNAS_TIPO = ("Tipo", "Qué es", "Estados", "Qué lo prueba", "Quién decide")


def tipos_incompletos(f: Path) -> list[str]:
    """La primera tabla de TIPOS.md: cada tipo con sus estados (dos o más), su prueba y su dueño."""
    if not f.is_file():
        return ["no existe"]
    tabla: list[list[str]] = []
    for linea in f.read_text(encoding="utf-8").splitlines():
        if linea.startswith("|"):
            tabla.append([c.strip() for c in linea.strip().strip("|").split("|")])
        elif tabla:
            break
    if not tabla or tuple(tabla[0]) != COLUMNAS_TIPO:
        return [f"la primera tabla tiene que llevar las columnas {', '.join(COLUMNAS_TIPO)}"]
    out = []
    for fila in tabla[2:]:
        faltan = [c for c, v in zip(COLUMNAS_TIPO, fila + [""] * len(COLUMNAS_TIPO)) if not v]
        if faltan:
            out.append(f"al tipo «{fila[0]}» le falta: {', '.join(faltan)}")
        elif len(fila[2].split("·")) < 2:
            out.append(f"el tipo «{fila[0]}» tiene un solo estado")
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    estricto = "--estricto" in sys.argv
    r = Path(args[0]).resolve() if args else Path(__file__).resolve().parents[4]
    avisos: list[str] = []

    cfg_path = r / ".claude" / "metodo.json"
    if not cfg_path.is_file():
        print("AVISO falta .claude/metodo.json")
        return 1 if estricto else 0
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    for c in CAMPOS:
        if not cfg.get(c):
            avisos.append(f"metodo.json sin '{c}'")

    rutas = list(cfg.get("mapa") or []) + [cfg.get(k) for k in ("estado", "tareas", "decisiones", "lecciones")]
    for ruta in filter(None, rutas):
        if not (r / ruta).exists():
            avisos.append(f"no existe {ruta}")

    claude = r / "CLAUDE.md"
    if not claude.is_file():
        avisos.append("falta CLAUDE.md")
    else:
        n = len(claude.read_text(encoding="utf-8").splitlines())
        if n > TOPE_CLAUDE_LINEAS:
            avisos.append(f"CLAUDE.md tiene {n} líneas (tope {TOPE_CLAUDE_LINEAS}): mover contenido a docs")
        if "metodo-proyectos" not in claude.read_text(encoding="utf-8"):
            avisos.append("CLAUDE.md no menciona metodo-proyectos")

    e = cfg.get("estado")
    if e and (r / e).is_file() and (r / e).stat().st_size / 1024 > TOPE_ESTADO_KB:
        avisos.append(f"{e} pasa de {TOPE_ESTADO_KB} KB: resumir (estado = solo lo vigente)")

    t = cfg.get("tareas")
    if t and (r / t / "ACTIVE").is_dir():
        for f in sorted((r / t / "ACTIVE").glob("*.md")):
            if not re.search(r"^##\s*(Siguiente paso|Next step)", f.read_text(encoding="utf-8"), re.M | re.I):
                avisos.append(f"tarea sin 'Siguiente paso': {f.relative_to(r)}")

    l = cfg.get("lecciones")
    if l and (r / l).is_file():
        for b in re.split(r"^### ", (r / l).read_text(encoding="utf-8"), flags=re.M)[1:]:
            m = re.search(r"\*\*Evidencia:\*\*\s*(.*)", b)
            if not m or not m.group(1).strip() or m.group(1).strip().startswith("<"):
                avisos.append(f"lección sin evidencia: {b.splitlines()[0].strip()}")

    # Prueba en frío (§5): un agente sin memoria se ubica con la entrada y como mucho 2 lecturas más.
    mapa = [m for m in (cfg.get("mapa") or []) if m not in CATALOGO]
    if len(mapa) > 2:
        avisos.append(f"prueba en frío: el mapa pide {len(mapa) + 1} lecturas para ubicarse (máximo 3)")
    entradas = [f for f in CATALOGO if (r / f).is_file()
                and len((r / f).read_text(encoding="utf-8").splitlines()) > TOPE_PUNTERO_LINEAS]
    if len(entradas) > 1:
        avisos.append(f"dos archivos de entrada con contenido ({' y '.join(entradas)}): uno debe ser puntero de una línea")

    archivos = [f for f in [*CATALOGO, *(cfg.get("mapa") or []), ".claude/metodo.json"] if (r / f).is_file()]
    # Romper una regla a propósito se permite, con su razón: `"excepciones_enlaces": {"ruta": "por qué"}`.
    excepciones = cfg.get("excepciones_enlaces") or {}
    for origen, destino in enlaces_rotos(r, sorted(set(archivos))):
        if destino in excepciones:
            continue
        avisos.append(f"link roto en {origen}: {destino}")

    for c in contratos_de_etapa(r, cfg.get("etapas")):
        for falta in revisar_contrato(c):
            avisos.append(f"contrato {c.relative_to(r)}: {falta}")
    for ruta, razon in checks_en_fail(r, cfg.get("etapas")):
        avisos.append(f"chequeo en fail (la cadena se detiene ahí): {ruta} — {razon}")

    hooks = r / ".claude" / "settings.json"
    if not (hooks.is_file() and "metodo-proyectos/scripts/arranque.py" in hooks.read_text(encoding="utf-8")):
        avisos.append(".claude/settings.json no corre arranque.py en SessionStart")
    if cfg.get("en_vivo", True) is not False:
        try:
            conf = json.loads(hooks.read_text(encoding="utf-8")) if hooks.is_file() else {}
        except ValueError:
            conf = {}
            avisos.append(".claude/settings.json no es JSON válido")
        for evento in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"):
            grupos = (conf.get("hooks") or {}).get(evento) or []
            if not any("en_vivo.py" in h.get("command", "") for g in grupos for h in g.get("hooks", [])):
                avisos.append(f".claude/settings.json no corre en_vivo.py en {evento} (bitácora en vivo, §0)")

    # §2.1 (v5): lo pendiente contra la rama principal
    from pendientes import revisar

    res = revisar(r, cfg)
    for a, n, x, _ in res["viejas"]:
        avisos.append(f"pendiente viejo en {a}:{n}: {x} ya está en {res['principal']}")
    for a, n, x, _ in res["falsas"]:
        avisos.append(f"pendiente falso en {a}:{n}: dice «en {res['principal']} {x}» y no está")

    # §7 (v5): skills como puertas + biblioteca. La carga al arrancar es nombre + descripción de cada puerta.
    carga, puertas = 0, 0
    for s in sorted((r / ".claude" / "skills").glob("*/SKILL.md")):
        m = re.match(r"---\n(.*?)\n---", s.read_text(encoding="utf-8"), re.S)
        cab = m.group(1) if m else ""
        nombre = re.search(r"^name:\s*(.+)$", cab, re.M)
        desc = re.search(r"^description:\s*(.+)$", cab, re.M)
        puertas += 1
        carga += len(nombre.group(1).strip() if nombre else "") + len(desc.group(1).strip() if desc else "")
        if nombre and nombre.group(1).strip() != s.parent.name:
            avisos.append(f"skill {s.parent.name}: su name no es el nombre de la carpeta")
    tope = int(cfg.get("tope_skills_arranque", TOPE_SKILLS_ARRANQUE))
    if carga > tope:
        avisos.append(f"las {puertas} skills de .claude/skills/ cargan {carga} caracteres al arrancar (tope {tope}): "
                      "lo de terceros o de un solo tema va a .claude/biblioteca/<tema>/ (§7)")
    bib = r / ".claude" / "biblioteca"
    if bib.is_dir() and not (bib / "MAPA.md").is_file():
        avisos.append(".claude/biblioteca/ sin MAPA.md (qué tema hay y cuándo abrirlo)")

    # v6: la tabla de tipos, completa (un tipo sin estados, prueba o dueño no se puede revisar), y los procesos programados
    for falta in tipos_incompletos(Path(__file__).resolve().parents[1] / "TIPOS.md"):
        avisos.append(f"TIPOS.md: {falta}")
    from procesos import revisar as revisar_procesos

    pro = revisar_procesos(r, cfg)
    for e in pro["estados"]:
        if e["estado"] == "fallando":
            avisos.append(f"proceso fallando: {e['nombre']}: {e['detalle']} · si falla avisa: {e['avisa']}")
    for nombre, razon in pro["mal"]:
        avisos.append(f"proceso mal declarado en metodo.json: {nombre}: {razon}")
    for f in pro["sin_declarar"]:
        avisos.append(f"proceso programado sin declarar: {f} tiene horario y no está en `procesos` de metodo.json (TIPOS.md)")
    ciegos = [e for e in pro["estados"] if e["estado"] == "sin comprobar"]

    for a in avisos:
        print(f"AVISO {a}")
    for e in ciegos:  # no es un aviso (aquí no se puede arreglar) pero tampoco un OK callado
        print(f"SIN COMPROBAR {e['nombre']}: {e['detalle']}")
    print(f"auditoría: {'OK' if not avisos else f'{len(avisos)} aviso(s)'}"
          + (f" · {len(ciegos)} proceso(s) sin comprobar" if ciegos else "") + f" · {cfg.get('proyecto', r.name)}")
    return 1 if (estricto and avisos) else 0


if __name__ == "__main__":
    try:  # consola de Windows (cp1252): que las flechas y tildes no rompan la salida
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
