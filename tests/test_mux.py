"""Capa de multiplexor: seleccion de backend, [mux] en lane.ini y Rex pendiente sin flags inventados."""

import configparser
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
import lanecfg  # noqa: E402
import mux  # noqa: E402


def cfg(text: str) -> configparser.ConfigParser:
    c = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";", "#"))
    c.optionxform = str
    c.read_string(text)
    return c


class Resolve(unittest.TestCase):
    def test_auto(self):
        self.assertEqual(mux.resolve("auto", {}), "tmux")
        self.assertEqual(mux.resolve("auto", {"TMUX": "/tmp/x,1,0"}), "tmux")
        self.assertEqual(mux.resolve("auto", {"REX_BLOCK": "1", "TMUX": "/tmp/x"}), "rex")
        self.assertEqual(mux.resolve("", {}), "tmux")

    def test_explicit_wins_over_env(self):
        self.assertEqual(mux.resolve("tmux", {"REX_BLOCK": "1"}), "tmux")
        self.assertEqual(mux.resolve("REX", {}), "rex")

    def test_unknown(self):
        with self.assertRaises(SystemExit):
            mux.resolve("screen", {})

    def test_get_types(self):
        self.assertIsInstance(mux.get("tmux"), mux.TmuxMux)
        self.assertIsInstance(mux.get("rex"), mux.RexMux)


class Settings(unittest.TestCase):
    def test_defaults_without_section(self):
        self.assertEqual(lanecfg.mux_settings(cfg("[project]\nname=x\n")), {"backend": "auto", "diff_split": False})

    def test_values_and_inline_comments(self):
        s = lanecfg.mux_settings(cfg("[mux]\nbackend = tmux ; comentario\ndiff_split = true\n"))
        self.assertEqual(s, {"backend": "tmux", "diff_split": True})

    def test_invalid(self):
        with self.assertRaises(SystemExit):
            lanecfg.mux_settings(cfg("[mux]\nbackend = zellij\n"))
        with self.assertRaises(SystemExit):
            lanecfg.mux_settings(cfg("[mux]\ndiff_split = quizas\n"))

    def test_template_parses(self):
        tpl = (Path(__file__).resolve().parent.parent / "project" / ".lane" / "lane.ini").read_text()
        self.assertEqual(lanecfg.mux_settings(cfg(tpl)), {"backend": "auto", "diff_split": False})


class RexPending(unittest.TestCase):
    def test_operations_fail_loudly(self):
        r = mux.RexMux()
        for call in (lambda: r.launch("s", "w", Path("."), "true"), lambda: r.find_pane(Path(".")),
                     lambda: r.capture("t", 10), lambda: r.send_text("t", "x"), lambda: r.focus("t")):
            with self.assertRaises(SystemExit) as e:
                call()
            self.assertIn("rex --help", str(e.exception))


if __name__ == "__main__":
    unittest.main()
