#!/usr/bin/env python3
"""AlphaBot2 web control: HUD page, gamepad/keyboard driving, sensor telemetry."""
import glob
import json
import os
import threading
import time
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer

import RPi.GPIO as GPIO
from bottle import get, post, request, response, run, static_file

from AlphaBot import AlphaBot
from PCA9685 import PCA9685

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.expanduser("~/.config/alphabot2/settings.json")

DRIVE_TIMEOUT = 0.5      # stop if no /drive arrives for this long
SERVO_MAX_STEP = 15      # pulse change per 20 ms tick at full stick
SERVO_MIN, SERVO_MAX = 500, 2500

BUZ = 4
TRIG, ECHO = 22, 27
IR_RIGHT, IR_LEFT = 16, 19
ADC_CS, ADC_CLK, ADC_ADDR, ADC_DOUT = 5, 25, 24, 23
JOYSTICK = {"center": 7, "up": 8, "right": 9, "left": 10, "down": 11}

GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup(BUZ, GPIO.OUT, initial=GPIO.LOW)
GPIO.setup(TRIG, GPIO.OUT, initial=GPIO.LOW)
GPIO.setup(ECHO, GPIO.IN)
GPIO.setup(ADC_CLK, GPIO.OUT)
GPIO.setup(ADC_ADDR, GPIO.OUT)
GPIO.setup(ADC_CS, GPIO.OUT, initial=GPIO.HIGH)
GPIO.setup(ADC_DOUT, GPIO.IN, GPIO.PUD_UP)
for pin in (IR_RIGHT, IR_LEFT, *JOYSTICK.values()):
    GPIO.setup(pin, GPIO.IN, GPIO.PUD_UP)

bot = AlphaBot()
pwm = PCA9685(0x40)
pwm.setPWMFreq(50)
lock = threading.Lock()


def load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


settings = load_settings()
home = settings.get("home", {"pan": 1500, "tilt": 1500})

state = {
    "pan": home["pan"], "tilt": home["tilt"],   # servo pulses (us)
    "pan_rate": 0, "tilt_rate": 0,
    "left": 0, "right": 0,                       # wheel duty -100..100
    "beep": False,
    "drive_active": False, "last_drive": 0.0,
}
sensors = {}


def clamp(value, low, high):
    return max(low, min(high, value))


def apply_servos():
    pwm.setServoPulse(0, state["pan"])
    pwm.setServoPulse(1, state["tilt"])


def set_wheels(left, right):
    if (left, right) != (state["left"], state["right"]):
        bot.drive(left, right)
        state["left"], state["right"] = left, right


def stop_all():
    set_wheels(0, 0)
    bot.stop()
    state["pan_rate"] = state["tilt_rate"] = 0
    state["beep"] = False
    GPIO.output(BUZ, GPIO.LOW)


# ---------- sensors ----------

def read_distance_cm():
    GPIO.output(TRIG, GPIO.HIGH)
    time.sleep(0.00001)
    GPIO.output(TRIG, GPIO.LOW)
    start = time.perf_counter()
    while not GPIO.input(ECHO):
        if time.perf_counter() - start > 0.03:
            return None
    rise = time.perf_counter()
    while GPIO.input(ECHO):
        if time.perf_counter() - rise > 0.03:
            return None
    return round((time.perf_counter() - rise) * 17150, 1)


def adc_cycle(address):
    """One TLC1543 transfer: sends the next address, returns the previous conversion."""
    value = 0
    GPIO.output(ADC_CS, GPIO.LOW)
    for i in range(12):
        GPIO.output(ADC_ADDR, GPIO.HIGH if i < 4 and (address >> (3 - i)) & 1 else GPIO.LOW)
        value = (value << 1) | GPIO.input(ADC_DOUT)
        GPIO.output(ADC_CLK, GPIO.HIGH)
        GPIO.output(ADC_CLK, GPIO.LOW)
    time.sleep(0.0001)
    GPIO.output(ADC_CS, GPIO.HIGH)
    return value >> 2


def read_adc(channels):
    results = [adc_cycle(ch) for ch in list(channels) + [channels[0]]]
    return results[1:]


