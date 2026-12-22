"""Personal Google Chat, Gmail and ChatGPT Dot delivery. No network calls on startup."""
import json
import re
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from urllib.parse import urlsplit, parse_qs
import vault

DEFAULTS = dict(webhook="", gmail="", password="", dot="", chatEnabled=False, mailEnabled=False)


def settings_update(old, new):
    current = old.copy()
    for field in DEFAULTS:
        value = new.get(field)
        if field in ("webhook", "password") and value == "":
            continue
        if value is None:
            continue
        if isinstance(DEFAULTS[field], bool):
            current[field] = value is True
        elif isinstance(value, str):
            current[field] = value.strip()
        else:
            raise ValueError("설정 형식 오류")
    if new.get("clearChat"):
        current.update(webhook="", chatEnabled=False)
    if new.get("clearMail"):
        current.update(gmail="", password="", mailEnabled=False)
    if current["webhook"] and (new.get("webhook") or not current["webhook"].startswith(vault.PREFIX)):
        url = urlsplit(current["webhook"])
        if not (url.scheme == "https" and url.netloc == "chat.googleapis.com" and
                re.fullmatch(r"/v1/spaces/[\w-]+/messages", url.path) and
                {"key", "token"} <= parse_qs(url.query).keys()):
            raise ValueError("Google Chat 수신 웹훅 URL 확인 필요")
    if current["chatEnabled"] and not current["webhook"]:
        raise ValueError("Google Chat 수신 웹훅 미등록")
    if current["gmail"] and not re.fullmatch(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", current["gmail"]):
        raise ValueError("Gmail 주소 확인 필요")
    if current["mailEnabled"] and not (current["gmail"] and current["password"]):
        raise ValueError("Gmail 주소·앱 비밀번호 미등록")
    if current["dot"] and not re.fullmatch(r"[\w.+-]+@(?:[\w-]+\.)*dotmail\.com", current["dot"], re.I):
        raise ValueError("Dot 프로필의 dotmail.com 주소 확인 필요")
    if old.get("password") and current["gmail"]!=old.get("gmail") and current["gmail"] and not new.get("password"):
        raise ValueError("Gmail 변경 시 앱 비밀번호 재입력 필요")
    for secret in ("password","webhook"):
        if current[secret] and (new.get(secret) or not current[secret].startswith(vault.PREFIX)):
            current[secret] = vault.seal(current[secret])
    return current


def public_settings(config):
    return {**config, "webhook": bool(config["webhook"]), "password": bool(config["password"]), "dpapi":vault.ENABLED}


def send_email(config, subject, text, dot=False):
    recipient = config["dot" if dot else "gmail"]
    if not (recipient and config["gmail"] and config["password"]):
        raise ValueError("설정에서 Gmail 주소·앱 비밀번호 및 수신 주소 등록 필요")
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = config["gmail"], recipient, subject
    mail.set_content(text)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=15) as smtp:
        smtp.login(config["gmail"], vault.read(config["password"]).replace(" ", ""))
        smtp.send_message(mail)


def send_notice(config, channel, text):
    if channel == "chat":
        if not config["chatEnabled"]:
            raise ValueError("Google Chat 알림 비활성화")
        req = urllib.request.Request(vault.read(config["webhook"]), data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=12) as response:
            response.read(4096)
    elif channel == "mail" and config["mailEnabled"]:
        send_email(config, "Orbit · ORCA 계산 알림", text)
    else:
        raise ValueError("Gmail 알림 비활성화")
