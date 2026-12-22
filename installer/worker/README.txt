Orbit Worker · 추가 계산 PC 설치

준비
  • 메인 PC의 Orbit 허브 실행 및 HTTPS 접속 주소
  • Tailscale 사용 시 두 PC의 동일 네트워크 연결
  • 메인 PC Orbit 설정의 워커 키
  • Linux 또는 Windows 기본 WSL 배포판의 Python 3.10 이상 및 ORCA 7
  • 병렬 계산용 OpenMPI · ORCA 배포본과 호환되는 버전 및 환경 변수
  • ORCA 실행 파일·라이선스·워커 키 미포함

Windows + WSL
  1. ZIP 전체 압축 해제
  2. Installer.cmd 더블클릭
  3. 메인 PC HTTPS 주소 입력 · 예시 https://my-pc.example.ts.net
  4. 워커 키 붙여넣기 후 Enter · 입력 문자 숨김
  5. ORCA 실행 경로 및 워커 이름 확인 · Enter로 기본값 선택
  6. CPU 코어 수 및 총 메모리 상한(MB) 입력 · Enter로 자동 설정
  7. 바탕화면 바로가기 생성 및 즉시 실행 · Enter로 선택
  8. 메인 PC에서 워커 이름·온라인 상태·가용 자원 확인
  재시작 · 바탕화면 Orbit Worker 또는 Start-Worker.cmd

Linux
  설치 · 압축 해제한 디렉터리에서 다음 명령 실행
  python3 -I ./setup_worker.py

  재시작
  python3 -I ~/.local/share/orbit-worker/setup_worker.py --start

운영
  • 워커 실행 창 유지 · 재부팅 후 재시작 필요
  • Ctrl+C · 워커 중지, 실행 중인 ORCA 계산 유지 가능
  • 계산 취소 · 워커 온라인 상태에서 메인 PC의 작업 취소 사용
  • CPU 자동 설정 · 사용 가능한 논리 코어 수
  • 메모리 자동 설정 · 워커 시작 시 가용 메모리의 75%
  • 메모리 직접 설정 · 입력 상한과 자동 설정값 중 작은 값
  • 작업 예약 메모리 · %maxcore × PAL 프로세스 수
  • 설치 위치 · ~/.local/share/orbit-worker/
  • 워커 키 · worker.token · 공유·백업 시 노출 주의
  • 계산 파일 · runs/ · 결과 전송 후에도 로컬 보관
  • 설정 변경 · 작업 종료 및 결과 전송 확인 → Ctrl+C → 설치 프로그램 재실행

오류 확인
  • 허브 연결 · 메인 PC 실행 상태, HTTPS 주소, Tailscale, 인증서, 시스템 시간
  • HTTP 404 · 메인 PC Orbit 허브 업데이트 및 재시작
  • 인증 오류 · 메인 PC 설정의 워커 키 재확인
  • ORCA 자동 감지 실패 · Linux 실행 파일 절대 경로 입력 (예시 /opt/orca/orca)
  • WSL 배포판 확인 · PowerShell에서 wsl.exe --list --verbose
  • Windows 바로가기 생성 실패 · Start-Worker.cmd 사용
