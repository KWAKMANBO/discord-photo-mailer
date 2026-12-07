from http import HTTPStatus
from http.client import HTTPException
import logging
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_STORED, ZipFile

from .config import Settings
from .images import ImageResizeError, resize_photo


log = logging.getLogger(__name__)
DOWNLOAD_USER_AGENT = "DiscordPhotoMailer/1.0"
DOWNLOAD_LIMIT_REPLY = "사진 용량이 너무 큽니다. 사진을 나눠 보내 주세요."
INCOMPLETE_DOWNLOAD_REPLY = "사진을 온전히 내려받지 못했습니다. 사진을 다시 보내 주세요."
STORAGE_ERROR_REPLY = "사진을 저장하지 못했습니다. 잠시 후 다시 보내 주세요."


class ArchiveError(ValueError):
    def __init__(self, message: str, *, reason: str):
        super().__init__(message)
        self.reason = reason


FILE_FORMATS = {
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".png": "png",
    ".gif": "gif",
    ".webp": "webp",
    ".heic": "heic",
}
HEIC_BRANDS = {b"heic", b"heix", b"heim", b"heis"}


def has_heic_brand(header: bytes) -> bool:
    if header[4:8] != b"ftyp":
        return False
    box_size = int.from_bytes(header[:4], "big")
    brand_start = 8
    if box_size == 1:
        box_size = int.from_bytes(header[8:16], "big")
        brand_start = 16
    compatible_start = brand_start + 8  # Skip major_brand and minor_version.
    if not compatible_start <= box_size <= len(header) or (box_size - compatible_start) % 4:
        return False
    return any(header[offset:offset + 4] in HEIC_BRANDS for offset in range(compatible_start, box_size, 4))


def image_format(header: bytes) -> str | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if has_heic_brand(header):
        return "heic"
    return None


def archive_name(filename: str, used: set[str]) -> str:
    basename = re.split(r"[/\\]", filename)[-1]
    path = Path(re.sub(r'[<>:"|?*\x00-\x1f]', "_", basename).strip(" ."))
    stem = path.stem.strip(" .") or "photo"
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])", stem.split(".")[0]):
        stem = f"_{stem}"
    candidate = f"{stem}{path.suffix}"
    index = 2
    while candidate.casefold() in used:
        candidate = f"{stem}-{index}{path.suffix}"
        index += 1
    used.add(candidate.casefold())
    return candidate


