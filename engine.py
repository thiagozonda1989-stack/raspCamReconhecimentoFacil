import os
import select
import socket
import subprocess
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

import cv2
import numpy as np


class Vision:
    def __init__(self, directory):
        directory = Path(directory)
        self.detector = cv2.FaceDetectorYN.create(
            str(directory / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.85
        )
        self.recognizer = cv2.FaceRecognizerSF.create(
            str(directory / "face_recognition_sface_2021dec.onnx"), ""
        )

    def inspect(self, frame):
        height, width = frame.shape[:2]
        scale = min(1, 640 / max(width, height))
        small = cv2.resize(frame, None, fx=scale, fy=scale)
        self.detector.setInputSize((small.shape[1], small.shape[0]))
        _, faces = self.detector.detect(small)
        if faces is None:
            return "Nenhum rosto detectado.", None, None
        if len(faces) != 1:
            return "Mais de um rosto na área.", None, None
        face = faces[0].copy()
        face[:14] /= scale
        x, y, w, h = face[:4].astype(int)
        crop = frame[max(y, 0):y+h, max(x, 0):x+w]
        if min(w, h) < 55 or crop.size == 0:
            return "Rosto muito distante.", None, None
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if cv2.Laplacian(gray, cv2.CV_64F).var() < 35:
            return "Rosto desfocado.", None, None
        aligned = self.recognizer.alignCrop(frame, face)
        feature = self.recognizer.feature(aligned).reshape(-1).astype(np.float32)
        norm = np.linalg.norm(feature)
        if not np.isfinite(norm) or norm <= 0:
            return "Referência facial inválida.", None, None
        return "Rosto válido.", feature / norm, (x, y, w, h)


def overlap(first, second):
    x, y, w, h = first
    a, b, c, d = second
    intersection = max(0, min(x+w, a+c)-max(x, a)) * max(0, min(y+h, b+d)-max(y, b))
    return intersection / (w*h + c*d - intersection)


class Confirmation:
    def __init__(self):
        self.observations = deque()
        self.box = None
        self.last_seen = 0
        self.emitted = False

    def observe(self, now, box, person):
        if box is None:
            self.observations.clear()
            return False
        if self.box is None or now - self.last_seen > 1 or overlap(box, self.box) < 0.35:
            self.observations.clear()
            self.emitted = False
        self.box = box
        self.last_seen = now
        if person is None:
            self.observations.clear()
            return False
        if self.observations and self.observations[-1][1] != person:
            self.observations.clear()
        self.observations.append((now, person))
        while self.observations and now - self.observations[0][0] > 2:
            self.observations.popleft()
        if len(self.observations) >= 3 and not self.emitted:
            self.emitted = True
            return True
        return False


def read_windows_frames(url, fps, active):
    capture = cv2.VideoCapture(
        url, cv2.CAP_FFMPEG,
        [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 8000],
    )
    next_frame = 0.0
    try:
        while capture.isOpened() and active():
            ok, frame = capture.read()
            now = time.monotonic()
            if not ok:
                return
            if now < next_frame:
                continue
            next_frame = now + 1 / fps
            rows, columns = frame.shape[:2]
            ratio = min(640 / columns, 480 / rows)
            resized = cv2.resize(frame, (round(columns * ratio), round(rows * ratio)))
            height, width = resized.shape[:2]
            canvas = np.zeros((480, 640, 3), dtype=np.uint8)
            left, top = (640 - width) // 2, (480 - height) // 2
            canvas[top:top + height, left:left + width] = resized
            yield canvas
    finally:
        capture.release()


def read_frames(url, fps, active):
    if os.name == "nt":
        yield from read_windows_frames(url, fps, active)
        return

    # O preenchimento preserva a proporção do vídeo recebido.
    width, height = 640, 480
    size = width * height * 3
    command = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp",
        "-protocol_whitelist", "rtsp,tcp,udp,rtp",
        "-i", url, "-an", "-sn", "-dn",
        "-vf", f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
        "-threads", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1",
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            buffer = bytearray()
            deadline = time.monotonic() + 12
            while active():
                if time.monotonic() > deadline:
                    return
                if not select.select([process.stdout], [], [], 0.25)[0]:
                    continue
                chunk = os.read(process.stdout.fileno(), size - len(buffer))
                if not chunk:
                    return
                buffer.extend(chunk)
                if len(buffer) == size:
                    yield np.frombuffer(buffer, np.uint8).reshape(height, width, 3)
                    buffer = bytearray()
                    deadline = time.monotonic() + 8
        finally:
            if process.poll() is None:
                process.kill()


def latest_frames(url, fps, active):
    condition = threading.Condition()
    pending = deque(maxlen=1)
    stopped = threading.Event()
    finished = False
    failure = None

    def capture():
        nonlocal finished, failure
        try:
            for frame in read_frames(url, fps, lambda: not stopped.is_set() and active()):
                with condition:
                    pending.append(frame)
                    condition.notify()
        except Exception as error:
            failure = error
        finally:
            with condition:
                finished = True
                condition.notify()

    thread = threading.Thread(target=capture, daemon=True)
    thread.start()
    try:
        while True:
            with condition:
                condition.wait_for(lambda: pending or finished)
                if finished:
                    if failure is not None:
                        raise failure
                    return
                frame = pending.pop()
            yield frame
    finally:
        stopped.set()
        thread.join()


def discover():
    probe = f'''<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
       xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
       xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
       xmlns:n="http://www.onvif.org/ver10/network/wsdl"><e:Header>
       <w:MessageID>urn:uuid:{uuid.uuid4()}</w:MessageID>
       <w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
       <w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
       </e:Header><e:Body><d:Probe><d:Types>n:NetworkVideoTransmitter</d:Types>
       </d:Probe></e:Body></e:Envelope>'''
    found = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        connection.sendto(probe.encode(), ("239.255.255.250", 3702))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(found) < 32:
            connection.settimeout(max(0.01, deadline - time.monotonic()))
            try:
                packet, address = connection.recvfrom(16384)
                root = ET.fromstring(packet)
                if root.find(".//{http://schemas.xmlsoap.org/ws/2005/04/discovery}ProbeMatch") is not None:
                    found.add(address[0])
            except socket.timeout:
                break
            except ET.ParseError:
                continue
    return sorted(found)
