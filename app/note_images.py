"""Keep inline images immutable so existing Markdown versions can still display them."""
import hashlib
import re
from io import BytesIO
from pathlib import Path
from uuid import UUID

from flask import abort, current_app
from PIL import Image

from .storage import atomic_write

MAX_FILE_SIZE = 16 * 1024 * 1024
MAX_PIXELS = 64_000_000
FORMATS = {
    "AVIF": ("avif", "image/avif"),
    "GIF": ("gif", "image/gif"),
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
MIME = dict(FORMATS.values())
ASSET = re.compile(r"[0-9a-f]{64}\.(avif|gif|jpg|png|webp)")


def image_path(note, name):
    directory = Path(current_app.config["DATA_ROOT"]) / "note-images"
    return directory / str(UUID(str(note["storage_owner"]))) / str(note["id"]) / name


def read_upload(stream):
    content = stream.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        abort(413, "图片大小不能超过 16 MB")
    try:
        with Image.open(BytesIO(content), formats=list(FORMATS)) as image:
            if image.width * image.height > MAX_PIXELS:
                abort(400, "图片像素过大，请缩小后重试")
            suffix, _ = FORMATS[image.format]
            image.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        abort(400, "无法读取图片，请使用有效的 JPEG、PNG、WebP、GIF 或 AVIF 文件")
    return f"{hashlib.sha256(content).hexdigest()}.{suffix}", content


def store_image(note, name, content):
    path = image_path(note, name)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(path, content)
