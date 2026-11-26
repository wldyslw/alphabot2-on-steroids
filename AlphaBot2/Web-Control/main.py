#!/usr/bin/env python3
"""AlphaBot2 web control: HUD page, gamepad/keyboard driving, sensor telemetry."""
import glob
import json
import os
import subprocess
import threading
import time
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer

import RPi.GPIO as GPIO
import lgpio
from bottle import get, post, request, response, run, static_file

from AlphaBot import AlphaBot
from PCA9685 import PCA9685

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.expanduser("~/.config/alphabot2/settings.json")

DRIVE_TIMEOUT = 0.5      # stop if no /drive arrives for this long
SERVO_MIN, SERVO_MAX = 500, 2500
WATCH_TIMEOUT = 3        # read sensors only while a page polled /state this recently
SENSOR_PERIOD = 0.1
LINE_EVERY = 3           # read line and battery ADC channels every Nth sensor cycle

# ADC channel 10 sees VBAT through a divider (stock: 10k/10k, so VBAT / 2) against a 3.3 V reference.
# Stock, it saturates above 6.6 V. See README "Battery level" for the mod that gives a full-range reading.
ADC_VREF = 3.3
BATTERY_DIVIDER = 2.0
BATTERY_EMPTY, BATTERY_FULL = 6.4, 8.4   # 2S Li-ion, volts

BUZ = 4
TRIG, ECHO = 22, 27
IR_LEFT, IR_RIGHT = 16, 19   # Waveshare names these the other way round; checked on the robot
ADC_CS, ADC_CLK, ADC_ADDR, ADC_DOUT = 5, 25, 24, 23
JOYSTICK = {"center": 7, "up": 8, "right": 9, "left": 10, "down": 11}

GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup(BUZ, GPIO.OUT, initial=GPIO.LOW)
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

# Driving feel, tuned from the HUD settings panel. Limits: (min, max).
CONTROL_LIMITS = {
    "min_power": (0, 60),       # % duty for the slightest stick push
    "cruise_power": (10, 100),  # % duty at full stick
    "boost_power": (10, 100),   # % duty at full stick with RT / Shift
    "curve": (1.0, 3.0),        # 1 = linear, higher = finer control near the stick center
    "turn": (0.2, 1.0),         # how sharply the left stick steers
    "dead_zone": (0.0, 0.4),
    "camera_speed": (1, 40),    # servo pulse change per 20 ms at full stick
}
CONTROL_DEFAULTS = {
    "min_power": 8, "cruise_power": 55, "boost_power": 100,
    "curve": 2.0, "turn": 0.7, "dead_zone": 0.15, "camera_speed": 15,
}


def clean_controls(values):
    out = {}
    for key, (low, high) in CONTROL_LIMITS.items():
        if key in values:
            try:
                out[key] = round(max(low, min(high, float(values[key]))), 2)
            except (TypeError, ValueError):
                pass
    return out


controls = {**CONTROL_DEFAULTS, **clean_controls(settings.get("controls", {}))}

state = {
    "pan": home["pan"], "tilt": home["tilt"],   # servo pulses (us)
    "pan_rate": 0, "tilt_rate": 0,
    "left": 0, "right": 0,                       # wheel duty -100..100
    "beep": False,
    "drive_active": False, "last_drive": 0.0,
}
sensors = {}
last_state_request = 0.0
ip_cache = {"ips": [], "at": 0.0}


def own_ips():
    """The Pi's IPv4 addresses (LAN, Tailscale), so the page can load video directly instead of through the SSH tunnel."""
    now = time.monotonic()
    if now - ip_cache["at"] > 30:
        try:
            out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2).stdout
            ip_cache["ips"] = [ip for ip in out.split() if ":" not in ip]
        except (OSError, subprocess.SubprocessError):
            pass
        ip_cache["at"] = now
    return ip_cache["ips"]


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

# Ultrasonic and ADC pins use lgpio directly: the RPi.GPIO shim is ~4x slower per call,
# and kernel edge timestamps time the echo without a busy loop.
chip = lgpio.gpiochip_open(0)
for pin, level in ((TRIG, 0), (ADC_CLK, 0), (ADC_ADDR, 0), (ADC_CS, 1)):
    lgpio.gpio_claim_output(chip, pin, level)
lgpio.gpio_claim_input(chip, ADC_DOUT, lgpio.SET_PULL_UP)
lgpio.gpio_claim_alert(chip, ECHO, lgpio.BOTH_EDGES)

