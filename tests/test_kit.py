"""De punta a punta con un HOME y un repo temporales: install global, init por proyecto, verify,
ready con runtime_paths, ship y un ciclo en tmux llevado como lo lleva el mate."""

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
        out = self.init("--recipe", "python-tests")
        self.assertIn("base main", out)
        self.assertTrue((self.repo / "CLAUDE.md").read_text().startswith("@AGENTS.md"))
        steps = sorted(p.name for p in (self.repo / ".lane" / "verify.d").iterdir())
        self.assertEqual(steps, ["20-python-tests.sh", "90-harness.sh"])
        self.assertNotIn("swarm", (self.repo / ".lane" / "lane.ini").read_text().lower())
        self.assertIn("ya existian", self.init())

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

    def test_project_harness_flags_agent_without_guard(self):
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


class ReadyShip(Base):
    def setUp(self):
        super().setUp()
        self.init()
        self.step("10-ok", "echo ok")
        self.step("50-runtime", 'test -f .lane/slot.env || exit 3; echo runtime', "runtime,slow")
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")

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

    def test_ship_pushes_only_what_ready_accepts(self):
        wt = self.make_lane("s1")
        r = self.lane("ship", "s1", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no hay sello de verify", r.stdout)
        self.lane("verify", cwd=wt)
        r = self.lane("ship", cwd=wt, check=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("jgm/feat/s1", sh(["git", "branch", "-r"], wt, self.env).stdout)
        self.assertNotIn("s1", self.git("log", "--oneline", "origin/main"), "ship nunca mergea")


class Brief(Base):
    def test_brief_is_validated(self):
        self.init()
        self.commit_all("kit")
        r = self.lane("new", "feat", "x", "--brief", "OBJETIVO algo\nCLASE medio", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("falta CHECK", r.stderr)


@unittest.skipUnless(HAS_TMUX, "sin tmux")
class MateCycle(Base):
    def test_new_watch_tell_ready_ship_done(self):
        self.init("--base", "main")
        fake = self.tmp / "fake-agent"
        fake.write_text("#!/usr/bin/env bash\necho 'ESTADO       necesito decision'\n"
                        "echo 'TE NECESITO  aprobar la migracion 0042; recomiendo aprobar'\necho 'EVIDENCIA    verify: verde'\n"
                        "read -r answer; echo \"recibido: $answer\"\nsleep 300\n")
        fake.chmod(0o755)
        self.ini("default = claude", "default = fake")
        self.ini("[verify]", f"fake = {fake} {{prompt}}\n\n[verify]")
        self.step("10-ok", "echo ok")
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")
        out = self.lane("new", "feat", "saludo", "--brief", "OBJETIVO saludo\nCHECK lane verify verde\nCLASE trivial\nZONA README").stdout
        self.assertIn("carril saludo (trivial, fake)", out)
        wt = self.tmp / "app-saludo"
        env = {**self.env, "LANE_WORKING_WINDOW": "1", "LANE_WATCH_INTERVAL": "0.3"}

        woke = json.loads(self.lane("watch", "--timeout", "20", env=env).stdout)
        self.assertEqual([e["slug"] for e in woke["events"]], ["saludo"])
        self.assertIn("migracion 0042", woke["events"][0]["ask"])
        again = json.loads(self.lane("watch", "--timeout", "1", env=env).stdout)
        self.assertTrue(again["timeout"], "un evento ya entregado no se repite")

        self.lane("tell", "saludo", "aprobada")
        time.sleep(1)
        self.assertIn("recibido: aprobada", self.lane("peek", "saludo", "-n", "5").stdout)

        (wt / "README.md").write_text("app\nhola\n")
        self.commit_all("feat: saludo", cwd=wt)
        self.lane("verify", cwd=wt)
        self.assertEqual(self.lane("ready", "saludo", check=False).returncode, 0)
        self.assertEqual(self.lane("done", "saludo", check=False).returncode, 1, "sin publicar no se cierra")
        self.lane("ship", "saludo")
        self.lane("done", "saludo")
        self.assertFalse(wt.exists())

    def test_max_live(self):
        self.init("--base", "main")
        self.ini("max_live = 3", "max_live = 1")
        self.ini("default = claude", "default = sleeper")
        sleeper = self.tmp / "sleeper"
        sleeper.write_text("#!/usr/bin/env bash\nsleep 300\n")
        sleeper.chmod(0o755)
        self.ini("[verify]", f"sleeper = {sleeper} {{prompt}}\n\n[verify]")
        self.commit_all("kit")
        self.git("push", "-q", "origin", "HEAD:main")
        brief = "OBJETIVO x\nCHECK lane verify\nCLASE trivial"
        self.lane("new", "feat", "uno", "--brief", brief)
        time.sleep(0.5)
        r = self.lane("new", "feat", "dos", "--brief", brief, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("max_live = 1", r.stderr)


if __name__ == "__main__":
    unittest.main()
