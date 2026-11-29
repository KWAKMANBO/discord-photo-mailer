from http.client import HTTPException
import logging
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_STORED, ZipFile

from .config import Settings


log = logging.getLogger(__name__)
DOWNLOAD_USER_AGENT = "DiscordPhotoMailer/1.0"


class ArchiveError(ValueError):
    pass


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


def create_archive(attachments, directory: Path, settings: Settings) -> Path:
    if len(attachments) > settings.max_attachments:
        raise ArchiveError("사진이 너무 많습니다. 사진을 나눠 선택해 /전송을 다시 실행해 주세요.")
    if sum(item.size for item in attachments) > settings.max_download_bytes:
        raise ArchiveError("사진 용량이 너무 큽니다. 사진을 나눠 선택해 /전송을 다시 실행해 주세요.")

    used_names: set[str] = set()
    files = []
    for attachment in attachments:
        name = archive_name(attachment.filename, used_names)
        expected_format = FILE_FORMATS.get(Path(name).suffix.lower())
        if expected_format not in settings.image_formats:
            raise ArchiveError("지원하는 형식의 사진만 선택해 주세요.")
        files.append((attachment, name, expected_format))

    archive_path = directory / "photos.zip"
    remaining = settings.max_download_bytes
    with ZipFile(archive_path, "w", compression=ZIP_STORED) as archive:
        for index, (attachment, name, expected_format) in enumerate(files):
            local_path = directory / f"attachment-{index}"
            request = Request(attachment.url, headers={"User-Agent": DOWNLOAD_USER_AGENT})
            try:
                with urlopen(request, timeout=30) as download, local_path.open("wb") as file:
                    header_size = 4096 if expected_format == "heic" else 12
                    header = download.read(min(header_size, remaining + 1))
                    if len(header) > remaining:
                        raise ArchiveError("사진 용량이 너무 큽니다. 사진을 나눠 선택해 /전송을 다시 실행해 주세요.")
                    if image_format(header) != expected_format:
                        raise ArchiveError("파일 형식과 확장자가 일치하는 사진을 선택해 주세요.")
                    downloaded = len(header)
                    file.write(header)
                    while chunk := download.read(min(64 * 1024, remaining - downloaded + 1)):
                        downloaded += len(chunk)
                        if downloaded > remaining:
                            raise ArchiveError("사진 용량이 너무 큽니다. 사진을 나눠 선택해 /전송을 다시 실행해 주세요.")
                        file.write(chunk)
            except HTTPError as error:
                log.warning("Discord attachment download failed (HTTP %s)", error.code)
                raise ArchiveError("Discord에서 사진을 내려받지 못했습니다. /전송을 다시 실행해 주세요.") from error
            except (OSError, HTTPException) as error:
                log.warning("Attachment download or temporary file write failed (%s)", type(error).__name__)
                raise ArchiveError("사진을 저장하지 못했습니다. 잠시 후 /전송을 다시 실행해 주세요.") from error
            if downloaded != attachment.size:
                raise ArchiveError("사진을 온전히 내려받지 못했습니다. /전송을 다시 실행해 주세요.")
            remaining -= downloaded
            archive.write(local_path, name)
            local_path.unlink()
    return archive_path
