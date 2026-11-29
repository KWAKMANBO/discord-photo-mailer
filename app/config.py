from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
import os
from pathlib import Path
import re


DEFAULT_IMAGE_FORMATS = "jpeg,png,gif,webp,heic"
IMAGE_FORMATS = frozenset(DEFAULT_IMAGE_FORMATS.split(","))


class ConfigError(ValueError):
    pass


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is required")
    return value


def positive_int(name: str, default: int | None = None) -> int:
    value = required(name) if default is None else os.environ.get(name, str(default))
    try:
        number = int(value)
    except ValueError:
        raise ConfigError(f"{name} must be a positive integer") from None
    if number <= 0:
        raise ConfigError(f"{name} must be a positive integer")
    return number


def parse_address(value: str, *, require_dns_domain: bool = False) -> str:
    value = value.strip()
    if not value or len(value) > 254 or not value.isascii():
        raise ValueError("Invalid email address")
    try:
        parsed = Address(addr_spec=value)
    except (HeaderParseError, IndexError):
        raise ValueError("Invalid email address") from None
    if parsed.addr_spec != value or not parsed.domain:
        raise ValueError("Invalid email address")
    if require_dns_domain:
        labels = parsed.domain.split(".")
        if len(labels) < 2 or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label, re.IGNORECASE)
            for label in labels
        ):
            raise ValueError("Invalid email domain")
    return value


def address(name: str) -> str:
    value = required(name)
    try:
        return parse_address(value)
    except ValueError:
        raise ConfigError(f"{name} must be a single ASCII email address") from None


@dataclass(frozen=True)
class Settings:
    discord_token: str = field(repr=False)
    guild_id: int
    channel_id: int
    user_id: int
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str = field(repr=False)
    mail_from: str
    image_formats: frozenset[str]
    max_attachments: int
    max_download_bytes: int
    max_mail_bytes: int
    database_path: Path
    additional_user_ids: frozenset[int] = field(default_factory=frozenset)


def load_settings() -> Settings:
    formats = frozenset(
        item.strip().lower()
        for item in os.environ.get("ALLOWED_IMAGE_FORMATS", DEFAULT_IMAGE_FORMATS).split(",")
    )
    if not formats <= IMAGE_FORMATS:
        raise ConfigError("ALLOWED_IMAGE_FORMATS must list jpeg, png, gif, webp or heic")

    port = positive_int("SMTP_PORT", 587)
    if port > 65535:
        raise ConfigError("SMTP_PORT must be at most 65535")

    username = os.environ.get("SMTP_USERNAME", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    if bool(username) != bool(password):
        raise ConfigError("SMTP_USERNAME and SMTP_PASSWORD must be set together")
    state_directory = Path(os.environ.get("STATE_DIRECTORY", "state"))
    database_path = Path(os.environ.get("JOBS_DB_PATH") or state_directory / "jobs.sqlite3")
    extra_users = os.environ.get("DISCORD_ADDITIONAL_USER_IDS", "").strip()
    try:
        additional_user_ids = frozenset(int(item) for item in extra_users.split(",")) if extra_users else frozenset()
        if any(user_id <= 0 for user_id in additional_user_ids):
            raise ValueError
    except ValueError:
        raise ConfigError("DISCORD_ADDITIONAL_USER_IDS must contain comma-separated positive IDs") from None

    return Settings(
        discord_token=required("DISCORD_TOKEN"),
        guild_id=positive_int("DISCORD_GUILD_ID"),
        channel_id=positive_int("DISCORD_CHANNEL_ID"),
        user_id=positive_int("DISCORD_USER_ID"),
        smtp_host=required("SMTP_HOST"),
        smtp_port=port,
        smtp_username=username,
        smtp_password=password,
        mail_from=address("MAIL_FROM"),
        image_formats=formats,
        max_attachments=positive_int("MAX_ATTACHMENTS", 10),
        max_download_bytes=positive_int("MAX_DOWNLOAD_BYTES", 15 * 1024 * 1024),
        max_mail_bytes=positive_int("MAX_MAIL_BYTES", 25 * 1024 * 1024),
        database_path=database_path,
        additional_user_ids=additional_user_ids,
    )
