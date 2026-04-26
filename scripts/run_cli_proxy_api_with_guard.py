from __future__ import annotations

import argparse
import subprocess
import sys
import threading
from pathlib import Path

import codex_quota_guard as guard


def normalize_command(text: str) -> str:
    return text.strip().lower()


def clean_server_args(server_args: list[str]) -> list[str]:
    return server_args[1:] if server_args[:1] == ["--"] else server_args


def render_guard_actions(actions: list[dict[str, str]]) -> str:
    if not actions:
        return "[guard] 没有账号状态变化。"
    lines = ["[guard] 本轮执行结果:"]
    for item in actions:
        lines.append(f"  - {item['action']}: {item['file']} ({item['reason']})")
    return "\n".join(lines)


def build_help_text(interval_seconds: int) -> str:
    return (
        "\n可用命令:\n"
        "  status  立即查询当前账号配额状态\n"
        "  check   立即执行一次停用/恢复检查\n"
        "  help    显示帮助\n"
        "  quit    退出启动器并关闭 CLIProxyAPI\n"
        f"\n后台守护间隔: {interval_seconds} 秒\n"
    )


class Launcher:
    def __init__(self, exe_path: Path, auth_dir: Path, state_file: Path, interval_seconds: int, server_args: list[str]):
        self.exe_path = exe_path
        self.auth_dir = auth_dir
        self.state_file = state_file
        self.interval_seconds = interval_seconds
        self.server_args = server_args
        self.stop_event = threading.Event()
        self.print_lock = threading.Lock()
        self.server: subprocess.Popen[str] | None = None

    def safe_print(self, message: str) -> None:
        with self.print_lock:
            print(message, flush=True)

    def run_guard_once(self) -> None:
        actions = guard.process_accounts(self.auth_dir, self.state_file, dry_run=False)
        self.safe_print(render_guard_actions(actions))

    def show_status(self) -> None:
        rows = guard.collect_account_statuses(self.auth_dir)
        self.safe_print(guard.render_status_report(rows))

    def stream_server_output(self) -> None:
        assert self.server and self.server.stdout
        for line in self.server.stdout:
            self.safe_print(line.rstrip("\n"))
        self.stop_event.set()

    def guard_loop(self) -> None:
        self.run_guard_once()
        while not self.stop_event.wait(self.interval_seconds):
            self.run_guard_once()

    def command_loop(self) -> None:
        self.safe_print(build_help_text(self.interval_seconds))
        while not self.stop_event.is_set():
            try:
                command = input("> ")
            except EOFError:
                self.stop_event.set()
                break
            normalized = normalize_command(command)
            if not normalized:
                continue
            if normalized in {"status", "quota"}:
                self.show_status()
            elif normalized in {"check", "guard"}:
                self.run_guard_once()
            elif normalized in {"help", "?"}:
                self.safe_print(build_help_text(self.interval_seconds))
            elif normalized in {"quit", "exit"}:
                self.stop_event.set()
                self.stop_server()
            else:
                self.safe_print("未知命令，请输入 help 查看可用命令。")

    def stop_server(self) -> None:
        if not self.server or self.server.poll() is not None:
            return
        self.server.terminate()
        try:
            self.server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.server.kill()

    def run(self) -> int:
        if not self.exe_path.exists():
            self.safe_print(f"未找到可执行文件: {self.exe_path}")
            return 1
        self.server = subprocess.Popen(
            [str(self.exe_path), *self.server_args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        output_thread = threading.Thread(target=self.stream_server_output, daemon=True)
        guard_thread = threading.Thread(target=self.guard_loop, daemon=True)
        output_thread.start()
        guard_thread.start()
        try:
            if sys.stdin.isatty():
                self.command_loop()
            return_code = self.server.wait()
        except KeyboardInterrupt:
            self.stop_event.set()
            self.stop_server()
            return_code = self.server.wait()
        self.stop_event.set()
        self.safe_print(f"CLIProxyAPI 已退出，返回码: {return_code}")
        return return_code


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CLIProxyAPI 前台启动器，附带 Codex 周限额守护")
    parser.add_argument("--exe-path", default=str(Path(__file__).resolve().parents[1] / "cli-proxy-api.exe"))
    parser.add_argument("--auth-dir", default=str(Path.home() / ".cli-proxy-api"))
    parser.add_argument("--state-file", default="")
    parser.add_argument("--guard-interval-seconds", type=int, default=300)
    parser.add_argument("server_args", nargs=argparse.REMAINDER)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    auth_dir = Path(args.auth_dir).expanduser().resolve()
    state_file = Path(args.state_file).expanduser().resolve() if args.state_file else auth_dir / guard.STATE_FILE_NAME
    launcher = Launcher(
        exe_path=Path(args.exe_path).expanduser().resolve(),
        auth_dir=auth_dir,
        state_file=state_file,
        interval_seconds=args.guard_interval_seconds,
        server_args=clean_server_args(args.server_args),
    )
    return launcher.run()


if __name__ == "__main__":
    raise SystemExit(main())
