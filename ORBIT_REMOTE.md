# Orbit 원격 연결

Windows 허브에서 설치·연결 후 모바일 기기 등록 · 첫 설정은 아래 Windows 설치·복구 절 참고

## 휴대폰 최초 등록

1. PC에서 Orbit 실행 → [휴대폰 연결 화면](http://127.0.0.1:7842/?pair=1) · 대체 경로 바탕화면 `Orbit-Connect\Phone.html`
2. [Android Tailscale 설치](https://play.google.com/store/apps/details?id=com.tailscale.ipn) → PC와 같은 개인 계정 로그인 → VPN 승인 및 연결
3. 휴대폰 기본 카메라로 PC의 QR 스캔 → 비공개 웹 접속 · 개인용 APK 설치 시 앱 실행으로 대체
4. PC에서 **코드 발급** → 휴대폰에서 기기 이름 확인·8자리 입력·제어 허브 연결 · 2분 내 1회 · 5회 오류 시 재발급
5. Android Chrome 메뉴 또는 iOS Safari 공유 → 홈 화면에 추가 · Android APK 선택 시 등록된 웹의 계산 노드 → Android 앱 다운로드
6. 모바일에서 트래커와 계산 결과 확인 · 별도 브라우저 프로필·앱 저장소 초기화 시 재등록

QR·개인 APK 포함 정보 · 허브 HTTPS 주소만 · 로그인 토큰·페어링 코드 미포함 · 개인용 파일 외부 배포 제외\
분실 기기 · PC 계산 노드 → 연결 기기 관리 → 접속 권한 해제 · Tailscale 관리자 화면에서도 기기 해제\
유지 조건 · 허브 전원·로그인·네트워크·Orbit 실행·Tailscale 연결 · 절전 시 접속 중단\
선택 · 트레이 Orbit 우클릭 → Windows 로그인 시 실행 · 전원 정책·방화벽·공유기 변경 없음\
비용 · [Tailscale Personal](https://tailscale.com/pricing) 개인·비상업용 무료 범위 · 유료 플랜·별도 호스팅 미신청

## 태블릿 접속 오류

- 태블릿에서 PC용 `127.0.0.1` 링크 사용 금지 · PC 화면의 QR 또는 개인용 APK 사용
- [Android Tailscale](https://tailscale.com/docs/install/android) 로그인 전·`Disconnected` → PC와 같은 계정 로그인 → VPN 허용 → `Connected` 및 기기 목록의 `허브 PC 이름` 확인
- APK 1.2 · [Android VPN 상태](https://developer.android.com/reference/android/net/NetworkCapabilities#TRANSPORT_VPN) 미감지 시 자동 브라우저 실행 보류 · Tailscale 열기·설치 지원 · VPN 연결 후 앱 재실행
- VPN 감지만으로 계정·허브 접속 확인 불가 · 미감지 오판 시 Tailscale 연결 확인 후 수동 Orbit 열기
- 태블릿 Orbit 재실행 → 최초 등록 화면에서 PC 코드 발급 → 2분 내 8자리 입력
- 연결 후에도 오류 지속 → 다른 VPN 사용 여부·앱별 분할 터널 제외 목록·DNS 확인 · 임의 설정 변경 금지

Codex 인계 · 아래 재점검 절의 `$status` 확보 후 온라인 Android 기기 수만 조회

```powershell
@($status.Peer.PSObject.Properties | Where-Object { $_.Value.OS -eq 'android' -and $_.Value.Online }).Count
```

PC HTTP 정상·온라인 기기 수와 태블릿 실접속 구분 · 태블릿의 트래커 조회로 최종 확인

## Codex 재점검

Windows PowerShell 5.1 · 저장소 루트에서 실행 · 기본 WSL 배포판 Ubuntu\
출력 제한 · 상태 값·HTTP 코드만 · 계정·IP·DNS·승인 링크·키·OTP·QR·원본 JSON은 로그·채팅에 기록 금지

```powershell
if (!(Test-Path -LiteralPath './installer/remote/Connect.ps1')) { throw '프로젝트 루트 확인 필요' }
. .\installer\remote\Connect.ps1
if (!(Test-OrbitReady)) {
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Orbit.ps1 -NoBrowser
    if (!(Test-OrbitReady)) { throw 'WSL 및 7843 확인 필요' }
}
$exe = Find-OrbitTailscale
if (!$exe) { throw '아래 Windows 설치 단계 필요' }
$status = Read-OrbitStatus $exe
$dns = Get-OrbitDnsName $status
if (!$dns) { throw 'Windows Tailscale 로그인·연결 확인 필요' }
$route = Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dns
$route
if ($route -eq 'Free' -and (Test-OrbitListenerConflict $status)) { throw '443 수신 충돌' }
if ($route -notin @('Free','Orbit')) { throw '기존 경로 보존 · 설정 중단' }
```

- `Orbit` · 기존 경로 유지 → HTTP 검증
- `Free` · 443 충돌이 없을 때만 아래 복구 단계
- `Busy`·`Public`·판정 실패 · 기존 Serve·Funnel·Windows 서비스 보존 · 새 경로 설정 중단

### Windows 설치·복구

설치 누락 시에만 [Windows 공식 가이드](https://tailscale.com/docs/install/windows) 또는 다음 명령

```powershell
winget.exe install --id Tailscale.Tailscale --exact --source winget
```

수동 설치 · [공식 안정판](https://pkgs.tailscale.com/stable/)의 Windows amd64 MSI → 공식 .sha256 대조·서명자 Tailscale Inc 확인 → msiexec /i /passive /norestart → 서비스 확인\
Windows Tailscale 트레이 → 사용자 직접 로그인·MFA → 재점검 코드 재실행 · WSL 중복 설치 불필요

`Free`일 때만 PC 로컬 창에서 `Start-OrbitRemoteSetup` 실행 · 내부 명령 `tailscale serve --bg http://127.0.0.1:7843`\
[Serve](https://tailscale.com/docs/features/tailscale-serve) 비활성 시 공식 승인 화면 → HTTPS 활성화 · Funnel 제외 · 인증서 투명성 로그에 DNS 이름 기록 가능\
7842 프록시·WAN 공개·방화벽 포트 개방·기존 경로 덮어쓰기·전체 Serve 초기화 금지 · 설정 후 재점검 코드 재실행

### HTTP 검증

```powershell
if ($route -ne 'Orbit') { throw 'Orbit 경로 미확인' }
function Get-OrbitHttpCode([string]$Path) {
    $response = $null
    try {
        $req = [Net.WebRequest]::Create("https://$dns/api/$Path")
        $req.Proxy = $null
        $req.AllowAutoRedirect = $false
        $req.Timeout = 18000
        $req.Headers['X-Orbit'] = '1'
        $response = $req.GetResponse()
        [int]$response.StatusCode
    } catch {
        $response = $_.Exception.GetBaseException().Response
        if ($response) { [int]$response.StatusCode } else { 0 }
    } finally { if ($response) { $response.Dispose() } }
}
Get-OrbitHttpCode 'health'
Get-OrbitHttpCode 'state'
Get-OrbitHttpCode 'android.apk'
```

정상 순서 · `200` · `401` · `401`\
오류 · 로컬 7843 → Tailscale 온라인 → MagicDNS → 인증서 → Serve 라우팅 점검 · TLS 검증 생략 금지\
등록 전 state 성공 시 연결 중단 · 프록시의 7842 오연결 확인\
인증 검증 · 기존 기기의 작업 중단 방지 · 새 코드 발급 시 이전 미사용 코드 만료 · 임시 기기 테스트 후 해당 기기만 해제

### 호스트 이름 변경·개인용 QR 및 APK 갱신

재점검 후 저장소 루트에서 실행 · Python ReportLab·Pillow 필요 · Android 빌드 도구 목록은 android/build.sh 참고

```powershell
if ($route -ne 'Orbit' -or !$dns -or (Get-OrbitHttpCode 'health') -ne 200 -or
    (Get-OrbitHttpCode 'state') -ne 401) { throw '경로 검증 필요' }
$dir = New-Item -Path '.check\android' -ItemType Directory -Force
[IO.File]::WriteAllText((Join-Path $dir.FullName 'origin.txt'), "https://$dns", [Text.Encoding]::ASCII)
python -B tools/make_phone.py
if ($LASTEXITCODE) { throw 'QR 생성 실패 · Python ReportLab·Pillow 확인' }
wsl.exe --exec bash android/build.sh
if ($LASTEXITCODE) { throw '빌드 도구 복구 필요 · 기존 APK 배포 중단' }
& .\tools\package.ps1 -Desktop
```

- QR 생성기 · 로컬 PNG 픽셀에서 URL 재검증 · 외부 QR 서비스 미사용
- Android 업데이트 시 `android/AndroidManifest.xml` versionCode 증가 · WSL `~/.local/share/orbit/android-signing` 기존 서명키 유지 · 키·암호 외부 반출 금지
- 개인 주소 파일·출력물 · Git 제외 경로 `.check/` 및 `release/` · 배포 대상 바탕화면 Orbit-Connect, Orbit-Android.apk, Orbit-Worker.zip, Orbit 바로가기
- React 코드 변경 시 `node node_modules/typescript/bin/tsc --noEmit` → 성공 후 `node node_modules/vite/bin/vite.js build`
- Python 허브 변경 시 WSL 테스트 통과 및 유휴 확인 후에만 `wsl.exe --exec python3 tools/restart_idle.py` → `Start-Orbit.ps1 -NoBrowser` 재실행

### 원격 접속 해제

사용자 해제 요청 시에만 · 위 재점검 코드 실행 직후 · 직접 생성한 Orbit 전용 443 경로만 해제

```powershell
if ($route -eq 'Orbit' -and (Get-OrbitDnsName (Read-OrbitStatus $exe)) -eq $dns -and
    (Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dns) -eq 'Orbit') {
    & $exe serve --https=443 off *> $null
    if ($LASTEXITCODE -ne 0) { throw '해제 실패 · 기존 설정 확인' }
    Get-OrbitRoute (Read-OrbitStatus $exe -Serve) $dns
}
```
