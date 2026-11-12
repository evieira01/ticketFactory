"""Build onedir Ticket Factory, then wrap it in a tiny cached-unpack launcher EXE."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAYLOAD_RESOURCE = "TicketFactory.Payload.zip"
DIGEST_RESOURCE = "TicketFactory.Payload.sha256"


def _compiler() -> Path:
    windows = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for framework in ("Framework64", "Framework"):
        candidate = windows / "Microsoft.NET" / framework / "v4.0.30319" / "csc.exe"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Windows .NET Framework C# compiler (csc.exe) was not found. "
        "It ships with Windows; if missing, install .NET Framework 4.x Developer Pack."
    )


def _make_payload(folder: Path, archive: Path, digest_file: Path) -> None:
    if not (folder / "TicketFactory.exe").is_file() or not (folder / "_internal").is_dir():
        raise RuntimeError(f"Staged application folder is incomplete: {folder}")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                output.write(path, path.relative_to(folder).as_posix())
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    digest_file.write_text(digest.hexdigest() + "\n", encoding="ascii")


def main() -> int:
    build_root = ROOT / "build"
    build_root.mkdir(exist_ok=True)
    compiler = _compiler()
    launcher_source = ROOT / "launcher" / "TicketFactoryLauncher.cs"
    if not launcher_source.is_file():
        raise FileNotFoundError(f"Launcher source not found: {launcher_source}")

    with tempfile.TemporaryDirectory(prefix="launcher-stage-", dir=build_root) as temporary:
        stage = Path(temporary)
        env = os.environ.copy()
        env["PYINSTALLER_CONFIG_DIR"] = str(build_root / "pyinstaller-cache")
        print("Building onedir app with PyInstaller...")
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller", "--noconfirm",
                "--distpath", str(stage / "dist"),
                "--workpath", str(stage / "work"),
                str(ROOT / "TicketFactory.spec"),
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )

        app_dir = stage / "dist" / "TicketFactory"
        archive = stage / "payload.zip"
        digest_file = stage / "payload.sha256"
        print("Packaging payload for cached install...")
        _make_payload(app_dir, archive, digest_file)

        staged_exe = stage / "TicketFactory.exe"
        icon = ROOT / "myicon.ico"
        print(f"Compiling launcher with {compiler} ...")
        cmd = [
            str(compiler),
            "/nologo",
            "/target:winexe",
            "/optimize+",
            f"/out:{staged_exe}",
            f"/resource:{archive},{PAYLOAD_RESOURCE}",
            f"/resource:{digest_file},{DIGEST_RESOURCE}",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            str(launcher_source),
        ]
        if icon.is_file():
            cmd.insert(4, f"/win32icon:{icon}")
        subprocess.run(cmd, cwd=ROOT, check=True)

        # Confirm resources were embedded before publishing.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
        kernel32.LoadLibraryExW.restype = wintypes.HMODULE
        LOAD_LIBRARY_AS_DATAFILE = 0x00000002
        handle = kernel32.LoadLibraryExW(str(staged_exe), None, LOAD_LIBRARY_AS_DATAFILE)
        if not handle:
            raise RuntimeError("Built launcher could not be opened for resource verification.")
        kernel32.FreeLibrary(handle)

        destination = ROOT / "dist" / "TicketFactory.exe"
        destination.parent.mkdir(exist_ok=True)
        os.replace(staged_exe, destination)

    print(f"Built: {destination}")
    print("First launch installs into Documents\\factory\\bin; later launches reuse that copy.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        sys.exit(1)
