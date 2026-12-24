"""Qt window hosting the shared React UI."""
from __future__ import annotations

import functools
import json
import logging
from concurrent.futures import Future
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QLineEdit, QMainWindow, QMessageBox

from image_engine.from_images import SUFFIXES
from shared.config import resource_root
from shared.exceptions import PMSError

from .main import APP, SOCKET, Backend

log = logging.getLogger("pms.desktop")


class GuiCalls(QObject):
    """Runs a function on the GUI thread for an API thread and returns its result."""

    _sig = Signal(object, object, object)

    def __init__(self):
        super().__init__()
        self._sig.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fut: Future, fn, args):
        try:
            fut.set_result(fn(*args))
        except Exception as e:
            fut.set_exception(e)

    def wrap(self, fn):
        def call(*args):
            f: Future = Future()
            self._sig.emit(f, fn, args)
            return f.result()
        return call


class Page(QWebEnginePage):
    def __init__(self, profile, parent, origin: str):
        super().__init__(profile, parent)
        self.origin = origin

    def acceptNavigationRequest(self, url: QUrl, kind, main_frame: bool) -> bool:
        ok = url.toString().startswith(self.origin + "/") or url.scheme() in ("blob", "about", "data")
        if not ok:
            log.warning("blocked navigation to %s", url.host())
        return ok

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            log.error("ui: %s (%s:%s)", message, source.rsplit("/", 1)[-1], line)


