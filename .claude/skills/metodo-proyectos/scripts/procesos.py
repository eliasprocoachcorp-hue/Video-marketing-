#!/usr/bin/env python3
"""Procesos programados (TIPOS.md): en qué estado está cada uno, según su última corrida buena, sin usar el modelo.

Lee `procesos` de `.claude/metodo.json`. Un proceso está sano si su última corrida buena cabe en `tope_horas`; si no, está
fallando. Lo que no se puede ver desde aquí sale «sin comprobar», con la razón: nunca se da por sano. También busca en el
repo los horarios que nadie declaró (workflows con `schedule`, `crons` de wrangler, cron de render.yaml).
Uso: python3 .claude/skills/metodo-proyectos/scripts/procesos.py [raiz]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

CAMPOS = ("nombre", "tope_horas", "prueba", "avisa")
PRUEBAS = {"actions": "workflow", "repo": "repo", "url": "url", "manual": "como"}  # tipo -> el dato que necesita
ESPERA = 8  # segundos por consulta; van todas a la vez, así que es también lo más que tarda la revisión
SALTAR = {"node_modules", ".git", ".claude", ".venv", "venv", "dist", "build"}


class SinComprobar(Exception):
    """No se pudo ver la huella desde aquí. No dice nada del proceso."""


def fecha(v) -> datetime:
    """ISO, solo el día, o época en segundos o milisegundos. Sin zona se lee como UTC."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except ValueError:
        raise SinComprobar(f"la respuesta no trae una fecha ({str(v)[:40]!r})")
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def gh(ruta: str):
    try:
        p = subprocess.run(["gh", "api", ruta], capture_output=True, text=True, timeout=ESPERA, encoding="utf-8")
    except FileNotFoundError:
        raise SinComprobar("falta el programa gh")
    except subprocess.TimeoutExpired:
        raise SinComprobar("GitHub no contestó a tiempo")
    if p.returncode:
        cod = re.search(r"HTTP (\d+)", p.stderr)
        raise SinComprobar(f"sin acceso en GitHub ({'HTTP ' + cod.group(1) if cod else 'gh sin sesión'})")
    return json.loads(p.stdout)


def repo_de(r: Path) -> str:
    from pendientes import git

    try:
        m = re.search(r"([^/:]+/[^/]+?)(?:\.git)?/?$", git(r, "remote", "get-url", "origin"))
    except (subprocess.SubprocessError, OSError):
        m = None
    if not m:
        raise SinComprobar("el repo no tiene origin")
    return m.group(1)


def _actions(r: Path, cfg: dict, p: dict):
    from pendientes import principal

    rama = principal(r, cfg)
    filtro = f"&branch={rama}" if rama else ""
    d = gh(f"repos/{repo_de(r)}/actions/workflows/{p['workflow']}/runs?status=success&per_page=1{filtro}")
    corridas = d.get("workflow_runs") or []
    return fecha(corridas[0]["run_started_at"]) if corridas else None


def _repo(r: Path, cfg: dict, p: dict):
    d = gh(f"repos/{p['repo']}/commits?per_page=1")
    return fecha(d[0]["commit"]["committer"]["date"]) if d else None


class _SinRedirigir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # la llave va en un encabezado: no se le manda a otra dirección
        return None


def _url(r: Path, cfg: dict, p: dict):
    if not re.match(r"https://|http://(127\.0\.0\.1|localhost)[:/]", p["url"]):
        raise SinComprobar("la url tiene que ser https")
    enc, faltan = {"User-Agent": "metodo-proyectos"}, []
    for k, v in (p.get("encabezados") or {}).items():
        if str(v).startswith("$"):
            if not os.environ.get(v[1:]):
                faltan.append(v[1:])  # en la nube la llave la pone el proxy: se intenta igual
                continue
            v = os.environ[v[1:]]
        enc[k] = v
    try:
        with urllib.request.build_opener(_SinRedirigir).open(urllib.request.Request(p["url"], headers=enc), timeout=ESPERA) as resp:
            d = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SinComprobar(f"el servidor respondió {e.code}" + (f"; falta la llave {', '.join(faltan)}" if faltan else ""))
    except (OSError, ValueError) as e:
        razon = str(getattr(e, "reason", e))
        raise SinComprobar("la red de este entorno no deja llegar al servidor" if "403" in razon else f"sin respuesta ({razon[:60]})")
    for parte in str(p.get("campo") or "").split("."):
        if isinstance(d, list) and parte.isdigit():
            d = d[int(parte)] if int(parte) < len(d) else None
        elif isinstance(d, list):
            d = next((x for x in d if isinstance(x, dict) and x.get("nombre") == parte), None)
        elif isinstance(d, dict) and parte in d:
            d = d[parte]
        else:
            raise SinComprobar(f"la respuesta no trae «{p.get('campo')}»")
        if d is None:
            return None
    return fecha(d)


def _manual(r: Path, cfg: dict, p: dict):
    raise SinComprobar(p["como"])


