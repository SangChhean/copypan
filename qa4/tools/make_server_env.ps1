#Requires -Version 5.1
<#
.SYNOPSIS
  从本机 qa4/backend/.env 按白名单抽取 API 密钥类变量，并生成服务器非密钥 env 模板。
.NOTES
  由 Srey 本机手动运行。不打印任何密钥值。
  ES/Neo4j/JWT/管理口令/Redis URL/QA4_DEV_AUTOLOGIN/QA4_DEBUG_TRACE 绝不写入密钥文件。
  白名单依据 notes/stage7_backend_deploy_steps.md 密钥清单中的「API 密钥类」。
.PARAMETER EnvFile
  源 .env 路径；默认 qa4/backend/.env
.PARAMETER OutDir
  输出目录；默认 G:\PanAI4.0专用\qa4_transfer
#>
[CmdletBinding()]
param(
  [string]$EnvFile = "",
  [string]$OutDir = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# qa4/tools -> qa4
$Qa4Root = Split-Path -Parent $PSScriptRoot
if (-not $EnvFile) {
  $EnvFile = Join-Path $Qa4Root "backend\.env"
}
if (-not $OutDir) {
  $OutDir = "G:\PanAI4.0专用\qa4_transfer"
}
$OutKeys = Join-Path $OutDir "qa4_server_env_keys.env"
$OutNon = Join-Path $OutDir "qa4_server_env_nonsecret.env"

# API 密钥类白名单（仅这些可从 .env 拷贝到 keys 文件）
$KeyWhitelist = @(
  "CLAUDE_API_KEY",
  "QA4_ANTHROPIC_API_KEY",
  "OPENROUTER_API_KEY",
  "QA4_EMBED_API_KEY",
  "QA4_RERANK_API_KEY",
  "GEMINI_API_KEY",
  "QA4_GEMINI_API_KEY",
  "MINIMAX_API_KEY",
  "QA4_MINIMAX_API_KEY",
  "MINIMAX_GROUP_ID",
  "QA4_MINIMAX_GROUP_ID",
  "OPENAI_API_KEY",
  "QA4_OPENAI_API_KEY"
)

# 绝对禁止进入 keys 文件
$KeysDeny = @(
  "QA4_ES_PASSWORD",
  "QA4_NEO4J_PASSWORD",
  "QA4_JWT_SECRET",
  "QA4_ADMIN_TOKEN",
  "QA4_REDIS_URL",
  "QA4_DEV_AUTOLOGIN",
  "QA4_DEBUG_TRACE",
  "REDIS_PASSWORD"
)

function Get-DotEnvMap {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Path
  )
  if (-not (Test-Path -LiteralPath $Path)) {
    throw "找不到 .env：$Path"
  }
  $map = @{}
  $lines = Get-Content -LiteralPath $Path -Encoding UTF8
  foreach ($raw in $lines) {
    $line = $raw.Trim()
    if (-not $line -or $line.StartsWith("#")) { continue }
    $eq = $line.IndexOf("=")
    if ($eq -lt 1) { continue }
    $k = $line.Substring(0, $eq).Trim()
    $v = $line.Substring($eq + 1).Trim()
    if ($v.Length -ge 2) {
      $q0 = $v[0]
      $q1 = $v[$v.Length - 1]
      if (($q0 -eq [char]34 -and $q1 -eq [char]34) -or ($q0 -eq [char]39 -and $q1 -eq [char]39)) {
        $v = $v.Substring(1, $v.Length - 2)
      }
    }
    if ($k) { $map[$k] = $v }
  }
  return $map
}

function Write-EnvFileUtf8Bom {
  param(
    [Parameter(Mandatory = $true)]
    [string]$Path,
    [Parameter(Mandatory = $true)]
    [AllowEmptyString()]
    [AllowEmptyCollection()]
    [string[]]$Lines
  )
  $utf8Bom = New-Object System.Text.UTF8Encoding $true
  # WriteAllLines 接受 string[]；空行（""）须保留
  [System.IO.File]::WriteAllLines($Path, $Lines, $utf8Bom)
}

if (-not (Test-Path -LiteralPath $OutDir)) {
  New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
}

$envMap = Get-DotEnvMap -Path $EnvFile

# ---- keys 文件 ----
$keyLines = New-Object System.Collections.Generic.List[string]
[void]$keyLines.Add("# qa4_server_env_keys.env — 仅 API 密钥类；由 make_server_env.ps1 生成")
[void]$keyLines.Add("# 禁止含 ES/Neo4j/JWT/管理口令/Redis URL/DEV_AUTOLOGIN/DEBUG_TRACE")
[void]$keyLines.Add("")

$writtenKeys = New-Object System.Collections.Generic.List[string]
$missingKeys = New-Object System.Collections.Generic.List[string]

