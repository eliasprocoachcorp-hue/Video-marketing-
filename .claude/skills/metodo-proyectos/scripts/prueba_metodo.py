#!/usr/bin/env python3
"""Pruebas de las revisiones del método (auditar.py, enlaces.py y, desde v5, pendientes.py y las puertas; desde v6,
procesos.py y TIPOS.md) sobre repos de juguete.

Uso: python3 .claude/skills/metodo-proyectos/scripts/prueba_metodo.py   (solo biblioteca estándar)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import procesos  # noqa: E402
from auditar import tipos_incompletos  # noqa: E402
from enlaces import checks_en_fail, contratos_de_etapa, enlaces_rotos, revisar_contrato  # noqa: E402

def _hook(s: str) -> dict:
    return {"hooks": [{"type": "command", "command": f"python3 .claude/skills/metodo-proyectos/scripts/{s}"}]}


SETTINGS = json.dumps({"hooks": {"SessionStart": [_hook("arranque.py"), _hook("en_vivo.py")],
                                 **{e: [_hook("en_vivo.py")] for e in ("UserPromptSubmit", "PostToolUse", "Stop")}}})
CONTRATO_OK = "# 01 Guion\n## Entradas\n- `a.md`\n## Proceso\n1. x\n## Salidas\n- `output/g.md`\n## Chequeo\nel coach\n"


def repo(tmp: Path, archivos: dict[str, str], cfg: dict | None = None) -> Path:
    base = {"proyecto": "prueba", "mapa": ["CLAUDE.md"], "estado": "ESTADO.md", "lecciones": "L.md"}
    archivos = {"ESTADO.md": "ok", "L.md": "", "CLAUDE.md": "metodo-proyectos\n", **archivos}
    archivos[".claude/metodo.json"] = json.dumps({**base, **(cfg or {})})
    archivos[".claude/settings.json"] = SETTINGS
    for nombre, texto in archivos.items():
        (tmp / nombre).parent.mkdir(parents=True, exist_ok=True)
        (tmp / nombre).write_text(texto, encoding="utf-8")
    return tmp


def auditar(r: Path) -> str:
    return subprocess.run([sys.executable, str(AQUI / "auditar.py"), str(r)], capture_output=True, text=True).stdout


class Enlaces(unittest.TestCase):
    def test_link_y_ruta_rotos_se_reportan_y_los_buenos_no(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"docs/a.md": "x", "CLAUDE.md": "[a](docs/a.md) [b](docs/b.md) `docs/c.py` `docs/a.md`"})
            self.assertEqual(enlaces_rotos(r, ["CLAUDE.md"]), [("CLAUDE.md", "docs/b.md"), ("CLAUDE.md", "docs/c.py")])

    def test_nombres_sueltos_comandos_y_plantillas_no_son_rutas(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"CLAUDE.md": "`words.json` `videos/<id>/x.md` `https://a.b/c.md` `.md/.json` [w](https://x.y)"})
            self.assertEqual(enlaces_rotos(r, ["CLAUDE.md"]), [])

    def test_ruta_de_repo_hermano_resuelve_sin_importar_mayusculas(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "epc" / "12_SYSTEM").mkdir(parents=True)
            r = repo(Path(d) / "plataforma", {"CLAUDE.md": "`EPC/12_SYSTEM/`"})
            self.assertEqual(enlaces_rotos(r, ["CLAUDE.md"]), [])

    def test_excepcion_con_razon_no_avisa(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"CLAUDE.md": "metodo-proyectos `docs/futuro/`"},
                     {"excepciones_enlaces": {"docs/futuro/": "se crea cuando se apruebe"}})
            self.assertIn("auditoría: OK", auditar(r))


class Contratos(unittest.TestCase):
    def test_contrato_completo_pasa_y_acepta_vinetas_en_ingles(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"etapas/01_guion/CONTEXT.md": CONTRATO_OK,
                               "etapas/02_voz/context.md": "- **Input:** a\n- **Do:** b\n- **Output:** c\n- **Human Check:** d\n"})
            cs = contratos_de_etapa(r)
            self.assertEqual(len(cs), 2)
            self.assertEqual([revisar_contrato(c) for c in cs], [[], []])

    def test_contrato_sin_chequeo_y_gigante_avisa(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"01_x/CONTEXT.md": "## Entradas\n## Salidas\n" + "palabra " * 5000})
            faltas = revisar_contrato(contratos_de_etapa(r)[0])
            self.assertIn("falta chequeo", faltas)
            self.assertTrue(any("tokens" in f for f in faltas))

    def test_check_md_en_fail_detiene_y_pass_no(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"01_a/output/check.md": "pass\n", "02_b/output/check.md": "fail: faltan citas\n"})
            self.assertEqual(checks_en_fail(r), [("02_b/output/check.md", "fail: faltan citas")])
            self.assertIn("chequeo en fail", auditar(r))

    def test_node_modules_no_se_recorre(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"node_modules/01_x/CONTEXT.md": "nada", "node_modules/01_x/check.md": "fail"})
            self.assertEqual((contratos_de_etapa(r), checks_en_fail(r)), ([], []))


class PruebaEnFrio(unittest.TestCase):
    def test_dos_entradas_con_contenido_avisa_y_puntero_no(self):
        with tempfile.TemporaryDirectory() as d:
            largo = "metodo-proyectos\n" + "línea\n" * 20
            r = repo(Path(d), {"CLAUDE.md": largo, "AGENTS.md": largo})
            self.assertIn("dos archivos de entrada", auditar(r))
            (r / "AGENTS.md").write_text("Leer CLAUDE.md.\n", encoding="utf-8")
            self.assertNotIn("dos archivos de entrada", auditar(r))

    def test_mapa_que_pide_mas_de_tres_lecturas_avisa(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"a.md": "", "b.md": "", "c.md": ""}, {"mapa": ["CLAUDE.md", "a.md", "b.md", "c.md"]})
            self.assertIn("prueba en frío", auditar(r))

    def test_repo_sano_da_ok(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {"etapas/01_guion/CONTEXT.md": CONTRATO_OK, "etapas/01_guion/output/check.md": "pass"})
            self.assertIn("auditoría: OK", auditar(r))


def sh(r: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(r), *args], capture_output=True, text=True, check=True).stdout.strip()


def con_origin(tmp: Path, estado: str) -> Path:
    """Repo de juguete con su origin: main, una rama mezclada salvo un commit de estado y otra con trabajo sin mezclar."""
    origen, r = tmp / "origen.git", tmp / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origen)], check=True)
    repo(r, {"ESTADO.md": "x", "TAREAS/ACTIVE/t.md": "## Siguiente paso\nalgo\n", "app.py": "1"})
    for c in (["init", "-q", "-b", "main"], ["config", "user.email", "a@b.c"], ["config", "user.name", "p"],
              ["add", "-A"], ["commit", "-qm", "inicio"], ["remote", "add", "origin", str(origen)]):
        sh(r, *c)
    sh(r, "checkout", "-qb", "claude/hecha")
    (r / "app.py").write_text("2")
    sh(r, "commit", "-qam", "trabajo")
    sh(r, "checkout", "-q", "main")
    sh(r, "merge", "-q", "--no-ff", "-m", "mezcla", "claude/hecha")
    sh(r, "checkout", "-q", "claude/hecha")
    (r / "ESTADO.md").write_text("estado de la sesión")  # el commit de estado que se quedó en la rama
    sh(r, "commit", "-qam", "estado")
    sh(r, "checkout", "-qb", "claude/abierta")
    (r / "app.py").write_text("3")
    sh(r, "commit", "-qam", "sin mezclar de verdad")
    fuera = sh(r, "rev-parse", "--short=8", "HEAD")
    sh(r, "checkout", "-q", "main")
    sh(r, "push", "-q", "origin", "main", "claude/hecha", "claude/abierta")
    sh(r, "fetch", "-q", "origin")
    (r / "ESTADO.md").write_text(estado.replace("FUERA", fuera))
    return r


class Pendientes(unittest.TestCase):
    def test_rama_ya_mezclada_que_dice_sin_mezclar_avisa_y_la_abierta_no(self):
        with tempfile.TemporaryDirectory() as d:
            r = con_origin(Path(d), "- Lo de `claude/hecha`, sin mezclar.\n- Lo de `claude/abierta`: espera el sí.\n")
            out = auditar(r)
            self.assertIn("pendiente viejo en ESTADO.md:1: claude/hecha", out)
            self.assertNotIn("claude/abierta", out)

    def test_falta_el_si_dos_lineas_abajo_tambien_cuenta(self):
        with tempfile.TemporaryDirectory() as d:
            r = con_origin(Path(d), "- **Algo (rama `claude/hecha`):** hace esto\n  y esto otro.\n  Falta: el sí del coach.\n")
            self.assertIn("pendiente viejo en ESTADO.md:1", auditar(r))

    def test_dice_en_main_un_commit_que_no_esta_avisa(self):
        with tempfile.TemporaryDirectory() as d:
            r = con_origin(Path(d), "- Publicado en main FUERA.\n")
            self.assertIn("pendiente falso en ESTADO.md:1", auditar(r))

    def test_al_dia_no_avisa_y_el_arranque_dice_contra_que_main(self):
        with tempfile.TemporaryDirectory() as d:
            r = con_origin(Path(d), "- Lo de `claude/abierta`: espera el sí.\n")
            self.assertNotIn("pendiente", auditar(r))
            out = subprocess.run([sys.executable, str(AQUI / "arranque.py"), str(r)], capture_output=True, text=True).stdout
            self.assertIn("pendientes: contra main", out)


class Puertas(unittest.TestCase):
    def test_skills_que_cargan_de_mas_al_arrancar_avisan(self):
        with tempfile.TemporaryDirectory() as d:
            grande = {f".claude/skills/s{i}/SKILL.md": f"---\nname: s{i}\ndescription: {'x' * 900}\n---\n" for i in range(8)}
            self.assertIn("cargan", auditar(repo(Path(d), grande)))

    def test_pocas_puertas_y_biblioteca_con_mapa_no_avisan(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {".claude/skills/a/SKILL.md": "---\nname: a\ndescription: corta\n---\n",
                               ".claude/biblioteca/MAPA.md": "| tema | cuándo |", ".claude/biblioteca/x/SKILL.md": "x"})
            self.assertIn("auditoría: OK", auditar(r))

    def test_biblioteca_sin_mapa_y_name_distinto_avisan(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {".claude/skills/a/SKILL.md": "---\nname: otra\ndescription: c\n---\n",
                               ".claude/biblioteca/x/SKILL.md": "x"})
            out = auditar(r)
            self.assertIn("sin MAPA.md", out)
            self.assertIn("su name no es el nombre de la carpeta", out)


AHORA = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
CRON = "on:\n  schedule:\n    - cron: \"30 4 * * *\"\n"


def proceso(prueba: dict, **mas) -> dict:
    return {"nombre": "Respaldo", "tope_horas": 48, "prueba": prueba, "avisa": "nadie", **mas}


class Procesos(unittest.TestCase):
    def ver(self, p: dict, gh=None, archivos: dict | None = None, env: dict | None = None) -> dict:
        """Estado de un proceso con un GitHub de mentira (`gh` = lo que contesta, o la excepción que lanza)."""
        def falso(ruta):
            self.ruta = ruta
            if isinstance(gh, Exception):
                raise gh
            return gh
        with tempfile.TemporaryDirectory() as d, mock.patch.object(procesos, "gh", falso), \
                mock.patch.object(procesos, "repo_de", lambda r: "a/b"), mock.patch.dict(os.environ, env or {}):
            r = repo(Path(d), archivos or {}, {"procesos": [p], "rama_principal": "main"})
            return procesos.revisar(r, json.loads((r / ".claude/metodo.json").read_text(encoding="utf-8")), AHORA)

    def corrida(self, cuando: str) -> dict:
        return {"workflow_runs": [{"run_started_at": cuando}]}

    def test_actions_dentro_del_tope_sano_y_pasado_fallando(self):
        p = proceso({"tipo": "actions", "workflow": "r.yml"})
        self.assertEqual(self.ver(p, self.corrida("2026-12-21T04:30:00Z"))["estados"][0]["estado"], "sano")
        self.assertIn("status=success", self.ruta)   # la última buena, no la última
        self.assertIn("branch=main", self.ruta)
        e = self.ver(p, self.corrida("2026-11-11T11:59:15Z"))["estados"][0]
        self.assertEqual(e["estado"], "fallando")
        self.assertIn("2026-11-11, hace 41 días", e["detalle"])

    def test_nunca_salio_bien_es_fallando(self):
        self.assertEqual(self.ver(proceso({"tipo": "actions", "workflow": "r.yml"}), {"workflow_runs": []})["estados"][0]["estado"], "fallando")

    def test_repo_mira_el_ultimo_commit(self):
        p = proceso({"tipo": "repo", "repo": "a/copias"})
        c = [{"commit": {"committer": {"date": "2026-12-08T06:17:32Z"}}}]
        self.assertEqual(self.ver(p, c)["estados"][0]["estado"], "fallando")

    def test_lo_que_no_se_puede_ver_nunca_sale_sano(self):
        for prueba, gh in (({"tipo": "actions", "workflow": "r.yml"}, procesos.SinComprobar("sin acceso en GitHub")),
                           ({"tipo": "actions", "workflow": "r.yml"}, {"otra": "cosa", "workflow_runs": [{}]}),
                           ({"tipo": "manual", "como": "mirar el registro de la PC"}, None),
                           ({"tipo": "url", "url": "http://ejemplo.com/x", "campo": "a"}, None)):
            self.assertEqual(self.ver(proceso(prueba), gh)["estados"][0]["estado"], "sin comprobar", prueba)

    def test_apagado_con_razon_no_avisa_y_sin_razon_si(self):
        p = {"tipo": "actions", "workflow": "r.yml"}
        self.assertEqual(self.ver(proceso(p, apagado="espera el dominio"))["estados"][0]["estado"], "apagado")
        self.assertIn("razón", self.ver(proceso(p, apagado=""))["mal"][0][1])
        self.assertIn("razón", self.ver(proceso(p, apagado=True))["mal"][0][1])

    def test_mal_declarado_dice_que_falta(self):
        ok = {"tipo": "actions", "workflow": "r.yml"}
        for p, dice in ((proceso(ok, avisa=""), "avisa"), (proceso(ok, tope_horas="48"), "tope_horas"),
                        (proceso({"tipo": "ojo"}), "no existe"), (proceso({"tipo": "url"}), "le falta url"),
                        (proceso(ok, archivo="no/esta.yml"), "no existe no/esta.yml"), ("suelto", "objeto")):
            res = self.ver(p)
            self.assertEqual(res["estados"], [])
            self.assertIn(dice, res["mal"][0][1])

    def test_url_lee_el_campo_y_manda_la_llave_solo_a_ese_servidor(self):
        vistas = []

        class S(BaseHTTPRequestHandler):
            def do_GET(self):
                vistas.append((self.path, self.headers.get("X-Llave")))
                if self.path == "/mudado":
                    self.send_response(302)
                    self.send_header("Location", "/tareas")
                    self.end_headers()
                    return
                if self.headers.get("X-Llave") != "secreta":
                    self.send_response(401)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps([{"nombre": "purga", "ultima_ok_at": None},
                                             {"nombre": "backup", "ultima_ok_at": "2026-12-22T05:00:00"}]).encode())

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), S)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        enc = {"X-Llave": "$LLAVE_DE_PRUEBA"}
        def p(ruta, campo):
            return proceso({"tipo": "url", "url": base + ruta, "campo": campo, "encabezados": enc})
        try:
            con = {"LLAVE_DE_PRUEBA": "secreta"}
            self.assertEqual(self.ver(p("/tareas", "backup.ultima_ok_at"), env=con)["estados"][0]["estado"], "sano")
            self.assertEqual(self.ver(p("/tareas", "purga.ultima_ok_at"), env=con)["estados"][0]["estado"], "fallando")
            self.assertEqual(self.ver(p("/tareas", "1.ultima_ok_at"), env=con)["estados"][0]["estado"], "sano")
            self.assertEqual(self.ver(p("/tareas", "9.ultima_ok_at"), env=con)["estados"][0]["estado"], "fallando")
            sin = self.ver(p("/tareas", "backup.ultima_ok_at"), env={"LLAVE_DE_PRUEBA": ""})["estados"][0]
            self.assertEqual(sin["estado"], "sin comprobar")
            self.assertIn("LLAVE_DE_PRUEBA", sin["detalle"])
            vistas.clear()
            self.assertEqual(self.ver(p("/mudado", "backup.ultima_ok_at"), env=con)["estados"][0]["estado"], "sin comprobar")
            self.assertEqual([v[0] for v in vistas], ["/mudado"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_horario_sin_declarar_avisa_y_declarado_no(self):
        with tempfile.TemporaryDirectory() as d:
            r = repo(Path(d), {".github/workflows/r.yml": CRON, ".github/workflows/ci.yml": "on: push\n",
                               "infra/w/wrangler.toml": "[triggers]\ncrons = [\n  \"0 * * * *\",\n]\n",
                               "wrangler.toml": "name = \"x\"\ncrons = []\n", "node_modules/p/wrangler.toml": "crons = [\"0 1 * * *\"]"})
            self.assertEqual(procesos.horarios(r), [".github/workflows/r.yml", "infra/w/wrangler.toml"])
            self.assertIn("sin declarar: .github/workflows/r.yml", auditar(r))
            man = {"tipo": "manual", "como": "mirar el panel"}
            repo(r, {}, {"procesos": [proceso(man, archivo=".github/workflows/r.yml"), proceso(man, archivo="infra/w/wrangler.toml")]})
            out = auditar(r)
            self.assertNotIn("AVISO", out)
            self.assertIn("SIN COMPROBAR Respaldo: mirar el panel", out)
            self.assertIn("auditoría: OK · 2 proceso(s) sin comprobar", out)


class Tipos(unittest.TestCase):
    def test_la_pagina_de_tipos_esta_completa(self):
        self.assertEqual(tipos_incompletos(AQUI.parent / "TIPOS.md"), [])

    def test_tipo_sin_prueba_o_con_un_solo_estado_avisa(self):
        cab = "| Tipo | Qué es | Estados | Qué lo prueba | Quién decide |\n|---|---|---|---|---|\n"
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "TIPOS.md"
            f.write_text(cab + "| Llave | abre algo | sirve · vencida | | el coach |\n| Idea | x | nueva | y | z |\n", encoding="utf-8")
            faltas = tipos_incompletos(f)
            self.assertIn("le falta: Qué lo prueba", faltas[0])
            self.assertIn("un solo estado", faltas[1])
            f.write_text("sin tabla", encoding="utf-8")
            self.assertEqual(len(tipos_incompletos(f)), 1)
            self.assertEqual(tipos_incompletos(Path(d) / "no.md"), ["no existe"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
