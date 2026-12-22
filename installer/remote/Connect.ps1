#requires -Version 5.1
# Orbit's optional, interactive Tailscale Serve setup. No access keys are read here.
function Confirm-OrbitStep([string] $Label) {
    return (Read-Host "$Label [y/N]") -match '^(y|yes|예|네)$'
}

function Test-OrbitReady {
    $reply = $null
    try {
        $req = [System.Net.WebRequest]::Create('http://127.0.0.1:7843/api/health')
        $req.Proxy = $null
        $req.AllowAutoRedirect = $false
        $req.Timeout = 3000
        $req.ReadWriteTimeout = 3000
        $reply = $req.GetResponse()
        if ([int]$reply.StatusCode -ne 200) { return $false }
        $reader = New-Object System.IO.StreamReader($reply.GetResponseStream())
        try {
            $health = ConvertFrom-Json -InputObject $reader.ReadToEnd()
            return $health.app -eq 'Orbit' -and $health.ok -eq $true
        } finally { $reader.Dispose() }
    } catch { return $false }
    finally { if ($reply) { $reply.Close() } }
}

function Find-OrbitTailscale {
    foreach ($root in @($env:ProgramW6432, $env:ProgramFiles)) {
        if ($root) {
            $file = Join-Path $root 'Tailscale\tailscale.exe'
            if (Test-Path -LiteralPath $file -PathType Leaf) { return $file }
        }
    }
    return $null
}

