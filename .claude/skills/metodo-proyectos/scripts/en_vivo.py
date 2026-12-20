#!/usr/bin/env python3
"""Bitácora en vivo: copia en la nube, minuto a minuto, de lo que se pide y se hace en una sesión de Claude Code.

Corre en los hooks SessionStart, UserPromptSubmit, PostToolUse y Stop. Lee el transcript de la sesión y escribe
en Markdown lo que pide la persona, lo que contesta el agente y lo que hace (archivos que escribe, comandos,
preguntas y sus respuestas). Lo sube a una rama aparte `<rama de trabajo>-en-vivo` del mismo repo, así que si la
sesión se corta (sin tokens, contenedor reciclado, límite de uso) el proceso queda en GitHub tal como pasó.

- No toca la rama de trabajo, el índice ni los archivos: escribe con git de bajo nivel en la rama espejo.
- Solo en ramas de trabajo: nada en main/master ni con HEAD suelto.
- Tapa secretos (tokens, llaves, contraseñas) y correos antes de escribir.
- Nunca frena a Claude: el hook responde al instante y el trabajo sigue en segundo plano; siempre sale con 0.
- Sesión dentro de un repo: escribe en ese repo. Sesión en una carpeta con varios repos (la nube): escribe en los
  repos con el método instalado que la sesión tocó (o en todos si todavía no tocó ninguno).
- Apagar: variable EN_VIVO=0, archivo `.claude/en-vivo.off` o `"en_vivo": false` en `.claude/metodo.json`.

Uso:
  python3 en_vivo.py               hook: lee el JSON del evento por stdin
  python3 en_vivo.py --instalar    pone los hooks en ~/.claude/settings.json (sesión fuera de un repo, p. ej. la nube)
  python3 en_vivo.py --ahora       escribe y sube ya (sin esperar) e imprime qué hizo
  python3 en_vivo.py --probar      prueba propia con repos y remotos temporales
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SUFIJO = "-en-vivo"
RAMAS_FIJAS = {"main", "master", "HEAD", "gh-pages", "demos"}
RUTA_SCRIPT = ".claude/skills/metodo-proyectos/scripts/en_vivo.py"
ESPERA_S = 60            # PostToolUse: como mucho una escritura por minuto (los otros eventos siempre)
CANDADO_VIEJO_S = 300    # un candado más viejo que esto quedó de un proceso que murió
TOPE_PEDIDO = 8000       # caracteres por pedido de la persona
TOPE_AGENTE = 4000       # caracteres por mensaje del agente
TOPE_PARTE = 350_000     # bytes por archivo de sesión (GitHub deja de mostrar Markdown muy largo)
ULTIMOS = 40             # elementos de la línea de tiempo que van en EN_VIVO.md
SALTAR = {"Read", "Grep", "Glob", "LS", "ToolSearch", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet",
          "TaskStop", "TaskOutput", "Monitor", "ReadNotifications", "ListAgents", "TodoWrite"}

# ---------------------------------------------------------------- secretos y correos

_SECRETOS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
]
_CLAVE_VALOR = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:password|passwd|contrase[ñn]a|secret|token|api[_-]?key|private[_-]?key|access[_-]?key"
    r"|client[_-]?secret)[A-Z0-9_]*)(\"?'?\s*[:=]\s*[\"']?)([^\s\"'<>,;`)]{6,})")
_PORTADOR = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{12,}")
_URL_CON_CLAVE = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@")
_CORREO = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")
_MODELO = re.compile(r"\bclaude-(?:opus|sonnet|haiku|fable)-[0-9][\w.-]*")
_CORREOS_OK = ("noreply@anthropic.com",)
_DOMINIOS_OK = (".test", ".local", ".invalid", ".example", "example.com", "example.org", "example.net")


def tapar(texto: str) -> str:
    """Quita lo que no debe quedar en un repo: secretos, correos reales e identificadores de modelo."""
    if not texto:
        return ""
    for rx in _SECRETOS:
        texto = rx.sub("[oculto]", texto)
    texto = _CLAVE_VALOR.sub(lambda m: m.group(1) + m.group(2) + "[oculto]", texto)
    texto = _PORTADOR.sub(lambda m: m.group(1) + " [oculto]", texto)
    texto = _URL_CON_CLAVE.sub(r"\1[oculto]@", texto)

    def correo(m: re.Match) -> str:
        c = m.group(0).lower()
        return m.group(0) if c in _CORREOS_OK or c.endswith(_DOMINIOS_OK) else "[correo]"

    texto = _CORREO.sub(correo, texto)
    return _MODELO.sub("[modelo]", texto)


# ---------------------------------------------------------------- utilidades

def git(repo, *args, entrada: str | None = None, env: dict | None = None, timeout: float = 20) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], input=entrada, capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, **(env or {})})
        return r.returncode, r.stdout.strip()
    except Exception as e:  # git ausente, tiempo agotado: la bitácora nunca rompe la sesión
        return 1, str(e)


def leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:
        return defecto


def escribir_json(ruta: Path, datos) -> None:
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ruta)


def cache_dir() -> Path:
    base = os.environ.get("EN_VIVO_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(Path.home(), ".cache"), "claude-en-vivo")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def metodo(repo: Path) -> dict:
    return leer_json(Path(repo) / ".claude" / "metodo.json", {})


def zona(repos: list[Path]):
    nombre = os.environ.get("EN_VIVO_ZONA") or next((metodo(r).get("zona") for r in repos if metodo(r).get("zona")), "")
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(nombre) if nombre else dt.timezone.utc
    except Exception:
        return dt.timezone.utc


def hora(ts: str, tz, con_fecha: bool = False) -> str:
    try:
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(tz)
        return t.strftime("%d/%m %H:%M" if con_fecha else "%H:%M")
    except Exception:
        return ts[:16]


def apagado(repo: Path) -> bool:
    return (os.environ.get("EN_VIVO", "1") == "0" or (Path(repo) / ".claude" / "en-vivo.off").exists()
            or metodo(repo).get("en_vivo") is False)


def rama_de(repo: Path) -> str | None:
    rc, out = git(repo, "symbolic-ref", "--short", "-q", "HEAD", timeout=5)
    return out if rc == 0 and out else None


def principal_de(repo: Path) -> str:
    """La rama principal del remoto (la que se publica): main, master o la que diga origin/HEAD."""
    rc, out = git(repo, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD", timeout=5)
    return out.split("/", 1)[1] if rc == 0 and "/" in out else ""


def espejo_de(repo: Path) -> str | None:
    rama = rama_de(repo)
    if not rama or rama in RAMAS_FIJAS or rama.endswith(SUFIJO) or rama == principal_de(repo):
        return None
    return rama + SUFIJO


def raiz_sesion(ev: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or ev.get("cwd") or os.getcwd()).resolve()


def repo_de(carpeta: Path) -> Path | None:
    rc, out = git(carpeta, "rev-parse", "--show-toplevel", timeout=5)
    return Path(out).resolve() if rc == 0 and out else None


def candidatos(raiz: Path) -> list[Path]:
    """Repos donde se puede escribir: el repo de la raíz, o los repos con el método dentro de la raíz."""
    propio = repo_de(raiz)
    if propio:
        return [propio]
    try:
        hijos = sorted(p for p in raiz.iterdir() if p.is_dir() and (p / ".git").exists() and (p / RUTA_SCRIPT).is_file())
    except OSError:
        hijos = []
    return [p.resolve() for p in hijos]


def enlace(repo: Path, espejo: str, ruta: str = "EN_VIVO.md") -> str:
    _, url = git(repo, "remote", "get-url", "origin", timeout=5)
    m = re.search(r"github\.com[:/]+([^/]+)/([^/\s]+?)(?:\.git)?/?$", url) or \
        re.search(r"/git/([^/]+)/([^/\s]+?)(?:\.git)?/?$", url)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}/blob/{espejo}/{ruta}"
    return f"rama {espejo}, archivo {ruta}"


# ---------------------------------------------------------------- lectura del transcript

def _texto_de(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    partes = []
    for b in contenido or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            partes.append(b.get("text") or "")
        elif b.get("type") == "image":
            partes.append("[imagen]")
        elif b.get("type") == "document":
            partes.append("[documento]")
    return "\n".join(p for p in partes if p)


def limpiar_pedido(texto: str) -> str:
    texto = re.sub(r"<system-reminder>.*?</system-reminder>", "", texto, flags=re.S)
    return texto.strip()


def _es_pedido(d: dict, contenido) -> bool:
    origen = d.get("origin")
    if isinstance(origen, dict):
        return origen.get("kind") == "human"
    if d.get("isMeta") or d.get("isCompactSummary"):
        return False
    if isinstance(contenido, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in contenido):
        return False
    t = _texto_de(contenido).lstrip()
    return bool(t) and not t.startswith(("<command-", "<local-command", "<task-notification", "[Request interrupted",
                                         "Caveat:", "This session is being continued"))


def _ruta(inp: dict) -> str:
    return str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "")


def _marcar_tocados(cache: dict, raiz: str, nombre: str, inp: dict) -> None:
    """Anota qué carpetas de primer nivel de la raíz tocó la sesión (para saber en qué repos escribir)."""
    tocados = set(cache.setdefault("tocados", []))
    ruta = _ruta(inp)
    if ruta.startswith(raiz.rstrip("/") + "/"):
        tocados.add(ruta[len(raiz.rstrip("/")) + 1:].split("/")[0])
    if nombre == "Bash":
        cmd = str(inp.get("command") or "")
        base = re.escape(raiz.rstrip("/"))
        tocados.update(re.findall(base + r"/([\w.-]+)", cmd))
        tocados.update(re.findall(r"(?:\bcd|\bgit\s+-C|\bpushd)\s+[\"']?(?:\./)?([\w.-]+)", cmd))
    cache["tocados"] = sorted(tocados)


def _accion(nombre: str, inp: dict) -> str | None:
    if nombre in SALTAR:
        return None
    ruta = _ruta(inp)
    if nombre in ("Edit", "MultiEdit"):
        return f"Editó `{ruta}`"
    if nombre == "Write":
        return f"Escribió `{ruta}`"
    if nombre == "NotebookEdit":
        return f"Editó el cuaderno `{ruta}`"
    if nombre == "Bash":
        desc = str(inp.get("description") or "").strip()
        cmd = str(inp.get("command") or "").strip().splitlines()[0:1]
        if desc:
            return f"Comando: {desc}"
        return f"Comando: `{(cmd[0] if cmd else '')[:140]}`"
    if nombre in ("Agent", "Task"):
        return f"Agente: {inp.get('description') or inp.get('subagent_type') or ''}".strip()
    if nombre == "Skill":
        return f"Skill `{inp.get('skill', '')}`"
    if nombre == "WebFetch":
        return f"Leyó la página {inp.get('url', '')}"
    if nombre == "WebSearch":
        return f"Buscó en la web: {inp.get('query', '')}"
    if nombre == "SendUserFile":
        return "Mandó archivo: " + ", ".join(f"`{f}`" for f in inp.get("files") or [])
    if nombre.startswith("mcp__"):
        partes = nombre.split("__")
        return f"Herramienta `{partes[1]}.{partes[-1]}`" if len(partes) >= 3 else f"Herramienta `{nombre}`"
    return f"Herramienta `{nombre}`"


def _respuesta(contenido) -> str:
    texto = _texto_de(contenido) if not isinstance(contenido, str) else contenido
    pares = re.findall(r'"([^"]+)"="([^"]*)"', texto)
    if pares:
        return "\n".join(f"{p} → {r}" for p, r in pares)
    return texto.strip()[:800]


def procesar(d: dict, cache: dict, raiz: str) -> None:
    if d.get("isSidechain") or d.get("isCompactSummary"):
        return
    tipo = d.get("type")
    ts = d.get("timestamp") or ""
    items = cache.setdefault("items", [])
    pendientes = cache.setdefault("preguntas", {})
    msg = d.get("message") or {}
    contenido = msg.get("content")
    if tipo == "user":
        if isinstance(contenido, list):
            for b in contenido:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in pendientes:
                    pendientes.pop(b["tool_use_id"], None)
                    items.append({"t": ts, "k": "respuesta", "x": _respuesta(b.get("content"))})
        if d.get("isMeta") or not _es_pedido(d, contenido):
            return
        texto = limpiar_pedido(_texto_de(contenido))
        if texto:
            items.append({"t": ts, "k": "pedido", "x": texto[:TOPE_PEDIDO]})
            cache.setdefault("inicio", ts)
    elif tipo == "assistant" and isinstance(contenido, list):
        for b in contenido:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and (b.get("text") or "").strip():
                items.append({"t": ts, "k": "agente", "x": b["text"].strip()[:TOPE_AGENTE]})
            elif b.get("type") == "tool_use":
                nombre, inp = b.get("name") or "", b.get("input") or {}
                _marcar_tocados(cache, raiz, nombre, inp)
                if nombre == "AskUserQuestion":
                    preguntas = [q.get("question", "") for q in inp.get("questions") or [] if isinstance(q, dict)]
                    pendientes[b.get("id", "")] = 1
                    items.append({"t": ts, "k": "pregunta", "x": "\n".join(preguntas)})
                    continue
                accion = _accion(nombre, inp)
                if accion:
                    items.append({"t": ts, "k": "accion", "x": accion, "ruta": _ruta(inp)})
    if ts:
        cache.setdefault("inicio", ts)
        cache["ultimo"] = ts


def actualizar_cache(sid: str, transcript: str, raiz: Path) -> dict:
    """Lee solo lo nuevo del transcript (guarda hasta qué byte leyó) y devuelve la lista de lo que pasó."""
    ruta_cache = cache_dir() / f"{re.sub(r'[^\w-]', '_', sid)}.json"
    cache = leer_json(ruta_cache, {})
    if cache.get("transcript") != transcript:
        cache = {"transcript": transcript, "offset": 0, "items": []}
    try:
        tam = os.path.getsize(transcript)
    except OSError:
        return cache
    if tam < cache.get("offset", 0):  # el archivo se rehízo: empezar de nuevo
        cache = {"transcript": transcript, "offset": 0, "items": []}
    marcas = re.compile(rb'"type":\s*"(?:user|assistant)"')
    humano = re.compile(rb'"kind":\s*"human"')
    with open(transcript, "rb") as f:
        f.seek(cache.get("offset", 0))
        pos = f.tell()
        for linea in f:
            if not linea.endswith(b"\n"):
                break  # línea a medio escribir: se lee en la próxima vuelta
            pos += len(linea)
            if not marcas.search(linea):
                continue
            # los resultados de herramientas pesan mucho y casi nunca importan: solo los de una pregunta abierta
            if b'"tool_result"' in linea and not humano.search(linea) and \
                    not any(t.encode() in linea for t in cache.get("preguntas", {})):
                continue
            try:
                procesar(json.loads(linea), cache, str(raiz))
            except Exception:
                continue
        cache["offset"] = pos
    cache["sid"] = sid
    escribir_json(ruta_cache, cache)
    return cache


# ---------------------------------------------------------------- Markdown

def _cita(texto: str) -> str:
    texto = texto.replace("<", "&lt;")
    return "\n".join("> " + l if l.strip() else ">" for l in texto.splitlines())


def _relativa(ruta: str, raiz: str, repo: Path) -> str:
    for base in (str(repo), raiz):
        if ruta.startswith(base.rstrip("/") + "/"):
            return ruta[len(base.rstrip("/")) + 1:]
    return ruta


def _accion_txt(it: dict, raiz: str, repo: Path) -> str:
    x = it["x"]
    if it.get("ruta"):
        x = x.replace(it["ruta"], _relativa(it["ruta"], raiz, repo))
    return x


def bloques(items: list[dict], tz, raiz: str, repo: Path) -> list[str]:
    """Convierte la lista en bloques de Markdown: una sección por pedido, el texto del agente y las acciones."""
    out: list[str] = []
    acciones: list[tuple[str, str, int]] = []

    def soltar():
        if acciones:
            out.append("\n".join(f"- {h} · {a}" + (f" (×{n})" if n > 1 else "") for h, a, n in acciones) + "\n")
            acciones.clear()

    for it in items:
        k, h = it["k"], hora(it["t"], tz)
        if k == "accion":
            a = _accion_txt(it, raiz, repo)
            if acciones and acciones[-1][1] == a:
                acciones[-1] = (acciones[-1][0], a, acciones[-1][2] + 1)
            else:
                acciones.append((h, a, 1))
            continue
        soltar()
        if k == "pedido":
            out.append(f"### {hora(it['t'], tz, True)} · Pedido\n\n{_cita(it['x'])}\n")
        elif k == "agente":
            out.append(f"*{h} · Agente*\n\n{it['x']}\n")
        elif k == "pregunta":
            out.append(f"*{h} · El agente preguntó*\n\n{_cita(it['x'])}\n")
        elif k == "respuesta":
            out.append(f"*{h} · Respuesta*\n\n{_cita(it['x'])}\n")
    soltar()
    return out


def ahora(items: list[dict], tz, raiz: str, repo: Path) -> str:
    def ultimo(k):
        return next((it for it in reversed(items) if it["k"] == k), None)

    lineas = []
    for k, titulo, tope in (("pedido", "Último pedido", 600), ("agente", "Lo último que dijo el agente", 900)):
        it = ultimo(k)
        if it:
            x = it["x"] if len(it["x"]) <= tope else it["x"][:tope].rstrip() + " …"
            lineas.append(f"{titulo} ({hora(it['t'], tz, True)}):\n\n{_cita(x)}\n")
    it = ultimo("accion")
    if it:
        lineas.append(f"Lo último que hizo ({hora(it['t'], tz, True)}): {_accion_txt(it, raiz, repo)}\n")
    return "## Ahora\n\n" + ("\n".join(lineas) if lineas else "Todavía no hay nada.\n")


def partes_sesion(bls: list[str]) -> list[list[str]]:
    partes: list[list[str]] = [[]]
    tam = 0
    for b in bls:
        n = len(b.encode("utf-8"))
        if partes[-1] and tam + n > TOPE_PARTE and (b.startswith("### ") or tam + n > TOPE_PARTE * 1.5):
            partes.append([])
            tam = 0
        partes[-1].append(b)
        tam += n
    return partes


def archivos(cache: dict, repo: Path, rama: str, raiz: str, sid: str, tz, sesiones_previas: list[str],
             tocados: list[str]) -> dict[str, str]:
    """Arma los archivos de la rama espejo: EN_VIVO.md (lo de ahora) y sesiones/<fecha>-<sesión>[-NN].md (todo)."""
    items = cache.get("items", [])
    inicio = cache.get("inicio") or cache.get("ultimo") or dt.datetime.now(dt.timezone.utc).isoformat()
    try:
        fecha = dt.datetime.fromisoformat(inicio.replace("Z", "+00:00")).astimezone(tz).strftime("%Y-%m-%d")
    except Exception:
        fecha = inicio[:10]
    nombre = f"sesiones/{fecha}-{sid[:8]}"
    bls = bloques(items, tz, raiz, repo)
    partes = partes_sesion(bls)
    rutas = [f"{nombre}.md" if len(partes) == 1 else f"{nombre}-{i + 1:02d}.md" for i in range(len(partes))]
    ultimo = hora(cache.get("ultimo") or inicio, tz, True)
    cab = (f"Repo `{repo.name}` · rama de trabajo `{rama}` · sesión `{sid[:8]}` · empezó {hora(inicio, tz, True)}"
           f" · última actividad {ultimo}")
    if len(tocados) > 1:
        cab += "\n\nEsta sesión trabaja en varios repos: " + ", ".join(f"`{t}`" for t in tocados) + "."
    nota = ("Se escribe sola mientras se trabaja (skill `metodo-proyectos`, `scripts/en_vivo.py`): lo que pide la "
            "persona, lo que contesta el agente y lo que hace. Si la sesión se corta, aquí queda el proceso.")
    salida: dict[str, str] = {}
    indice = " · ".join(f"[parte {i + 1}]({Path(r).name})" for i, r in enumerate(rutas)) if len(rutas) > 1 else ""
    for i, (ruta, parte) in enumerate(zip(rutas, partes)):
        titulo = f"# Sesión {sid[:8]} ({fecha})" + (f" · parte {i + 1} de {len(partes)}" if len(partes) > 1 else "")
        cuerpo = [titulo, "", cab, "", nota, ""]
        if indice:
            cuerpo += [indice, ""]
        if i == len(partes) - 1:
            cuerpo += [ahora(items, tz, raiz, repo)]
        cuerpo += ["## Línea de tiempo", ""]
        salida[ruta] = tapar("\n".join(cuerpo) + "\n" + "\n".join(parte))
    todas = sorted(set(sesiones_previas) | set(rutas), reverse=True)
    lista = "\n".join(f"- [{Path(s).stem}]({s})" + (" (esta)" if s in rutas else "") for s in todas)
    recientes = bloques(items[-ULTIMOS:], tz, raiz, repo)
    vivo = [f"# En vivo · {repo.name}", "", cab, "", nota, "", ahora(items, tz, raiz, repo),
            f"## Lo más reciente (completo en [{rutas[-1]}]({rutas[-1]}))", "", "\n".join(recientes),
            "## Sesiones en esta rama", "", lista, "",
            "Para retomar una sesión cortada: `git fetch origin " + rama + SUFIJO + "` y leer "
            "`git show origin/" + rama + SUFIJO + ":EN_VIVO.md` (o la sesión en `sesiones/`).", ""]
    salida["EN_VIVO.md"] = tapar("\n".join(vivo))
    return salida


# ---------------------------------------------------------------- escribir en la rama espejo

def _rev(repo: Path, ref: str) -> str | None:
    rc, out = git(repo, "rev-parse", "-q", "--verify", ref + "^{commit}", timeout=5)
    return out if rc == 0 and out else None


def _ancestro(repo: Path, a: str, b: str) -> bool:
    return git(repo, "merge-base", "--is-ancestor", a, b, timeout=10)[0] == 0


def _base(repo: Path, local: str | None, remoto: str | None) -> tuple[str | None, list[str]]:
    """De qué commit parte la próxima escritura (para no pisar lo que otra sesión subió a la misma rama)."""
    if not local and not remoto:
        return None, []
    if not remoto or local == remoto:
        return local, [local]
    if not local:
        return remoto, [remoto]
    if _ancestro(repo, remoto, local):
        return local, [local]
    if _ancestro(repo, local, remoto):
        return remoto, [remoto]
    return remoto, [remoto, local]


def _identidad(repo: Path) -> dict:
    env = {}
    if not git(repo, "config", "user.name", timeout=5)[1]:
        env.update(GIT_AUTHOR_NAME="Bitácora en vivo", GIT_COMMITTER_NAME="Bitácora en vivo")
    if not git(repo, "config", "user.email", timeout=5)[1]:
        env.update(GIT_AUTHOR_EMAIL="en-vivo@localhost", GIT_COMMITTER_EMAIL="en-vivo@localhost")
    return env


def traer_espejo(repo: Path, espejo: str) -> None:
    git(repo, "fetch", "-q", "origin", f"+refs/heads/{espejo}:refs/remotes/origin/{espejo}", timeout=30)


def escribir(repo: Path, cache: dict, sid: str, raiz: str, tz, tocados: list[str], evento: str,
             subir: bool = True) -> str:
    """Escribe un commit nuevo en `<rama>-en-vivo` (sin tocar HEAD, el índice ni los archivos) y lo sube."""
    espejo = espejo_de(repo)
    if not espejo or apagado(repo):
        return "sin rama de trabajo o apagado"
    rama = espejo[: -len(SUFIJO)]
    ref, ref_remota = f"refs/heads/{espejo}", f"refs/remotes/origin/{espejo}"
    local, remoto = _rev(repo, ref), _rev(repo, ref_remota)
    base, padres = _base(repo, local, remoto)
    _, gitdir = git(repo, "rev-parse", "--absolute-git-dir", timeout=5)
    estado = Path(gitdir) / "en-vivo"
    estado.mkdir(parents=True, exist_ok=True)
    env = {"GIT_INDEX_FILE": str(estado / "index"), **_identidad(repo)}
    previas = []
    if base:
        rc, out = git(repo, "ls-tree", "--name-only", f"{base}:sesiones", timeout=10)
        previas = [f"sesiones/{n}" for n in out.splitlines() if rc == 0 and n.endswith(".md")]
        git(repo, "read-tree", base, env=env)
    else:
        git(repo, "read-tree", "--empty", env=env)
    for ruta, contenido in archivos(cache, repo, rama, raiz, sid, tz, previas, tocados).items():
        rc, sha = git(repo, "hash-object", "-w", "--stdin", entrada=contenido)
        if rc != 0:
            return "no se pudo guardar " + ruta
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},{ruta}", env=env)
    rc, arbol = git(repo, "write-tree", env=env)
    if rc != 0:
        return "no se pudo armar el árbol"
    nuevo = local
    if not base or arbol != git(repo, "rev-parse", f"{base}^{{tree}}", timeout=5)[1] or len(padres) > 1:
        msj = f"Bitácora en vivo · {evento or 'manual'} · {hora(cache.get('ultimo') or '', tz, True)}"
        args = ["commit-tree", arbol, "-m", msj]
        for p in padres:
            args[2:2] = ["-p", p]
        rc, nuevo = git(repo, *args, env=env)
        if rc != 0:
            return "no se pudo hacer el commit"
        git(repo, "update-ref", ref, nuevo, *( [local] if local else [] ))
    elif base != local:
        nuevo = base
        git(repo, "update-ref", ref, nuevo)
    if not subir or nuevo == remoto:
        return f"{espejo}: al día"
    rc, out = git(repo, "push", "-q", "origin", f"{ref}:{ref}", timeout=60)
    if rc == 0:
        git(repo, "update-ref", ref_remota, nuevo)
        return f"{espejo}: subido"
    traer_espejo(repo, espejo)  # la próxima vuelta parte de lo que hay en GitHub
    return f"{espejo}: no se pudo subir ({out[-200:]})"


# ---------------------------------------------------------------- orquestación

@contextlib.contextmanager
def candado(nombre: str):
    d = cache_dir() / f"{nombre}.candado"
    for _ in range(2):
        try:
            d.mkdir()
            break
        except FileExistsError:
            try:
                if time.time() - d.stat().st_mtime > CANDADO_VIEJO_S:
                    shutil.rmtree(d, ignore_errors=True)
                    continue
            except OSError:
                continue
            yield False
            return
    else:
        yield False
        return
    try:
        yield True
    finally:
        shutil.rmtree(d, ignore_errors=True)


def objetivos(raiz: Path, cache: dict) -> list[Path]:
    cands = [r for r in candidatos(raiz) if espejo_de(r) and not apagado(r)]
    if repo_de(raiz):
        return cands
    tocados = set(cache.get("tocados", []))
    return [r for r in cands if r.name in tocados] or cands


def trabajar(ev: dict, imprimir: bool = False) -> list[str]:
    sid = ev.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "sin-sesion"
    transcript = ev.get("transcript_path") or buscar_transcript(sid)
    raiz = raiz_sesion(ev)
    clave = re.sub(r"[^\w-]", "_", sid)
    pendiente = cache_dir() / f"{clave}.pendiente"
    hechos: list[str] = []
    with candado(clave) as mio:
        if not mio:
            pendiente.touch()
            return ["otra escritura en curso: queda pendiente"]
        for _ in range(3):
            pendiente.unlink(missing_ok=True)
            if ev.get("hook_event_name") == "SessionStart":
                for r in objetivos(raiz, {}):
                    traer_espejo(r, espejo_de(r))
            cache = actualizar_cache(sid, transcript, raiz) if transcript else {"items": []}
            if not cache.get("items"):
                break  # sin transcript o sin nada todavía: no pisar lo que ya está en la rama
            repos = objetivos(raiz, cache)
            tz = zona(repos)
            nombres = [r.name for r in repos]
            for r in repos:
                hechos.append(f"{r.name}: " + escribir(r, cache, sid, str(raiz), tz, nombres,
                                                       ev.get("hook_event_name") or ""))
            (cache_dir() / f"{clave}.ultima").touch()
            if not pendiente.exists():
                break
    if imprimir:
        print("\n".join(hechos) or "nada que escribir (¿rama de trabajo? ¿método instalado?)")
    return hechos


def buscar_transcript(sid: str) -> str:
    if not sid:
        return ""
    cand = sorted(Path.home().glob(f".claude/projects/*/{sid}.jsonl"))
    return str(cand[0]) if cand else ""


def reciente(sid: str) -> bool:
    try:
        return time.time() - (cache_dir() / f"{re.sub(r'[^\w-]', '_', sid)}.ultima").stat().st_mtime < ESPERA_S
    except OSError:
        return False


def en_segundo_plano(fn, *args) -> None:
    """Corre fn aparte para que el hook responda al instante (en Windows, o con EN_VIVO_SINCRONO=1, corre aquí)."""
    if os.environ.get("EN_VIVO_SINCRONO") == "1" or not hasattr(os, "fork"):
        fn(*args)
        return
    try:
        if os.fork() > 0:
            return
        os.setsid()
        if os.fork() > 0:
            os._exit(0)
        nulo = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(nulo, fd)
        try:
            fn(*args)
        finally:
            os._exit(0)
    except OSError:
        fn(*args)


def al_empezar(ev: dict) -> None:
    """SessionStart: dice dónde queda la bitácora de cada repo (y cómo leer la de una sesión anterior)."""
    raiz = raiz_sesion(ev)
    for r in candidatos(raiz):
        espejo = espejo_de(r)
        if espejo and not apagado(r):
            print(f"Bitácora en vivo de {r.name}: {enlace(r, espejo)} (rama {espejo}; sesiones anteriores en sesiones/,"
                  f" `git show origin/{espejo}:EN_VIVO.md` para retomar)")


def hook() -> None:
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except Exception:
        ev = {}
    if os.environ.get("EN_VIVO", "1") == "0":
        return
    if "--desde-usuario" in sys.argv:
        # hook de ~/.claude/settings.json: si el repo ya trae su propio hook, no correr dos veces
        r = repo_de(raiz_sesion(ev))
        conf = r / ".claude" / "settings.json" if r else None
        if conf and conf.is_file() and "en_vivo.py" in conf.read_text(encoding="utf-8", errors="ignore"):
            return
    evento = ev.get("hook_event_name") or ""
    sid = ev.get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if evento == "SessionStart":
        al_empezar(ev)
    elif evento == "PostToolUse" and reciente(sid):
        return
    en_segundo_plano(trabajar, ev)


# ---------------------------------------------------------------- instalar en ~/.claude/settings.json

ORDEN_USUARIO = ('for S in "${CLAUDE_PROJECT_DIR:-$PWD}/' + RUTA_SCRIPT + '" "${CLAUDE_PROJECT_DIR:-$PWD}"/*/'
                 + RUTA_SCRIPT + '; do [ -f "$S" ] && exec python3 "$S" --desde-usuario; done; exit 0')
EVENTOS = (("SessionStart", None, 15), ("UserPromptSubmit", None, 10), ("PostToolUse", "*", 10), ("Stop", None, 10))


def instalar(ruta: Path | None = None) -> str:
    ruta = ruta or Path.home() / ".claude" / "settings.json"
    datos = leer_json(ruta, {}) if ruta.is_file() else {}
    if ruta.is_file() and not datos:
        return f"{ruta} no es JSON válido: no lo toco"
    hooks = datos.setdefault("hooks", {})
    cambios = 0
    for evento, matcher, tope in EVENTOS:
        grupos = hooks.setdefault(evento, [])
        if any("en_vivo.py" in h.get("command", "") for g in grupos for h in g.get("hooks", [])):
            continue
        g = {"hooks": [{"type": "command", "command": ORDEN_USUARIO, "timeout": tope}]}
        if matcher:
            g["matcher"] = matcher
        grupos.append(g)
        cambios += 1
    if cambios:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        escribir_json(ruta, datos)
    return f"{ruta}: {'hooks agregados' if cambios else 'ya estaban'}"


# ---------------------------------------------------------------- prueba propia

def probar() -> int:
    fallas: list[str] = []
    n = 0

    def ok(cond: bool, que: str):
        nonlocal n
        n += 1
        if not cond:
            fallas.append(que)

    tmp = Path(tempfile.mkdtemp(prefix="en-vivo-"))
    viejo_env = dict(os.environ)
    try:
        os.environ.update(EN_VIVO_CACHE=str(tmp / "cache"), EN_VIVO_SINCRONO="1", EN_VIVO_ZONA="America/Panama",
                          GIT_AUTHOR_NAME="Prueba", GIT_AUTHOR_EMAIL="prueba@example.com",
                          GIT_COMMITTER_NAME="Prueba", GIT_COMMITTER_EMAIL="prueba@example.com")
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        os.environ.pop("EN_VIVO", None)
        raiz = tmp / "home"
        repos = {}
        for nombre in ("app", "otro"):
            remoto = tmp / f"{nombre}.git"
            subprocess.run(["git", "init", "-q", "--bare", str(remoto)], check=True)
            r = raiz / nombre
            subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
            (r / RUTA_SCRIPT).parent.mkdir(parents=True)
            shutil.copy(__file__, r / RUTA_SCRIPT)
            (r / "README.md").write_text("hola\n")
            git(r, "add", "README.md", RUTA_SCRIPT)
            git(r, "commit", "-q", "-m", "inicio")
            git(r, "remote", "add", "origin", str(remoto))
            git(r, "checkout", "-q", "-b", "trabajo")
            repos[nombre] = r
        app = repos["app"]
        secreto = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        correo = "persona.real" + "@" + "gmail.com"
        lineas = [
            {"type": "user", "timestamp": "2026-12-07T14:00:00Z", "origin": {"kind": "human"},
             "message": {"role": "user", "content": f"Haz el plan. Mi token es {secreto} y mi correo {correo}"}},
            {"type": "user", "timestamp": "2026-12-07T14:00:01Z", "isMeta": True,
             "message": {"content": "contenido interno que no va"}},
            {"type": "assistant", "timestamp": "2026-12-07T14:00:05Z",
             "message": {"content": [{"type": "thinking", "thinking": "pensamiento privado"},
                                     {"type": "text", "text": "Voy a escribir el plan."}]}},
            {"type": "assistant", "timestamp": "2026-12-07T14:00:06Z",
             "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Edit",
                                      "input": {"file_path": str(app / "src/plan.js")}}]}},
            {"type": "assistant", "timestamp": "2026-12-07T14:00:07Z",
             "message": {"content": [{"type": "tool_use", "id": "t2", "name": "Bash",
                                      "input": {"command": f"cd {app} && npm test", "description": "Correr las pruebas"}}]}},
            {"type": "assistant", "timestamp": "2026-12-07T14:00:08Z", "isSidechain": True,
             "message": {"content": [{"type": "text", "text": "texto de un subagente"}]}},
            {"type": "assistant", "timestamp": "2026-12-07T14:00:09Z",
             "message": {"content": [{"type": "tool_use", "id": "t3", "name": "AskUserQuestion",
                                      "input": {"questions": [{"question": "¿Dónde guardo la bitácora?"}]}}]}},
            {"type": "user", "timestamp": "2026-12-07T14:01:00Z",
             "message": {"content": [{"type": "tool_result", "tool_use_id": "t3",
                                      "content": 'User has answered your questions: "¿Dónde guardo la bitácora?"="Rama aparte". You can now continue.'}]}},
        ]
        transcript = tmp / "t.jsonl"
        transcript.write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lineas)
                              + '{"type":"assistant","incompleta', encoding="utf-8")
        cabeza = git(app, "rev-parse", "HEAD")[1]
        ev = {"hook_event_name": "Stop", "session_id": "abcdef1234567890", "transcript_path": str(transcript),
              "cwd": str(raiz)}
        hechos = trabajar(ev)
        ok(any("app: trabajo-en-vivo: subido" in h for h in hechos), f"subió la rama espejo de app ({hechos})")
        ok(not any(h.startswith("otro:") for h in hechos), "no escribe en un repo que la sesión no tocó")
        rc, vivo = git(tmp / "app.git", "show", "trabajo-en-vivo:EN_VIVO.md")
        _, ses = git(tmp / "app.git", "show", "trabajo-en-vivo:sesiones/2026-12-07-abcdef12.md")
        ok(rc == 0 and "Haz el plan" in vivo, "EN_VIVO.md tiene el pedido")
        ok("Voy a escribir el plan." in ses and "Editó `src/plan.js`" in ses, "la sesión tiene el texto y la edición")
        ok("Comando: Correr las pruebas" in ses, "la sesión tiene el comando por su descripción")
        ok("¿Dónde guardo la bitácora?" in ses and "→ Rama aparte" in ses, "la pregunta y su respuesta")
        ok(secreto not in vivo + ses and "[oculto]" in ses, "tapa el token")
        ok(correo not in vivo + ses and "[correo]" in ses, "tapa el correo")
        ok("pensamiento privado" not in ses and "contenido interno" not in ses and "subagente" not in ses,
           "no copia pensamiento, mensajes internos ni subagentes")
        ok("09:00" in ses, "horas en la zona del proyecto")
        ok(git(app, "rev-parse", "HEAD")[1] == cabeza and git(app, "symbolic-ref", "--short", "HEAD")[1] == "trabajo",
           "HEAD y la rama de trabajo quedan igual")
        ok(git(app, "status", "--porcelain")[1] == "", "el árbol de trabajo y el índice quedan limpios")
        ok(git(tmp / "app.git", "rev-parse", "-q", "--verify", "trabajo")[0] != 0, "no sube la rama de trabajo")
        # sin cambios: no hay commit nuevo
        antes = git(tmp / "app.git", "rev-parse", "trabajo-en-vivo")[1]
        trabajar(ev)
        ok(git(tmp / "app.git", "rev-parse", "trabajo-en-vivo")[1] == antes, "sin novedades no hace commit")
        # novedad: commit nuevo encima del anterior (también con el transcript completado)
        with open(transcript, "a", encoding="utf-8") as f:
            f.write('}\n' + json.dumps({"type": "user", "timestamp": "2026-12-07T14:05:00Z", "origin": {"kind": "human"},
                                        "message": {"content": "Ahora el segundo paso"}}) + "\n")
        trabajar(ev)
        _, vivo2 = git(tmp / "app.git", "show", "trabajo-en-vivo:EN_VIVO.md")
        ok("Ahora el segundo paso" in vivo2, "agrega lo nuevo del transcript")
        ok(git(tmp / "app.git", "rev-parse", "trabajo-en-vivo~1")[1] == antes, "el commit nuevo va encima del anterior")
        # otra sesión de la misma rama: queda su archivo y se listan las dos
        ev2 = {**ev, "session_id": "zzzz9999"}
        trabajar(ev2)
        _, vivo3 = git(tmp / "app.git", "show", "trabajo-en-vivo:EN_VIVO.md")
        ok("2026-12-07-abcdef12" in vivo3 and "2026-12-07-zzzz9999" in vivo3, "lista las sesiones de la rama")
        # en main no escribe; en la rama principal del remoto (origin/HEAD) tampoco; apagado no escribe
        git(app, "checkout", "-q", "main")
        ok(not any(h.startswith("app:") and "subido" in h for h in trabajar({**ev, "session_id": "main0000"})),
           "en main no escribe")
        git(app, "checkout", "-q", "-b", "publica")
        git(app, "update-ref", "refs/remotes/origin/publica", "HEAD")
        git(app, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/publica")
        ok(espejo_de(app) is None, "en la rama principal del remoto (origin/HEAD) no escribe")
        git(app, "checkout", "-q", "trabajo")
        (app / ".claude" / "en-vivo.off").write_text("")
        antes = git(tmp / "app.git", "rev-parse", "trabajo-en-vivo")[1]
        with open(transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "timestamp": "2026-12-07T14:09:00Z", "origin": {"kind": "human"},
                                "message": {"content": "tercer paso"}}) + "\n")
        trabajar(ev)
        ok(git(tmp / "app.git", "rev-parse", "trabajo-en-vivo")[1] == antes, "con .claude/en-vivo.off no escribe")
        (app / ".claude" / "en-vivo.off").unlink()
        # sesión abierta dentro del repo: escribe ahí aunque no lo haya tocado
        ev_dentro = {**ev, "cwd": str(repos["otro"]), "session_id": "dentro00"}
        ok(any(h.startswith("otro:") and "subido" in h for h in trabajar(ev_dentro)), "dentro de un repo escribe en él")
        # instalar en un settings.json de usuario
        conf = tmp / "settings.json"
        conf.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "otro.sh"}]}]}}))
        instalar(conf)
        instalar(conf)
        d = json.loads(conf.read_text())
        ok(len(d["hooks"]["Stop"]) == 2 and d["hooks"]["Stop"][0]["hooks"][0]["command"] == "otro.sh",
           "instalar conserva los hooks que había y no duplica")
        ok(all(e in d["hooks"] for e, _, _ in EVENTOS), "instalar pone los cuatro eventos")
        ok(tapar("API_KEY=abc123def456") == "API_KEY=[oculto]" and tapar("x@ejemplo.test") == "x@ejemplo.test",
           "tapar: clave=valor y correos de prueba")
    finally:
        os.environ.clear()
        os.environ.update(viejo_env)
        shutil.rmtree(tmp, ignore_errors=True)
    for f in fallas:
        print("FALLA:", f)
    print(f"en_vivo: {n - len(fallas)}/{n} pruebas bien")
    return 1 if fallas else 0


def main() -> int:
    try:
        if "--probar" in sys.argv:
            return probar()
        if "--instalar" in sys.argv:
            print(instalar())
            return 0
        if "--ahora" in sys.argv:
            resto = [a for a in sys.argv[1:] if not a.startswith("--")]
            ev = {"hook_event_name": "manual", "cwd": resto[0] if resto else os.getcwd(),
                  "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID") or "manual"}
            trabajar(ev, imprimir=True)
            return 0
        hook()
    except Exception as e:  # la bitácora nunca rompe la sesión
        if "--probar" in sys.argv or "--ahora" in sys.argv:
            raise
        print(f"en_vivo: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