def read_system():
    info = {}
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            info["cpu_temp"] = round(int(f.read()) / 1000, 1)
    except OSError:
        pass
    try:
        with open("/proc/net/wireless") as f:
            for line in f:
                if line.strip().startswith("wlan0:"):
                    info["wifi_dbm"] = int(float(line.split()[3]))
    except (OSError, ValueError, IndexError):
        pass
    for path in glob.glob("/sys/class/hwmon/hwmon*/in0_lcrit_alarm"):
        try:
            with open(path) as f:
                info["undervoltage"] = f.read().strip() == "1"
        except OSError:
            pass
    info["load"] = round(os.getloadavg()[0], 2)
    with open("/proc/uptime") as f:
        info["uptime"] = int(float(f.read().split()[0]))
    return info


def sensor_loop():
    system, last_system = {}, 0.0
    while True:
        now = time.monotonic()
        if now - last_system > 1:
            system, last_system = read_system(), now
        data = {
            "distance": read_distance_cm(),
            "obstacle_left": GPIO.input(IR_LEFT) == 0,
            "obstacle_right": GPIO.input(IR_RIGHT) == 0,
            "joystick": [name for name, pin in JOYSTICK.items() if GPIO.input(pin) == 0],
            "system": system,
        }
        line = read_adc([0, 1, 2, 3, 4, 10])
        data["line"], data["adc10"] = line[:5], line[5]
        sensors.clear()
        sensors.update(data)
        time.sleep(0.08)


# ---------- control loop (servos + safety stop) ----------

def control_loop():
    while True:
        with lock:
            if state["drive_active"] and time.monotonic() - state["last_drive"] > DRIVE_TIMEOUT:
                state["drive_active"] = False
                stop_all()
                print("drive timeout: stopped", flush=True)
            moved = False
            for key, rate in (("pan", "pan_rate"), ("tilt", "tilt_rate")):
                if state[rate]:
                    state[key] = clamp(state[key] + state[rate], SERVO_MIN, SERVO_MAX)
                    moved = True
            if moved:
                apply_servos()
        time.sleep(0.02)


# ---------- HTTP ----------

def body_json():
    try:
        return json.loads(request.body.read() or b"{}")
    except ValueError:
        return {}


@get("/")
def index():
    return static_file("index.html", root=HERE)


@get(r"/<filename:re:[\w-]+\.(js|css|png|svg)>")
def static(filename):
    return static_file(filename, root=HERE)


@post("/drive")
def drive():
    """left/right: wheel duty -100..100, pan/tilt: rate -1..1, beep: bool."""
    data = body_json()
    with lock:
        set_wheels(clamp(float(data.get("left", 0)), -100, 100),
                   clamp(float(data.get("right", 0)), -100, 100))
        state["pan_rate"] = round(-clamp(float(data.get("pan", 0)), -1, 1) * SERVO_MAX_STEP)
        state["tilt_rate"] = round(clamp(float(data.get("tilt", 0)), -1, 1) * SERVO_MAX_STEP)
        beep = bool(data.get("beep"))
        if beep != state["beep"]:
            GPIO.output(BUZ, GPIO.HIGH if beep else GPIO.LOW)
            state["beep"] = beep
        state["drive_active"] = True
        state["last_drive"] = time.monotonic()
    return "OK"


@post("/stop")
def stop():
    with lock:
        state["drive_active"] = False
        stop_all()
    return "OK"


@post("/home/go")
def home_go():
    with lock:
        state["pan"], state["tilt"] = home["pan"], home["tilt"]
        apply_servos()
    return home


@post("/home/set")
def home_set():
    with lock:
        home.update(pan=state["pan"], tilt=state["tilt"])
        settings["home"] = dict(home)
        save_settings(settings)
    print("camera home set to", home, flush=True)
    return home


@get("/state")
def get_state():
    response.content_type = "application/json"
    response.set_header("Cache-Control", "no-store")
    with lock:
        motion = {k: state[k] for k in ("pan", "tilt", "left", "right", "beep", "drive_active")}
    return json.dumps({"motion": motion, "home": home, "sensors": sensors, "time": time.time()})


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    apply_servos()
    for target in (sensor_loop, control_loop):
        threading.Thread(target=target, daemon=True).start()
    run(host="0.0.0.0", port=8000, quiet=True, server_class=ThreadingWSGIServer)