def create_archive(attachments, directory: Path, settings: Settings, *, resize: bool = False) -> Path:
    if len(attachments) > settings.max_attachments:
        raise ArchiveError(
            "사진이 너무 많습니다. 사진을 나눠 보내 주세요.",
            reason=f"attachment count limit exceeded (count {len(attachments)}, limit {settings.max_attachments})",
        )
    used_names: set[str] = set()
    files = []
    for number, attachment in enumerate(attachments, start=1):
        name = archive_name(attachment.filename, used_names)
        expected_format = FILE_FORMATS.get(Path(name).suffix.lower())
        if expected_format not in settings.image_formats:
            raise ArchiveError(
                "지원하는 형식의 사진만 선택해 주세요.",
                reason=f"unsupported attachment format (attachment {number}, format {expected_format or 'unknown'})",
            )
        files.append((attachment, name, expected_format))

    archive_path = directory / "photos.zip"
    download_limit = settings.max_resize_download_bytes if resize else settings.max_download_bytes
    remaining = download_limit
    resized_names: set[str] = set()
    with ZipFile(archive_path, "w", compression=ZIP_STORED) as archive:
        for index, (attachment, name, expected_format) in enumerate(files):
            local_path = directory / f"attachment-{index}"
            request = Request(
                attachment.url, headers={"User-Agent": DOWNLOAD_USER_AGENT, "Accept-Encoding": "identity"}
            )
            attachment_number = index + 1
            size_limit_reason = (
                f"download size limit exceeded (attachment {attachment_number}, "
                f"total limit {download_limit / 1_000_000:.2f} MB)"
            )
            with local_path.open("wb") as file:
                # Disk writes raise ArchiveError so they stay distinct from network I/O failures.
                try:
                    with urlopen(request, timeout=30) as download:
                        if download.status != HTTPStatus.OK or download.getheader("Content-Range") is not None:
                            raise ArchiveError(
                                INCOMPLETE_DOWNLOAD_REPLY,
                                reason=f"unexpected attachment response (attachment {attachment_number}, HTTP {download.status})",
                            )
                        # HTTPResponse.length counts down as bytes are read. Chunked responses
                        # verify the terminating chunk while reading instead.
                        response_size = download.length
                        chunked = download.chunked
                        if response_size is None and not chunked:
                            raise ArchiveError(
                                INCOMPLETE_DOWNLOAD_REPLY,
                                reason=f"attachment response has no verifiable body length (attachment {attachment_number})",
                            )
                        if response_size is not None and response_size > remaining:
                            raise ArchiveError(DOWNLOAD_LIMIT_REPLY, reason=size_limit_reason)
                        header_size = 4096 if expected_format == "heic" else 12
                        read_size = min(header_size, remaining + 1)
                        header = download.read(read_size)
                        if len(header) > remaining:
                            raise ArchiveError(DOWNLOAD_LIMIT_REPLY, reason=size_limit_reason)
                        if response_size is not None and len(header) < min(read_size, response_size):
                            raise _incomplete_download(attachment_number, len(header), response_size)
                        detected_format = image_format(header)
                        if detected_format != expected_format:
                            raise ArchiveError(
                                "파일 형식과 확장자가 일치하는 사진을 선택해 주세요.",
                                reason=(
                                    f"attachment format mismatch (attachment {attachment_number}, "
                                    f"expected {expected_format}, detected {detected_format or 'unknown'})"
                                ),
                            )
                        downloaded = len(header)
                        _write_chunk(file, header, attachment_number)
                        while chunk := download.read(min(64 * 1024, remaining - downloaded + 1)):
                            downloaded += len(chunk)
                            if downloaded > remaining:
                                raise ArchiveError(DOWNLOAD_LIMIT_REPLY, reason=size_limit_reason)
                            _write_chunk(file, chunk, attachment_number)
                except HTTPError as error:
                    raise ArchiveError(
                        "Discord에서 사진을 내려받지 못했습니다. 사진을 다시 보내 주세요.",
                        reason=f"Discord attachment download failed (attachment {attachment_number}, HTTP {error.code})",
                    ) from error
                except (OSError, HTTPException) as error:
                    raise ArchiveError(
                        STORAGE_ERROR_REPLY,
                        reason=f"Discord attachment download failed (attachment {attachment_number}, {type(error).__name__})",
                    ) from error
            if response_size is not None and downloaded != response_size:
                raise _incomplete_download(attachment_number, downloaded, response_size)
            if downloaded != attachment.size:
                log.info(
                    "Attachment %d size differs from Discord metadata (reported %.2f MB, downloaded %.2f MB, response %s)",
                    attachment_number,
                    attachment.size / 1_000_000,
                    downloaded / 1_000_000,
                    "chunked" if chunked else f"Content-Length {response_size / 1_000_000:.2f} MB",
                )
            remaining -= downloaded
            if resize:
                resized_path = directory / "resized-image"
                try:
                    suffix = resize_photo(local_path, resized_path, expected_format)
                except ImageResizeError as error:
                    raise ArchiveError(
                        f"{attachment_number}번째 사진을 축소할 수 없습니다. 사진을 다시 저장해 보내 주세요.",
                        reason=f"attachment resize failed (attachment {attachment_number}, {error})",
                    ) from error
                resized_name = archive_name(str(Path(name).with_suffix(suffix)), resized_names)
                archive.write(resized_path, resized_name)
                resized_path.unlink()
            else:
                archive.write(local_path, name)
            local_path.unlink()
    if resize:
        log.info(
            "Resized photos for ZIP (%d attachments, downloaded %.2f MB, ZIP %.2f MB)",
            len(files),
            (download_limit - remaining) / 1_000_000,
            archive_path.stat().st_size / 1_000_000,
        )
    return archive_path


def _incomplete_download(attachment_number: int, downloaded: int, expected_size: int) -> ArchiveError:
    return ArchiveError(
        INCOMPLETE_DOWNLOAD_REPLY,
        reason=(
            f"incomplete attachment download (attachment {attachment_number}, "
            f"received {downloaded / 1_000_000:.6f} MB of {expected_size / 1_000_000:.6f} MB)"
        ),
    )


def _write_chunk(file, chunk: bytes, attachment_number: int) -> None:
    try:
        file.write(chunk)
    except OSError as error:
        raise ArchiveError(
            STORAGE_ERROR_REPLY,
            reason=f"temporary attachment write failed (attachment {attachment_number}, {type(error).__name__})",
        ) from error