echo = {"rise": None, "width": None, "done": threading.Event()}


def on_echo(_chip, _gpio, level, tick):
    if level == 1:
        echo["rise"] = tick
    elif level == 0 and echo["rise"] is not None:
        echo["width"] = (tick - echo["rise"]) / 1e9
        echo["done"].set()


echo_callback = lgpio.callback(chip, ECHO, lgpio.BOTH_EDGES, on_echo)


def read_distance_cm():
    echo["rise"] = None
    echo["done"].clear()
    lgpio.gpio_write(chip, TRIG, 1)
    time.sleep(0.00001)
    lgpio.gpio_write(chip, TRIG, 0)
    if not echo["done"].wait(0.04):
        return None
    return round(echo["width"] * 17150, 1)


def adc_cycle(address):
    """One TLC1543 transfer: sends the next address, returns the previous conversion."""
    write, read = lgpio.gpio_write, lgpio.gpio_read
    value = 0
    write(chip, ADC_CS, 0)
    for i in range(12):
        write(chip, ADC_ADDR, (address >> (3 - i)) & 1 if i < 4 else 0)
        value = (value << 1) | read(chip, ADC_DOUT)
        write(chip, ADC_CLK, 1)
        write(chip, ADC_CLK, 0)
    time.sleep(0.0001)
    write(chip, ADC_CS, 1)
    return value >> 2


def read_adc(channels):
    results = [adc_cycle(ch) for ch in list(channels) + [channels[0]]]
    return results[1:]


def battery_info(raw):
    if raw >= 1020:
        return {"raw": raw, "saturated": True, "volts": None, "percent": None,
                "above": round(ADC_VREF * BATTERY_DIVIDER, 2)}
    volts = raw / 1023 * ADC_VREF * BATTERY_DIVIDER
    percent = (volts - BATTERY_EMPTY) / (BATTERY_FULL - BATTERY_EMPTY) * 100
    return {"raw": raw, "saturated": False, "volts": round(volts, 2),
            "percent": round(max(0.0, min(100.0, percent)))}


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
    global sensors
    system, last_system, line, battery, cycle = {}, 0.0, None, None, 0
    while True:
        now = time.monotonic()
        if now - last_state_request > WATCH_TIMEOUT:
            sensors = {}
            time.sleep(0.5)
            continue
        if now - last_system > 1:
            system, last_system = read_system(), now
        if cycle % LINE_EVERY == 0:
            adc = read_adc([0, 1, 2, 3, 4, 10])
            line, battery = adc[:5], battery_info(adc[5])
        cycle += 1
        data = {
            "distance": read_distance_cm(),
            "obstacle_left": GPIO.input(IR_LEFT) == 0,
            "obstacle_right": GPIO.input(IR_RIGHT) == 0,
            "joystick": [name for name, pin in JOYSTICK.items() if GPIO.input(pin) == 0],
            "line": line,
            "battery": battery,
            "system": system,
        }
        sensors = data
        time.sleep(max(0.0, SENSOR_PERIOD - (time.monotonic() - now)))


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
        state["pan_rate"] = round(-clamp(float(data.get("pan", 0)), -1, 1) * controls["camera_speed"])
        state["tilt_rate"] = round(clamp(float(data.get("tilt", 0)), -1, 1) * controls["camera_speed"])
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


@get("/settings")
def get_settings():
    return {"controls": controls, "defaults": CONTROL_DEFAULTS,
            "limits": {k: list(v) for k, v in CONTROL_LIMITS.items()}}


@post("/settings")
def set_settings():
    with lock:
        controls.update(clean_controls(body_json()))
        settings["controls"] = dict(controls)
        save_settings(settings)
    return get_settings()


@get("/state")
def get_state():
    global last_state_request
    last_state_request = time.monotonic()
    response.content_type = "application/json"
    response.set_header("Cache-Control", "no-store")
    with lock:
        motion = {k: state[k] for k in ("pan", "tilt", "left", "right", "beep", "drive_active")}
    return json.dumps({"motion": motion, "home": home, "sensors": sensors,
                       "video_hosts": own_ips(), "time": time.time()})


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    apply_servos()
    for target in (sensor_loop, control_loop):
        threading.Thread(target=target, daemon=True).start()
    run(host="0.0.0.0", port=8000, quiet=True, server_class=ThreadingWSGIServer)
