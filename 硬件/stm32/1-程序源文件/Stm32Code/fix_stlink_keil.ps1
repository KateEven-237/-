<#
  fix_stlink_keil.ps1
  修复 Keil uVision 5.30 报 "No ST-LINK detected" / "Target DLL has been cancelled"
  原因：工程 template.uvoptx 中的 ST-Link 参数带有 -HNlocalhost -HP7184，
        即强制走 ST-Link Server 共享通道；但本机 stlink-server 未安装/未运行，
        于是 Keil 永远找不到调试器。
  用法：先完全关闭 Keil，再右键“使用 PowerShell 运行”，或：
        pwsh -File .\fix_stlink_keil.ps1
#>

$ErrorActionPreference = 'Stop'
$uvoptx = Join-Path $PSScriptRoot 'Project\template.uvoptx'

if (-not (Test-Path $uvoptx)) { throw "找不到 $uvoptx" }

# 1. Keil 运行时改动会被覆盖，必须先退出
$keil = Get-Process UV4 -ErrorAction SilentlyContinue
if ($keil) {
    Write-Host "[!] Keil 正在运行 (PID $($keil.Id))。" -ForegroundColor Yellow
    Write-Host "    请先保存并完全关闭 Keil，然后重新运行本脚本。" -ForegroundColor Yellow
    Write-Host "    (Keil 退出时会用内存中的旧配置覆写 uvoptx，现在改无效)" -ForegroundColor Yellow
    exit 1
}

# 2. 备份
$bak = "$uvoptx.bak_$(Get-Date -Format yyyyMMdd_HHmmss)"
Copy-Item $uvoptx $bak -Force
Write-Host "[+] 已备份: $bak"

# 3. 修复
$t = Get-Content $uvoptx -Raw
$orig = $t

# 3.1 去掉 ST-Link Server 共享通道
$t = $t -replace '\-I0 -HNlocalhost -HP7184 -P1', '-I0 -P1'
$t = $t -replace '\-HN\S*\s*', ''
$t = $t -replace '\-HP\d+\s*', ''

# 3.2 SWD 时钟 36MHz -> 1.8MHz（ST-Link V2 + 杜邦线更稳）
$t = $t -replace '-TC36000000', '-TC1800000'
$t = $t -replace '-TT36000000', '-TT1800000'

if ($t -ne $orig) {
    Set-Content -Path $uvoptx -Value $t -NoNewline -Encoding UTF8
    Write-Host "[+] 已修复 ST-Link 参数：" -ForegroundColor Green
    Write-Host "    - 移除 -HNlocalhost -HP7184 (ST-Link Server 共享通道)"
    Write-Host "    - Max Clock 36MHz -> 1.8MHz"
} else {
    Write-Host "[=] 参数已是干净状态，无需修改。" -ForegroundColor Cyan
}

# 4. 回显结果
Write-Host "`n当前 ST-Link 调试参数:"
Select-String -Path $uvoptx -Pattern '<Name>-U# ' |
    ForEach-Object { $_.Line.Trim() }

Write-Host "`n[下一步] 重新打开 Keil -> Options for Target -> Debug -> Settings" -ForegroundColor Green
Write-Host "         应能看到 ST-LINK SN 37FF71064E57343606A91B43 / FW V2J47S7"
Write-Host "         若仍为空，把 Max Clock 选 1.8MHz、Connect 选 Normal，再点 Load 下载。"
