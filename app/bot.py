import asyncio
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

import discord
from discord import app_commands

from .archive import FILE_FORMATS, ArchiveError, create_archive
from .config import ConfigError, Settings, load_settings, parse_address
from .jobs import JobStore
from .mailer import DeliveryUncertain, MailFailed, MailTooLarge, build_mail, send_mail


log = logging.getLogger(__name__)
CHECK_DELIVERY = "메일 수락 여부가 불확실해 자동 재시도를 보류했습니다. 다시 보내기 전에 수신함을 확인해 주세요."
SMTP_FAILURE_REPLIES = {
    "connect": "메일 서버에 연결하지 못했습니다. 잠시 뒤 다시 보내 주세요.",
    "tls": "메일 서버와 암호화 연결을 설정하지 못했습니다. 봇 관리자에게 알려 주세요.",
    "auth": "메일 서버에서 발신 계정 인증에 실패했습니다. 봇 관리자에게 알려 주세요.",
    "sender": "메일 서버에서 발신 주소를 확인하는 단계에 실패했습니다. 봇 관리자에게 알려 주세요.",
    "recipient": "메일 서버에서 수신 주소를 확인하는 단계에 실패했습니다. 등록한 주소를 확인해 주세요.",
    "data": "메일 서버가 첨부 메일을 거절했습니다. 봇 관리자에게 알려 주세요.",
}


def previous_result(status: str | None) -> str:
    if status == "sent":
        return "이 전송에서 메일은 이미 발송됐습니다."
    if status == "failed":
        return "이 전송에서 메일 발송이 실패했습니다. 사진을 다시 보내 주세요."
    return CHECK_DELIVERY


