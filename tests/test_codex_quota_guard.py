import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import codex_quota_guard as guard


def write_auth_file(path: Path, *, disabled: bool) -> None:
    path.write_text(
        json.dumps(
            {
                "type": "codex",
                "email": "demo@example.com",
                "access_token": "token-demo",
                "disabled": disabled,
            }
        ),
        encoding="utf-8",
    )


class CodexQuotaGuardTests(unittest.TestCase):
    def test_limit_reached_counts_as_weekly_exhausted(self) -> None:
        usage = {
            "rate_limit": {
                "allowed": False,
                "limit_reached": True,
                "primary_window": {"used_percent": 100, "reset_at": 1778000000},
            }
        }

        self.assertTrue(guard.is_weekly_exhausted(usage))

    def test_manual_disabled_account_is_never_auto_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            auth_dir = Path(tmpdir)
            auth_file = auth_dir / "codex-demo.json"
            state_file = auth_dir / ".codex-quota-guard-state.json"
            write_auth_file(auth_file, disabled=True)

            actions = guard.process_accounts(
                auth_dir=auth_dir,
                state_file=state_file,
                fetch_usage=lambda _token: {
                    "rate_limit": {
                        "allowed": True,
                        "limit_reached": False,
                        "primary_window": {"used_percent": 12, "reset_at": 1778000000},
                    }
                },
                dry_run=False,
            )

            stored = json.loads(auth_file.read_text(encoding="utf-8"))
            self.assertTrue(stored["disabled"])
            self.assertEqual([], actions)
            self.assertFalse(state_file.exists())

    def test_exhausted_account_gets_disabled_and_state_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            auth_dir = Path(tmpdir)
            auth_file = auth_dir / "codex-demo.json"
            state_file = auth_dir / ".codex-quota-guard-state.json"
            write_auth_file(auth_file, disabled=False)

            actions = guard.process_accounts(
                auth_dir=auth_dir,
                state_file=state_file,
                fetch_usage=lambda _token: {
                    "rate_limit": {
                        "allowed": False,
                        "limit_reached": True,
                        "primary_window": {"used_percent": 100, "reset_at": 1778000000},
                    }
                },
                dry_run=False,
            )

            stored = json.loads(auth_file.read_text(encoding="utf-8"))
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertTrue(stored["disabled"])
            self.assertEqual("disable", actions[0]["action"])
            self.assertTrue(state["accounts"]["codex-demo.json"]["guard_disabled"])

    def test_guard_disabled_account_gets_enabled_after_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            auth_dir = Path(tmpdir)
            auth_file = auth_dir / "codex-demo.json"
            state_file = auth_dir / ".codex-quota-guard-state.json"
            write_auth_file(auth_file, disabled=True)
            state_file.write_text(
                json.dumps(
                    {
                        "accounts": {
                            "codex-demo.json": {
                                "guard_disabled": True,
                                "last_reset_at": 1778000000,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            actions = guard.process_accounts(
                auth_dir=auth_dir,
                state_file=state_file,
                fetch_usage=lambda _token: {
                    "rate_limit": {
                        "allowed": True,
                        "limit_reached": False,
                        "primary_window": {"used_percent": 8, "reset_at": 1778600000},
                    }
                },
                dry_run=False,
            )

            stored = json.loads(auth_file.read_text(encoding="utf-8"))
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertFalse(stored["disabled"])
            self.assertEqual("enable", actions[0]["action"])
            self.assertEqual({}, state["accounts"])

    def test_collect_account_statuses_returns_query_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            auth_dir = Path(tmpdir)
            auth_file = auth_dir / "codex-demo.json"
            write_auth_file(auth_file, disabled=False)

            rows = guard.collect_account_statuses(
                auth_dir=auth_dir,
                fetch_usage=lambda _token: {
                    "plan_type": "free",
                    "rate_limit": {
                        "allowed": True,
                        "limit_reached": False,
                        "primary_window": {
                            "used_percent": 66,
                            "reset_at": 1778000000,
                        },
                    },
                },
            )

            self.assertEqual(1, len(rows))
            self.assertEqual("demo@example.com", rows[0]["email"])
            self.assertEqual(66, rows[0]["used_percent"])
            self.assertEqual("ok", rows[0]["status"])

    def test_render_status_report_contains_core_fields(self) -> None:
        report = guard.render_status_report(
            [
                {
                    "email": "demo@example.com",
                    "file": "codex-demo.json",
                    "disabled": False,
                    "status": "ok",
                    "plan_type": "free",
                    "allowed": True,
                    "limit_reached": False,
                    "used_percent": 66,
                    "reset_at_text": "2026-05-03 08:00:00 +0800",
                }
            ]
        )

        self.assertIn("demo@example.com", report)
        self.assertIn("周窗口使用率: 66%", report)
        self.assertIn("允许调用: True", report)


if __name__ == "__main__":
    unittest.main()
