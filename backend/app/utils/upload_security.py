"""Upload validation and /uploads static serving defense-in-depth helpers."""
from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import re
import typing
import zipfile

from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import PlainTextResponse, Response
from starlette.types import Scope

# Active/executable web file extensions that must never be uploaded or served from /uploads.
BLOCKED_WEB_EXTENSIONS = frozenset({
    ".html", ".htm", ".xhtml", ".shtml", ".mhtml", ".mht",
    ".svg", ".svgz",
    ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
    ".xml", ".xsl", ".xslt",
    ".php", ".phtml", ".phar", ".php3", ".php4", ".php5", ".php7", ".php8",
    ".jsp", ".jspx", ".asp", ".aspx", ".ashx", ".asmx",
    ".swf", ".hta", ".htc", ".htaccess",
    ".cgi", ".pl", ".py", ".rb", ".sh", ".bash", ".bat", ".cmd", ".ps1", ".exe", ".dll",
})

AVATAR_ALLOWED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp"})
SAFE_INLINE_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"})
SERVABLE_UPLOAD_EXTENSIONS = frozenset({
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
    ".pdf", ".doc", ".docx", ".ofd",
})

MAX_AVATAR_SIZE = 5 * 1024 * 1024  # 5MB

UPLOAD_CSP = "default-src 'none'; sandbox"
UPLOAD_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": UPLOAD_CSP,
}

_EXTENSION_TOKEN_RE = re.compile(r"^\.[a-z][a-z0-9]{0,7}$")

_IMAGE_FORMAT_BY_EXT = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".gif": "GIF",
    ".webp": "WEBP",
    ".bmp": "BMP",
}

_CANONICAL_EXT_BY_IMAGE_FORMAT = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "GIF": ".gif",
    "WEBP": ".webp",
    "BMP": ".bmp",
}


def _sanitize_and_extract_suffixes(filename: typing.Optional[str]) -> tuple[str, list[str]]:
    if not filename or not filename.strip():
        raise HTTPException(status_code=400, detail="文件名不能为空")
    raw = filename.strip()
    if "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw:
        raise HTTPException(status_code=400, detail="非法文件名")
    if raw.startswith(".") or raw.endswith("."):
        raise HTTPException(status_code=400, detail="非法文件名")
    suffixes = [suffix.lower() for suffix in Path(raw).suffixes]
    if not suffixes:
        raise HTTPException(status_code=400, detail="文件缺少扩展名")
    return raw, suffixes


def _detect_raster_image_magic(content: bytes) -> typing.Optional[str]:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if content.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "GIF"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "WEBP"
    if content.startswith(b"BM"):
        return "BMP"
    return None


def _verify_raster_image(content: bytes, expected_format: str) -> str:
    magic_format = _detect_raster_image_magic(content)
    if magic_format != expected_format:
        raise HTTPException(status_code=400, detail="文件内容与图片格式不匹配")
    try:
        with Image.open(BytesIO(content)) as img:
            actual_format = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(status_code=400, detail="无效的图片文件内容")
    if actual_format != expected_format:
        raise HTTPException(status_code=400, detail="文件内容与图片格式不匹配")
    return _CANONICAL_EXT_BY_IMAGE_FORMAT[expected_format]


def _verify_document_magic(content: bytes, ext: str) -> None:
    if ext in _IMAGE_FORMAT_BY_EXT:
        _verify_raster_image(content, _IMAGE_FORMAT_BY_EXT[ext])
        return
    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="无效的 PDF 文件内容")
        return
    if ext == ".docx":
        if not content.startswith(b"PK\x03\x04") or not zipfile.is_zipfile(BytesIO(content)):
            raise HTTPException(status_code=400, detail="无效的 DOCX 文件内容")
        return
    if ext == ".doc":
        is_ole2 = content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
        is_rtf = content.lstrip().startswith(b"{\\rtf")
        if not (is_ole2 or is_rtf):
            raise HTTPException(status_code=400, detail="无效的 DOC 文件内容")
        return
    raise HTTPException(status_code=400, detail="不支持的文件格式")


