#!/bin/bash
# Inksolk 桌面版一键安装脚本
#
# 用法（无需克隆仓库）：
#   curl -fL https://raw.githubusercontent.com/ayoblock/gscratchpad/main/install.sh | bash
#
# 行为：
#   1. 从 GitHub Releases 解析最新桌面版（DEB 资产）
#   2. 检查并补齐 APT 依赖
#   3. 下载 DEB 并用 apt 安装（自动处理依赖关系）
#
# 可选：GSCRATCHPAD_DEB_URL=<直链> 指定安装某个特定版本。
set -euo pipefail

REPO="ayoblock/gscratchpad"
DEB_URL="${GSCRATCHPAD_DEB_URL:-}"

if ! command -v curl >/dev/null 2>&1; then
    echo "错误：需要 curl，请先安装（sudo apt install curl）" >&2
    exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
    echo "错误：本脚本仅支持 DEB 系发行版（Ubuntu / Debian）。" >&2
    echo "其它发行版请从 Releases 页面获取源码或产物：https://github.com/${REPO}/releases" >&2
    exit 1
fi

if [ "$(id -u)" -ne 0 ] && ! command -v sudo >/dev/null 2>&1; then
    echo "错误：需要 root 权限安装，且未找到 sudo。" >&2
    exit 1
fi
if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

# ---------- 1. 解析最新桌面版 DEB 直链 ----------
if [ -z "$DEB_URL" ]; then
    echo "==> 查询最新桌面版..."
    DEB_URL="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases?per_page=100" \
        | grep -o '"browser_download_url": *"[^"]*/gscratchpad_[^"]*_all\.deb"' \
        | head -1 | sed 's/.*"\(https[^"]*\)"/\1/')" || true
    if [ -z "${DEB_URL:-}" ]; then
        echo "错误：未能从 GitHub Releases 解析到桌面版 DEB，请到 https://github.com/${REPO}/releases 手动下载。" >&2
        exit 1
    fi
fi
DEB_NAME="$(basename "$DEB_URL")"
echo "==> 目标版本：${DEB_NAME}"

# ---------- 2. 下载 ----------
TMPDIR_DL="$(mktemp -d /tmp/gscratchpad-install.XXXXXX)"
trap 'rm -rf "$TMPDIR_DL"' EXIT
echo "==> 下载中..."
curl -fL --progress-bar "$DEB_URL" -o "${TMPDIR_DL}/${DEB_NAME}"

# ---------- 3. 依赖 ----------
DEPS=(
    python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1
    gir1.2-gtksource-5 gir1.2-webkit-6.0 gir1.2-javascriptcoregtk-6.0
    python3-pygments fonts-noto-cjk
)
echo "==> 检查依赖（Ubuntu 26.04 LTS）"
MISSING=()
for dep in "${DEPS[@]}"; do
    if ! dpkg -s "$dep" >/dev/null 2>&1; then
        MISSING+=("$dep")
    fi
done
if [ "${#MISSING[@]}" -gt 0 ]; then
    echo "==> 缺少依赖：${MISSING[*]}"
    $SUDO apt-get update
    $SUDO apt-get install -y "${MISSING[@]}"
else
    echo "==> 依赖已全部就绪"
fi

# ---------- 4. 安装 ----------
echo "==> 安装 ${DEB_NAME}"
$SUDO apt-get install -y "${TMPDIR_DL}/${DEB_NAME}"

$SUDO update-desktop-database >/dev/null 2>&1 || true
$SUDO gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

echo "==> 安装完成。可从应用菜单启动 Inksolk，或执行：gscratchpad"
