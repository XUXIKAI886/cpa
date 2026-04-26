# Codex 周限额守护脚本

这个脚本用于管理 `CLIProxyAPI` 的 Codex OAuth 多账号轮询。

它的工作方式很简单：

1. 扫描 `auth-dir` 里的 `codex-*.json`
2. 直接调用 Codex 配额接口 `https://chatgpt.com/backend-api/wham/usage`
3. 如果某个账号的周限额已经耗尽，就把该账号文件里的 `disabled` 改成 `true`
4. 当下一个周窗口重置后，再把这个账号恢复为 `disabled: false`

## 为什么这样做更稳

- 不依赖管理面板前端页面结构
- 不依赖管理 API 明文密钥
- 直接复用 `CLIProxyAPI` 当前已经识别的账号文件
- 只会恢复“脚本自己禁用”的账号，不会误恢复你手动禁用的账号

## 脚本文件

- 主脚本：[scripts/codex_quota_guard.py](/G:/codex/CLIProxyAPI/scripts/codex_quota_guard.py)
- 前台启动器：[scripts/run_cli_proxy_api_with_guard.py](/G:/codex/CLIProxyAPI/scripts/run_cli_proxy_api_with_guard.py)
- Windows 启动入口：[start-cli-proxy-api-with-guard.cmd](/G:/codex/CLIProxyAPI/start-cli-proxy-api-with-guard.cmd)
- 回归测试：[tests/test_codex_quota_guard.py](/G:/codex/CLIProxyAPI/tests/test_codex_quota_guard.py)

## 运行前提

- Windows 已安装 Python 3
- `config.yaml` 的 `auth-dir` 指向你的 OAuth 账号目录
- 账号文件里存在 `access_token`

当前这份项目默认是：

```text
auth-dir: ~/.cli-proxy-api
```

## 先做只读演练

```powershell
python scripts/codex_quota_guard.py --dry-run
```

## 正式执行一次

```powershell
python scripts/codex_quota_guard.py
```

## 持续运行模式

每 10 分钟检查一次：

```powershell
python scripts/codex_quota_guard.py --interval-seconds 600
```

## 同终端启动 CLIProxyAPI

如果你希望启动 `cli-proxy-api.exe` 后，同一个终端里每 5 分钟自动守护，并支持随时输入命令查询状态，直接运行：

```powershell
.\start-cli-proxy-api-with-guard.cmd
```

或者：

```powershell
python scripts/run_cli_proxy_api_with_guard.py --guard-interval-seconds 300
```

启动后可用命令：

- `status`：立即查询当前所有 Codex 账号额度
- `check`：立即执行一次停用/恢复检查
- `help`：显示帮助
- `quit`：退出启动器并关闭 CLIProxyAPI

## 推荐方式：Windows 计划任务

比起长期挂一个终端，更建议每 10 分钟执行一次：

```powershell
$python = (Get-Command python).Source
$script = "G:\codex\CLIProxyAPI\scripts\codex_quota_guard.py"
schtasks /Create /TN "CodexQuotaGuard" /SC MINUTE /MO 10 /TR "`"$python`" `"$script`"" /F
```

删除任务：

```powershell
schtasks /Delete /TN "CodexQuotaGuard" /F
```

## 状态文件

脚本会在 `auth-dir` 里写一个状态文件：

```text
.codex-quota-guard-state.json
```

这个文件只记录一件事：哪些账号是“被脚本自动关闭”的。

这样可以避免下面这个问题：

- 你手动在管理页里把账号关掉
- 脚本误以为它是自己关的
- 下周又把它错误打开

## 当前判定规则

当以下条件成立时，脚本会关闭账号：

- `rate_limit.limit_reached == true`

或者：

- `rate_limit.allowed == false`
- 且 `rate_limit.primary_window.used_percent >= 100`

当账号已经被脚本关闭，并且下次检查发现不再满足上面的耗尽条件时，脚本会自动恢复。

## 注意事项

- 脚本只处理 `codex-*.json`
- 脚本不会删除账号文件
- 单次配额查询失败时，脚本会跳过该账号，等下一个周期再检查
- 当前 OpenAI access token 实测有效期长于 7 天周窗口，因此即使账号被禁用，通常也仍能在下周重查并恢复