foreach ($name in $KeyWhitelist) {
  if ($KeysDeny -contains $name) { continue }
  $has = $envMap.ContainsKey($name)
  if ($has) {
    $val = [string]$envMap[$name]
    $trim = $val.Trim()
    if ($trim -ne "" -and $trim -ne "__FILL_ME__") {
      [void]$keyLines.Add(("{0}={1}" -f $name, $val))
      [void]$writtenKeys.Add($name)
      continue
    }
  }
  [void]$missingKeys.Add($name)
}
Write-EnvFileUtf8Bom -Path $OutKeys -Lines $keyLines.ToArray()

# ---- nonsecret：服务器约定值；不含四项手填密钥 ----
$nonLines = @(
  "# qa4_server_env_nonsecret.env — 无密钥；由 make_server_env.ps1 生成",
  "# 勿写入：QA4_ES_PASSWORD QA4_NEO4J_PASSWORD QA4_JWT_SECRET QA4_ADMIN_TOKEN",
  "# 勿写入：QA4_DEV_AUTOLOGIN QA4_DEBUG_TRACE",
  "# 应用日志由 systemd 写入 /opt/qa4_logs（无对应 QA4_* 环境变量）",
  "",
  "QA4_ENV_FILE=/etc/qa4/qa4.env",
  "QA4_PORT=8030",
  "QA4_BIND_HOST=127.0.0.1",
  "QA4_LLM_MODE=live",
  "QA4_RETRIEVAL_MODE=live",
  "QA4_PROMPT_CHANNEL=stable",
  "QA4_FAKE_LLM=0",
  "QA4_LLM_STRICT_MODEL=0",
  "QA4_DAILY_LIMIT_DEFAULT=30",
  "QA4_JWT_EXPIRE_DAYS=7",
  "QA4_TZ=UTC",
  "QA4_RATE_LIMIT_PER_MINUTE=15",
  "QA4_ES_VERIFY=1",
  "QA4_REDIS_PREFIX=qa4:",
  "",
  "QA4_DATA_DIR=/opt/qa4_repo/qa4/data",
  "QA4_LOOKUP_DIR=/opt/qa4_repo/qa4/data/lookups",
  "QA4_READING_JSON_DIR=/opt/qa4_repo/qa4/data/reading_json",
  "QA4_READING_SUPPLEMENT_DIR=/opt/qa4_repo/qa4/data/reading_json_supplement",
  "QA4_MAP_NOTE_JSON_DIR=/opt/qa4_repo/qa4/data/map_note_json",
  "QA4_HYMN_CATALOG_JSON=/opt/qa4_repo/qa4/data/hymns/chunks_hymns.json",
  "QA4_GRAPH_ANNOTATIONS_DIR=/opt/qa4_repo/qa4/data/graph_annotations",
  "QA4_LIFE_HTML_DIR=/opt/qa4_repo/qa4/data/zhi_shi_html/read_life_v2",
  "",
  "QA4_ES_URL=http://127.0.0.1:9202",
  "QA4_ES_USER=elastic",
  "QA4_NEO4J_URI=bolt://127.0.0.1:7689",
  "QA4_NEO4J_USER=neo4j",
  "QA4_REDIS_URL=redis://127.0.0.1:6381/0",
  "",
  "QA4_EMBED_MODEL=qwen/qwen3-embedding-8b",
  "QA4_RERANK_MODEL=jina-reranker-v3",
  "# QA4_EMBED_BASE_URL=  # 非密钥 URL，由运维按现网网关补全（本脚本不从 .env 拷贝）",
  "# QA4_RERANK_BASE_URL=  # 同上"
)
Write-EnvFileUtf8Bom -Path $OutNon -Lines $nonLines

# ---- 屏幕报告：路径、名字与长度（不打印值）----
Write-Host ("OUT_KEYS={0}" -f $OutKeys)
Write-Host ("OUT_NONSECRET={0}" -f $OutNon)
Write-Host "--- keys (name len) ---"
foreach ($name in $writtenKeys) {
  $len = ([string]$envMap[$name]).Length
  Write-Host ("{0} {1}" -f $name, $len)
}
Write-Host "--- keys missing (whitelist, empty or absent) ---"
if ($missingKeys.Count -eq 0) {
  Write-Host "(none)"
} else {
  foreach ($name in $missingKeys) { Write-Host $name }
}
Write-Host "--- nonsecret (name len) ---"
foreach ($line in $nonLines) {
  $t = $line.Trim()
  if (-not $t -or $t.StartsWith("#")) { continue }
  $eq = $t.IndexOf("=")
  if ($eq -lt 1) { continue }
  $k = $t.Substring(0, $eq)
  $v = $t.Substring($eq + 1)
  Write-Host ("{0} {1}" -f $k, $v.Length)
}