def validate_avatar_upload(filename: typing.Optional[str], content: bytes) -> str:
    """Validate avatar filename, extension allowlist, size limit, and real image bytes."""
    _, suffixes = _sanitize_and_extract_suffixes(filename)
    final_ext = suffixes[-1]

    if any(suffix in BLOCKED_WEB_EXTENSIONS for suffix in suffixes):
        raise HTTPException(status_code=400, detail="不允许上传可执行或脚本类文件")

    # Reject deceptive double extensions such as shell.php.png or avatar.jpg.png.
    for earlier in suffixes[:-1]:
        if _EXTENSION_TOKEN_RE.match(earlier):
            raise HTTPException(status_code=400, detail="不允许使用双重扩展名")

    if final_ext not in AVATAR_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="仅支持 JPG、JPEG、PNG、GIF、WebP 格式的头像图片",
        )

    if not content:
        raise HTTPException(status_code=400, detail="上传文件不能为空")
    if len(content) > MAX_AVATAR_SIZE:
        raise HTTPException(status_code=413, detail="头像文件大小不能超过 5MB")

    expected_format = _IMAGE_FORMAT_BY_EXT[final_ext]
    return _verify_raster_image(content, expected_format)


def validate_document_upload(
    filename: typing.Optional[str],
    content: bytes,
    allowed_extensions: typing.Iterable[str],
    max_size: int,
) -> str:
    """Validate document/attachment filename, extension allowlist, size, and magic bytes."""
    _, suffixes = _sanitize_and_extract_suffixes(filename)
    final_ext = suffixes[-1]
    normalized_allowed = {
        ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        for ext in allowed_extensions
    }

    if any(suffix in BLOCKED_WEB_EXTENSIONS for suffix in suffixes):
        raise HTTPException(status_code=400, detail="不允许上传可执行或脚本类文件")

    if final_ext not in normalized_allowed:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式，允许：{', '.join(sorted(normalized_allowed))}",
        )

    if not content:
        raise HTTPException(status_code=400, detail="上传文件不能为空")
    if len(content) > max_size:
        raise HTTPException(status_code=413, detail="文件超过大小限制")

    _verify_document_magic(content, final_ext)
    return final_ext


def _validate_served_upload_path(path: str) -> typing.Optional[str]:
    """Return normalized extension if path is allowed to be served, else None."""
    if not path or "\\" in path:
        return None
    parts = [part for part in path.split("/") if part]
    if not parts:
        return None
    for part in parts:
        if part in (".", "..") or part.startswith("."):
            return None

    basename = parts[-1].rstrip(" .")
    if not basename or basename.startswith("."):
        return None

    suffixes = [suffix.lower() for suffix in Path(basename).suffixes]
    if not suffixes:
        return None
    if any(suffix in BLOCKED_WEB_EXTENSIONS for suffix in suffixes):
        return None

    final_ext = suffixes[-1]
    if final_ext not in SERVABLE_UPLOAD_EXTENSIONS:
        return None
    return final_ext


def _apply_upload_headers(response: Response, ext: typing.Optional[str]) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = UPLOAD_CSP
    if response.status_code == 200 and ext and ext not in SAFE_INLINE_IMAGE_EXTENSIONS:
        response.headers["Content-Disposition"] = "attachment"
    return response


class HardenedUploadsStaticFiles(StaticFiles):
    """StaticFiles mount for /uploads with extension blocking and security headers."""

    def __init__(
        self,
        *,
        directory: typing.Optional[str] = None,
        directory_getter: typing.Optional[typing.Callable[[], str]] = None,
    ) -> None:
        self._directory_getter = directory_getter
        super().__init__(directory=directory, check_dir=False)

    def _current_directories(self) -> list[str]:
        if self._directory_getter is not None:
            current_dir = self._directory_getter()
            return [current_dir] if current_dir else []
        return [str(d) for d in self.all_directories]

    def lookup_path(
        self, path: str
    ) -> typing.Tuple[str, typing.Optional[os.stat_result]]:
        for directory in self._current_directories():
            joined_path = os.path.join(directory, path)
            full_path = os.path.realpath(joined_path)
            real_dir = os.path.realpath(directory)
            if os.path.commonpath([full_path, real_dir]) != real_dir:
                continue
            try:
                return full_path, os.stat(full_path)
            except (FileNotFoundError, NotADirectoryError):
                continue
        return "", None

    async def get_response(self, path: str, scope: Scope) -> Response:
        if scope["method"] not in ("GET", "HEAD"):
            return PlainTextResponse(
                "Method Not Allowed",
                status_code=405,
                headers=UPLOAD_SECURITY_HEADERS,
            )

        ext = _validate_served_upload_path(path)
        if ext is None:
            return PlainTextResponse(
                "Forbidden",
                status_code=403,
                headers=UPLOAD_SECURITY_HEADERS,
            )

        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            return PlainTextResponse(
                str(exc.detail),
                status_code=exc.status_code,
                headers=UPLOAD_SECURITY_HEADERS,
            )
        return _apply_upload_headers(response, ext)
