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
WIKI_LIMIT_BYTES = 50 * 1024 * 1024
# Screenshot OCR runtime. Kept out of the app exe so each wiki upload stays under 50MB.
TESSERACT_RUNTIME = [
    "tesseract.exe", "libarchive-13.dll", "libb2-1.dll", "libbz2-1.dll",
    "libcrypto-3-x64.dll", "libdeflate.dll", "libexpat-1.dll", "libgcc_s_seh-1.dll",
    "libgif-7.dll", "libiconv-2.dll", "libjbig-0.dll", "libjpeg-8.dll",
    "libleptonica-6.dll", "libLerc.dll", "liblz4.dll", "liblzma-5.dll",
    "libopenjp2-7.dll", "libpng16-16.dll", "libsharpyuv-0.dll", "libstdc++-6.dll",
    "libtesseract-5.dll", "libtiff-6.dll", "libwebp-7.dll", "libwebpmux-3.dll",
    "libwinpthread-1.dll", "libzstd.dll", "zlib1.dll",
]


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


def _make_tesseract_zip(destination: Path) -> None:
    """One copy of the OCR runtime. Training tools are not included."""
    source = ROOT / "vendor" / "Tesseract-OCR"
    trained = source / "tessdata" / "eng.traineddata"
    missing = [name for name in TESSERACT_RUNTIME if not (source / name).is_file()]
    if missing or not trained.is_file():
        raise FileNotFoundError(f"Missing Tesseract runtime files: {missing}")
    destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for name in TESSERACT_RUNTIME:
            output.write(source / name, name)
        output.write(trained, "tessdata/eng.traineddata")


def _check_wiki_size(path: Path) -> None:
    size = path.stat().st_size
    megabytes = size / (1024 * 1024)
    print(f"{path.name}: {megabytes:.1f} MB")
    if size >= WIKI_LIMIT_BYTES:
        raise RuntimeError(
            f"{path.name} is {megabytes:.1f} MB. Confluence rejects attachments of 50MB or more."
        )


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

        # Sanity-check: launcher must exist and be larger than the embedded payload.
        if not staged_exe.is_file():
            raise RuntimeError("Launcher EXE was not produced.")
        if staged_exe.stat().st_size <= archive.stat().st_size:
            raise RuntimeError(
                "Launcher EXE looks too small — payload resources may not have been embedded."
            )

        destination = ROOT / "dist" / "TicketFactory.exe"
        destination.parent.mkdir(exist_ok=True)
        os.replace(staged_exe, destination)

        print(f"Built: {destination}")
        ocr_zip = ROOT / "dist" / "Tesseract-OCR.zip"
        _make_tesseract_zip(ocr_zip)
        _check_wiki_size(destination)
        _check_wiki_size(ocr_zip)
        print("Upload both files to the wiki. Keep Tesseract-OCR.zip in the same folder as the exe.")
        print("First launch installs into Documents\\factory\\bin; later launches reuse that copy.")
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        sys.exit(1)
