"""Application settings, read from PMS_* environment variables or .env."""
from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


def resource_root() -> Path:
    """Folder holding bundled read-only resources (assets, web build, migrations)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PMS_",
                                      # An installed app may start in any folder; never trust a stray .env there.
                                      env_file=None if getattr(sys, "frozen", False) else ".env", extra="ignore")

    mode: Literal["desktop", "web"] = "web"
    database_url: str = ""
    storage_dir: Path = resource_root() / "storage"

    max_upload_mb: int = 200
    max_pages: int = 5000
    user_quota_mb: int = 5000
    temp_ttl_hours: int = 24
    max_revisions: int = 60

    allow_registration: bool = True
    cookie_secure: bool = False
    session_hours: int = 12
    admin_email: str = ""
    admin_password: str = ""

    tesseract_path: str = ""
    tessdata_dir: str = ""
    font_dirs: str = ""  # os.pathsep separated extra folders
    font_cache: str = ""
    job_workers: int = 1
    ocr_timeout_s: int = 180

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.storage_dir / 'pms.db').as_posix()}"

    def find_tesseract(self) -> str | None:
        root = resource_root()
        for c in (
            self.tesseract_path,
            root / "tesseract" / "tesseract.exe",
            root / ".tools" / "tesseract" / "Library" / "bin" / "tesseract.exe",
        ):
            if c and Path(c).is_file():
                return str(c)
        return shutil.which("tesseract")

    def find_tessdata(self) -> str | None:
        root = resource_root()
        for c in (self.tessdata_dir, root / "tessdata", root / ".tools" / "tessdata"):
            if c and (Path(c) / "eng.traineddata").is_file():
                return str(c)
        return os.environ.get("TESSDATA_PREFIX")

    def all_font_dirs(self) -> list[Path]:
        dirs = [resource_root() / "assets" / "fonts"]
        dirs.append(self.storage_dir / "fonts")
        dirs += [Path(p) for p in self.font_dirs.split(os.pathsep) if p]
        if sys.platform == "win32":
            dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
            if la := os.environ.get("LOCALAPPDATA"):
                dirs.append(Path(la) / "Microsoft" / "Windows" / "Fonts")
        else:
            dirs += [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
        return [d for d in dirs if d.is_dir()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    # pythainlp would otherwise create a folder in the user's home directory
    os.environ.setdefault("PYTHAINLP_DATA", str(s.storage_dir.absolute() / "cache" / "pythainlp"))
    return s
