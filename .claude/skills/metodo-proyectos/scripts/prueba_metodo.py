#!/usr/bin/env python3
"""Pruebas de las revisiones del método (auditar.py, enlaces.py y, desde v5, pendientes.py y las puertas) sobre repos de juguete.

Uso: python3 .claude/skills/metodo-proyectos/scripts/prueba_metodo.py   (solo biblioteca estándar)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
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


if __name__ == "__main__":
    unittest.main(verbosity=1)
