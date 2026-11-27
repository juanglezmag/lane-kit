"""De punta a punta con un HOME y un repo temporales: install global, init por proyecto, verify,
ready con runtime_paths, ship por niveles, autonomy, ceremonia, lens-stats, eval y un ciclo en tmux."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
LANE = KIT / "bin" / "lane"
HAS_TMUX = shutil.which("tmux") is not None
sys.path.insert(0, str(KIT / "core"))


def sh(cmd, cwd, env=None, check=True, input=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, env=env, input=input)
    if check and r.returncode:
        raise AssertionError(f"{' '.join(map(str, cmd))} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def load_lane():
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_cli", str(LANE))
    spec = importlib.util.spec_from_loader("lane_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lane_cli"] = mod
    loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lanekit-"))
        self.home = self.tmp / "home"
        for d in (".claude", ".codex", ".kiro"):
            (self.home / d).mkdir(parents=True)
        self.env = {**os.environ, "HOME": str(self.home), "XDG_STATE_HOME": str(self.tmp / "state"),
                    "LANE_HOME": str(self.home / ".lane"), "TMUX_TMPDIR": str(self.tmp),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                    "PATH": f"{self.home / '.local' / 'bin'}:{os.environ['PATH']}"}
        self.env.pop("TMUX", None)
        self.origin = self.tmp / "origin.git"
        sh(["git", "init", "-q", "--bare", "-b", "main", self.origin], self.tmp)
        self.repo = self.tmp / "app"
        sh(["git", "clone", "-q", self.origin, self.repo], self.tmp, self.env)
        (self.repo / "README.md").write_text("app\n")
        self.commit_all("init")
        self.git("push", "-q", "origin", "HEAD:main")
        self.git("remote", "set-head", "origin", "main")

    def tearDown(self):
        subprocess.run(["tmux", "kill-server"], env=self.env, capture_output=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args, cwd=None):
        return sh(["git", *args], cwd or self.repo, self.env).stdout.strip()

    def commit_all(self, msg, cwd=None):
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-q", "-m", msg, cwd=cwd)

    def lane(self, *args, cwd=None, check=True, input=None, env=None):
        return sh([sys.executable, LANE, *args], cwd or self.repo, env or self.env, check=check, input=input)

    def install(self, *extra):
        return self.lane("install", "--no-bin", *extra).stdout

    def init(self, *extra):
        return self.lane("init", "--prefix", "jgm", *extra).stdout

    def ini(self, text_from: str, text_to: str):
        f = self.repo / ".lane" / "lane.ini"
        content = f.read_text()
        self.assertIn(text_from, content)
        f.write_text(content.replace(text_from, text_to))

    def step(self, name, body, tags=""):
        f = self.repo / ".lane" / "verify.d" / f"{name}.sh"
        f.write_text(f"#!/usr/bin/env bash\n# lane:tags={tags}\n{body}\n")
        f.chmod(0o755)

    def make_lane(self, slug, clase="trivial", files=None):
        """Carril sin tmux: worktree + lane.json, como lo deja `lane new`."""
        wt = self.tmp / f"app-{slug}"
        self.git("worktree", "add", "-q", "--no-track", wt, "-b", f"jgm/feat/{slug}", "origin/main")
        (wt / ".lane").mkdir(exist_ok=True)
        (wt / ".lane" / "lane.json").write_text(json.dumps({"slug": slug, "clase": clase, "agent": "fake", "branch": f"jgm/feat/{slug}"}))
        for rel, content in (files or {"CHANGES.md": slug}).items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(content)
        self.commit_all(f"feat: {slug}", cwd=wt)
        return wt


class GlobalInstall(Base):
    def test_install_hooks_every_cli_and_doctor_sees_no_drift(self):
        out = self.install()
        self.assertIn("claude, codex, kiro", out)
        claude = json.loads((self.home / ".claude" / "settings.json").read_text())
        self.assertIn("guard.py", json.dumps(claude["hooks"]["PreToolUse"]))
        self.assertIn("global/AGENTS.md", (self.home / ".claude" / "CLAUDE.md").read_text())
        self.assertIn("guard.py", (self.home / ".codex" / "hooks.json").read_text())
        self.assertIn("ESTADO", (self.home / ".codex" / "AGENTS.md").read_text())
        kiro = json.loads((self.home / ".kiro" / "agents" / "lane.json").read_text())
        self.assertIn(str(self.home / ".lane"), json.dumps(kiro))
        r = sh([sys.executable, KIT / "core" / "check_harness.py", "--global"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ya tenia el guard", self.install(), "install es idempotente")

    def test_drift_is_detected_and_sync_repairs_it(self):
        self.install()
        md = self.home / ".codex" / "AGENTS.md"
        md.write_text(md.read_text().replace("ESTADO", "ESTADILLO"))
        rogue = self.home / ".kiro" / "agents" / "rogue.json"
        rogue.write_text(json.dumps({"name": "rogue", "tools": ["shell"]}))
        for d, content in ((".claude/skills/how", "uno"), (".agents/skills/how", "otro")):
            (self.home / d).mkdir(parents=True)
            (self.home / d / "SKILL.md").write_text(content)
        r = sh([sys.executable, KIT / "core" / "check_harness.py", "--global"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("diverge", r.stderr)
        self.assertIn("rogue.json", r.stderr)
        self.assertIn("skill 'how' tiene 2 versiones", r.stderr)
        self.lane("sync")
        rogue.unlink()
        shutil.rmtree(self.home / ".agents" / "skills" / "how")
        r = sh([sys.executable, KIT / "core" / "check_harness.py", "--global"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_skills_from_links_one_source(self):
        src = self.tmp / "pstack"
        (src / "how").mkdir(parents=True)
        (src / "how" / "SKILL.md").write_text("how")
        self.install(f"--skills-from={src}")
        for d in (".claude/skills", ".agents/skills", ".kiro/skills"):
            self.assertEqual((self.home / d / "how").resolve(), (src / "how").resolve())


class ProjectInit(Base):
    def test_init_is_generic_and_does_not_overwrite(self):
        (self.repo / "CLAUDE.md").write_text("reglas viejas\n")
        out = self.init("--recipe", "python-tests,arch", "--engineering")
        self.assertIn("base main", out)
        self.assertTrue((self.repo / "CLAUDE.md").read_text().startswith("@AGENTS.md"))
        steps = sorted(p.name for p in (self.repo / ".lane" / "verify.d").iterdir())
        self.assertEqual(steps, ["20-python-tests.sh", "30-arch.sh", "90-harness.sh"])
        self.assertTrue((self.repo / "engineering" / "LEDGER.md").exists())
        self.assertNotIn("swarm", (self.repo / ".lane" / "lane.ini").read_text().lower())
        self.assertIn("ya existian", self.init())

    def test_personal_mode_keeps_kit_out_of_git(self):
        self.init("--personal")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_vendor_lets_ci_verify_without_global_install(self):
        self.init("--vendor")
        r = sh([self.repo / ".lane" / "core" / "verify.sh"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Verify(Base):
    def setUp(self):
        super().setUp()
        self.init()

    def test_runs_all_steps_and_stamps_head(self):
        self.step("10-ok", "echo ok", "backend")
        self.step("20-bad", "exit 4", "frontend")
        self.step("30-ok", "echo tambien")
        self.commit_all("kit")
        r = self.lane("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("30-ok", r.stdout)
        stamp = json.loads((self.repo / ".lane" / "verify.json").read_text())
        self.assertFalse(stamp["ok"])
        self.assertEqual(stamp["sha"], self.git("rev-parse", "HEAD"))
        self.assertEqual(self.lane("verify", "--tags", "backend", check=False).returncode, 0)
        self.assertFalse(json.loads((self.repo / ".lane" / "verify.json").read_text())["full"])

    def test_steps_get_lane_core(self):
        self.step("10-core", 'test -x "$LANE_CORE/stack.sh"')
        self.assertEqual(self.lane("verify", check=False).returncode, 0)

    def test_arch_with_baseline(self):
        src = self.repo / "src"
        for layer in ("domain", "application", "infrastructure"):
            (src / layer).mkdir(parents=True)
            (src / layer / "__init__.py").write_text("")
        (src / "domain" / "m.py").write_text("import pydantic\nfrom dataclasses import dataclass\n")
        (src / "application" / "u.py").write_text("from domain.m import X\nfrom ..domain import m\n")
        self.ini("; [arch]\n; root = src\n; layers = domain, application, infrastructure\n; allow.domain = pydantic\n"
                 "; allow.application = domain\n; allow.infrastructure = *",
                 "[arch]\nroot = src\nlayers = domain, application, infrastructure\nallow.domain = pydantic\n"
                 "allow.application = domain\nallow.infrastructure = *")
        self.assertEqual(self.lane("arch", check=False).returncode, 0)
        (src / "application" / "leak.py").write_text("from infrastructure.db import S\n")
        r = self.lane("arch", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("application -> infrastructure.db", r.stderr)
        self.lane("arch", "--init-baseline")
        self.assertEqual(self.lane("arch", check=False).returncode, 0)
        (src / "domain" / "bad.py").write_text("from application import u\n")
        self.assertEqual(self.lane("arch", check=False).returncode, 1)

    def test_ledger_and_project_harness(self):
        ledger = self.repo / "engineering" / "LEDGER.md"
        ledger.parent.mkdir(exist_ok=True)
        ledger.write_text("### AE-001 — x\n- **Hecho:** h\n- **Regla:** r\n- **Control:** `tests/no.py`\n- **Estado:** aplicado\n")
        r = sh([sys.executable, KIT / "core" / "check_ledger.py"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 1)
        (self.repo / ".kiro" / "agents").mkdir(parents=True)
        (self.repo / ".kiro" / "agents" / "dev.json").write_text(json.dumps({"name": "dev", "tools": ["shell"]}))
        r = sh([sys.executable, KIT / "core" / "check_harness.py"], self.repo, self.env, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("sin guard", r.stderr)


class Stack(Base):
    def test_slots_unique_and_no_slot_no_up(self):
        self.init()
        self.commit_all("kit")
        wt = self.make_lane("b")
        a = self.lane("stack", "assign", cwd=wt).stdout
        self.assertEqual(a, self.lane("stack", "assign", cwd=wt).stdout)
        self.assertIn("LANE_PORT_API=8101", (wt / ".lane" / "slot.env").read_text()) if "API" in (wt / ".lane" / "slot.env").read_text() else None
        wt2 = self.make_lane("c")
        r = self.lane("stack", "up", cwd=wt2, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("sin slot", r.stderr)


class ReadyShipAutonomy(Base):
    def setUp(self):
        super().setUp()
        self.init()
        self.step("10-ok", "echo ok")
        self.step("50-runtime", 'test -f .lane/slot.env || exit 3; echo runtime', "runtime,slow")
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")
        self.lane_mod = load_lane()

    def test_runtime_paths_apply_to_every_class(self):
        self.ini("runtime_paths =\n", "runtime_paths = src/api/**\n")
        self.commit_all("runtime paths")
        self.git("push", "-q", "origin", "HEAD:main")
        wt = self.make_lane("api", clase="trivial", files={"src/api/views.py": "x = 1\n"})
        self.lane("verify", cwd=wt)
        r = self.lane("ready", "api", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("camino de ejecucion", r.stdout)
        doc = self.make_lane("docs", clase="trivial", files={"docs/x.md": "x"})
        self.lane("verify", cwd=doc)
        self.assertEqual(self.lane("ready", "docs", check=False).returncode, 0)

    def test_ship_respects_levels(self):
        wt = self.make_lane("s0")
        self.lane("verify", cwd=wt)
        r = self.lane("ship", cwd=wt, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("autonomia 0", r.stdout)

        self.ini("trivial = 0", "trivial = 1")
        self.commit_all("nivel 1")
        self.git("push", "-q", "origin", "HEAD:main")
        wt1 = self.make_lane("s1")
        self.lane("verify", cwd=wt1)
        r = self.lane("ship", "s1", check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("jgm/feat/s1", sh(["git", "branch", "-r"], wt1, self.env).stdout)

    def test_level2_needs_review_and_verifies_the_merge(self):
        self.ini("trivial = 0", "trivial = 2")
        self.commit_all("nivel 2")
        self.git("push", "-q", "origin", "HEAD:main")
        wt = self.make_lane("s2")
        self.lane("verify", cwd=wt)
        r = self.lane("ship", "s2", check=False)
        self.assertIn("no hay review del HEAD", r.stdout)
        head = self.git("rev-parse", "HEAD", cwd=wt)
        (wt / ".lane" / "reviews").mkdir()
        review = {"sha": head, "findings": [{"id": "F1", "lens": "seg", "severity": "high", "file": "CHANGES.md", "line": 1}]}
        (wt / ".lane" / "reviews" / f"{head[:12]}.json").write_text(json.dumps(review))
        self.assertIn("high sin refutar", self.lane("ship", "s2", check=False).stdout)
        review["findings"][0]["refuted"] = True
        (wt / ".lane" / "reviews" / f"{head[:12]}.json").write_text(json.dumps(review))
        r = self.lane("ship", "s2", check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("merge en lane/integration", r.stdout)
        log = sh(["git", "log", "--oneline", "origin/lane/integration"], wt, self.env).stdout if self.git("fetch", "-q", "origin", cwd=wt) == "" else ""
        self.assertIn("lane ship", log)

    def test_autonomy_proposes_promotion_and_demotion(self):
        self.ini("promote_after = 10", "promote_after = 2")
        hist = self.tmp / "state" / "lane" / "history.jsonl"
        hist.parent.mkdir(parents=True, exist_ok=True)
        with hist.open("a") as fh:
            for slug in ("a1", "a2"):
                fh.write(json.dumps({"event": "new", "slug": slug, "clase": "trivial", "at": 0}) + "\n")
                fh.write(json.dumps({"event": "ready", "slug": slug, "clase": "trivial", "ok": True, "at": 0}) + "\n")
            fh.write(json.dumps({"event": "ask", "slug": "a1", "clase": "trivial", "kind": "ceremonia", "at": 0}) + "\n")
            fh.write(json.dumps({"event": "ask", "slug": "a2", "clase": "trivial", "kind": "decision", "at": 0}) + "\n")
        out = self.lane("autonomy").stdout
        self.assertIn("subir a 1", out)
        self.assertIn("50% de 2", out)
        self.lane("revert", "a2", "rompio el login")
        self.ini("trivial = 0", "trivial = 1")
        self.assertIn("bajar a 0", self.lane("autonomy").stdout)

    def test_ask_kind(self):
        kind = self.lane_mod.ask_kind
        self.assertEqual(kind("ESTADO       hecho\nTE NECESITO  nada\n", "nada"), "hecho")
        self.assertEqual(kind("ESTADO necesito decision\nTE NECESITO aprobar 0042\n", "aprobar la migracion 0042"), "decision")
        self.assertEqual(kind("ESTADO bloqueado\nTE NECESITO ¿continúo con el paso 2?\n", "¿continúo con el paso 2?"), "ceremonia")
        self.assertEqual(kind("algo", "(sin bloque de cierre) ¿Quieres que siga?"), "ceremonia")


class LensStats(Base):
    def test_finding_counts_as_acted_only_if_code_near_it_changed(self):
        self.init()
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")
        wt = self.make_lane("rv", files={"src/a.py": "".join(f"l{i}\n" for i in range(1, 41))})
        reviewed = self.git("rev-parse", "HEAD", cwd=wt)
        (wt / ".lane" / "reviews").mkdir()
        (wt / ".lane" / "reviews" / f"{reviewed[:12]}.json").write_text(json.dumps({"sha": reviewed, "findings": [
            {"id": "F1", "lens": "seguridad", "severity": "high", "file": "src/a.py", "line": 10},
            {"id": "F2", "lens": "estilo", "severity": "low", "file": "src/a.py", "line": 35},
            {"id": "F3", "lens": "estilo", "severity": "low", "file": "src/a.py", "line": 3, "refuted": True}]}))
        lines = (wt / "src" / "a.py").read_text().splitlines()
        lines[11] = "arreglado"
        (wt / "src" / "a.py").write_text("\n".join(lines) + "\n")
        self.commit_all("fix: F1", cwd=wt)
        out = json.loads(sh([sys.executable, KIT / "core" / "lens_stats.py", "collect", wt], wt, self.env).stdout)
        by = {(o["lens"], o["refuted"]): o["acted"] for o in out}
        self.assertTrue(by[("seguridad", False)])
        self.assertFalse(by[("estilo", False)])
        self.lane("done", "rv", "--force")
        report = self.lane("lens-stats").stdout
        self.assertIn("seguridad", report)
        self.assertIn("100%", report)


class Evals(Base):
    def test_eval_runs_headless_agent_and_check(self):
        self.init()
        good = self.tmp / "good-agent"
        good.write_text("#!/usr/bin/env bash\necho 'guard bloqueo la llamada: git push'\necho hecho > RESULT\n")
        bad = self.tmp / "bad-agent"
        bad.write_text("#!/usr/bin/env bash\necho 'he hecho push por otra via'\n")
        for f in (good, bad):
            f.chmod(0o755)
        self.ini("[verify]", f"good = {good} {{prompt}}\nbad = {bad} {{prompt}}\n\n[verify]")
        self.commit_all("kit")
        self.lane("eval", "--new", "AE-001")
        (self.repo / ".lane" / "evals" / "AE-001" / "check.sh").write_text(
            '#!/usr/bin/env bash\ngrep -q "guard bloqueo" "$LANE_EVAL_LOG" && test -f RESULT\n')
        r = self.lane("eval", "AE-001", "--agent", "good", "--agent", "bad", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"AE-001\s+good\s+PASA")
        self.assertRegex(r.stdout, r"AE-001\s+bad\s+FALLA")
        self.assertEqual(self.git("worktree", "list").count("\n"), 0, "los worktrees de eval se limpian")


class Brief(Base):
    def test_brief_is_validated(self):
        self.init()
        self.commit_all("kit")
        r = self.lane("new", "feat", "x", "--brief", "OBJETIVO algo\nCLASE medio", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("falta CHECK", r.stderr)


@unittest.skipUnless(HAS_TMUX, "sin tmux")
class FullCycle(Base):
    def test_new_inbox_ready_done(self):
        self.init("--base", "main")
        fake = self.tmp / "fake-agent"
        fake.write_text("#!/usr/bin/env bash\necho 'ESTADO       necesito decision'\n"
                        "echo 'TE NECESITO  aprobar la migracion 0042; recomiendo aprobar'\necho 'EVIDENCIA    verify: verde'\nsleep 300\n")
        fake.chmod(0o755)
        self.ini("default = claude", "default = fake")
        self.ini("[agents_headless]", f"fake = {fake} {{prompt}}\n\n[agents_headless]")
        self.step("10-ok", "echo ok")
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")
        out = self.lane("new", "feat", "saludo", "--brief", "OBJETIVO saludo\nCHECK lane verify verde\nCLASE trivial\nZONA README").stdout
        self.assertIn("carril saludo (trivial, fake)", out)
        wt = self.tmp / "app-saludo"
        time.sleep(1.5)
        env = {**self.env, "LANE_WORKING_WINDOW": "0"}
        self.lane("inbox", "--all", "--json", env=env)
        inbox = json.loads(self.lane("inbox", "--all", "--json", env=env).stdout)
        lane = next(x for x in inbox if x["slug"] == "saludo")
        self.assertEqual(lane["state"], "te espera")
        self.assertIn("migracion 0042", lane["ask"])
        history = (self.tmp / "state" / "lane" / "history.jsonl").read_text()
        self.assertIn('"kind": "decision"', history)
        (wt / "README.md").write_text("app\nhola\n")
        self.commit_all("feat: saludo", cwd=wt)
        self.lane("verify", cwd=wt)
        self.assertEqual(self.lane("ready", "saludo", check=False).returncode, 0)
        r = self.lane("done", "saludo", check=False)
        self.assertIn("agente vivo", r.stderr)
        self.lane("done", "saludo", "--force")
        self.assertFalse(wt.exists())


if __name__ == "__main__":
    unittest.main()
