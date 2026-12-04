"""Gera um ZIP portátil Windows x64 em um host com Python e Zig."""
import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
NAME = "RaspCam-v0.2.0-Windows-x64"
PYTHON = "3.13.11"
PYTHON_HASH = "1ec066fb61ba5e8c73e29e048cd07c26850f74585e3a116005135b31b8004890"
MODELS_ROOT = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"


def download(url, target, expected=None):
    with urllib.request.urlopen(url, timeout=45) as response, target.open("wb") as output:
        shutil.copyfileobj(response, output)
    if expected:
        with target.open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if actual != expected:
            raise RuntimeError(f"SHA-256 incorreto: {target.name}")


def build(destination):
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        package = work / NAME
        runtime = package / "runtime"
        models = package / "models"
        runtime.mkdir(parents=True)
        models.mkdir()
        wheels = work / "wheels"
        subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:",
                        "--platform", "win_amd64", "--python-version", "3.13",
                        "-r", str(ROOT / "requirements.txt"), "-d", str(wheels)], check=True)
        python_zip = work / "python.zip"
        download(f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
                 python_zip, PYTHON_HASH)
        with ZipFile(python_zip) as archive:
            archive.extractall(runtime)
        packages = runtime / "packages"
        for wheel in sorted(wheels.glob("*.whl")):
            with ZipFile(wheel) as archive:
                archive.extractall(packages)
        (runtime / "python313._pth").write_text("python313.zip\n.\npackages\n..\nimport site\n",
                                                  encoding="ascii")

        for setting in (ROOT / "models.sha256").read_text().splitlines():
            digest, filename = setting.split()
            folder = "face_detection_yunet" if "yunet" in filename else "face_recognition_sface"
            download(f"{MODELS_ROOT}/{folder}/{filename}", models / filename, digest)
            download(f"https://raw.githubusercontent.com/opencv/opencv_zoo/main/models/{folder}/LICENSE",
                     models / f"{folder}-LICENSE.txt")

        for filename in ("app.py", "engine.py", "README.md"):
            shutil.copy2(ROOT / filename, package)
        shutil.copy2(ROOT / "windows" / "desktop.py", package)
        for folder in ("static", "templates"):
            shutil.copytree(ROOT / folder, package / folder)
        subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "x86_64-windows-gnu",
                        "-municode", "-O2", str(ROOT / "windows" / "launcher.c"),
                        "-o", str(package / "RaspCam.exe")], check=True)
        archive = Path(shutil.make_archive(str(destination / NAME), "zip", work, NAME))
        with archive.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
        print(archive)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve())
