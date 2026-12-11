"""El guard: lo irreversible se bloquea en los tres CLIs y lo reversible pasa (casos sacados de sesiones reales)."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parent.parent / "core" / "guard.py"
sys.path.insert(0, str(GUARD.parent))
import guard  # noqa: E402


def run(event: dict, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(GUARD), *args], input=json.dumps(event), capture_output=True, text=True)
    return r.returncode, r.stderr


def bash(cmd: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(GUARD.parent)}


class ToolNames(unittest.TestCase):
    def test_every_cli_shell_name_is_checked(self):
        # El tool_guard original solo miraba "shell": con Claude Code ("Bash") o Kiro "execute_bash", git push pasaba.
        for name in ("Bash", "shell", "execute_bash"):
            code, err = run({"tool_name": name, "tool_input": {"command": "git push origin main"}})
            self.assertEqual(code, 2, name)
            self.assertIn("git push", err)

    def test_non_shell_tools_pass(self):
        self.assertEqual(run({"tool_name": "Write", "tool_input": {"file_path": "x", "content": "rm -rf /"}})[0], 0)
        self.assertEqual(run({"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch"}})[0], 0)

    def test_garbage_input_fails_closed(self):
        r = subprocess.run([sys.executable, str(GUARD)], input="{no json", capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class Irreversible(unittest.TestCase):
    blocked = [
        "git push -u origin feat/x",
        "git reset --hard HEAD~1",
        "git clean -fd",
        "git commit --amend -m x",
        "git rebase origin/main",
        "git branch -D feat/x",
        "git worktree remove --force ../x",
        "git checkout -- .",
        "git restore .",
        "rm -rf build",
        "sudo ss -ltnp",
        "docker compose down -v",
        "docker system prune -af",
        "poetry run python src/manage.py migrate",
        "find /tmp -name '*.md' -delete",
        "ls | xargs rm -rf",
        "bash -c 'rm -rf /tmp/x'",
        "echo $(git push)",
        "lane done feat-x",
        "pkill -f uvicorn",
        "git worktree remove ../x",
    ]
    allowed = [
        "git status && git diff --stat",
        "git commit -m 'feat: x'",
        "git log --oneline -5 | head",
        "poetry run pytest -q",
        "scripts/verify.sh --skip-slow",
        "scripts/stack.sh logs --tail=200 api",
        "rm build/tmp.txt",
        "python3 /tmp/check.py",
        "git checkout -b scratch",
        "echo $((1 + 2))",
        "git checkout -- poetry.lock",
        "git restore --staged .",
        "git worktree add /tmp/base origin/main",
        "kill 4242",
    ]

    def test_blocked(self):
        for cmd in self.blocked:
            with self.subTest(cmd=cmd):
                with self.assertRaises(guard.Blocked):
                    guard.check(cmd)

    def test_allowed(self):
        for cmd in self.allowed:
            with self.subTest(cmd=cmd):
                guard.check(cmd)


class MateRole(unittest.TestCase):
    def test_only_the_mate_runs_lanes(self):
        lane_cmds = ["lane new feat x --brief-file b.md", "lane done x", "lane tell x 'sigue'", "lane stack on x"]
        for cmd in lane_cmds:
            with self.subTest(cmd=cmd), self.assertRaises(guard.Blocked):
                guard.check(cmd)
        with self.assertRaises(guard.Blocked):
            guard.check("LANE_ROLE=mate lane new feat x -")  # un carril no se hace pasar por el mate
        old = os.environ.get("LANE_ROLE")
        os.environ["LANE_ROLE"] = "mate"
        try:
            for cmd in lane_cmds + ["lane watch --timeout 600", "lane peek x -n 30", "lane ship x"]:
                with self.subTest(cmd=cmd):
                    guard.check(cmd)
            with self.assertRaises(guard.Blocked):
                guard.check("lane done x --force")
        finally:
            os.environ.pop("LANE_ROLE") if old is None else os.environ.__setitem__("LANE_ROLE", old)


class Heredocs(unittest.TestCase):
    def test_file_content_is_not_a_command(self):
        # Sesion real: `cat >> tests/test_excel_compiler.py <<'PY'` con una linea `dd = ...` -> "dd sobrescribe datos".
        guard.check("cat >> t.py <<'PY'\nx = 1\ndd = 2\nrm -rf no_es_un_comando\nPY")
        # Sesion real: escribir un Dockerfile que contiene `rm -rf /var/lib/apt/lists/*`.
        guard.check("cat > Dockerfile <<'EOF'\nRUN apt-get update && rm -rf /var/lib/apt/lists/*\nEOF\necho ok")

    def test_heredoc_into_a_shell_is_checked(self):
        with self.assertRaises(guard.Blocked):
            guard.check("bash <<'EOF'\necho hola\ngit push origin main\nEOF")

    def test_heredoc_into_python_with_dangerous_code(self):
        with self.assertRaises(guard.Blocked):
            guard.check("python3 - <<'EOF'\nimport shutil; shutil.rmtree('x')\nEOF")

    def test_unquoted_heredoc_runs_substitutions(self):
        with self.assertRaises(guard.Blocked):
            guard.check("cat > x.txt <<EOF\n$(git push)\nEOF")

    def test_quoted_heredoc_does_not_run_substitutions(self):
        guard.check("cat > x.sh <<'EOF'\necho $(git push)\nEOF")

    def test_unclosed_heredoc_is_not_inspectable(self):
        with self.assertRaises(guard.NotInspectable):
            guard.check("cat > x <<EOF\nsin cierre")


class Dynamic(unittest.TestCase):
    def test_variable_as_command_asks_for_rewrite(self):
        code, err = run(bash("C=scripts/x; $C doctor"))
        self.assertEqual(code, 2)
        self.assertIn("reescribelo", err)


class Aws(unittest.TestCase):
    def test_deny_mode(self):
        with self.assertRaises(guard.Blocked):
            guard.check("aws s3 ls", aws="deny")

    def test_readonly_reads(self):
        for cmd in (
            "aws logs tail /ecs/app --since 1h --profile dev",
            "aws ecs describe-task-definition --task-definition app:47",
            "aws s3 ls s3://bucket/",
            # 33 bloqueos en sesiones reales: descargar un fichero para leerlo es una lectura.
            "aws s3 cp s3://bucket/uploads/a.xlsx /tmp/a.xlsx --region eu-south-2",
            "aws sts get-caller-identity --profile dev",
        ):
            with self.subTest(cmd=cmd):
                guard.check(cmd, aws="readonly")

    def test_readonly_blocks_writes_and_secrets(self):
        for cmd in (
            "aws s3 cp /tmp/a.zip s3://bucket/lambda/a.zip",
            "aws s3 rm s3://bucket/x",
            "aws lambda update-function-code --function-name f --zip-file fileb://a.zip",
            "aws secretsmanager get-secret-value --secret-id x",
            "aws ssm get-parameter --name x --with-decryption",
            "aws events put-targets --rule r --targets x",
        ):
            with self.subTest(cmd=cmd):
                with self.assertRaises(guard.Blocked):
                    guard.check(cmd, aws="readonly")

    def test_native_use_aws(self):
        token = guard._AWS_MODE.set("readonly")
        try:
            guard.check_use_aws({"service_name": "codecommit", "operation_name": "get-pull-request"})
            with self.assertRaises(guard.Blocked):
                guard.check_use_aws({"service_name": "codecommit", "operation_name": "merge-pull-request-by-fast-forward"})
        finally:
            guard._AWS_MODE.reset(token)


class ProjectRules(unittest.TestCase):
    def test_deny_rule_from_config(self):
        import re

        rules = [(re.compile(r"\bterraform\s+apply"), "terraform apply cambia infraestructura")]
        with self.assertRaises(guard.Blocked) as ctx:
            guard.check("cd infra && terraform apply -auto-approve", project_rules=rules)
        self.assertIn("terraform", str(ctx.exception))
        guard.check("cat > docs/infra.md <<'EOF'\nNunca hagas terraform apply a mano\nEOF", project_rules=rules)
        with self.assertRaises(guard.Blocked):
            guard.check("bash <<'EOF'\nterraform apply\nEOF", project_rules=rules)


if __name__ == "__main__":
    unittest.main()
