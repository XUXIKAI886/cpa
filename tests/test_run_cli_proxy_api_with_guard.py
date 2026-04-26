import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import run_cli_proxy_api_with_guard as runner


class RunCliProxyApiWithGuardTests(unittest.TestCase):
    def test_clean_server_args_strips_remainder_separator(self) -> None:
        self.assertEqual(["-c", "print('ok')"], runner.clean_server_args(["--", "-c", "print('ok')"]))

    def test_normalize_command_trims_and_lowercases(self) -> None:
        self.assertEqual("status", runner.normalize_command("  STATUS  "))

    def test_render_guard_actions_handles_empty_list(self) -> None:
        self.assertIn("没有账号状态变化", runner.render_guard_actions([]))

    def test_render_guard_actions_lists_each_action(self) -> None:
        report = runner.render_guard_actions(
            [{"action": "disable", "file": "codex-demo.json", "reason": "weekly_quota_exhausted"}]
        )
        self.assertIn("disable", report)
        self.assertIn("codex-demo.json", report)


if __name__ == "__main__":
    unittest.main()
