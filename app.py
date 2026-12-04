import hmac
import os
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np
from flask import Flask, Response, abort, jsonify, render_template, request, session

from engine import Confirmation, Vision, discover, latest_frames

os.umask(0o077)
DATA = Path(os.getenv("RASPCAM_DATA", "data")).resolve()
MODELS = Path(os.getenv("RASPCAM_MODELS", "models")).resolve()
PASSWORD = os.environ.get("RASPCAM_PASSWORD", "")
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
app = Flask(__name__)
app.secret_key = secrets.token_bytes(32)
app.config.update(MAX_CONTENT_LENGTH=32 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Strict")
lock = threading.Lock()
state = {"camera": "Aguardando configuração", "motor": "Iniciando", "preview": None, "addresses": []}


def db():
    connection = sqlite3.connect(DATA / "raspcam.db", timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


with closing(db()) as connection, connection:
    connection.executescript("""
      PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS camera (id INTEGER PRIMARY KEY, name TEXT, url TEXT,
          threshold REAL, fps INTEGER, x INTEGER, y INTEGER, w INTEGER, h INTEGER);
      CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS refs (person INTEGER REFERENCES people(id) ON DELETE CASCADE, vector BLOB);
      CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, person INTEGER REFERENCES people(id) ON DELETE CASCADE,
          camera TEXT, created INTEGER, score REAL, status TEXT, due INTEGER, tries INTEGER DEFAULT 0);
    """)


def show(**values):
    with lock:
        state.update(values)


@app.before_request
def authorize():
    auth = request.authorization
    if not PASSWORD or not auth or auth.username != "admin" or not hmac.compare_digest(
        (auth.password or "").encode(), PASSWORD.encode()
    ):
        return Response("Entre com o usuário admin e a senha da instalação.", 401,
                        {"WWW-Authenticate": 'Basic realm="RaspCam"'})
    if request.method in {"POST", "DELETE"} and not hmac.compare_digest(
        request.headers.get("X-RaspCam-Token", ""), session.get("token", "!no-session")
    ):
        abort(403)


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    return response


@app.errorhandler(413)
def oversized(_error):
    return jsonify(error="O lote excede 32 MB. Reduza as fotos."), 413


@app.get("/")
def index():
    session.setdefault("token", secrets.token_urlsafe(32))
    return render_template("index.html", token=session["token"])


@app.get("/api/status")
def status():
    with closing(db()) as connection:
        camera = connection.execute("SELECT name,threshold,fps,x,y,w,h FROM camera").fetchone()
        people = connection.execute(
            "SELECT p.id,p.name,count(r.vector) AS photos FROM people p JOIN refs r ON p.id=r.person GROUP BY p.id"
        ).fetchall()
        events = connection.execute(
            "SELECT p.name,e.camera,e.created,e.score,e.status FROM events e JOIN people p ON p.id=e.person "
            "ORDER BY e.id DESC LIMIT 50"
        ).fetchall()
    with lock:
        live = {key: value for key, value in state.items() if key != "preview"}
        live["preview"] = state["preview"] is not None
    return jsonify(**live, config=dict(camera) if camera else None,
                   people=[dict(row) for row in people], events=[dict(row) for row in events],
                   email=bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_TO") and os.getenv("SMTP_FROM")))


@app.get("/api/preview")
def preview():
    with lock:
        jpeg = state["preview"]
    return Response(jpeg, mimetype="image/jpeg") if jpeg else ("", 404)


@app.post("/api/discover")
def discovery():
    try:
        addresses = discover()
        show(addresses=addresses)
        return jsonify(addresses=addresses)
    except OSError:
        return jsonify(error="Falha na descoberta. Confira a rede ou informe a URL RTSP."), 503


@app.post("/api/camera")
def configure():
    fields = request.form
    try:
        name = fields["name"].strip()
        url = fields["url"].strip()
        threshold, fps = float(fields["threshold"]), int(fields["fps"])
        x, y, w, h = [int(fields[key]) for key in ("x", "y", "w", "h")]
        with closing(db()) as connection, connection:
            old = connection.execute("SELECT url FROM camera").fetchone()
            if not url and old:
                url = old["url"]
            parsed = urlsplit(url)
            if not (name and len(name) <= 80 and len(url) <= 2048 and parsed.scheme == "rtsp"
                    and parsed.hostname and not any(char.isspace() for char in url)
                    and 0.35 <= threshold <= 0.95 and 3 <= fps <= 5
                    and min(x, y) >= 0 and min(w, h) >= 10 and x+w <= 100 and y+h <= 100):
                raise ValueError
            parsed.port
            connection.execute("REPLACE INTO camera VALUES (1,?,?,?,?,?,?,?,?)",
                               (name, url, threshold, fps, x, y, w, h))
        show(camera="Aplicando configuração", preview=None)
        return jsonify(message="Câmera salva. Aguarde a imagem na aba Painel.")
    except (ValueError, KeyError):
        return jsonify(error="Confira o nome, a URL RTSP e os parâmetros da área de análise."), 400


@app.post("/api/people")
def enroll():
    name = request.form.get("name", "").strip()
    photos = request.files.getlist("photos")
    if not name or len(name) > 80 or not 1 <= len(photos) <= 15:
        return jsonify(error="Informe um nome e selecione de 1 a 15 imagens."), 400
    try:
        vision = Vision(MODELS)
    except cv2.error:
        return jsonify(error="Os modelos faciais não estão disponíveis. Revise a instalação."), 503
    accepted, rejected = [], []
    for photo in photos:
        payload = photo.read(6 * 1024 * 1024 + 1)
        if not payload or len(payload) > 6 * 1024 * 1024:
            rejected.append({"file": photo.filename, "reason": "Arquivo vazio ou acima de 6 MB."})
            continue
        try:
            image = cv2.imdecode(np.frombuffer(payload, np.uint8), cv2.IMREAD_COLOR)
            reason, vector, _ = vision.inspect(image) if image is not None else ("Imagem ilegível.", None, None)
        except cv2.error:
            reason, vector = "Imagem ilegível.", None
        if vector is None:
            rejected.append({"file": photo.filename, "reason": reason})
        else:
            accepted.append(vector.tobytes())
    if not accepted:
        return jsonify(error="Nenhuma foto válida. Revise as imagens.", rejected=rejected), 400
    with closing(db()) as connection, connection:
        person = connection.execute("INSERT INTO people(name) VALUES (?)", (name,)).lastrowid
        connection.executemany("INSERT INTO refs VALUES (?,?)", [(person, vector) for vector in accepted])
        connection.execute("UPDATE change_counter SET value=value+1")
    return jsonify(message=f"{len(accepted)} foto(s) aceita(s). Cadastro salvo.", rejected=rejected)


@app.delete("/api/people/<int:person>")
def remove_person(person):
    with closing(db()) as connection, connection:
        connection.execute("DELETE FROM people WHERE id=?", (person,))
        connection.execute("UPDATE change_counter SET value=value+1")
    return jsonify(message="Cadastro, referências e alertas associados excluídos.")


with closing(db()) as connection, connection:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS change_counter (value INTEGER NOT NULL);
        INSERT INTO change_counter SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM change_counter);
    """)


def snapshot():
    with closing(db()) as connection:
        row = connection.execute("SELECT * FROM camera").fetchone()
        return tuple(row) if row else None


def monitor():
    vision = None
    try:
        vision = Vision(MODELS)
        show(motor="Pronto")
    except cv2.error:
        show(motor="Modelos indisponíveis")
    while True:
        camera = snapshot()
        if camera is None:
            time.sleep(1)
            continue
        _, name, url, threshold, fps, x, y, w, h = camera
        track = Confirmation()
        references, generation = [], -1
        show(camera="Conectando", preview=None)
        try:
            with closing(latest_frames(url, fps, lambda: snapshot() == camera)) as frames:
                for frame in frames:
                    if vision is None:
                        try:
                            vision = Vision(MODELS)
                        except cv2.error:
                            show(motor="Modelos indisponíveis")
                    show(camera="Vídeo online")
                    left, top, right, bottom = x*640//100, y*480//100, (x+w)*640//100, (y+h)*480//100
                    view = frame[top:bottom, left:right]
                    if vision is not None:
                        _, vector, box = vision.inspect(view)
                        show(motor="Ativo")
                        with closing(db()) as connection:
                            current = connection.execute("SELECT value FROM change_counter").fetchone()[0]
                            if current != generation:
                                references = connection.execute("SELECT person,vector FROM refs").fetchall()
                                generation = current
                            scores = {}
                            if vector is not None:
                                for person, raw in references:
                                    score = float(vector @ np.frombuffer(raw, np.float32))
                                    scores[person] = max(scores.get(person, -1), score)
                            ranked = sorted(scores, key=scores.get, reverse=True)
                            match = ranked[0] if ranked and scores[ranked[0]] >= threshold else None
                            if match and len(ranked) > 1 and scores[match] - scores[ranked[1]] < .07:
                                match = None
                            if track.observe(time.monotonic(), box, match):
                                now = int(time.time())
                                queued = "Na fila" if os.getenv("SMTP_HOST") and os.getenv("SMTP_FROM") and os.getenv("SMTP_TO") else "Somente painel"
                                with connection:
                                    connection.execute(
                                        "INSERT INTO events(person,camera,created,score,status,due) "
                                        "SELECT id,?,?,?,?,? FROM people WHERE id=? AND "
                                        "(SELECT value FROM change_counter)=?",
                                        (name, now, scores[match], queued, now, match, generation),
                                    )
                    annotated = frame.copy()
                    cv2.rectangle(annotated, (left, top), (right-1, bottom-1), (225, 190, 30), 2)
                    ok, image = cv2.imencode(".jpg", annotated)
                    if ok:
                        show(preview=image.tobytes())
        except (OSError, cv2.error, sqlite3.Error):
            show(motor="Falha de processamento. Tentando novamente.")
        show(camera="Sem vídeo. Nova tentativa em 2 s.", preview=None)
        time.sleep(2)


def send_mail(camera, created):
    message = EmailMessage()
    message["From"], message["To"] = os.environ["SMTP_FROM"], os.environ["SMTP_TO"]
    message["Subject"] = "RaspCam | Possível correspondência"
    date = time.strftime("%d/%m/%Y %H:%M:%S %Z", time.localtime(created))
    message.set_content(f"Possível correspondência na câmera {camera}, em {date}. Confira no painel local.")
    host = os.environ["SMTP_HOST"]
    direct_tls = os.getenv("SMTP_MODE") == "ssl"
    port = int(os.getenv("SMTP_PORT", "465" if direct_tls else "587"))
    context = ssl.create_default_context()
    transport = (smtplib.SMTP_SSL(host, port, timeout=10, context=context) if direct_tls
                 else smtplib.SMTP(host, port, timeout=10))
    with transport:
        if not direct_tls:
            transport.starttls(context=context)
        if os.getenv("SMTP_USER"):
            transport.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        transport.send_message(message)


def mailer():
    while True:
        now = int(time.time())
        with closing(db()) as connection, connection:
            connection.execute("DELETE FROM events WHERE created < ?", (now - 7*86400,))
            event = connection.execute("SELECT * FROM events WHERE status='Na fila' AND due<=? ORDER BY id LIMIT 1",
                                       (now,)).fetchone()
        if event:
            try:
                send_mail(event["camera"], event["created"])
                status, tries, due = "Enviado", event["tries"], now
            except (OSError, smtplib.SMTPException, ValueError, KeyError):
                tries = event["tries"] + 1
                status, due = ("Falha no e-mail" if tries >= 5 else "Na fila"), now + 30 * tries
            with closing(db()) as connection, connection:
                connection.execute("UPDATE events SET status=?, tries=?, due=? WHERE id=?",
                                   (status, tries, due, event["id"]))
        time.sleep(3)


def startup_discovery():
    try:
        show(addresses=discover())
    except OSError:
        app.logger.info("Descoberta ONVIF inicial indisponível.")


def run(on_ready=None):
    if not PASSWORD:
        raise SystemExit("Defina RASPCAM_PASSWORD antes de iniciar.")
    from waitress import create_server

    threading.Thread(target=startup_discovery, daemon=True).start()
    threading.Thread(target=monitor, daemon=True).start()
    threading.Thread(target=mailer, daemon=True).start()
    server = create_server(app, host=os.getenv("RASPCAM_BIND", "127.0.0.1"),
                           port=int(os.getenv("RASPCAM_PORT", "8080")), threads=6)
    if on_ready:
        on_ready()
    server.run()


if __name__ == "__main__":
    run()