CORRER = {"actions": _actions, "repo": _repo, "url": _url, "manual": _manual}


def mal_declarado(r: Path, p: dict) -> str | None:
    if not isinstance(p, dict):
        return "tiene que ser un objeto con nombre, tope_horas, prueba y avisa"
    faltan = [c for c in CAMPOS if not p.get(c)]
    if faltan:
        return f"le falta {', '.join(faltan)}"
    if not isinstance(p["tope_horas"], (int, float)) or isinstance(p["tope_horas"], bool) or p["tope_horas"] <= 0:
        return "tope_horas tiene que ser un número de horas"
    tipo = p["prueba"].get("tipo") if isinstance(p["prueba"], dict) else None
    if tipo not in PRUEBAS:
        return f"prueba «{tipo}» no existe ({', '.join(PRUEBAS)})"
    if not p["prueba"].get(PRUEBAS[tipo]):
        return f"a la prueba «{tipo}» le falta {PRUEBAS[tipo]}"
    if "apagado" in p and not str(p["apagado"] if isinstance(p["apagado"], str) else "").strip():
        return "«apagado» tiene que decir la razón"
    if p.get("archivo") and not (r / p["archivo"]).is_file():
        return f"no existe {p['archivo']}"
    return None


def estado(r: Path, cfg: dict, p: dict, ahora: datetime) -> dict:
    out = {"nombre": p["nombre"], "avisa": p["avisa"], "ultima": None}
    if p.get("apagado"):
        return {**out, "estado": "apagado", "detalle": p["apagado"]}
    try:
        ultima = CORRER[p["prueba"]["tipo"]](r, cfg, p["prueba"])
    except SinComprobar as e:
        return {**out, "estado": "sin comprobar", "detalle": str(e)}
    except Exception as e:  # una respuesta rara no tumba la revisión ni pasa por sana
        return {**out, "estado": "sin comprobar", "detalle": f"respuesta inesperada ({type(e).__name__})"}
    if ultima is None:
        return {**out, "estado": "fallando", "detalle": "no hay ninguna corrida buena"}
    horas = (ahora - ultima).total_seconds() / 3600
    hace = f"hace {horas / 24:.0f} días" if horas >= 48 else f"hace {max(horas, 0):.0f} h"
    return {**out, "ultima": ultima, "estado": "sano" if horas <= p["tope_horas"] else "fallando",
            "detalle": f"la última buena fue el {ultima:%Y-%m-%d}, {hace} (tope {p['tope_horas']} h)"}


def horarios(r: Path) -> list[str]:
    """Archivos del repo que ponen algo a correr con horario."""
    out = [f for f in sorted((r / ".github" / "workflows").glob("*.y*ml"))
           if re.search(r"^\s*-\s*cron:", f.read_text(encoding="utf-8", errors="ignore"), re.M)]
    for base, carpetas, archivos in os.walk(r):
        carpetas[:] = [c for c in carpetas if c not in SALTAR]
        for n in archivos:
            f = Path(base) / n
            if re.fullmatch(r"wrangler.*\.toml", n):
                if re.search(r"^\s*crons\s*=\s*\[\s*[^\]\s]", f.read_text(encoding="utf-8", errors="ignore"), re.M):
                    out.append(f)
            elif n == "render.yaml" and re.search(r"^\s*-?\s*type:\s*cron\b", f.read_text(encoding="utf-8", errors="ignore"), re.M):
                out.append(f)
    return [f.relative_to(r).as_posix() for f in out]


def revisar(r: Path, cfg: dict, ahora: datetime | None = None) -> dict:
    """{'estados': [...], 'mal': [(nombre, razón)], 'sin_declarar': [archivo]}"""
    ahora = ahora or datetime.now(timezone.utc)
    mal, buenos = [], []
    for i, p in enumerate(cfg.get("procesos") or [], 1):
        razon = mal_declarado(r, p)
        if razon:
            mal.append(((p.get("nombre") if isinstance(p, dict) else None) or f"proceso {i}", razon))
        else:
            buenos.append(p)
    with ThreadPoolExecutor(max_workers=8) as ex:
        estados = list(ex.map(lambda p: estado(r, cfg, p, ahora), buenos))
    declarados = {p.get("archivo") for p in cfg.get("procesos") or [] if isinstance(p, dict)}
    return {"estados": estados, "mal": mal, "sin_declarar": [f for f in horarios(r) if f not in declarados]}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    r = Path(args[0]).resolve() if args else Path(__file__).resolve().parents[4]
    cfg = json.loads((r / ".claude" / "metodo.json").read_text(encoding="utf-8"))
    res = revisar(r, cfg)
    for e in res["estados"]:
        print(f"{e['estado'].upper():<14} {e['nombre']}: {e['detalle']} · si falla avisa: {e['avisa']}")
    for nombre, razon in res["mal"]:
        print(f"MAL DECLARADO  {nombre}: {razon}")
    for f in res["sin_declarar"]:
        print(f"SIN DECLARAR   {f}")
    if not any(res.values()):
        print("sin procesos programados")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
