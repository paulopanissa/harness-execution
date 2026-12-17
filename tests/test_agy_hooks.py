"""Tests for the pure-Python Antigravity hook adapter (hooks/agy-hook.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _util import REPO

AGY_HOOK = REPO / "hooks" / "agy-hook.py"


def run_agy_hook(subcmd: str, payload: object, env: dict[str, str] | None = None) -> dict[str, object]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    proc = subprocess.run(
        [sys.executable, str(AGY_HOOK), subcmd],
        input=raw,
        env=env or dict(os.environ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"agy-hook exited {proc.returncode}: {proc.stderr}")
    return json.loads(proc.stdout.strip() or "{}")


class AgyBlockSpecMdTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.project = tmp / "project"
        self.artifacts = tmp / "brain" / "conv-1"
        self.project.mkdir()
        self.artifacts.mkdir(parents=True)
        self.env = {
            **{k: v for k, v in os.environ.items() if k != "HX_ALLOW_MD"},
            "HX_HOME": str(tmp / "hx"),
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, rel_or_abs: str | Path, extra_args: dict[str, object] | None = None, **extra_env: str) -> dict[str, object]:
        p = Path(rel_or_abs)
        target = p if p.is_absolute() else (self.project / p)
        args: dict[str, object] = {"Path": str(target), **(extra_args or {})}
        body = {
            "hookEventName": "PreToolUse",
            "cwd": str(self.project),
            "artifactDirectoryPath": str(self.artifacts),
            "toolCall": {"id": "t1", "name": "write_file", "args": args},
        }
        return run_agy_hook("block-spec-md", body, {**self.env, **extra_env})

    def test_denies_intermediate_plan_and_spec_files(self) -> None:
        for name in ("plan.md", "feature-spec.md", "analysis.md", "notes.md", "code-review.md", "specs/x.md"):
            with self.subTest(name=name):
                res = self.call(name)
                self.assertEqual(res.get("decision"), "deny")
                self.assertIn("HX anti-.md", str(res.get("reason", "")))

    def test_allows_regular_docs_existing_files_and_antigravity_artifacts(self) -> None:
        for name in ("README.md", "reviewer.md", "CHANGELOG.md", "plan.ts", "docs/guide.md"):
            with self.subTest(name=name):
                self.assertEqual(self.call(name), {})

        existing = self.project / "plan.md"
        existing.write_text("existing", encoding="utf-8")
        self.assertEqual(self.call("plan.md"), {})

        # Antigravity artifacts (via ArtifactMetadata or artifactDirectoryPath) must never be blocked.
        self.assertEqual(self.call("notes.md", {"ArtifactMetadata": {"Summary": "ok"}}), {})
        self.assertEqual(self.call(self.artifacts / "implementation_plan.md"), {})
        self.assertEqual(self.call("todo.md", HX_ALLOW_MD="1"), {})


class AgyReadGuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.big = tmp / "big.txt"
        self.small = tmp / "small.txt"
        self.big.write_text("\n".join(map(str, range(500))) + "\n", encoding="utf-8")
        self.small.write_text("a\nb\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if k not in ("HX_ALLOW_READ", "HX_READ_MAX_LINES")}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, path: Path, **extra_args: object) -> dict[str, object]:
        body = {
            "hookEventName": "PreToolUse",
            "toolCall": {"id": "t2", "name": "read_file", "args": {"Path": str(path), **extra_args}},
        }
        return run_agy_hook("read-guard", body, self.env)

    def test_denies_whole_read_above_threshold_and_allows_ranges(self) -> None:
        denied = self.call(self.big)
        self.assertEqual(denied.get("decision"), "deny")
        self.assertIn("500 lines", str(denied.get("reason", "")))

        self.assertEqual(self.call(self.big, StartLine=1, EndLine=80), {})
        self.assertEqual(self.call(self.small), {})
        png = self.big.with_suffix(".png")
        png.write_bytes(self.big.read_bytes())
        self.assertEqual(self.call(png), {})

        self.env["HX_ALLOW_READ"] = "1"
        self.assertEqual(self.call(self.big), {})


class AgyGraphifySetupTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.hx, self.repo, self.bin = tmp / "hx", tmp / "repo", tmp / "bin"
        for d in (self.hx, self.repo, self.bin):
            d.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.calls = tmp / "calls.txt"
        helper = tmp / "fake_graphify.py"
        helper.write_text(
            "import os, pathlib, subprocess, sys\n"
            "calls = pathlib.Path(os.environ['FAKE_GRAPHIFY_CALLS'])\n"
            "with calls.open('a', encoding='utf-8') as fh:\n"
            "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n"
            "cmd = ' '.join(sys.argv[1:3])\n"
            "if cmd == 'hook status':\n"
            "    hp = subprocess.check_output(['git', 'rev-parse', '--git-path', 'hooks/post-commit'], text=True).strip()\n"
            "    p = pathlib.Path(hp)\n"
            "    print('post-commit: installed' if p.is_file() and 'graphify-hook-start' in p.read_text() else 'not installed')\n"
            "elif cmd == 'hook install':\n"
            "    hp = subprocess.check_output(['git', 'rev-parse', '--git-path', 'hooks/post-commit'], text=True).strip()\n"
            "    p = pathlib.Path(hp); p.parent.mkdir(parents=True, exist_ok=True)\n"
            "    p.write_text('#!/bin/sh\\n# graphify-hook-start\\n', encoding='utf-8')\n"
            "elif sys.argv[1:2] == ['extract']:\n"
            "    out = pathlib.Path(sys.argv[2]) / 'graphify-out'\n"
            "    out.mkdir(exist_ok=True); (out / 'graph.json').write_text('{}', encoding='utf-8')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            shim = self.bin / "graphify.cmd"
            shim.write_text(f'@"{sys.executable}" "{helper}" %*\r\n', encoding="utf-8")
        else:
            shim = self.bin / "graphify"
            shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{helper}" "$@"\n', encoding="utf-8")
            shim.chmod(0o755)

        clean_path = os.pathsep.join(
            d for d in os.environ.get("PATH", "").split(os.pathsep)
            if d and not any((Path(d) / n).exists() for n in ("graphify", "graphify.exe", "graphify.cmd"))
        )
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("HX_")},
            "HX_HOME": str(self.hx),
            "HX_GRAPHIFY_SYNC": "1",
            "PATH": clean_path,
            "FAKE_GRAPHIFY_CALLS": str(self.calls),
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fire(self, with_graphify: bool = True, cwd: Path | None = None) -> dict[str, object]:
        env = dict(self.env)
        if with_graphify:
            env["PATH"] = str(self.bin) + os.pathsep + env["PATH"]
        return run_agy_hook("graphify-setup", {"hookEventName": "SessionStart", "cwd": str(cwd or self.repo)}, env)

    def test_warns_once_when_graphify_missing_and_sets_up_idempotently(self) -> None:
        first = self.fire(with_graphify=False)
        steps = first.get("injectSteps")
        self.assertIsInstance(steps, list)
        self.assertIn("uv tool install graphifyy", json.dumps(steps))
        self.assertEqual(self.fire(with_graphify=False), {})

        self.assertEqual(self.fire(with_graphify=True), {})
        self.assertEqual(self.fire(with_graphify=True), {})
        self.assertTrue((self.repo / "graphify-out" / "graph.json").is_file())
        self.assertIn("graphify-out/", (self.repo / ".gitignore").read_text(encoding="utf-8"))
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls.count("hook install"), 1)
        self.assertEqual(sum(c.startswith("extract ") for c in calls), 1)

    def test_malformed_stdin_fails_open(self) -> None:
        self.assertEqual(run_agy_hook("read-guard", "{not-valid-json", self.env), {})


if __name__ == "__main__":
    unittest.main()
