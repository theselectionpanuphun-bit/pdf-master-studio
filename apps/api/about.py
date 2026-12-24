"""Version, copyright, licence texts and where the source code is (AGPL-3.0 sections 5, 6 and 13)."""
from __future__ import annotations

import webbrowser

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from shared.config import resource_root

VERSION = "1.2.1"
COPYRIGHT = "Copyright (C) 2026 Kasidit Y."
SOURCE_URL = "https://github.com/theselectionpanuphun-bit/pdf-master-studio"
router = APIRouter(tags=["about"])


def _text(*names: str) -> str:
    """The first file that exists: the installed program keeps them in licenses/, the sources elsewhere."""
    f = next((p for n in names if (p := resource_root() / n).is_file()), None)
    return f.read_text("utf-8") if f else ""


@router.get("/about")
def about():
    return {"version": VERSION, "copyright": COPYRIGHT, "source_url": SOURCE_URL}


@router.get("/licenses/{which}", response_class=PlainTextResponse)
def licence(which: str):
    return _text("licenses/LICENSE", "LICENSE") if which == "program" else \
        _text("licenses/THIRD-PARTY.txt", "docs/LICENSES.md")


def open_source_page() -> bool:
    return webbrowser.open(SOURCE_URL)  # a fixed address; only when the user presses the button
