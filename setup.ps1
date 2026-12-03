<#
  LanDrop 首次配置 —— 建本地账号、开通 SMB 共享、放行防火墙、网络改专用

  用法（在“以管理员身份运行”的 PowerShell 里）：
      .\setup.ps1 -User lan -Password 你的密码

  可选参数：
      -Root    共享目录，默认 <脚本所在目录>\shared
      -Share   共享名，默认 LanDrop
      -Port    网页端口，默认 8080
#>
param(
    [string]$Root = "",
    [string]$Share = "LanDrop",
    [Parameter(Mandatory = $true)][string]$User,
    [Parameter(Mandatory = $true)][string]$Password,
    [int]$Port = 8080
)

$ErrorActionPreference = 'Stop'
if (-not $Root) { $Root = Join-Path $PSScriptRoot 'shared' }
$log = Join-Path $PSScriptRoot 'setup.log'
function W($m) { $m | Out-File $log -Append -Encoding UTF8 }

"=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File $log -Encoding UTF8
Write-Host ""
Write-Host "  LanDrop 配置" -ForegroundColor Cyan
Write-Host "  共享目录：$Root"
Write-Host "  共享名称：$Share"
Write-Host "  访问账号：$User"
Write-Host "  网页端口：$Port"
Write-Host ""

try {
    # 0. 共享目录
    if (-not (Test-Path -LiteralPath $Root)) {
        New-Item -ItemType Directory -Path $Root -Force | Out-Null
        W "dir: created $Root"
    }
    $inbox = Join-Path $Root '_inbox'
    if (-not (Test-Path -LiteralPath $inbox)) {
        New-Item -ItemType Directory -Path $inbox -Force | Out-Null
        W 'dir: created _inbox'
    }

    # 1. 本地账号
    $secure = ConvertTo-SecureString $Password -AsPlainText -Force
    $u = Get-LocalUser -Name $User -ErrorAction SilentlyContinue
    if (-not $u) {
        New-LocalUser -Name $User -Password $secure -PasswordNeverExpires -AccountNeverExpires -Description 'LanDrop' | Out-Null
        W 'user: created'
    } else {
        Set-LocalUser -Name $User -Password $secure
        W 'user: password reset'
    }
    Enable-LocalUser -Name $User
    W 'user: enabled'

    # 2. NTFS 权限
    & icacls $Root /grant "${User}:(OI)(CI)M" | Out-Null
    W 'icacls: ok'

    # 3. SMB 共享
    if (Get-SmbShare -Name $Share -ErrorAction SilentlyContinue) {
        Grant-SmbShareAccess -Name $Share -AccountName $User -AccessRight Change -Force -Confirm:$false | Out-Null
        W 'share: existed, access granted'
    } else {
        New-SmbShare -Name $Share -Path $Root -ChangeAccess $User -Description 'LanDrop' | Out-Null
        W 'share: created'
    }

    # 4. 防火墙：SMB 入站
    Get-NetFirewallRule -Direction Inbound -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like '*SMB-In*' } |
        Enable-NetFirewallRule -ErrorAction SilentlyContinue
    W 'firewall: smb enabled'

    # 5. 防火墙：网页端口兜底规则
    $ruleName = "LanDrop $Port"
    if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null
    }
    W 'firewall: web port ok'

    # 6. 网络类型 → 专用
    Get-NetConnectionProfile | Set-NetConnectionProfile -NetworkCategory Private -ErrorAction SilentlyContinue
    W 'network: private'

    # 7. 摘要
    (Get-SmbShare -Name $Share | Select-Object Name, Path, ScopeName | Format-List | Out-String) | ForEach-Object { W $_ }
    W 'DONE-OK'

    Write-Host ""
    Write-Host "  配置完成。" -ForegroundColor Green
    Write-Host "  下一步：双击 launch.bat 打开控制台，把网页服务启起来。" -ForegroundColor Green
    Write-Host ""
    Write-Host "  访问方式（把尖括号换成实际值）：" -ForegroundColor Cyan
    Write-Host "    网页：http://<本机IP>:$Port/"
    Write-Host "    共享：\\<计算机名>\$Share"
    Write-Host "    账号：$User"
    Write-Host ""
} catch {
    W "ERROR: $($_.Exception.Message)"
    Write-Host ""
    Write-Host "  失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  详细记录见 setup.log" -ForegroundColor Yellow
    exit 1
}
