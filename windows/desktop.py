import json
import os
import secrets
import sys
import webbrowser
from pathlib import Path

base = Path(__file__).resolve().parent
profile = Path(os.environ["LOCALAPPDATA"]) / "RaspCam"
profile.mkdir(parents=True, exist_ok=True)
settings = profile / "config.json"

if not settings.exists():
    try:
        with settings.open("x", encoding="utf-8") as output:
            json.dump({"RASPCAM_PASSWORD": secrets.token_urlsafe(16)}, output, indent=2)
    except FileExistsError:
        pass

try:
    config = json.loads(settings.read_text(encoding="utf-8"))
    for key in ("RASPCAM_PASSWORD", "RASPCAM_PORT", "SMTP_HOST", "SMTP_PORT",
                "SMTP_MODE", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_TO"):
        if key in config:
            os.environ[key] = str(config[key])
except (OSError, ValueError, TypeError):
    sys.exit(f"Arquivo de configuração inválido: {settings}")

os.environ.update(
    RASPCAM_DATA=str(profile / "data"),
    RASPCAM_MODELS=str(base / "models"),
    RASPCAM_BIND="127.0.0.1",
)

from app import run


def ready():
    url = f'http://127.0.0.1:{os.getenv("RASPCAM_PORT", "8080")}'
    print(f"RaspCam iniciado em {url}")
    print("Usuário: admin")
    print("Senha:", os.environ["RASPCAM_PASSWORD"])
    print("Mantenha esta janela aberta. Pressione Ctrl+C para encerrar.")
    if "--smoke" not in sys.argv:
        webbrowser.open(url)


if __name__ == "__main__":
    if "--check" in sys.argv:
        from engine import Vision
        import cv2

        Vision(base / "models")
        if not cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG):
            sys.exit("Backend de vídeo FFmpeg indisponível no OpenCV.")
        sys.exit(0)
    run(ready)
