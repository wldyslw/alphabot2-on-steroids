#!/usr/bin/env python3
# Replaces mjpg-streamer (no longer works with the libcamera stack).
# Keeps its URLs so the stock web pages work: /?action=stream and /?action=snapshot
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


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if "action=stream" in self.path:
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with frames.condition:
                        frames.condition.wait()
                        frame = frames.frame
                    self.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(b"Content-Length: %d\r\n\r\n" % len(frame))
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif "action=snapshot" in self.path:
            with frames.condition:
                frames.condition.wait()
                frame = frames.frame
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(frame)
        elif self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        else:
            self.send_error(404)


class StreamingServer(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


frames = FrameBuffer()
cam = Picamera2()
cam.configure(cam.create_video_configuration(main={"size": (WIDTH, HEIGHT)}))
cam.start_recording(MJPEGEncoder(), FileOutput(frames))
try:
    print(f"Camera stream on http://0.0.0.0:{PORT}/?action=stream", flush=True)
    StreamingServer(("", PORT), Handler).serve_forever()
finally:
    cam.stop_recording()
