Orbit · 제어 허브

01  이 컴퓨터
    바탕화면 Orbit → 앱
    http://127.0.0.1:7842 → 브라우저
    Orbit 트레이 우클릭 → Windows 로그인 시 실행 (선택)
    원격 접속·배정·결과 수집 조건 · 허브 PC 전원 및 네트워크 유지

02  휴대폰·태블릿
    1. 허브 PC에서 Orbit 실행 → http://127.0.0.1:7842/?pair=1
    2. 휴대폰 Tailscale 앱 → PC와 같은 계정 로그인 → VPN 연결 승인
    3. 휴대폰 카메라로 PC의 QR 스캔 또는 개인용 Android APK 실행
       QR 대체 경로 · 이 폴더의 Phone.html · HTTPS 주소 확인·복구 · Connect.cmd
    4. PC → 코드 발급 → 2분 내 휴대폰에서 기기 이름 확인·8자리 입력
    5. iOS Safari 공유 또는 Android Chrome 메뉴 → 홈 화면에 추가
       Android 7 이상 · 모바일 웹의 계산 노드 → Android 앱 다운로드 또는 바탕화면 APK 전송
       개인용 APK · HTTPS 주소 내장 · 기본 브라우저 Custom Tabs · 뒤로 가기 → 주소 변경·삭제
       태블릿 접속 오류 · Tailscale → Connected 및 허브 PC 표시 확인 → Orbit 재실행
       1.2부터 VPN 미감지 시 Tailscale 열기·설치 안내 · 127.0.0.1은 PC 전용
       브라우저별 최초 등록 · 분실 시 계산 노드 및 Tailscale 관리자 화면에서 해당 기기 해제
    6. 설정·복구·점검 절차 · ORBIT_REMOTE.md
    외부 공개 포트·Funnel 불필요 · 7842 로컬 전용 · 7843 인증 전용
    HTTPS 인증서 발급 시 기기·네트워크 이름 공개 인증서 로그 기록
    무료 조건 · 개인·비상업 용도 · 개인 이메일 · 유료 체험 선택 제외

03  추가 계산 PC
    1. 추가 PC에 WSL 또는 Linux, Python 3.10+, ORCA 및 호환 MPI 준비
    2. 동일한 Tailscale 네트워크 연결
    3. 바탕화면의 Orbit-Worker.zip만 전송 · 전체 압축 해제
    4. Installer.cmd → 허브 HTTPS 주소 → 워커 키 → 자원 설정
    5. 허브 PC의 Orbit → 왼쪽 아래 허브 → 워커 온라인 확인
    6. 재부팅 시 Orbit Worker 바로가기 또는 Start-Worker.cmd
    워커 키와 접속 키 구분 · 워커 PC에는 워커 키만 입력
    ORCA 배포본·인증 정보 미포함 · PC별 사용 자격 필요

04  계산
    입력 편집기 → Ctrl+Space 자동완성 · Ctrl+S 저장 · Ctrl+Enter 실행
    파일 탐색기 → 가져오기 → 여러 .inp·.xyz 또는 ZIP → 새 브랜치
    파일 탐색기 → 보관함 아이콘 → 전체 입력 ZIP · 브랜치 관리 → 개별 입력 ZIP
    ZIP 백업 범위 · 브랜치 구조·입력 파일 · 결과·연결 설정 제외
    계산 트래커 → 일괄 실행 · 대기 작업 우선 배정 · 취소 · 재실행 · 브랜치 필터 · CSV
    대기 계산 상세 → 실행 PC 변경 · 계산 노드 → 신규 배정 중지·재개
    결과 분석 → 최종 좌표·XYZ 복사 · 최적화 경로 · 후속 입력 · 출력 로그
    후속 예약 → 저장된 입력 선택 → 최적화 좌표 적용 또는 기존 좌표 유지
    최적화 연계 조건 · 선행 수렴 · 단일 * xyz 블록 · 동일 원자 순서 · Å
    분자 미리보기 → 거리 측정 → 두 원자 선택 · 단위 Å
    진동 계산 → IR 스펙트럼·열화학 → CSV
    드라이브 → 내 파일 · 계산 기록 · 기존 계산(읽기 전용) · 휴지통
    입력 파일·계산 기록과 드라이브 파일은 독립 보관
    WSL 작업 폴더 · ~/orca-cals/Orbit
    Windows · \\wsl.localhost\Ubuntu\home\user\orca-cals\Orbit

05  알림·Dot
    오른쪽 상단 설정 → 알림 · Dot → 이 기기 알림 (앱을 열어 둔 경우)
    Gmail 종료 알림 → Google 계정 앱 비밀번호 등록 → 알림 켜기 → 설정 저장
    Google Chat → 기존 Google Workspace 수신 웹훅 지원 시에만 선택
    Dot → 명령 복사 → Dot 열기 또는 기존 Dotmail 계정에 Gmail로 전송
    원격 → 허브 명령함에 전달 → 허브 PC의 Dot 메뉴 → 명령 복사 → Dot 붙여넣기
    명령함 · 허브 PC 전용 열람 · 자동 발송·실행 없음 · 처리 완료 최근 30개
    새 구독·유료 API 불필요 · 기존 서비스 사용 자격에 따라 기능 차이
    전기·인터넷·기존 서비스 이용료 별도

공식 안내
    https://tailscale.com/pricing
    https://tailscale.com/docs/features/tailscale-serve
    https://support.google.com/accounts/answer/185833
    https://developers.google.com/workspace/chat/quickstart/webhooks
    https://help.openai.com/en/articles/20001732-set-up-and-use-your-dots-email
