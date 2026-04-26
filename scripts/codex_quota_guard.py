from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable


USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
USER_AGENT = "codex_cli_rs/0.76.0 (Debian 13.0.0; x86_64) WindowsTerminal"
STATE_FILE_NAME = ".codex-quota-guard-state.json"


def load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    temp_path = path.with_suffix(f"{path.suffix}.tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp_path.replace(path)


def is_weekly_exhausted(usage: dict[str, Any]) -> bool:
    rate_limit = usage.get("rate_limit") or {}
    primary_window = rate_limit.get("primary_window") or {}
    used_percent = primary_window.get("used_percent")
    if rate_limit.get("limit_reached") is True:
        return True
    return rate_limit.get("allowed") is False and isinstance(used_percent, (int, float)) and used_percent >= 100


def extract_reset_at(usage: dict[str, Any]) -> int | None:
    rate_limit = usage.get("rate_limit") or {}
    primary_window = rate_limit.get("primary_window") or {}
    reset_at = primary_window.get("reset_at")
    return reset_at if isinstance(reset_at, int) else None


def fetch_usage_http(access_token: str) -> dict[str, Any]:
    request = urllib.request.Request(
        USAGE_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:200]
        raise RuntimeError(f"usage_check_failed http={exc.code} body={body}") from exc


def iter_codex_auth_files(auth_dir: Path) -> list[Path]:
    return sorted(path for path in auth_dir.glob("codex-*.json") if path.is_file())


def format_reset_at(reset_at: int | None) -> str:
    if not isinstance(reset_at, int):
        return "-"
    return datetime.fromtimestamp(reset_at).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def collect_account_statuses(
    auth_dir: Path,
    fetch_usage: Callable[[str], dict[str, Any]] = fetch_usage_http,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for auth_file in iter_codex_auth_files(auth_dir):
        auth_data = load_json(auth_file, {})
        row: dict[str, Any] = {
            "file": auth_file.name,
            "email": auth_data.get("email") or auth_file.name,
            "disabled": bool(auth_data.get("disabled")),
        }
        access_token = auth_data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            row["status"] = "missing_access_token"
            rows.append(row)
            continue
        try:
            usage = fetch_usage(access_token)
            rate_limit = usage.get("rate_limit") or {}
            primary_window = rate_limit.get("primary_window") or {}
            row.update(
                {
                    "status": "ok",
                    "plan_type": usage.get("plan_type"),
                    "allowed": rate_limit.get("allowed"),
                    "limit_reached": rate_limit.get("limit_reached"),
                    "used_percent": primary_window.get("used_percent"),
                    "reset_at": primary_window.get("reset_at"),
                    "reset_at_text": format_reset_at(primary_window.get("reset_at")),
                }
            )
        except Exception as exc:
            row["status"] = f"query_failed: {exc}"
        rows.append(row)
    return rows


def render_status_report(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "未发现 Codex 账号文件。"
    lines = [f"账号总数: {len(rows)}", f"查询成功: {sum(1 for row in rows if row.get('status') == 'ok')}", ""]
    for index, row in enumerate(rows, 1):
        lines.append(f"[{index}] {row['email']}")
        lines.append(f"  文件: {row['file']}")
        lines.append(f"  已禁用: {row['disabled']}")
        lines.append(f"  状态: {row['status']}")
        if row.get("status") == "ok":
            lines.append(f"  套餐: {row.get('plan_type')}")
            lines.append(f"  允许调用: {row.get('allowed')}")
            lines.append(f"  已触发限额: {row.get('limit_reached')}")
            lines.append(f"  周窗口使用率: {row.get('used_percent')}%")
            lines.append(f"  周窗口重置时间: {row.get('reset_at_text')}")
        lines.append("")
    return "\n".join(lines).rstrip()


def process_accounts(
    auth_dir: Path,
    state_file: Path,
    fetch_usage: Callable[[str], dict[str, Any]] = fetch_usage_http,
    dry_run: bool = False,
) -> list[dict[str, str]]:
    state = load_json(state_file, {"accounts": {}})
    accounts_state = state.setdefault("accounts", {})
    seen_files: set[str] = set()
    actions: list[dict[str, str]] = []

    for auth_file in iter_codex_auth_files(auth_dir):
        seen_files.add(auth_file.name)
        auth_data = load_json(auth_file, {})
        if auth_data.get("type") != "codex":
            continue

        access_token = auth_data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            actions.append({"file": auth_file.name, "action": "skip", "reason": "missing_access_token"})
            continue

        try:
            usage = fetch_usage(access_token)
        except Exception as exc:
            actions.append({"file": auth_file.name, "action": "skip", "reason": str(exc)})
            continue

        exhausted = is_weekly_exhausted(usage)
        disabled = bool(auth_data.get("disabled"))
        managed = bool(accounts_state.get(auth_file.name, {}).get("guard_disabled"))

        if exhausted and not disabled:
            auth_data["disabled"] = True
            accounts_state[auth_file.name] = {
                "guard_disabled": True,
                "last_reset_at": extract_reset_at(usage),
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
            if not dry_run:
                write_json(auth_file, auth_data)
            actions.append({"file": auth_file.name, "action": "disable", "reason": "weekly_quota_exhausted"})
            continue

        if disabled and managed and not exhausted:
            auth_data["disabled"] = False
            accounts_state.pop(auth_file.name, None)
            if not dry_run:
                write_json(auth_file, auth_data)
            actions.append({"file": auth_file.name, "action": "enable", "reason": "weekly_quota_reset"})

    for file_name in list(accounts_state):
        if file_name not in seen_files:
            accounts_state.pop(file_name, None)

    if not dry_run and (actions or state_file.exists()):
        write_json(state_file, state)
    return actions


def run_once(auth_dir: Path, state_file: Path, dry_run: bool) -> int:
    actions = process_accounts(auth_dir=auth_dir, state_file=state_file, dry_run=dry_run)
    if not actions:
        print("没有账号状态需要变更。")
        return 0

    for item in actions:
        print(f"{item['action']}: {item['file']} ({item['reason']})")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Codex 周限额守护脚本")
    parser.add_argument("--auth-dir", default=str(Path.home() / ".cli-proxy-api"))
    parser.add_argument("--state-file", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--interval-seconds", type=int, default=0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    auth_dir = Path(args.auth_dir).expanduser().resolve()
    state_file = Path(args.state_file).expanduser().resolve() if args.state_file else auth_dir / STATE_FILE_NAME
    if not auth_dir.exists():
        print(f"认证目录不存在: {auth_dir}", file=sys.stderr)
        return 1

    if args.interval_seconds <= 0:
        return run_once(auth_dir, state_file, args.dry_run)

    while True:
        run_once(auth_dir, state_file, args.dry_run)
        time.sleep(args.interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
