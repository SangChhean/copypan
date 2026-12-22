#!/usr/bin/env bash
# qa4 服务器一键更新：拉取 qa4-v4-build → 依赖有变才重装 → 重启 back-qa4 → 自检。
# 用法（在服务器上，用平时的账号，不要整条加 sudo；需要时脚本自己调用 sudo）：
#   bash /opt/qa4_repo/qa4/scripts/server_update.sh                 # 只更新后端
#   bash /opt/qa4_repo/qa4/scripts/server_update.sh --frontend /opt/qa4_transfer/qa4_dist.zip
#                                                                    # 同时换前端（本机 npm run build 后把 dist 打成 zip 上传）
# 出错即停；不改 /opt/pansearch、旧站服务与任何 qa4 以外的东西。

set -euo pipefail

REPO=/opt/qa4_repo
BRANCH=qa4-v4-build
VENV=/opt/qa4_venv
SERVICE=back-qa4
PORT=8030
FRONT_DIR=/opt/qa4_frontend/dist
REQ=qa4/backend/requirements.txt

# git pull 会改写本脚本；先复制到临时位置再执行，避免执行到一半文件被换掉
if [[ "${QA4_UPDATE_COPY:-}" != "1" ]]; then
  tmp=$(mktemp /tmp/qa4_update.XXXXXX.sh)
  cp "$0" "$tmp"
  QA4_UPDATE_COPY=1 exec bash "$tmp" "$@"
fi

say()  { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m✔ %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

FRONT_ZIP=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --frontend) FRONT_ZIP="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) fail "不认识的参数：$1" ;;
  esac
done
if [[ -n "$FRONT_ZIP" && ! -f "$FRONT_ZIP" ]]; then fail "找不到前端压缩包：$FRONT_ZIP"; fi
if [[ -n "$FRONT_ZIP" ]]; then
  for t in unzip rsync; do command -v "$t" >/dev/null || fail "服务器缺少 $t（sudo apt install $t）"; done
fi

cd "$REPO" || fail "找不到 $REPO"

say "1/5 检查仓库"
cur=$(git branch --show-current)
[[ "$cur" == "$BRANCH" ]] || fail "当前分支是 $cur，不是 $BRANCH；请先手动处理"
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  git status --short --untracked-files=no
  fail "仓库里有未提交的改动（见上）；请先处理，脚本不会覆盖"
fi
OLD=$(git rev-parse --short HEAD)
ok "分支 $BRANCH，当前 $OLD，工作区干净"

say "2/5 拉取代码"
git pull --ff-only origin "$BRANCH"
NEW=$(git rev-parse --short HEAD)
if [[ "$OLD" == "$NEW" ]]; then
  ok "已是最新（$NEW）"
else
  ok "$OLD → $NEW"
  git log --oneline "$OLD..$NEW" | sed 's/^/   /'
fi

say "3/5 Python 依赖"
if [[ "$OLD" != "$NEW" ]] && ! git diff --quiet "$OLD" "$NEW" -- "$REQ"; then
  echo "requirements.txt 有变动，重新安装："
  git diff "$OLD" "$NEW" -- "$REQ" | grep '^[+-][^+-]' | sed 's/^/   /' || true
  sudo "$VENV/bin/pip" install -q -r "$REPO/$REQ"
  ok "依赖已更新"
else
  ok "依赖没有变动，跳过"
fi

say "4/5 重启 $SERVICE"
sudo systemctl restart "$SERVICE"
up=""
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then up=1; break; fi
  sleep 1
done
if [[ -z "$up" ]]; then
  sudo journalctl -u "$SERVICE" -n 40 --no-pager || true
  echo
  [[ "$OLD" != "$NEW" ]] && echo "回到上一版：cd $REPO && git reset --hard $OLD && sudo systemctl restart $SERVICE"
  fail "$SERVICE 30 秒内没有起来（日志见上）"
fi
ok "healthz 正常（约 ${i} 秒）"
code=$(curl -sS -o /tmp/qa4_readyz.json -w '%{http_code}' "http://127.0.0.1:$PORT/readyz" || true)
if [[ "$code" == "200" ]]; then
  ok "readyz $code：$(head -c 300 /tmp/qa4_readyz.json)"
else
  echo "readyz 返回 $code：$(head -c 600 /tmp/qa4_readyz.json 2>/dev/null)"
  echo "（ES、图谱或 Redis 有一项没就绪；后台已在运行，请看上面的内容）"
fi

say "5/5 前端"
if [[ -n "$FRONT_ZIP" ]]; then
  work=$(mktemp -d /tmp/qa4_front.XXXXXX)
  unzip -q "$FRONT_ZIP" -d "$work"
  src="$work"
  [[ -f "$src/index.html" ]] || src="$work/dist"
  [[ -f "$src/index.html" ]] || fail "压缩包里找不到 index.html（应是 dist 里的内容或整个 dist 文件夹）"
  if [[ -d "$FRONT_DIR" ]]; then
    bak="${FRONT_DIR}_bak_$(date +%Y%m%d_%H%M%S)"
    sudo cp -a "$FRONT_DIR" "$bak"
    echo "旧前端备份到 $bak"
  fi
  sudo mkdir -p "$FRONT_DIR"
  sudo rsync -a --delete "$src/" "$FRONT_DIR/"
  rm -rf "$work"
  ok "前端已换成 $FRONT_ZIP 里的版本"
else
  ok "没有指定 --frontend，前端不动"
fi

say "完成：后端 $NEW"
if [[ "$OLD" != "$NEW" ]]; then
  echo "出问题要回到上一版：cd $REPO && git reset --hard $OLD && sudo systemctl restart $SERVICE"
fi
