#!/usr/bin/env python3
"""Cross-platform SMS2Desktop environment installer and checker."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent
REQUIREMENTS_PATH = ROOT_DIR / "requirements.txt"
MINIMUM_PYTHON = (3, 10)


def run(command: list[str], *, check: bool = False) -> subprocess.CompletedProcess[str]:
    """Run a command in the project directory and print it for visibility."""

    print("[SMS2Desktop] "+" ".join(command))
    return subprocess.run(command, cwd=ROOT_DIR, text=True, check=check)


def has_tkinter() -> bool:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import tkinter; print(tkinter.TkVersion)",
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode == 0:
        print(f"[SMS2Desktop] Tkinter 可用，版本：{result.stdout.strip()}")
        return True
    print("[SMS2Desktop] 当前 Python 没有可用的 Tkinter。")
    if result.stderr.strip():
        print(result.stderr.strip())
    return False


def install_macos_tkinter() -> bool:
    """Try to install the matching Homebrew Tk formula on macOS."""

    if sys.platform != "darwin":
        return False

    brew = shutil.which("brew")
    if brew is None:
        print("[SMS2Desktop] 未找到 Homebrew，无法自动安装 Tkinter。")
        return False

    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    formulas = [f"python-tk@{version}", "python-tk"]
    for formula in formulas:
        result = run([brew, "install", formula])
        if result.returncode == 0 and has_tkinter():
            return True
    return False


def ensure_pip() -> bool:
    pip_check = run(
        [sys.executable, "-m", "pip", "--version"],
        check=False,
    )
    if pip_check.returncode == 0:
        return True

    print("[SMS2Desktop] 当前 Python 没有 pip，尝试使用 ensurepip 安装。")
    pip_install = run(
        [sys.executable, "-m", "ensurepip", "--upgrade"],
        check=False,
    )
    return pip_install.returncode == 0


def install_requirements() -> bool:
    if not REQUIREMENTS_PATH.exists():
        print(f"[SMS2Desktop] 找不到 {REQUIREMENTS_PATH.name}。")
        return False

    entries = [
        line.strip()
        for line in REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not entries:
        print("[SMS2Desktop] requirements.txt 无第三方依赖，跳过 pip 下载。")
        return True

    result = run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-r",
            str(REQUIREMENTS_PATH),
        ],
        check=False,
    )
    return result.returncode == 0


def main() -> int:
    print("[SMS2Desktop] 开始检查运行环境")
    print(f"[SMS2Desktop] Python：{sys.executable}")

    if sys.version_info < MINIMUM_PYTHON:
        required = ".".join(str(part) for part in MINIMUM_PYTHON)
        print(f"[SMS2Desktop] 需要 Python {required} 或更高版本。")
        return 2

    if not ensure_pip():
        print("[SMS2Desktop] pip 安装失败。")
        return 3

    if not install_requirements():
        print("[SMS2Desktop] requirements.txt 安装失败。")
        return 4

    if not has_tkinter() and not install_macos_tkinter():
        if sys.platform == "win32":
            print(
                "[SMS2Desktop] Windows 请重新安装 python.org 的 Python 3，"
                "并确保安装了 Tcl/Tk。"
            )
        else:
            print(
                "[SMS2Desktop] macOS 请安装 Homebrew，并重新运行安装器；"
                "或手动安装对应版本的 python-tk。"
            )
        return 5

    print("[SMS2Desktop] 安装检查完成，可以启动 SMS2Desktop。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
