from contextlib import suppress
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate, make_msgid
from pathlib import Path
import smtplib
import ssl

from .config import Settings


class MailTooLarge(ValueError):
    pass


class MailFailed(Exception):
    def __init__(self, stage: str):
        super().__init__(stage)
        self.stage = stage


class DeliveryUncertain(Exception):
    pass


def build_mail(archive_path: Path, settings: Settings, *, recipient: str, resized: bool = False) -> bytes:
    if archive_path.stat().st_size > settings.max_mail_bytes:
        raise MailTooLarge
    message = EmailMessage(policy=SMTP)
    message["From"] = settings.mail_from
    message["To"] = recipient
    message["Subject"] = "Discord 사진"
    message["Date"] = formatdate(usegmt=True)
    message["Message-ID"] = make_msgid()
    message.set_content(
        "Discord에 올린 사진을 축소해 ZIP으로 첨부했습니다."
        if resized
        else "Discord에 올린 원본 사진을 ZIP으로 첨부했습니다.",
        cte="quoted-printable",
    )
    message.add_attachment(
        archive_path.read_bytes(), maintype="application", subtype="zip", filename=archive_path.name
    )
    payload = message.as_bytes()
    if len(payload) > settings.max_mail_bytes:
        raise MailTooLarge
    return payload


def send_mail(payload: bytes, settings: Settings, *, recipient: str) -> None:
    client = None
    stage = "connect"
    try:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
        stage = "tls"
        client.ehlo_or_helo_if_needed()
        client.starttls(context=ssl.create_default_context())
        client.ehlo_or_helo_if_needed()
        if settings.smtp_username:
            stage = "auth"
            client.login(settings.smtp_username, settings.smtp_password)

        stage = "sender"
        code, response = client.mail(settings.mail_from)
        if code != 250:
            raise smtplib.SMTPSenderRefused(code, response, settings.mail_from)
        stage = "recipient"
        code, response = client.rcpt(recipient)
        if code not in (250, 251):
            raise smtplib.SMTPResponseException(code, response)

        stage = "data"
        try:
            code, response = client.data(payload)
        except smtplib.SMTPDataError:
            raise
        except OSError as error:
            raise DeliveryUncertain from error
        if code != 250:
            raise smtplib.SMTPDataError(code, response)
    except OSError as error:
        raise MailFailed(stage) from error
    finally:
        if client is not None:
            with suppress(OSError):
                client.close()
