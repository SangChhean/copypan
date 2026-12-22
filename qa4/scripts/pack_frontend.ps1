# 本机：构建 qa4 前端并打成 zip，供服务器 server_update.sh --frontend 使用
# 用法（在 G:\copypan 下）：powershell -ExecutionPolicy Bypass -File qa4\scripts\pack_frontend.ps1
$ErrorActionPreference = 'Stop'
$front = Join-Path $PSScriptRoot '..\frontend'
Push-Location $front
try {
  npm run build
  if ($LASTEXITCODE -ne 0) { throw 'npm run build 失败' }
  $zip = Join-Path $front 'qa4_dist.zip'
  if (Test-Path $zip) { Remove-Item $zip }
  # 用 Windows 自带的 tar 打 zip（路径用 /，Linux 解压不出错；Compress-Archive 在 PS 5.1 会写成 \）
  tar.exe -a -c -f $zip -C (Join-Path $front 'dist') .
  if ($LASTEXITCODE -ne 0) { throw '打包失败' }
  Write-Host "已生成 $zip" -ForegroundColor Green
  Write-Host '上传到服务器 /opt/qa4_transfer/ 后，在服务器上运行：'
  Write-Host '  bash /opt/qa4_repo/qa4/scripts/server_update.sh --frontend /opt/qa4_transfer/qa4_dist.zip'
} finally { Pop-Location }