class Window(QMainWindow):
    def __init__(self, backend: Backend, state_file: Path):
        super().__init__()
        self.backend, self.state_file = backend, state_file
        self.folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon(str(resource_root() / "assets" / "icon.ico")))
        self.setMinimumSize(900, 600)
        self.view = QWebEngineView(self)
        self.profile = QWebEngineProfile(self)  # off the record: no cookies or cache on disk
        self.profile.downloadRequested.connect(self._download)
        page = Page(self.profile, self.view, backend.url)
        s = page.settings()
        A = QWebEngineSettings.WebAttribute
        s.setAttribute(A.FullScreenSupportEnabled, True)
        s.setAttribute(A.JavascriptCanAccessClipboard, True)
        s.setAttribute(A.LocalContentCanAccessFileUrls, False)
        s.setAttribute(A.PluginsEnabled, False)
        page.fullScreenRequested.connect(self._fullscreen)
        page.renderProcessTerminated.connect(self._crashed)
        page.titleChanged.connect(lambda t: self.setWindowTitle(t or APP))
        self.view.setPage(page)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setCentralWidget(self.view)
        try:
            st = json.loads(state_file.read_text("utf-8"))
            self.resize(int(st["w"]), int(st["h"]))
            if st.get("max"):
                self.setWindowState(Qt.WindowState.WindowMaximized)
        except (OSError, ValueError, KeyError, TypeError):
            self.resize(1360, 860)
        self.timer = QTimer(self)
        self.timer.timeout.connect(backend.ensure_worker)
        self.timer.start(3000)

    # --- navigation -----------------------------------------------------------
    def launch(self, doc: str = "") -> None:
        from apps.api import desktop

        q = f"&open={doc}" if doc else ""
        self.view.load(QUrl(f"{self.backend.url}/api/desktop/launch?token={desktop.new_launch_token()}{q}"))

    def open_files(self, files: list[str]) -> None:
        doc = ""
        pics = [f for f in files if Path(f).suffix.lower() in SUFFIXES]
        if pics:  # opened from Explorer: all of them become one document
            try:
                doc = self.backend.import_images(pics)
            except PMSError as e:
                QMessageBox.warning(self, APP, f"เปิดรูปไม่ได้\n{e.message}")
        for f in files:
            if f in pics:
                continue
            try:
                doc = self.backend.import_file(f)
            except PMSError as e:
                if e.code == "password_required":
                    doc = self._with_password(f) or doc
                else:
                    QMessageBox.warning(self, APP, f"เปิดไฟล์ไม่ได้: {Path(f).name}\n{e.message}")
        if doc or not files:
            self.launch(doc)
        elif self.view.url().isEmpty():
            self.launch()

    def _with_password(self, f: str) -> str:
        label = f"{Path(f).name}\nไฟล์นี้มีรหัสผ่าน:"
        while True:
            pw, ok = QInputDialog.getText(self, APP, label, QLineEdit.EchoMode.Password)
            if not ok:
                return ""
            try:
                return self.backend.import_file(f, pw)
            except PMSError as e:
                label = f"{Path(f).name}\n{e.message}"

    # --- dialogs used by the API ------------------------------------------------
    def ask_open(self, kind: str = "any") -> list[str]:
        pics = "รูปภาพ (" + " ".join("*" + s for s in SUFFIXES) + ")"
        both = "PDF และรูปภาพ (*.pdf " + " ".join("*" + s for s in SUFFIXES) + ")"
        title, flt = {"pdf": ("เปิด PDF", "PDF (*.pdf)"), "image": ("เลือกรูปภาพ", pics)}.get(
            kind, ("เปิด PDF หรือรูปภาพ", f"{both};;PDF (*.pdf);;{pics}"))
        files, _ = QFileDialog.getOpenFileNames(self, title, self.folder, flt)
        if files:
            self.folder = str(Path(files[0]).parent)
        return files

    def ask_save(self, name: str, flt: str) -> str:
        path, _ = QFileDialog.getSaveFileName(self, "บันทึกเป็น", str(Path(self.folder) / name), flt)
        if path:
            self.folder = str(Path(path).parent)
        return path

    def ask_folder(self) -> str:
        path = QFileDialog.getExistingDirectory(self, "เลือกโฟลเดอร์", self.folder)
        self.folder = path or self.folder
        return path

    def ask_print(self, title: str):
        from . import printing

        printer = printing.ask(self, title)
        return functools.partial(printing.render, printer) if printer else None

    # --- web view events ----------------------------------------------------------
    def _download(self, item) -> None:
        path = self.ask_save(item.downloadFileName(), "ทุกไฟล์ (*.*)")
        if not path:
            return item.cancel()
        item.setDownloadDirectory(str(Path(path).parent))
        item.setDownloadFileName(Path(path).name)
        item.accept()

    def _fullscreen(self, req) -> None:
        req.accept()
        if req.toggleOn():
            self._was_max = self.isMaximized()
            self.showFullScreen()
        elif self._was_max:
            self.showMaximized()
        else:
            self.showNormal()

    def _crashed(self, status, code) -> None:
        if status != QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            log.error("renderer terminated: %s %s", status, code)
            QTimer.singleShot(500, self.launch)  # every edit is already stored as a revision

    def closeEvent(self, e) -> None:
        size = self.normalGeometry()
        try:
            self.state_file.write_text(json.dumps({"w": size.width(), "h": size.height(), "max": self.isMaximized()}))
        except OSError:
            log.exception("window state")
        # The page must go before its profile.
        page = self.view.page()
        self.view.setPage(None)
        page.deleteLater()
        super().closeEvent(e)

    def raise_front(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()


def _hand_over(name: str, files: list[str]) -> bool:
    """Give the files to a running instance."""
    s = QLocalSocket()
    s.connectToServer(name)
    if not s.waitForConnected(400):
        return False
    s.write(json.dumps(files).encode())
    s.waitForBytesWritten(2000)
    s.disconnectFromServer()
    if s.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        s.waitForDisconnected(2000)
    return True


def run(data: Path, files: list[str], on_ready=None) -> int:
    import hashlib

    app = QApplication.instance() or QApplication([APP])
    app.setApplicationName(APP)
    name = f"{SOCKET}-{hashlib.sha256(str(data).encode()).hexdigest()[:12]}"  # one instance per data folder
    if _hand_over(name, files):
        return 0
    try:
        backend = Backend()
        backend.start()
    except Exception as e:
        log.exception("start")
        QMessageBox.critical(None, APP, f"เริ่มโปรแกรมไม่ได้\n{e}\n\nบันทึกอยู่ที่ {data / 'logs'}")
        return 1
    from apps.api import desktop

    win, gui = Window(backend, data / "window.json"), GuiCalls()
    desktop.dialogs.update(open=gui.wrap(win.ask_open), save=gui.wrap(win.ask_save), folder=gui.wrap(win.ask_folder),
                           print=gui.wrap(win.ask_print))
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def incoming():
        c = server.nextPendingConnection()
        buf = bytearray()

        def done():
            buf.extend(bytes(c.readAll()))
            c.deleteLater()
            win.raise_front()
            try:
                new = [str(f) for f in json.loads(bytes(buf) or b"[]")]
            except ValueError:
                return
            if new:
                win.open_files(new)
        c.readyRead.connect(lambda: buf.extend(bytes(c.readAll())))
        if c.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            done()
        else:
            c.disconnected.connect(done)
    server.newConnection.connect(incoming)
    server.listen(name)
    win.show()
    win.open_files(files)
    if on_ready:
        on_ready(win)
    try:
        return app.exec()
    finally:
        backend.stop()
