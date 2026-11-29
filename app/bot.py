import asyncio
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import discord
from discord import app_commands

from .archive import ArchiveError, create_archive
from .config import ConfigError, Settings, load_settings, parse_address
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

        recipient = jobs.recipient(settings.guild_id, message.author.id)
        if recipient is None:
            return "사진을 보내려면 먼저 /이메일 등록 명령으로 받을 주소를 등록해 주세요."

        with TemporaryDirectory(prefix="discord-photo-mailer-") as temp:
            archive = create_archive(message.attachments, Path(temp), settings)
            payload = build_mail(archive, settings, recipient=recipient)

        if not jobs.claim(message.id):
            return previous_result(jobs.status(message.id))

        try:
            send_mail(payload, settings, recipient=recipient)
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
        self.allowed_user_ids = settings.additional_user_ids | {settings.user_id}
        self.command_guild = discord.Object(id=settings.guild_id)
        self.tree = app_commands.CommandTree(self)
        email_group = app_commands.Group(name="이메일", description="사진을 받을 이메일 주소를 관리합니다.")
        email_group.command(name="등록", description="내 사진을 받을 이메일 주소를 처음 등록합니다.")(
            self.register_email
        )
        email_group.command(name="변경", description="이미 등록한 수신 이메일 주소를 바꿉니다.")(self.change_email)
        self.tree.add_command(email_group, guild=self.command_guild)

    async def setup_hook(self) -> None:
        try:
            await self.tree.sync(guild=self.command_guild)
        except discord.HTTPException as error:
            log.error("Discord command registration failed (HTTP %s)", error.status)
        else:
            log.info("Discord email registration command synced")

    def is_allowed(self, guild_id: int | None, channel_id: int | None, user: discord.User | discord.Member) -> bool:
        return (
            guild_id == self.settings.guild_id
            and channel_id == self.settings.channel_id
            and not user.bot
            and user.id in self.allowed_user_ids
        )

    @app_commands.rename(email="주소")
    @app_commands.describe(email="사진 ZIP을 받을 이메일 주소")
    async def register_email(self, interaction: discord.Interaction, email: str) -> None:
        await self.save_email(interaction, email, change=False)

    @app_commands.rename(email="주소")
    @app_commands.describe(email="사진 ZIP을 받을 새 이메일 주소")
    async def change_email(self, interaction: discord.Interaction, email: str) -> None:
        await self.save_email(interaction, email, change=True)

    async def save_email(self, interaction: discord.Interaction, email: str, *, change: bool) -> None:
        if not self.is_allowed(interaction.guild_id, interaction.channel_id, interaction.user):
            await interaction.response.send_message(
                "이 채널 또는 계정에서는 이메일 주소를 설정할 수 없습니다.", ephemeral=True
            )
            return
        try:
            recipient = parse_address(email, require_dns_domain=True)
        except ValueError:
            await interaction.response.send_message(
                "이메일 형식이 올바르지 않습니다. name@example.com과 같은 주소를 다시 입력해 주세요.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if change:
                updated = await asyncio.to_thread(
                    self.jobs.change_recipient, self.settings.guild_id, interaction.user.id, recipient
                )
                response = (
                    "이메일 주소를 변경했습니다."
                    if updated
                    else "등록된 이메일 주소가 없습니다. 먼저 /이메일 등록을 실행해 주세요."
                )
            else:
                registered = await asyncio.to_thread(
                    self.jobs.register_recipient, self.settings.guild_id, interaction.user.id, recipient
                )
                response = (
                    "이메일 주소를 등록했습니다. 지정 채널에 사진을 올리면 해당 주소로 보내 드립니다."
                    if registered
                    else "이미 이메일 주소가 등록되어 있습니다. 주소를 바꾸려면 /이메일 변경을 실행해 주세요."
                )
        except sqlite3.Error as error:
            log.error("Could not save recipient (%s)", type(error).__name__)
            response = "이메일 주소를 저장하지 못했습니다. 잠시 후 다시 시도해 주세요."
        await interaction.edit_original_response(content=response)

    async def on_message(self, message: discord.Message) -> None:
        if (
            message.author.bot
            or message.webhook_id is not None
            or message.guild is None
            or message.guild.id != self.settings.guild_id
            or message.channel.id != self.settings.channel_id
            or message.author.id not in self.allowed_user_ids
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
