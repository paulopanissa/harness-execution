"""Tests for the Harness² recursive evolution engine (scripts/evolve.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _util import SCRIPTS, make_sandbox, run_py

sys.path.insert(0, str(SCRIPTS))
import evolve  # noqa: E402


class ComponentClassificationTest(unittest.TestCase):
    def test_maps_hx_paths_to_c1_through_c8(self) -> None:
        cases = {
            "AGENTS.md": "c1",
            "i18n/pt-BR/AGENTS.md": "c1",
            "hooks/read-guard.sh": "c2",
            "hooks/agy-hook.py": "c2",
            "skills/core/memory-distill.md": "c3",
            "i18n/pt-BR/skills/core/memory-distill.md": "c3",
            "scripts/sync.py": "c4",
            "agents/explorer.md": "c5",
            "i18n/pt-BR/agents/reviewer.md": "c5",
            "skills/quality/lean-test.md": "c6",
            "commands/hx-fix.md": "c6",
            "scripts/gate.sh": "c7",
            "mods/catalog.json": "c8",
        }
        for rel, expected in cases.items():
            with self.subTest(rel=rel):
                self.assertEqual(evolve.classify_component(rel), expected)


class EvolveWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = make_sandbox(self.tmp)
        self.hx = self.tmp / "hx"
        self.script = self.hx / "scripts" / "evolve.py"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_evolve(self, *args: str, expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
        res = run_py(self.script, *args, env=self.env)
        if expect_ok and res.returncode != 0:
            raise AssertionError(f"evolve {' '.join(args)} failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
        return res

    def test_probe_catches_empty_untranslated_and_bloated_candidates(self) -> None:
        init = json.loads(self.run_evolve("init", "--symptom", "test guards", "--candidates", "3", "--json").stdout)
        run_id = init["run_id"]
        c1, c2, c3 = (Path(p) for p in init["candidates"])

        # cand-1: untouched -> must fail diff check
        # cand-2: English-only skill without pt-BR counterpart -> must fail parity check
        (c2 / "skills" / "core" / "only-en.md").write_text("# English only\n", encoding="utf-8")
        # cand-3: huge AGENTS.md inflation -> must fail token budget check
        bloat = "\n" + ("extra token bloat line " * 80) + "\n"
        for rel in ("AGENTS.md", "i18n/pt-BR/AGENTS.md"):
            p = c3 / rel
            p.write_text(p.read_text(encoding="utf-8") + bloat, encoding="utf-8")

        probe = self.run_evolve("probe", run_id, "--max-token-delta", "50", "--json", expect_ok=False)
        self.assertNotEqual(probe.returncode, 0)
        results = {r["candidate"]: r for r in json.loads(probe.stdout)}
        self.assertFalse(results["cand-1"]["passed"])
        self.assertIn("diff", results["cand-1"]["checks"])
        self.assertFalse(results["cand-2"]["passed"])
        self.assertTrue(any("missing pt-BR" in e for e in results["cand-2"]["errors"]))
        self.assertFalse(results["cand-3"]["passed"])
        self.assertTrue(any("token delta" in e for e in results["cand-3"]["errors"]))

    def test_propose_probe_compose_disjoint_and_branch_promote(self) -> None:
        # Turn self.hx into a real git repo so branch-first promotion is verified end-to-end.
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.hx)], env=self.env, check=True)
        subprocess.run(["git", "-C", str(self.hx), "add", "."], env=self.env, check=True)
        subprocess.run(["git", "-C", str(self.hx), "commit", "-q", "-m", "chore: initial"], env=self.env, check=True)

        init = json.loads(self.run_evolve("init", "--symptom", "improve lean test & debugging", "--candidates", "2", "--json").stdout)
        run_id = init["run_id"]
        c1, c2 = (Path(p) for p in init["candidates"])

        # cand-1 edits lean-test (EN + pt-BR); cand-2 edits systematic-debugging (EN + pt-BR).
        for root in (c1 / "skills/quality/lean-test.md", c1 / "i18n/pt-BR/skills/quality/lean-test.md"):
            root.write_text(root.read_text(encoding="utf-8") + "\n- Prefer deterministic fixtures.\n", encoding="utf-8")
        for root in (c2 / "skills/core/systematic-debugging.md", c2 / "i18n/pt-BR/skills/core/systematic-debugging.md"):
            root.write_text(root.read_text(encoding="utf-8") + "\n- Capture minimal stderr repro.\n", encoding="utf-8")

        probed = json.loads(self.run_evolve("probe", run_id, "--json").stdout)
        self.assertTrue(all(r["passed"] for r in probed), probed)

        composed = json.loads(self.run_evolve("compose", run_id, "--merge-disjoint", "--json").stdout)
        self.assertEqual(composed["status"], "ok")
        self.assertEqual(composed["selected"], ["cand-1", "cand-2"])
        self.assertEqual(len(composed["changed_files"]), 4)

        # Dry-run promote must NOT modify HX_HOME or switch branch.
        self.run_evolve("promote", run_id)
        branch_before = subprocess.check_output(
            ["git", "-C", str(self.hx), "rev-parse", "--abbrev-ref", "HEAD"], text=True,
        ).strip()
        self.assertEqual(branch_before, "main")
        self.assertNotIn("Prefer deterministic fixtures.", (self.hx / "skills/quality/lean-test.md").read_text(encoding="utf-8"))

        # Real promote switches to a separate branch, writes files, syncs all 3 tools, and updates library + memory.
        lesson = "[hx/c6] Added deterministic fixture and stderr repro guidance."
        self.run_evolve(
            "promote", run_id, "--apply", "--sync",
            "--branch", "feat/evolve-test",
            "--lesson", lesson,
        )
        branch_after = subprocess.check_output(
            ["git", "-C", str(self.hx), "rev-parse", "--abbrev-ref", "HEAD"], text=True,
        ).strip()
        self.assertEqual(branch_after, "feat/evolve-test")
        self.assertIn("Prefer deterministic fixtures.", (self.hx / "skills/quality/lean-test.md").read_text(encoding="utf-8"))
        self.assertIn("Capture minimal stderr repro.", (self.hx / "i18n/pt-BR/skills/core/systematic-debugging.md").read_text(encoding="utf-8"))

        # Library and context retrieval must surface the promoted lesson.
        ctx = json.loads(self.run_evolve("context", "--symptom", "deterministic fixture", "--json").stdout)
        self.assertTrue(any(lesson in (x.get("lesson") or "") for x in ctx["prior_lessons"]))
        self.assertIn("deterministic fixture", (self.hx / "fallback-memory.jsonl").read_text(encoding="utf-8"))

    def test_headless_dual_runner_with_cli_shims(self) -> None:
        bin_dir = self.tmp / "fake-clis"
        bin_dir.mkdir()
        helper = self.tmp / "fake_agent_cli.py"
        helper.write_text(
            "import pathlib, sys\n"
            "kind = sys.argv[1]\n"
            "cwd = pathlib.Path.cwd()\n"
            "if kind == 'claude':\n"
            "    targets = ['skills/quality/pre-pr-gate.md', 'i18n/pt-BR/skills/quality/pre-pr-gate.md']\n"
            "else:\n"
            "    targets = ['skills/quality/security-check.md', 'i18n/pt-BR/skills/quality/security-check.md']\n"
            "for rel in targets:\n"
            "    p = cwd / rel\n"
            "    p.write_text(p.read_text(encoding='utf-8') + f'\\n- Checked by {kind}.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        for tool in ("claude", "codex"):
            if os.name == "nt":
                shim = bin_dir / f"{tool}.cmd"
                shim.write_text(f'@"{sys.executable}" "{helper}" {tool} %*\r\n', encoding="utf-8")
            else:
                shim = bin_dir / tool
                shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{helper}" {tool} "$@"\n', encoding="utf-8")
                shim.chmod(0o755)

        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env.get("PATH", "")
        out = self.run_evolve("run", "--symptom", "strengthen quality skills", "--runner", "dual", "--merge-disjoint").stdout
        self.assertIn("COMPOSE ", out)
        self.assertIn(": OK", out)


if __name__ == "__main__":
    unittest.main()
