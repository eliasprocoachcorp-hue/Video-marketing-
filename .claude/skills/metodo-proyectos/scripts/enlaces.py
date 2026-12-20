#!/usr/bin/env python3
"""Revisiones de estructura del método, sin modelo: links, contratos de etapa y chequeos.

Ideas adaptadas de icm-architect (RinDig/icm-architect@8bc2f56, MIT): `links.py`, el contrato con `## Check`
y el veredicto `check.md`. Reescrito para nuestras convenciones; no es copia del original.

Uso directo: python3 .claude/skills/metodo-proyectos/scripts/enlaces.py [raiz] [archivo.md ...]
  sin archivos revisa los de entrada (CLAUDE.md, AGENTS.md y el mapa de metodo.json).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

CATALOGO = ("CLAUDE.md", "AGENTS.md")
TOPE_CONTRATO_TOKENS = 8000  # un contrato de etapa entero, como el tope de ICM (≈ 4 caracteres por token)
SALTAR = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "_archivo", "_archive"}
NOMBRES_CONTRATO = ("CONTEXT.md", "context.md")
ETAPA = re.compile(r"^\d{2}[_-]")

LINK_MD = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODIGO = re.compile(r"`([^`\s]+)`")
EXTENSIONES = (".md", ".py", ".json", ".mjs", ".js", ".ts", ".yml", ".yaml", ".sh", ".txt", ".html", ".toml")

# Lo que debe tener un contrato: una de estas formas por pieza (encabezado `## Entradas` o viñeta `**Input:**`).
PIEZAS = {
    "entradas": r"entradas?|inputs?",
    "salidas": r"salidas?|outputs?",
    "chequeo": r"chequeo|check|human check|checkpoints?|auditor[ií]a|verificar",
}


def _parece_ruta(t: str) -> bool:
    # Solo rutas con carpeta: un nombre suelto (`words.json`) es un nombre, no una ruta que se pueda resolver.
    if any(c in t for c in "<>*{}$|") or t.startswith(("http", "-", "~", "/", ".")) or "://" in t or "/" not in t.rstrip("/"):
        return False
    return t.endswith(EXTENSIONES) or t.endswith("/")


def _existe(r: Path, base: Path, destino: str) -> bool:
    destino = destino.split("#", 1)[0].rstrip("/")
    if not destino:
        return True
    # relativa al archivo, a la raíz, o a un repo hermano (`EPC/12_SYSTEM/...` desde otro repo)
    candidatos = [base / destino, r / destino, r.parent / destino]
    primero, _, resto = destino.partition("/")
    if resto:
        candidatos += [h / resto for h in r.parent.iterdir() if h.is_dir() and h.name.lower() == primero.lower()]
    return any(c.exists() for c in candidatos)


def enlaces_rotos(r: Path, archivos: list[str]) -> list[tuple[str, str]]:
    """Links markdown relativos y rutas entre comillas invertidas que no existen."""
    rotos: list[tuple[str, str]] = []
    for nombre in archivos:
        f = r / nombre
        texto = f.read_text(encoding="utf-8", errors="replace")
        vistos: set[str] = set()
        for d in LINK_MD.findall(texto):
            if not d.startswith(("http", "#", "mailto:")) and not _existe(r, f.parent, d) and d not in vistos:
                vistos.add(d)
                rotos.append((nombre, d))
        for d in CODIGO.findall(texto):
            if _parece_ruta(d) and d not in vistos and not _existe(r, f.parent, d):
                vistos.add(d)
                rotos.append((nombre, d))
    return rotos


def _carpetas_etapa(r: Path, etapas: str | list[str] | None):
    raices = [r / e for e in ([etapas] if isinstance(etapas, str) else etapas or [])] or [r]
    for raiz in raices:
        for d, subs, _ in os.walk(raiz):
            subs[:] = [s for s in subs if s not in SALTAR and not s.startswith(".")]
            if ETAPA.match(Path(d).name):
                yield Path(d)


def contratos_de_etapa(r: Path, etapas=None) -> list[Path]:
    """El contrato de cada carpeta numerada (`01_guion/CONTEXT.md`) que tenga uno."""
    out = []
    for d in _carpetas_etapa(r, etapas):
        c = next((d / n for n in NOMBRES_CONTRATO if (d / n).is_file()), None)
        if c:
            out.append(c)
    return sorted(out)


def revisar_contrato(c: Path) -> list[str]:
    texto = c.read_text(encoding="utf-8", errors="replace")
    faltas = []
    for pieza, patron in PIEZAS.items():
        enc = re.search(rf"^#+\s*({patron})\b", texto, re.M | re.I)
        viñ = re.search(rf"^\s*[-*]\s*\*\*({patron})\b[^*]*:?\*\*", texto, re.M | re.I)
        if not (enc or viñ):
            faltas.append(f"falta {pieza}")
    tokens = len(texto) // 4
    if tokens > TOPE_CONTRATO_TOKENS:
        faltas.append(f"~{tokens} tokens (tope {TOPE_CONTRATO_TOKENS}): partir el contrato o mover reglas a references/")
    return faltas


def checks_en_fail(r: Path, etapas=None) -> list[tuple[str, str]]:
    """`check.md` cuya primera línea no es `pass`: la cadena se detiene en esa salida."""
    out = []
    for d in _carpetas_etapa(r, etapas):
        for f in d.rglob("check.md"):
            primera = (f.read_text(encoding="utf-8", errors="replace").strip().splitlines() or [""])[0].strip()
            if primera.lower() != "pass":
                out.append((str(f.relative_to(r)), primera or "vacío"))
    return sorted(out)


def main() -> int:
    args = sys.argv[1:]
    r = Path(args[0]).resolve() if args else Path(__file__).resolve().parents[4]
    archivos = args[1:]
    if not archivos:
        cfg_p = r / ".claude" / "metodo.json"
        cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.is_file() else {}
        archivos = sorted({f for f in [*CATALOGO, *(cfg.get("mapa") or [])] if (r / f).is_file()})
    rotos = enlaces_rotos(r, archivos)
    for origen, destino in rotos:
        print(f"ROTO {origen}: {destino}")
    print(f"enlaces: {'OK' if not rotos else f'{len(rotos)} roto(s)'} en {len(archivos)} archivo(s)")
    return 1 if rotos else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
