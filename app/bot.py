import asyncio
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import discord

from .archive import ArchiveError, create_archive
from .config import ConfigError, Settings, load_settings
from .jobs import JobStore
from .mailer import DeliveryUncertain, MailFailed, MailTooLarge, build_mail, send_mail


log = logging.getLogger(__name__)
CHECK_DELIVERY = "메일 발송 여부를 확인해 주세요. 이 메시지는 자동으로 재발송하지 않습니다."
CHECK_STATUS = "작업 상태를 기록하거나 읽을 수 없습니다. 다시 올리기 전에 메일 발송 여부를 확인해 주세요."


def previous_result(status: str | None) -> str | None:
    if status == "sent":
        return None
    if status == "failed":
        return "이전 발송에 실패했습니다. 다시 시도하려면 사진을 새 메시지로 올려 주세요."
    return CHECK_DELIVERY


def process_message(message: discord.Message, settings: Settings, jobs: JobStore) -> str | None:
    try:
        status = jobs.status(message.id)
        if status is not None:
            return previous_result(status)

        with TemporaryDirectory(prefix="discord-photo-mailer-") as temp:
            archive = create_archive(message.attachments, Path(temp), settings)
            payload = build_mail(archive, settings)

        if not jobs.claim(message.id):
            return previous_result(jobs.status(message.id))

        try:
            send_mail(payload, settings)
        except MailFailed as error:
            log.warning("SMTP rejected or failed for message %s (%s)", message.id, type(error.__cause__).__name__)
            jobs.finish(message.id, "failed")
            return "메일 발송에 실패했습니다. SMTP 설정을 확인한 뒤 사진을 새 메시지로 올려 주세요."
        except DeliveryUncertain as error:
            log.warning("SMTP acceptance uncertain for message %s (%s)", message.id, type(error.__cause__).__name__)
            jobs.finish(message.id, "uncertain")
            return CHECK_DELIVERY

        jobs.finish(message.id, "sent")
        return "SMTP 서버가 사진 ZIP을 첨부한 메일을 수락했습니다."
    except ArchiveError as error:
        return str(error)
    except MailTooLarge:
        return "첨부 메일이 용량 한도를 넘었습니다. 사진을 여러 메시지로 나눠 올려 주세요."
    except sqlite3.Error as error:
        log.error("Job store error for message %s (%s)", message.id, type(error).__name__)
        return CHECK_STATUS
    except OSError as error:
        log.warning("Attachment processing failed for message %s (%s)", message.id, type(error).__name__)
        return "사진 ZIP을 준비하지 못했습니다. 잠시 후 다시 시도해 주세요."


class PhotoMailer(discord.Client):
    def __init__(self, settings: Settings, jobs: JobStore):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.settings = settings
        self.jobs = jobs
        self.job_lock = asyncio.Lock()

    async def on_message(self, message: discord.Message) -> None:
        if (
            message.author.bot
            or message.webhook_id is not None
            or message.guild is None
            or message.guild.id != self.settings.guild_id
            or message.channel.id != self.settings.channel_id
            or message.author.id != self.settings.user_id
            or not message.attachments
        ):
            return

        async with self.job_lock:
            result = await asyncio.to_thread(process_message, message, self.settings, self.jobs)
            if result is not None:
                try:
                    await message.reply(result, mention_author=False)
                except discord.HTTPException as error:
                    log.warning("Discord reply failed for message %s (HTTP %s)", message.id, error.status)


def main() -> None:
    try:
        settings = load_settings()
        jobs = JobStore(settings.database_path)
    except (ConfigError, OSError, sqlite3.Error) as error:
        raise SystemExit(f"Startup failed: {error}") from None
    PhotoMailer(settings, jobs).run(settings.discord_token)


if __name__ == "__main__":
    main()