function Read-OrbitStatus([string] $Exe, [switch] $Serve) {
    $arguments = @('status', '--json')
    if ($Serve) { $arguments = @('serve') + $arguments }
    $raw = (& $Exe @arguments 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Tailscale 상태 확인 실패 · Windows 앱 로그인·연결 및 관리자 권한 확인' }
    if ($Serve -and $raw -ceq 'null') { return [pscustomobject]@{} }
    if (-not $raw.StartsWith('{')) { throw 'Tailscale JSON 응답 오류 · 기존 설정 유지' }
    return ConvertFrom-Json -InputObject $raw -ErrorAction Stop
}

function Get-OrbitDnsName($Status) {
    if ($Status.BackendState -ne 'Running' -or $Status.Self.Online -ne $true) { return '' }
    $dns = ([string]$Status.Self.DNSName).TrimEnd('.')
    if ($dns -notmatch '^[a-z0-9-]+(\.[a-z0-9-]+)+\.ts\.net$') { return '' }
    return $dns
}

function Get-OrbitRoute($Config, [string] $DnsName) {
    # Check both persisted routes and active foreground sessions on this node.
    # Named Tailscale Services have their own IPs. Leave them and other ports intact.
    foreach ($session in $Config.Foreground.PSObject.Properties) {
        if ((Get-OrbitRoute $session.Value $DnsName) -ne 'Free') { return 'Busy' }
    }
    foreach ($entry in $Config.AllowFunnel.PSObject.Properties) {
        if ($entry.Name -match ':443$' -and $entry.Value) { return 'Public' }
    }
    $routes = @($Config.Web.PSObject.Properties | Where-Object { $_.Name -match ':443$' })
    $listener = $Config.TCP.'443'
    if (-not $listener -and $routes.Count -eq 0) { return 'Free' }
    if ($listener.HTTPS -eq $true -and $routes.Count -eq 1 -and $routes[0].Name -eq ($DnsName + ':443')) {
        $handlers = $routes[0].Value.Handlers
        if (@($handlers.PSObject.Properties).Count -eq 1 -and
            $handlers.'/'.Proxy -in @('http://127.0.0.1:7843', 'http://127.0.0.1:7843/')) {
            return 'Orbit'
        }
    }
    return 'Busy'
}

function Test-OrbitListenerConflict($Status) {
    $localIPs = @('0.0.0.0', '::') + @($Status.TailscaleIPs)
    $network = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
    foreach ($listener in $network.GetActiveTcpListeners()) {
        if ($listener.Port -eq 443 -and $listener.Address.ToString() -in $localIPs) { return $true }
    }
    return $false
}

function Show-OrbitRemoteGuide([string] $DnsName) {
    $url = 'https://' + $DnsName
    Write-Host ''
    Write-Host 'Orbit · 비공개 HTTPS 주소' -ForegroundColor Green
    Write-Host $url -ForegroundColor Cyan
    if (Confirm-OrbitStep 'HTTPS 주소만 클립보드에 복사') { Set-Clipboard -Value $url }
    Write-Host '메인 PC · Orbit 허브와 Tailscale 연결 유지'
    Write-Host '휴대폰·태블릿·추가 PC · Tailscale 설치 → 같은 개인 Gmail 로그인 → 연결'
    Write-Host '메인 PC의 Orbit 앱 → 연결 설정 → 계산 노드 → 원격 접속'
    Write-Host '  휴대폰·태블릿에서 위 HTTPS 주소 접속 → 기기 이름 입력'
    Write-Host '  허브의 계산 노드 → 코드 발급 → 휴대폰·태블릿에서 2분 내 8자리 코드 입력'
    Write-Host '  워커 키 복사 → 추가 계산 PC의 Installer.cmd 실행 → HTTPS 주소 및 워커 키 입력'
    Write-Host '키 보관 · 본인 기기 전용 · 주소·공개 메시지에 키 삽입 금지'
    Write-Host '홈 화면 설치(PWA)'
    Write-Host '  iPhone·iPad · Safari → 공유 → 홈 화면에 추가 → 웹 앱으로 열기 → 추가'
    Write-Host '  Android · Chrome → ⋮ → 홈 화면에 추가 → 설치'
    Write-Host '  홈 화면 앱 재인증 시 새 코드 발급 · 분실 시 계산 노드에서 해당 기기 해제'
}

function Start-OrbitRemoteSetup {
    $ErrorActionPreference = 'Stop'
    Write-Host 'Orbit · 메인 PC 원격 접속 설정' -ForegroundColor Cyan
    Write-Host 'Tailscale Personal 무료 플랜 · 개인 비상업적 용도 전용'
    Write-Host '전체 기기 동일 개인 Gmail 계정 · 회사·학교·사용자 도메인 및 유료 체험 제외'
    Write-Host '설정 변경 전 단계별 동의 · Enter 기본값 N'
    if (-not (Confirm-OrbitStep '로컬 Orbit 허브 및 Tailscale 상태 확인')) { return }
    while (-not (Test-OrbitReady)) {
        Write-Host 'Orbit 허브 응답 없음 · 메인 PC의 Orbit 실행 필요'
        if (-not (Confirm-OrbitStep '허브 실행 후 다시 확인')) { return }
    }
    Write-Host 'Orbit 인증용 포트 7843 · 정상'
    $exe = Find-OrbitTailscale
    if (-not $exe) {
        Write-Host 'Windows용 Tailscale 필요 · https://tailscale.com/download/windows'
        if (Confirm-OrbitStep '공식 다운로드 페이지 열기') {
            Start-Process -FilePath 'https://tailscale.com/download/windows' -WindowStyle Normal
        }
        while (-not $exe) {
            Write-Host 'Windows 기본 위치 설치 → 작업 표시줄 Tailscale → 개인 Gmail 로그인 → 연결'
            if (-not (Confirm-OrbitStep '설치·로그인 완료 후 다시 확인')) { return }
            $exe = Find-OrbitTailscale
        }
    }
    do {
        try { $status = Read-OrbitStatus $exe } catch { $status = $null }
        $dnsName = Get-OrbitDnsName $status
        if (-not $dnsName) {
            Write-Host 'Tailscale 연결 확인 필요 · Windows 작업 표시줄 → Tailscale → 로그인·연결'
            if (-not (Confirm-OrbitStep '연결 후 다시 확인')) { return }
        }
    } until ($dnsName)
    Write-Host "Tailscale 연결 · $dnsName"
    $route = Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dnsName
    if ($route -eq 'Orbit') {
        Write-Host '기존 Orbit Serve 설정 유지'
        Show-OrbitRemoteGuide $dnsName
        return
    }
    if ($route -ne 'Free' -or (Test-OrbitListenerConflict $status)) {
        throw 'HTTPS 443 사용 중 · 기존 서비스 유지 · tailscale serve status 및 Windows 수신 포트 확인'
    }
    Write-Host 'HTTPS 443 충돌 없음 · 기존 서비스 유지'
    Write-Host '설정 대상 · tailscale serve --bg http://127.0.0.1:7843'
    Write-Host '접속 범위 · Tailscale 네트워크의 허용된 기기 · 재부팅 후 Serve 설정 유지'
    Write-Host 'HTTPS 인증서 발급 시 기기·네트워크 DNS 이름의 공개 인증서 로그 기록'
    Write-Host '승인 페이지 표시 시 HTTPS 활성화 · 공개 인터넷 공유(Funnel) 선택 해제 필수'
    if (-not (Confirm-OrbitStep '개인용 무료 네트워크 확인 및 비공개 Serve 설정 동의')) { return }

    # Re-check after the prompt in case the active account or port has changed.
    $status = Read-OrbitStatus $exe
    if ((Get-OrbitDnsName $status) -ne $dnsName -or -not (Test-OrbitReady) -or
        (Test-OrbitListenerConflict $status) -or
        (Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dnsName) -ne 'Free') {
        throw '접속 환경 변경 감지 · 설정 중단 · Connect.cmd 재실행 필요'
    }
    & $exe serve --bg http://127.0.0.1:7843
    if ($LASTEXITCODE -ne 0) {
        throw 'Serve 설정 실패 · HTTPS 승인 및 Connect.cmd 우클릭 → 관리자 권한으로 실행 확인'
    }
    if ((Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dnsName) -ne 'Orbit') {
        throw '비공개 Orbit 경로 확인 실패 · tailscale serve status 확인 필요'
    }
    Show-OrbitRemoteGuide $dnsName
}

if ($MyInvocation.InvocationName -ne '.') {
    try { Start-OrbitRemoteSetup }
    catch {
        Write-Host $_.Exception.Message -ForegroundColor Yellow
        exit 1
    }
}
