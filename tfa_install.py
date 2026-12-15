"""Ship Ticket Factory Assist (TFA) with the app and install/update it on demand.

Custom Field is never packaged. Chrome still needs a one-time “Load unpacked”
from Documents/factory/extension/tfa; later updates overwrite that folder and
ask a connected TFA to chrome.runtime.reload().
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import webbrowser
from pathlib import Path
from typing import Optional

import backend
import extension_bridge
import util

logger = logging.getLogger(__name__)

_TFA_REL = Path("extension") / "tfa"
_SKIP_NAMES = {".ds_store", "thumbs.db"}


def bundled_tfa_dir() -> Path:
    """TFA source shipped with the app (repo or PyInstaller extract)."""
    return util.repo_root() / _TFA_REL


def install_tfa_dir() -> Path:
    """Stable folder Chrome should Load unpacked from."""
    return backend.factory_root_dir() / "extension" / "tfa"


def _read_version(manifest_path: Path) -> str:
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return ""
    return str(data.get("version") or "").strip()


def bundled_version() -> str:
    return _read_version(bundled_tfa_dir() / "manifest.json")


def installed_version() -> str:
    return _read_version(install_tfa_dir() / "manifest.json")


def status_line() -> str:
    """Short status for Settings."""
    bundled = bundled_version() or "?"
    installed = installed_version()
    path = install_tfa_dir()
    if not installed:
        return f"Not installed · bundled v{bundled}"
    if installed == bundled:
        return f"Installed v{installed} · {path}"
    return f"Installed v{installed} (bundled v{bundled}) · update available"


def _iter_source_files(src: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        if path.name.casefold() in _SKIP_NAMES:
            continue
        files.append(path)
    return files


def install_or_update_tfa() -> dict:
    """Copy bundled TFA → Documents/factory/extension/tfa.

    Returns keys: ok, action (installed|updated|unchanged|missing),
    version, previous, path, error, files_copied.
    """
    src = bundled_tfa_dir()
    dest = install_tfa_dir()
    if not (src / "manifest.json").is_file():
        return {
            "ok": False,
            "action": "missing",
            "version": "",
            "previous": installed_version(),
            "path": str(dest),
            "error": f"Bundled TFA not found at {src}",
            "files_copied": 0,
        }
    previous = installed_version()
    version = bundled_version()
    dest.mkdir(parents=True, exist_ok=True)
    copied = 0
    errors: list[str] = []
    for path in _iter_source_files(src):
        rel = path.relative_to(src)
        target = dest / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied += 1
        except OSError as e:
            errors.append(f"{rel}: {e}")
            logger.warning("TFA install copy failed for %s: %s", rel, e)
    if errors and copied == 0:
        return {
            "ok": False,
            "action": "missing",
            "version": version,
            "previous": previous,
            "path": str(dest),
            "error": "; ".join(errors[:3]),
            "files_copied": 0,
        }
    if previous and previous == version and not errors:
        action = "unchanged"
    elif previous:
        action = "updated"
    else:
        action = "installed"
    # Stamp so support can see what TF last wrote.
    try:
        (dest / ".tf-bundled-version").write_text(version + "\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "ok": True,
        "action": action,
        "version": version,
        "previous": previous,
        "path": str(dest),
        "error": "; ".join(errors[:3]) if errors else "",
        "files_copied": copied,
    }


def copy_install_path_to_clipboard() -> str:
    path = str(install_tfa_dir())
    from PyQt6.QtWidgets import QApplication

    qapp = QApplication.instance()
    if qapp is not None:
        qapp.clipboard().setText(path)
    return path


def open_chrome_extensions_page() -> None:
    """Best-effort open chrome://extensions (OS may hand off to the default browser)."""
    try:
        os.startfile("chrome://extensions")  # type: ignore[attr-defined]
        return
    except (AttributeError, OSError):
        pass
    # Chrome often ignores chrome: URLs via webbrowser; still try.
    try:
        webbrowser.open("chrome://extensions")
    except Exception:  # noqa: BLE001
        logger.exception("Could not open chrome://extensions")


def open_install_folder() -> None:
    """Open Documents/factory/extension/tfa in the file manager (for Load unpacked)."""
    dest = install_tfa_dir()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning("Could not ensure TFA install folder: %s", e)
    try:
        os.startfile(str(dest))  # type: ignore[attr-defined]
        return
    except (AttributeError, OSError):
        pass
    try:
        webbrowser.open(dest.as_uri())
    except Exception:  # noqa: BLE001
        logger.exception("Could not open TFA install folder %s", dest)


def request_tfa_reload() -> bool:
    """Ask a connected TFA to chrome.runtime.reload() (no-op if offline)."""
    return extension_bridge.request_extension_reload()


def run_install_flow(parent) -> None:
    """Settings button: unpack/update, open folder, clipboard path, reload if connected."""
    result = install_or_update_tfa()
    path = result.get("path") or str(install_tfa_dir())
    version = result.get("version") or bundled_version() or "?"
    if not result.get("ok"):
        util.error(
            parent,
            "Ticket Factory Assist",
            result.get("error") or "Could not install the extension.",
        )
        return

    try:
        copy_install_path_to_clipboard()
    except Exception:  # noqa: BLE001
        logger.exception("Clipboard copy failed")

    open_install_folder()

    connected = extension_bridge.extension_connected()
    reloaded = False
    if connected and result.get("action") in ("installed", "updated", "unchanged"):
        # Always offer reload after an explicit button press when TFA is live,
        # so file overwrites are picked up. Not called on app startup.
        reloaded = request_tfa_reload()

    action = result.get("action")
    if action == "installed" or not connected:
        open_chrome_extensions_page()
        util.info(
            parent,
            "Ticket Factory Assist",
            "TFA v{ver} is ready at:\n{path}\n\n"
            "Folder opened and path copied to clipboard.\n\n"
            "In Chrome:\n"
            "1. Open chrome://extensions (opened if possible)\n"
            "2. Turn on Developer mode\n"
            "3. Load unpacked → select that folder\n\n"
            "Later updates: press this button again; if TFA is connected "
            "it will reload itself.".format(ver=version, path=path),
        )
        return

    note = ""
    if result.get("error"):
        note = f"\n\nSome files could not be overwritten (Chrome may lock them):\n{result['error']}"
    if reloaded:
        util.info(
            parent,
            "Ticket Factory Assist",
            f"Updated to v{version}.\n"
            "Asked Chrome to reload TFA and refresh open Evolution tabs "
            "(so the new content script loads).\n\n"
            f"Folder opened: {path}{note}",
        )
    else:
        util.info(
            parent,
            "Ticket Factory Assist",
            f"Files written (v{version}) at:\n{path}\n\n"
            "Folder opened. TFA was not connected — open chrome://extensions and click Reload "
            f"on Ticket Factory Assist, or Load unpacked if it is not installed yet.{note}",
        )
