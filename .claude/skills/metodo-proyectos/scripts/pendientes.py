#!/usr/bin/env python3
"""Lo pendiente contra producción (§2, desde v5): revisa el estado y las tareas contra la rama principal en GitHub.

Dos errores que avisa:
- VIEJA: una línea dice que algo espera mezcla, publicación o el sí («sin mezclar», «espera el sí», «falta el sí»…) de una
  rama cuyo trabajo ya está en la rama principal. Lo que la rama tiene afuera y solo toca el estado o las tareas cuenta como
  mezclado: así se quedó una lista vieja el 2026-12-19 (los commits de estado de otras sesiones no llegaron a main).
- FALSA: una línea dice «en main <commit>» o «publicado <commit>» y ese commit no está en la rama principal.

Solo lee git local: lo que no puede decir (rama sin bajar, clon superficial) lo calla y lo cuenta. Para mirar todo:
`git fetch origin` (y `git fetch --unshallow origin` si el clon es superficial).
Uso: python3 .claude/skills/metodo-proyectos/scripts/pendientes.py [raiz]   (sale con 1 si hay viejas o falsas)
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

PIDE_MEZCLA = re.compile(r"sin mezclar|sin publicar|lista para mezclar|espera el s[ií]|pruebe en la rama|"
                         r"con la rama en local|falta:? el s[ií]|waiting for merge|not merged", re.I)
RAMA = re.compile(r"\bclaude/[A-Za-z0-9._-]*[A-Za-z0-9]|(?<=rama `)[A-Za-z0-9._/-]+(?=`)")
SHA = r"\b([0-9a-f]{7,12})\b"


def git(r: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(r), *args], capture_output=True, text=True, timeout=20,
                          check=True).stdout.strip()


def principal(r: Path, cfg: dict) -> str | None:
    if cfg.get("rama_principal") and not str(cfg["rama_principal"]).startswith("<"):  # «<…>» es el texto de la plantilla
        return cfg["rama_principal"]
    try:
        return git(r, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    except (subprocess.SubprocessError, OSError):
        for b in ("main", "master"):
            try:
                git(r, "rev-parse", "-q", "--verify", f"origin/{b}")
                return b
            except (subprocess.SubprocessError, OSError):
                pass
    return None


def archivos(r: Path, cfg: dict) -> list[Path]:
    out = [r / cfg["estado"]] if cfg.get("estado") else []
    t = r / cfg.get("tareas", "TAREAS")
    if t.is_file():
        out.append(t)
    for sub in ("ACTIVE", "BLOCKED"):
        if (t / sub).is_dir():
            out += sorted((t / sub).glob("*.md"))
    return [p for p in out if p.is_file()]


def puntos(texto: str):
    """Un punto de lista sigue en las líneas con sangría de abajo: se lee entero («rama X… Falta: el sí» dos líneas abajo)."""
    acc: list[list] = []
    for i, linea in enumerate(texto.splitlines(), 1):
        if acc and re.match(r"^\s+\S", linea) and not re.match(r"^\s*([-*]|\d+\.)\s", linea):
            acc[-1][1] += " " + linea.strip()
        else:
            acc.append([i, linea])
    return acc


def revisar(r: Path, cfg: dict | None = None) -> dict:
    r = Path(r)
    if cfg is None:
        cfg = json.loads((r / ".claude" / "metodo.json").read_text(encoding="utf-8"))
    p = principal(r, cfg)
    res = {"principal": p, "sha": None, "viejas": [], "falsas": [], "sin_decir": 0, "superficial": False}
    if not p:
        return res
    try:
        res["sha"] = git(r, "rev-parse", "--short=8", f"origin/{p}")
    except (subprocess.SubprocessError, OSError):
        return res
    try:
        res["superficial"] = git(r, "rev-parse", "--is-shallow-repository") == "true"
    except (subprocess.SubprocessError, OSError):
        pass
    # lo que cuenta como «solo estado»: estado, tareas, lecciones y lo que se arma desde ellos ("archivos_de_estado" en metodo.json)
    solo_estado = [str(Path(cfg[k])) for k in ("estado", "tareas", "lecciones") if cfg.get(k)] + list(cfg.get("archivos_de_estado") or [])
    cache: dict[str, bool | None] = {}

    def mezclada(rama: str) -> bool | None:
        if rama not in cache:
            try:
                git(r, "rev-parse", "-q", "--verify", f"origin/{rama}")
                tocados = [f for f in git(r, "log", "--format=", "--name-only", f"origin/{p}..origin/{rama}").splitlines() if f]
                cache[rama] = all(any(f == s or f.startswith(s.rstrip("/") + "/") for s in solo_estado) for f in tocados)
            except (subprocess.SubprocessError, OSError):
                cache[rama] = None
                res["sin_decir"] += 1
        return cache[rama]

    def en_principal(sha: str) -> bool | None:
        if res["superficial"]:
            return None  # con la historia cortada, todo lo viejo parecería fuera
        try:
            git(r, "cat-file", "-e", f"{sha}^{{commit}}")
        except (subprocess.SubprocessError, OSError):
            return None  # no es un commit conocido (puede ser una versión de Cloudflare u otro número)
        return subprocess.run(["git", "-C", str(r), "merge-base", "--is-ancestor", sha, f"origin/{p}"],
                              capture_output=True).returncode == 0

    dice = re.compile(rf"(?:\b{re.escape(p)}\b|\bmain\b|producci[oó]n|publicad[oa])[^.;:\n]{{0,25}}?{SHA}", re.I)
    for a in archivos(r, cfg):
        rel = str(a.relative_to(r))
        for n, texto in puntos(a.read_text(encoding="utf-8")):
            for m in dice.finditer(texto):
                if en_principal(m.group(1)) is False:
                    res["falsas"].append((rel, n, m.group(1), texto.strip()[:140]))
            if not PIDE_MEZCLA.search(texto) or "~~" in texto:
                continue
            for rama in dict.fromkeys(RAMA.findall(texto)):
                if rama != p and mezclada(rama) is True:
                    res["viejas"].append((rel, n, rama, texto.strip()[:140]))
    return res


def main() -> int:
    r = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    res = revisar(r)
    if not res["sha"]:
        print("Sin rama principal en origin: correr git fetch origin")
        return 0
    p, sha = res["principal"], res["sha"]
    for rel, n, rama, t in res["viejas"]:
        print(f"VIEJA {rel}:{n} · {rama} ya está en {p} {sha}: {t}")
    for rel, n, s, t in res["falsas"]:
        print(f"FALSA {rel}:{n} · {s} no está en {p} {sha}: {t}")
    if res["superficial"]:
        print("Clon superficial: no se comprueba lo que dice «en main <commit>» (git fetch --unshallow origin)")
    if res["sin_decir"]:
        print(f"{res['sin_decir']} rama(s) nombradas sin bajar: git fetch origin para revisarlas")
    total = len(res["viejas"]) + len(res["falsas"])
    print(f"{len(res['viejas'])} vieja(s) y {len(res['falsas'])} falsa(s) contra {p} {sha}" if total else f"Al día contra {p} {sha}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