def process_photos(
    job_id: int,
    attachments: list[discord.Attachment],
    settings: Settings,
    jobs: JobStore,
    *,
    recipient: str,
    resize: bool = False,
) -> str:
    try:
        status = jobs.status(job_id)
        if status is not None:
            log.info("Skipping job %s with existing status %s", job_id, status)
            return previous_result(status)

        log.info("Preparing photo ZIP for job %s", job_id)
        with TemporaryDirectory(prefix="discord-photo-mailer-") as temp:
            archive = create_archive(attachments, Path(temp), settings, resize=resize)
            payload = build_mail(archive, settings, recipient=recipient, resized=resize)

        if not jobs.claim(job_id):
            status = jobs.status(job_id)
            log.info("Skipping job %s with existing status %s", job_id, status)
            return previous_result(status)

        log.info("Starting SMTP send for job %s (mail size %.2f MB)", job_id, len(payload) / 1_000_000)
        started = monotonic()
        try:
            send_mail(payload, settings, recipient=recipient)
        except MailFailed as error:
            log.warning(
                "SMTP rejected or failed for job %s at %s after %.1fs (%s)",
                job_id, error.stage, monotonic() - started, type(error.__cause__).__name__,
            )
            jobs.finish(job_id, "failed")
            return SMTP_FAILURE_REPLIES[error.stage]
        except DeliveryUncertain as error:
            log.warning(
                "SMTP acceptance uncertain for job %s after %.1fs (%s)",
                job_id, monotonic() - started, type(error.__cause__).__name__,
            )
            jobs.finish(job_id, "uncertain")
            return "메일을 전송하는 중 연결이 끊겼습니다. " + CHECK_DELIVERY

        jobs.finish(job_id, "sent")
        log.info("SMTP accepted job %s after %.1fs", job_id, monotonic() - started)
        return "SMTP 서버가 사진 ZIP을 첨부한 메일을 수락했습니다."
    except ArchiveError as error:
        log.warning("Photo preparation failed for job %s: %s", job_id, error.reason)
        return str(error)
    except MailTooLarge:
        log.info("Mail size limit exceeded for job %s (limit %.2f MB)", job_id, settings.max_mail_bytes / 1_000_000)
        return "첨부 메일이 용량 한도를 넘었습니다. 사진을 나눠 보내 주세요."
    except OSError as error:
        log.warning("Attachment processing failed for job %s (%s)", job_id, type(error).__name__)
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
        self.command_guild = discord.Object(id=settings.guild_id)
        self.tree = app_commands.CommandTree(self)
        email_group = app_commands.Group(name="이메일", description="사진을 받을 이메일 주소를 관리합니다.")
        email_group.command(name="등록", description="내 사진을 받을 이메일 주소를 처음 등록합니다.")(
            self.register_email
        )
        email_group.command(name="변경", description="이미 등록한 수신 이메일 주소를 바꿉니다.")(self.change_email)
        email_group.command(name="확인", description="내가 등록한 수신 이메일 주소를 확인합니다.")(self.check_email)
        self.tree.add_command(email_group, guild=self.command_guild)
        self.tree.command(
            name="전송", description="이번에 선택한 사진을 이메일로 보냅니다.", guild=self.command_guild
        )(self.open_upload)

    async def setup_hook(self) -> None:
        try:
            await self.tree.sync(guild=self.command_guild)
        except discord.HTTPException as error:
            log.error("Discord command registration failed (HTTP %s)", error.status)
        else:
            log.info("Discord commands synced")

    def is_allowed(self, interaction: discord.Interaction) -> bool:
        if (
            interaction.guild_id != self.settings.guild_id
            or interaction.channel_id != self.settings.channel_id
            or interaction.user.bot
        ):
            return False
        permissions = interaction.permissions
        return permissions.view_channel and permissions.use_application_commands

    @app_commands.rename(email="주소")
    @app_commands.describe(email="사진 ZIP을 받을 이메일 주소")
    async def register_email(self, interaction: discord.Interaction, email: str) -> None:
        await self.save_email(interaction, email, change=False)

    @app_commands.rename(email="주소")
    @app_commands.describe(email="사진 ZIP을 받을 새 이메일 주소")
    async def change_email(self, interaction: discord.Interaction, email: str) -> None:
        await self.save_email(interaction, email, change=True)

    async def check_email(self, interaction: discord.Interaction) -> None:
        if not self.is_allowed(interaction):
            await interaction.response.send_message(
                "이 채널 또는 계정에서는 이메일 주소를 확인할 수 없습니다.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            recipient = await asyncio.to_thread(self.jobs.recipient, self.settings.guild_id, interaction.user.id)
        except sqlite3.Error as error:
            log.error("Could not read recipient (%s)", type(error).__name__)
            response = "이메일 주소를 확인하지 못했습니다. 잠시 후 다시 시도해 주세요."
        else:
            response = (
                f"등록된 수신 이메일은 {discord.utils.escape_markdown(recipient)}입니다."
                if recipient is not None
                else "등록된 이메일 주소가 없습니다. 먼저 /이메일 등록을 실행해 주세요."
            )
        await interaction.edit_original_response(content=response)

    async def save_email(self, interaction: discord.Interaction, email: str, *, change: bool) -> None:
        if not self.is_allowed(interaction):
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
                    "이메일 주소를 등록했습니다. 사진을 채널에 올린 뒤 메일로 보내기를 눌러 주세요."
                    if registered
                    else "이미 이메일 주소가 등록되어 있습니다. 주소를 바꾸려면 /이메일 변경을 실행해 주세요."
                )
        except sqlite3.Error as error:
            log.error("Could not save recipient (%s)", type(error).__name__)
            response = "이메일 주소를 저장하지 못했습니다. 잠시 후 다시 시도해 주세요."
        await interaction.edit_original_response(content=response)

    async def open_upload(self, interaction: discord.Interaction) -> None:
        if not self.is_allowed(interaction):
            await interaction.response.send_message("이 채널 또는 계정에서는 전송할 수 없습니다.", ephemeral=True)
            return
        await interaction.response.send_modal(PhotoUpload(self, interaction.id, interaction.user.id))

    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or message.guild.id != self.settings.guild_id
            or message.channel.id != self.settings.channel_id
            or message.author.bot
            or message.webhook_id is not None
            or not message.attachments
        ):
            return

        if not isinstance(message.author, discord.Member) or isinstance(message.channel, discord.PartialMessageable):
            return
        permissions = message.channel.permissions_for(message.author)
        if not (permissions.view_channel and permissions.use_application_commands):
            return

        photos = [
            attachment for attachment in message.attachments
            if FILE_FORMATS.get(Path(attachment.filename).suffix.lower()) in self.settings.image_formats
        ]
        if not photos:
            return

        confirmation = PhotoConfirmation(self, message.id, message.author.id, photos)
        confirmation.prompt = await message.reply(
            f"방금 올린 사진 {len(photos)}장을 이메일로 보내시겠어요?",
            mention_author=False,
            view=confirmation,
        )

    async def send_attachments(
        self, interaction: discord.Interaction, job_id: int, attachments: list[discord.Attachment]
    ) -> None:
        if not self.is_allowed(interaction):
            await interaction.response.send_message("이 채널 또는 계정에서는 전송할 수 없습니다.", ephemeral=True)
            return
        if not attachments:
            await interaction.response.send_message("보낼 사진을 한 장 이상 선택해 주세요.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        response = await self.send_job(job_id, interaction.user.id, attachments)
        await interaction.edit_original_response(content=response)

    async def send_job(
        self, job_id: int, user_id: int, attachments: list[discord.Attachment], *, resize: bool = False
    ) -> str:
        log.info("Photo job %s submitted (%d attachments)", job_id, len(attachments))
        async with self.job_lock:
            try:
                recipient = await asyncio.to_thread(
                    self.jobs.recipient, self.settings.guild_id, user_id
                )
                if recipient is None:
                    log.info("Cannot send job %s without a registered recipient", job_id)
                    return "사진을 보내려면 먼저 /이메일 등록 명령으로 받을 주소를 등록해 주세요."
                return await asyncio.to_thread(
                    process_photos, job_id, attachments, self.settings, self.jobs, recipient=recipient, resize=resize
                )
            except sqlite3.Error as error:
                log.error("Could not record or read job %s (%s)", job_id, type(error).__name__)
                return "발송 상태를 확인하지 못했습니다. 다시 보내기 전에 수신함을 확인해 주세요."


class PhotoConfirmation(discord.ui.View):
    def __init__(
        self, bot: PhotoMailer, job_id: int, user_id: int, photos: list[discord.Attachment]
    ) -> None:
        super().__init__(timeout=300)
        self.bot = bot
        self.job_id = job_id
        self.user_id = user_id
        self.photos = photos
        self.prompt: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id or not self.bot.is_allowed(interaction):
            await interaction.response.send_message(
                "사진을 올린 사람만 이 발송을 확인하거나 취소할 수 있습니다.", ephemeral=True
            )
            return False
        if self.is_finished():
            await interaction.response.send_message("이미 닫힌 발송 확인입니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="메일로 보내기", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.close_prompt("메일 발송을 요청했습니다.")
        response = await self.bot.send_job(self.job_id, self.user_id, self.photos, resize=True)
        await interaction.edit_original_response(content=response)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="메일 발송을 취소했습니다.", view=None)

    async def on_timeout(self) -> None:
        await self.close_prompt("확인 시간이 지났습니다. 메일을 보내려면 사진을 다시 올려 주세요.")

    async def close_prompt(self, content: str) -> None:
        if self.prompt is not None:
            try:
                await self.prompt.edit(content=content, view=None)
            except discord.HTTPException as error:
                log.info("Could not update photo confirmation for job %s (HTTP %s)", self.job_id, error.status)


class PhotoUpload(discord.ui.Modal, title="사진 전송"):
    def __init__(self, bot: PhotoMailer, job_id: int, user_id: int) -> None:
        super().__init__(timeout=900)
        self.bot = bot
        self.job_id = job_id
        self.user_id = user_id
        self.files = discord.ui.FileUpload(min_values=1, max_values=min(10, bot.settings.max_attachments))
        self.add_item(discord.ui.Label(text="보낼 사진", component=self.files))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("본인이 연 전송 창에서 사진을 선택해 주세요.", ephemeral=True)
            return
        await self.bot.send_attachments(interaction, self.job_id, self.files.values)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        settings = load_settings()
        jobs = JobStore(settings.database_path)
    except (ConfigError, OSError, sqlite3.Error) as error:
        raise SystemExit(f"Startup failed: {error}") from None
    PhotoMailer(settings, jobs).run(settings.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
