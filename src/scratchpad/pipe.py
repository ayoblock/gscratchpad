"""管道外部命令的纯逻辑（不依赖 GTK，便于单测）。

把选区或整篇文本经 stdin 交给外部命令处理，stdout 作为替换文本：
- 使用 shell 执行，支持管道、重定向与引号（如 `sort | uniq -c`、`awk '{print $1}'`）；
- 输出大小上限、超时、非零退出码均视为失败，不写回缓冲区；
- 粘贴语义修正：若输入不以换行结尾而输出以换行结尾，去掉输出末尾**恰好一个**
  换行符（Unix 工具如 sort/awk 习惯补尾换行，避免选区替换凭空多出空行）。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

MAX_OUTPUT_BYTES = 20 * 1024 * 1024  # 20 MiB 输出上限
DEFAULT_TIMEOUT = 60  # 秒


class PipeError(Exception):
    """管道执行失败（供 UI 显示状态栏提示）。"""


@dataclass(frozen=True)
class PipeOutcome:
    text: str
    command: str


def normalize_trailing_newline(source: str, output: str) -> str:
    """输入无尾换行、输出有尾换行时去掉输出末尾恰好一个换行符。"""
    if not source.endswith("\n") and output.endswith("\n"):
        return output[:-1]
    return output


def run_pipe(
    command: str,
    text: str,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> PipeOutcome:
    """执行外部管道命令；返回替换文本，失败抛 PipeError。"""
    cmd = (command or "").strip()
    if not cmd:
        raise PipeError("命令为空")
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            executable="/bin/sh",
            input=text.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PipeError(f"命令超时（>{timeout} 秒）") from exc
    except OSError as exc:
        raise PipeError(f"无法启动命令：{exc}") from exc

    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise PipeError(
            (err.splitlines()[0][:160] if err else f"命令退出码 {proc.returncode}")
        )
    if len(proc.stdout) > max_output_bytes:
        raise PipeError(f"输出超过上限（{max_output_bytes // 1024 // 1024} MB），未写回")
    out = normalize_trailing_newline(text, proc.stdout.decode("utf-8", errors="replace"))
    return PipeOutcome(text=out, command=cmd)


PRESET_COMMANDS: tuple[str, ...] = (
    "sort",
    "sort -u",
    "sort -r",
    "uniq",
    "awk '{print $1}'",
    "sed 's/foo/bar/g'",
    "tr '[:lower:]' '[:upper:]'",
    "jq .",
)
