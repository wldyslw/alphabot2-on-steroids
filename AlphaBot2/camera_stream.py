#!/usr/bin/env python3
# Replaces mjpg-streamer (no longer works with the libcamera stack).
# Keeps its URLs so the stock web pages work: /?action=stream and /?action=snapshot
# The camera runs only while a client is connected, to save battery.
import io
import sys
import threading
from http import server
from socketserver import ThreadingMixIn

from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
WIDTH, HEIGHT = 640, 480
FPS = 15
IDLE_STOP_SECONDS = 5     # a page reload reconnects without restarting the camera
FRAME_TIMEOUT = 3

PAGE = b"""<html><head><title>AlphaBot2 camera</title></head>
<body style="margin:0;background:#111"><img src="/?action=stream" style="width:100%"></body></html>"""


class FrameBuffer(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = threading.Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()

    def next_frame(self):
        with self.condition:
            if not self.condition.wait(FRAME_TIMEOUT):
                return None
            return self.frame


class Camera:
    """Starts the camera for the first client and stops it a few seconds after the last one."""

    def __init__(self, frames):
        self.frames = frames
        self.cam = Picamera2()
        self.cam.configure(self.cam.create_video_configuration(
            main={"size": (WIDTH, HEIGHT)},
            controls={"FrameRate": FPS}))
        self.clients = 0
        self.running = False
        self.stop_timer = None
        self.lock = threading.Lock()

    def acquire(self):
        with self.lock:
            self.clients += 1
            if self.stop_timer:
                self.stop_timer.cancel()
                self.stop_timer = None
            if not self.running:
                self.cam.start_recording(MJPEGEncoder(), FileOutput(self.frames))
                self.running = True
                print("camera started", flush=True)

    def release(self):
        with self.lock:
            self.clients -= 1
            if self.clients == 0 and self.running:
                self.stop_timer = threading.Timer(IDLE_STOP_SECONDS, self._stop_if_idle)
                self.stop_timer.daemon = True
                self.stop_timer.start()

    def _stop_if_idle(self):
        with self.lock:
            if self.clients == 0 and self.running:
                self.cam.stop_recording()
                self.running = False
                print("camera stopped (no viewers)", flush=True)


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if "action=stream" in self.path:
            self.stream()
        elif "action=snapshot" in self.path:
            self.snapshot()
        elif self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        else:
            self.send_error(404)

    def stream(self):
        camera.acquire()
        try:
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            while True:
                frame = frames.next_frame()
                if frame is None:
                    break
                self.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\n")
                self.wfile.write(b"Content-Length: %d\r\n\r\n" % len(frame))
                self.wfile.write(frame)
                self.wfile.write(b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            camera.release()

    def snapshot(self):
        camera.acquire()
        try:
            frame = frames.next_frame()
        finally:
            camera.release()
        if frame is None:
            self.send_error(503, "No frame from camera")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(frame)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(frame)


class StreamingServer(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


frames = FrameBuffer()
camera = Camera(frames)
print(f"Camera stream on http://0.0.0.0:{PORT}/?action=stream", flush=True)
StreamingServer(("", PORT), Handler).serve_forever()
