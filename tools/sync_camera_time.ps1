# Sync TP-LINK camera clock over ONVIF (WS-Security digest).
# IP source: go2rtc.yaml, fallback: camera UDP broadcast on port 5001.
param(
    [string]$CameraIp = ''
)

$ErrorActionPreference = 'SilentlyContinue'
# 摄像头在链路本地网段，禁止走系统代理（Clash 等），否则请求会被代理拦截返回 502
[System.Net.WebRequest]::DefaultWebProxy = $null
$yaml = Join-Path $PSScriptRoot 'go2rtc\go2rtc.yaml'
$log = Join-Path $PSScriptRoot 'sync_camera_time.log'
$user = 'admin'
$pass = 'abc123456'

function Write-Log([string]$msg) {
    $line = "{0} {1}" -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Test-Rtsp([string]$ip) {
    $c = New-Object System.Net.Sockets.TcpClient
    try {
        if (-not $c.ConnectAsync($ip, 554).Wait(2000)) { return $false }
        return $c.Connected
    } catch { return $false } finally { $c.Close() }
}

function Find-ByUdp {
    try {
        $udp = New-Object System.Net.Sockets.UdpClient 5001
        $udp.Client.ReceiveTimeout = 6000
        $remote = New-Object System.Net.IPEndPoint([System.Net.IPAddress]::Any, 0)
        $udp.Receive([ref]$remote) | Out-Null
        $udp.Close()
        if ($remote.Address -and $remote.Address.ToString() -like '169.254.*') { return $remote.Address.ToString() }
    } catch { }
    return ''
}

function Sync-CameraTime([string]$ip) {
    $nonceBytes = New-Object byte[] 16
    (New-Object System.Random).NextBytes($nonceBytes)
    $nonceB64 = [Convert]::ToBase64String($nonceBytes)
    $created = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ")

    $ms = New-Object System.IO.MemoryStream
    $ms.Write($nonceBytes, 0, $nonceBytes.Length)
    $createdBytes = [Text.Encoding]::UTF8.GetBytes($created)
    $ms.Write($createdBytes, 0, $createdBytes.Length)
    $passBytes = [Text.Encoding]::UTF8.GetBytes($pass)
    $ms.Write($passBytes, 0, $passBytes.Length)
    $digest = [Convert]::ToBase64String([System.Security.Cryptography.SHA1]::Create().ComputeHash($ms.ToArray()))
    $ms.Dispose()

    $utc = [DateTime]::UtcNow
    $xml = @"
<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">
  <s:Header>
    <Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">
      <UsernameToken>
        <Username>$user</Username>
        <Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">$digest</Password>
        <Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">$nonceB64</Nonce>
        <Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">$created</Created>
      </UsernameToken>
    </Security>
  </s:Header>
  <s:Body>
    <SetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl">
      <DateTimeType>Manual</DateTimeType>
      <DaylightSavings>false</DaylightSavings>
      <TimeZone><TZ xmlns="http://www.onvif.org/ver10/schema">CST-8</TZ></TimeZone>
      <UTCDateTime>
        <Time xmlns="http://www.onvif.org/ver10/schema"><Hour>$($utc.Hour)</Hour><Minute>$($utc.Minute)</Minute><Second>$($utc.Second)</Second></Time>
        <Date xmlns="http://www.onvif.org/ver10/schema"><Year>$($utc.Year)</Year><Month>$($utc.Month)</Month><Day>$($utc.Day)</Day></Date>
      </UTCDateTime>
    </SetSystemDateAndTime>
  </s:Body>
</s:Envelope>
"@
    $resp = Invoke-WebRequest -Uri "http://$ip/onvif/device_service" -Method Post `
        -ContentType 'application/soap+xml; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($xml)) `
        -TimeoutSec 8 -UseBasicParsing
    return $resp.StatusCode
}

$ip = $CameraIp
if (-not $ip) {
    $parsed = (Select-String -Path $yaml -Pattern 'rtsp://[^@]*@(\d+\.\d+\.\d+\.\d+)' -AllMatches).Matches
    if ($parsed.Count -gt 0) { $ip = $parsed[0].Groups[1].Value }
}
if (-not $ip -or -not (Test-Rtsp $ip)) {
    $found = Find-ByUdp
    if ($found) { $ip = $found }
}
if (-not $ip -or -not (Test-Rtsp $ip)) {
    Write-Log "FAIL camera not reachable, configured=$ip"
    exit 1
}

try {
    $code = Sync-CameraTime $ip
    Write-Log "OK ip=$ip http=$code synced=$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    exit 0
} catch {
    Write-Log "FAIL ip=$ip sync error: $($_.Exception.Message)"
    exit 1
}
