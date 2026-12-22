# Orbit
ORCA 관리 프로그램

## ORCA 7

Windows 단일 제어 허브 · WSL Ubuntu 로컬 워커 · 추가 PC 워커 · React·TypeScript · Windows 트레이 앱 · 모바일 PWA

[로컬 웹](http://127.0.0.1:7842/) · [원격 연결 안내](installer/remote/README.txt) · [워커 설치 안내](installer/worker/README.txt)

## 실행

소스 배포본 · 하단 개발·검증 절의 빌드 명령 먼저 실행 · ORCA 실행 파일, 개인 계산 데이터, 접속 키, APK 별도 준비

- 기본 WSL 배포판 Ubuntu · 트레이의 계산 폴더 열기 경로는 `installer/hub/Orbit.cs`의 `Folder`에서 사용자 환경에 맞게 조정
- 개인용 QR·APK 생성 절차는 [원격 설정](ORBIT_REMOTE.md) 참고 · 일반 APK는 최초 실행 시 비공개 HTTPS 주소 입력

| 기기 | 시작 경로 | 조건 |
| --- | --- | --- |
| 허브 PC | 바탕화면 Orbit → 앱 또는 트레이 메뉴 → 웹 브라우저 | WSL 기본 배포판의 Python 3.10+ · ORCA 및 호환 MPI |
| 휴대폰·태블릿 | PC에서 [휴대폰 연결](http://127.0.0.1:7842/?pair=1) → 휴대폰 카메라로 QR 스캔 | 같은 Tailscale 계정·VPN 연결 · PC에서 코드 발급 → 2분 내 8자리 입력 |
| Android 7 이상 | 바탕화면 Orbit-Android.apk 또는 연결한 웹의 계산 노드 → Android 앱 다운로드 | 개인용 APK에 허브 주소 포함 · [Custom Tabs](https://developer.chrome.com/docs/android/custom-tabs/howto-custom-tab-low-level-api) 또는 기본 브라우저 · ORCA 계산은 PC에서 실행 |
| 추가 계산 PC | Orbit-Worker.zip 전체 해제 → Installer.cmd | 자체 WSL/Linux · Python · ORCA · MPI · 허브 HTTPS 주소 및 워커 키 |
| Linux 추가 PC | ZIP 해제 후 `python3 -I ./setup_worker.py` | 터미널 유지 · 재부팅 후 재시작 |

- 원격 작업 조건 · 허브 전원·네트워크·Orbit 유지 · 절전 중 접근 중단
- Windows 로그인 시 실행 · 트레이 우클릭 → 선택 설정
- 홈 화면 앱 · iOS Safari 공유 → 홈 화면에 추가 / Android Chrome 메뉴 → 설치
- Android APK 1.2 · VPN 감지 시 자동 접속 · VPN 미감지 시 Tailscale 열기·설치 안내 · 뒤로 가기 → 주소 변경·삭제 · 새 브라우저 프로필은 별도 기기 등록
- [원격 연결 안내](ORBIT_REMOTE.md) · QR 갱신·APK 재빌드·HTTPS 점검
- Android 소스 · `android/src/OrbitActivity.java` · 빌드 `bash android/build.sh` · 업데이트 서명키 WSL `~/.local/share/orbit/android-signing` 별도 비공개 보관
- 허브 로컬 포트 7842 · 인증 전용 7843 · 공개 포트 개방·Funnel 사용 금지
- 개인 비상업용 무료 연결 · [Tailscale Personal](https://tailscale.com/pricing) · [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)
- HTTPS 인증서 발급 시 기기·네트워크 이름의 공개 인증서 로그 기록 가능
- 기기 분실 · 허브 PC → 계산 노드 → 연결 기기 관리 → 접속 권한 해제
- 추가 결제·유료 API 불필요 · 기존 ORCA 사용 자격, 전기·인터넷, 기존 구독 비용 별도

## 작업 흐름

1. 파일 탐색기 → 새 브랜치·입력 추가 또는 여러 파일 가져오기
2. 입력 편집기 → Ctrl+Space 자동완성 · Ctrl+S 저장 · Ctrl+Enter 실행
3. XYZ → 파일 열기 또는 붙여넣기 → 전하·다중도 확인 · 분자 클릭 두 번으로 거리 측정
4. 계산 트래커 → 일괄 실행 · 우선 배정 · 대기 작업 PC 변경 · 취소 · 재실행 · 경로 필터 · CSV
5. 결과 분석 → 출력 로그 · 실행 입력 · 에너지 변화 · 최적화 경로 · IR·열화학 · XYZ 복사
6. 후속 입력 → 실행 당시 입력에 최종 좌표 반영 후 새 파일 생성
7. 후속 예약 → 저장된 후속 입력 선택 → 선행 성공 후 실행 · 최적화 좌표 자동 적용 또는 후속 원래 좌표 유지
8. 드라이브 → 계산 기록 → 브랜치별 결과 자동 표시 · 내 파일 저장 → WSL 작업 폴더 복사

### 입력과 자원

- [ORCA 7 입력](https://www.faccts.de/docs/orca/7.0/manual/contents/essentials/input.html) · 단일 작업, 자체 완결형 입력 · 외부 경로·외부 실행·GBW 재시작 파일 참조 미지원
- XYZ 자동 연계 · 선행 [최적화](https://www.faccts.de/docs/orca/7.0/manual/contents/structurereactivity/optimizations.html) 수렴 · 단일 `* xyz` 블록 · Å · 원자 종류와 순서 일치 · 후속 전하·다중도 유지 · 실패 시 후속 자동 취소
- [병렬 처리](https://www.faccts.de/docs/orca/7.0/manual/contents/essentials/parallel.html) · 입력별 한 PC 배정 · PC 내부 PAL 병렬화 · 독립 계산별 여러 PC 분산
- [메모리](https://www.faccts.de/docs/orca/7.0/manual/contents/essentials/memory.html) · PAL × MaxCore MB 예약 · 실행 중 실제 메모리 초과 가능 · 신규 배정 시 워커의 MemAvailable 75% 추가 한도
- 계산 노드 → 신규 배정 중지 · 기존 실행·취소·결과 전송 유지
- 워커 연결 끊김 · 실행 전 미확인 예약만 35초 후 재배정 · 이미 시작한 계산은 동일 워커의 재연결 대기
- 계산 종료와 파일 전송 분리 · 파일 전송 중 CPU·메모리 예약 해제 · 워커별 작업 폴더 유지
- 입력 1 MB · 일괄 실행 최대 100개 · 전송 파일당 512 MiB · 궤적 뷰어 20 MB · 열화학·IR 분석 마지막 8 MiB
- 자동완성·진단·구조 표시 보조용 · 에너지·수렴·허수 진동수 최종 확인은 원본 .out 기준

### 저장·복원

| 위치 | 내용 |
| --- | --- |
| `~/.local/share/orbit/hub` | SQLite · 계산 원본 · 연결 키 · 기기 목록 · 허브·워커 로그 |
| `~/.local/share/orbit/runs` | 허브 PC 로컬 워커 작업 및 전송 기록 |
| `~/.local/share/orbit-worker` | 추가 PC 워커 설치·설정·작업 |
| `~/orca-cals/Orbit` | 내 파일 · 폴더 · 휴지통 · 별도 복사한 계산 |
| `~/orca-cals` | 기존 계산 읽기 전용 |

- 저장 기록 · 최근 30개 입력 변경 · 이전 내용 복사본 복원
- 동시 수정 충돌 · 복사본 저장 또는 서버 버전 열기 · 미저장 초안 탭 내 보관
- 파일 탐색기 보관함 아이콘 → 전체 입력 ZIP · 브랜치 관리 → 선택 브랜치 ZIP
- 가져오기 → ZIP → 새 브랜치 복원 · 최대 1,000항목, 압축 전후 각각 25 MiB · 설정·결과·인증 정보 제외
- 결과 별도 백업 · 드라이브에서 계산 결과 저장 → 폴더 ZIP 다운로드 · 전체 이전 시 허브 종료 후 데이터 폴더 별도 보관
- 허브 키·워커 키·앱 비밀번호 외부 공유 금지 · Windows DPAPI 보호 정보는 원래 Windows 사용자에 종속

## 알림과 Dot

- 별도 계정 없는 알림 · 설정 → 이 기기 알림 · 웹 또는 앱이 열린 동안
- 개인 Gmail · 2단계 인증 및 [앱 비밀번호](https://support.google.com/accounts/answer/185833) 지원 계정 · SMTP 종료 알림
- Gmail 내 Google Chat · [수신 웹훅](https://developers.google.com/workspace/chat/quickstart/webhooks) 지원 기존 Workspace 스페이스 필요
- 외부 알림 내용 · 계산 이름·종료 상태·최종 에너지 · 기본 꺼짐
- ChatGPT Dot → 허브 명령함에 전달 → 허브 PC에서 명령 복사 → Dot에 직접 붙여넣기
- 이메일 전송 · [Dotmail 지원 계정](https://help.openai.com/en/articles/20001732-set-up-and-use-your-dots-email) 및 ChatGPT 소유자와 같은 Gmail 발신 주소 필요 · [Dot의 PC 사용 설정](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot)
- 명령함과 이메일 전송 분리 · 입력 본문 포함은 선택 · 명령함 자동 실행 없음

## 개발·검증

### Windows PowerShell

```powershell
pnpm.cmd install --frozen-lockfile --ignore-scripts
node node_modules/typescript/bin/tsc --noEmit
node --test tests/*.test.mjs
node node_modules/vite/bin/vite.js build
& .\installer\hub\build.ps1
& .\tools\package.ps1 -Desktop
```

- 검증 환경 · Node.js 24 · pnpm · WSL Python 3.14 · ORCA 7.0.0
- 앱 재빌드 전 트레이 메뉴 → 트레이 종료 · 허브 유지
- 대기·실행·전송 없는 허브 재시작 · `wsl.exe --exec python3 tools/restart_idle.py` 후 `.\Start-Orbit.ps1 -NoBrowser`

### WSL · 프로젝트 루트

```bash
python3 -B -m unittest discover -s tests -p 'test_*.py' -q
python3 -B tests/reconnect_cluster.py -q
python3 -B tests/elapsed_cluster.py
python3 -B tests/installer_check.py
python3 -B tests/sync_size.py
python3 -B tests/long_run.py --duration 90
python3 -B tests/live_cluster.py -v
```

- 테스트용 별도 임시 허브 · 사용자 계산과 분리 · 외부 메시지 발송 없음
- installer_check · release/Orbit-Worker.zip 필요 · 전송·바로가기 모의 처리
- live_cluster · ORCA PATH 필요 · 실계산 5건 · 동일 WSL의 워커 프로세스 2개
