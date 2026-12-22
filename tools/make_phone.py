"""Offline one-file phone guide. Uses installed ReportLab and Pillow only."""
from base64 import b64decode, b64encode
from io import BytesIO
from pathlib import Path
import re

from PIL import Image
from reportlab.graphics.barcode import qrencoder as qr


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".check/android/origin.txt"
OUTPUT = ROOT / "release/Orbit-Connect/Phone.html"
QUIET = 4
SCALE = 10
LEVEL = qr.QRErrorCorrectLevel.Q


def image_for(origin):
    code = qr.QRCode(None, LEVEL)
    code.addData(qr.QR8bitByte(origin.encode("ascii")))
    code.make()
    side = code.moduleCount + QUIET * 2
    image = Image.new("1", (side, side), color=1)
    for y, row in enumerate(code.modules):
        for x, dark in enumerate(row):
            if dark:
                image.putpixel((x + QUIET, y + QUIET), 0)
    data = BytesIO()
    image.resize((side * SCALE,) * 2, Image.Resampling.NEAREST).save(data, format="PNG")
    return code, b64encode(data.getvalue()).decode("ascii")


def verify(page, origin, code):
    """Read byte-mode data back from the embedded PNG, including multi-block QR."""
    if re.findall(r'href="([^"]*)"', page) != [origin, "http://127.0.0.1:7842/?pair=1"]:
        return False
    encoded, = re.findall(r'data:image/png;base64,([^"]+)', page)
    image = Image.open(BytesIO(b64decode(encoded, validate=True))).convert("L")
    n = code.moduleCount
    if image.size != ((n + QUIET * 2) * SCALE,) * 2:
        return False

    def dark(x, y):
        return image.getpixel(((x + QUIET) * SCALE + SCALE // 2,
                               (y + QUIET) * SCALE + SCALE // 2)) < 128

    # Read the vertical format information to find the selected data mask.
    positions = [0, 1, 2, 3, 4, 5, 7, 8, *range(n - 7, n)]
    fmt = sum(int(dark(8, y)) << i for i, y in enumerate(positions))
    index, = [i for i in range(8) if qr.QRUtil.getBCHTypeInfo((LEVEL << 3) | i) == fmt]
    mask = qr.QRUtil.getMask(index)
    bits = iter(int(dark(x, y) ^ mask(y, x)) for x, y in code.dataPosIterator())
    lengths = [b.dataCount for b in qr.QRRSBlock.getRSBlocks(code.version, LEVEL)]
    blocks = [bytearray() for _ in lengths]
    for col in range(max(lengths)):
        for block, length in zip(blocks, lengths):
            if col < length:
                block.append(sum(next(bits) << shift for shift in reversed(range(8))))
    raw = "".join(f"{b:08b}" for block in blocks for b in block)
    offset = 12 if code.version < 10 else 20
    length = int(raw[4:offset], 2)
    payload = bytes(int(raw[i:i + 8], 2) for i in range(offset, offset + length * 8, 8))
    return raw[:4] == "0100" and length == len(origin) and payload == origin.encode("ascii")


PAGE = """<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="x-dns-prefetch-control" content="off">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Orbit · 휴대폰 연결</title>
<style>
*{box-sizing:border-box}body{margin:0;display:grid;min-height:100svh;place-items:center;background:#0c1017;color:#f1f4f9;font:15px/1.6 "Malgun Gothic",sans-serif;word-break:keep-all}
main{width:min(93vw,860px);margin:28px auto}header,section{display:flex;align-items:center;gap:16px}
header{margin:0 0 24px;gap:12px;font-size:22px;font-weight:700}header i{display:block;width:25px;height:25px;border-radius:50%;border:5px solid #52d6b1;box-shadow:inset 0 0 0 3px #0c1017;background:#52d6b1}header small{color:#a6b7cc;font:14px system-ui}
section{background:#131b26;border:1px solid #293344;border-radius:22px;padding:clamp(20px,4vw,38px);gap:clamp(24px,4vw,46px)}
aside{width:45%;flex:none;text-align:center}img{width:100%;display:block;image-rendering:pixelated;border-radius:12px}
a{display:block;margin-top:16px;text-decoration:none;font-weight:700;padding:11px;background:#58dbb7;color:#061f19;border-radius:10px}
a:hover,a:focus-visible{background:#93f4d5;outline:2px solid white}
h1{margin:0 0 16px;font-size:clamp(24px,3vw,32px);letter-spacing:-1px}
ol{padding:0;margin:0;list-style:none;counter-reset:item}li{margin:20px 0;position:relative;padding-left:35px;color:#b3c0d1}
li:before{counter-increment:item;content:counter(item);position:absolute;left:0;top:1px;display:grid;place-items:center;border-radius:50%;background:#193630;color:#75edcf;width:24px;height:24px;font-weight:bold}
b{display:block;color:#f1f4f9;font-size:17px;margin-bottom:3px}p,footer{color:#96a8be;font-size:13px;margin:14px 0 0}
@media(max-width:680px){section{flex-direction:column;align-items:stretch}aside{width:min(100%,330px);margin:auto}article{order:-1}header{margin-bottom:14px}li{margin:12px 0}}
</style></head><body><main>
<header><i></i>Orbit <small>ORCA 7</small></header>
<section><aside><img src="data:image/png;base64,__IMAGE__" alt="Orbit 비공개 웹 주소 QR 코드">
<a href="__ORIGIN__" rel="noreferrer noopener">Orbit 웹 열기 ↗</a>
<p>비공개 접속 주소 · 본인 기기 전용</p></aside>
<article><h1>휴대폰·태블릿 연결</h1>
<ol>
<li><b>Tailscale VPN 연결</b>휴대폰에 Tailscale 설치 → 허브 PC와 같은 개인 계정 로그인 → VPN 연결</li>
<li><b>기본 카메라로 QR 스캔</b>휴대폰 기본 카메라 앱 → QR 코드 인식 → 브라우저 열기</li>
<li><b>최초 1회 기기 등록</b>PC에서 코드 발급 → 2분 내 휴대폰에 기기 이름과 8자리 일회용 코드 입력<a href="http://127.0.0.1:7842/?pair=1" target="_blank" rel="noreferrer noopener">PC에서 코드 발급 화면 열기 ↗</a></li>
</ol><p>홈 화면 앱 설치 · Safari 공유 또는 Chrome 메뉴 → 홈 화면에 추가</p></article></section>
<footer>접속 조건 · 허브 PC 전원 · Orbit 실행 · 양쪽 기기 Tailscale 연결 유지</footer>
</main></body></html>
"""


def main():
    origin = SOURCE.read_text(encoding="utf-8-sig").strip().removesuffix("/")
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(origin) > 261 or not re.fullmatch(rf"https://(?:{label}\.){{2,}}ts\.net", origin):
        raise ValueError
    code, data = image_for(origin)
    page = PAGE.replace("__IMAGE__", data).replace("__ORIGIN__", origin)
    if not verify(page, origin, code):
        raise ValueError
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    OUTPUT.write_text(page, encoding="utf-8")
    if not verify(OUTPUT.read_text(encoding="utf-8"), origin, code):
        raise ValueError
    SOURCE.with_name("pair-qr.png").write_bytes(b64decode(data, validate=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Phone guide failed: " + type(exc).__name__) from None
    print("Offline phone guide: PNG QR payload and HTTPS link verified")
