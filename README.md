# AlphaBot2-Pi

Setup and demo code for the [Waveshare AlphaBot2-Pi](https://www.waveshare.com/wiki/AlphaBot2) on a current Raspberry Pi OS (tested: Pi 4, Raspberry Pi OS / Debian 13 trixie, 64-bit, Python 3.13).

The Waveshare wiki and demo code were written for Python 2 and the old camera stack. Many of the steps there no longer work. This repo has the updated steps and the ported code.

## Quick start

1. Flash Raspberry Pi OS (64-bit) and enable SSH. Add an SSH host alias for the Pi (here: `rpi2`).
2. From this folder on your computer:

   ```sh
   ./deploy.sh rpi2 --setup
   ```

   This copies the code to `~/AlphaBot2` on the Pi and runs `setup.sh` there. The Pi reboots if the boot config changed.
3. Run `./connect.sh` to open the control panel (see below).

To push code changes later: `./deploy.sh` (copies the code and restarts the services).

## Control panel (HUD)

The panel is a full-screen camera view with a fighter-jet style HUD on top. Connect an Xbox controller to your computer (Bluetooth or USB), then run:

```sh
./connect.sh
```

This opens an SSH tunnel and the panel at `http://localhost:8000`. Browsers only give pages access to controllers when the page is secure (HTTPS or `localhost`). At the Pi's IP address the keyboard still works, but the HUD shows `PAD NEEDS LOCALHOST`. Press any button on the controller once the tab is open.

| Controller | Keyboard | Action |
|---|---|---|
| Left stick | W A S D | Drive (push gently for slow, diagonal to curve) |
| RT (hold) | Shift | Boost from cruise speed (55%) up to full speed |
| Right stick | Arrows | Pan and tilt the camera |
| A (hold) | Space | Horn |
| B | B | Emergency stop. Center the left stick to drive again. |
| Y | H | Move the camera to its home position |
| Y (hold 1.5 s) | Shift+H | Save the current camera position as home (the new zero for the HUD heading and horizon) |

The HOME, SET HOME and STOP buttons on the page do the same. The home position is saved on the Pi in `~/.config/alphabot2/settings.json`, and the camera moves there when the service starts.

| HUD element | Shows |
|---|---|
| Top tape | Camera pan as a heading. `000` = home position. |
| Center ladder | Camera tilt in degrees. Level horizon = home position. |
| SPD (left) | Average wheel power, with left/right below |
| RNG (right) | Ultrasonic distance in cm, red below 20 cm |
| TRK (bottom) | The 5 line sensors (higher = darker surface) |
| `◀ OBST` / `OBST ▶` | IR obstacle sensors |
| Top left | Link latency, input source, ESTOP state, boost |
| Top right | Clock, CPU temperature, Wi-Fi signal, load, uptime, power (Pi under-voltage flag) |
| Bottom left | Camera angles (from home), home offset from the servo center (`ZERO`), onboard joystick |
| Red box | Warnings: link lost, ESTOP, proximity, obstacle, low voltage, CPU hot, no video |

The robot stops by itself if no input arrives for 0.5 s (Wi-Fi drop, tab hidden or closed, controller off). Tune speeds and the dead zone at the top of `AlphaBot2/Web-Control/input.js`. All telemetry is also available as JSON at `/state`.

## What `setup.sh` does

| Step | Detail |
|---|---|
| Enable I2C | `dtparam=i2c_arm=on`. The PCA9685 servo driver is at `0x40`. |
| Disable analog audio | `dtparam=audio=off`. The WS2812 RGB LEDs on GPIO18 need the PWM block that audio uses. |
| Keep SPI off | The joystick is on GPIO 7-11, which are the SPI0 pins. The wiki says to enable SPI. Do not. |
| Packages | `python3-rpi-lgpio` (drop-in `RPi.GPIO` that works on new kernels), `python3-picamera2`, `python3-smbus`, `python3-bottle`, `i2c-tools` |
| venv | `~/alphabot2-venv` with system packages + `rpi_ws281x` from pip |
| Services | `alphabot2-camera` (port 8080) and `alphabot2-web` (port 8000), started on boot |
| Power saving | CPU at 900 MHz, Bluetooth off, Ethernet off, boot to console (no desktop). See [Battery life](#battery-life). |

A backup of the original boot config is kept at `/boot/firmware/config.txt.bak-alphabot2`.

## Battery life

A Pi 4 uses about 2.5-3 W even when idle, which drains the two small Li-ion cells in about an hour or two. To stretch that:

- The camera runs only while someone watches the stream (it stops 5 s after the last viewer), at 15 fps.
- The web server reads sensors only while a page is open.
- The HUD loads video straight from the Pi's IP, not through the SSH tunnel (encrypting video cost the Pi a lot of CPU).
- An idle controller sends a keep-alive 5 times a second instead of 20.
- `setup.sh` sets `arm_freq=900` and `dtoverlay=disable-bt`, turns off Ethernet (`alphabot2-powersave` service) and the desktop.

With the HUD open, Pi CPU use dropped from about 60% of one core at 1.5 GHz to about 28% at 900 MHz.

To undo a part:

| Undo | Command |
|---|---|
| Desktop | `sudo systemctl set-default graphical.target && sudo reboot` |
| Ethernet | `sudo systemctl disable --now alphabot2-powersave` |
| CPU clock, Bluetooth | Remove `arm_freq=900` / `dtoverlay=disable-bt` from `/boot/firmware/config.txt`, reboot, and `sudo systemctl enable --now bluetooth` |

A Pi Zero 2 W (about 0.6 W idle) or Pi 3A+ (about 1.1 W) fits the AlphaBot2 board and lasts much longer. The Zero needs a 22-pin camera cable.

## Differences from the Waveshare wiki

| Wiki step | Now |
|---|---|
| `pip install RPi.GPIO` | Use the system `python3-rpi-lgpio`. The old `RPi.GPIO` does not work with current kernels. |
| Build `rpi_ws281x` from source | `pip install rpi_ws281x` in the venv |
| mjpg-streamer + `bcm2835-v4l2` | Not supported by the libcamera stack. Replaced by `AlphaBot2/camera_stream.py` (picamera2). It keeps the same URLs (`:8080/?action=stream`, `?action=snapshot`). |
| Enable SPI, UART, "Camera" in raspi-config | Only I2C is needed. The camera is detected automatically. |
| `hdmi_force_hotplug` / `hdmi_force_edid_audio` for the LEDs | Use `dtparam=audio=off` |
| Python 2 demo code | Ported to Python 3 (see below) |

### Code changes

- Tabs expanded the same way Python 2 read them (`expand -t 8`). The originals mix tabs and spaces, which Python 3 rejects.
- `App-Control`: `SocketServer` to `socketserver`, socket bytes vs. text fixed, startup sleeps removed.
- `Web-Control`: starts no mjpg-streamer (the camera service does this). Paths are relative to the script, not `/home/pi`.
- `Web-Control`: rewritten. A full-screen HUD (`index.html`, `hud.js`), Xbox controller and keyboard input (`input.js`), sensor telemetry (`/state`), per-wheel speed control (`/drive`), the safety stop and a saved camera home position.
- `Web-RGB`: paths relative to the script, not `/home/pi/...`.
- All servers bind to `0.0.0.0` instead of looking up the IP through `8.8.8.8` (that failed without internet).
- `setDaemon(True)` to `daemon = True`.

## Running the demos

Run them on the Pi from `~/AlphaBot2/python`:

```sh
~/alphabot2-venv/bin/python Joystick.py
```

| Script | What it does | Needs `sudo` |
|---|---|---|
| `Joystick.py` | Drive with the joystick, beep on center press | |
| `IRremote.py` | Drive with the IR remote | |
| `Infrared_Obstacle_Avoidance.py` | Turn away from obstacles (IR sensors) | |
| `Ultrasonic_Ranging.py` | Print distance in cm | |
| `Ultrasonic_Obstacle_Avoidance.py` | Turn away from obstacles (ultrasonic) | |
| `Line_Follow.py` | Calibrate, then follow a black line | yes (LEDs) |
| `ws2812.py` | RGB LED test | yes |
| `../App-Control/main.py` | TCP server for the Waveshare Android app (port 8000) | yes |
| `../Web-RGB/main.py` | Web page to set LED colors (port 8002) | yes |

`sudo` is needed because `rpi_ws281x` uses `/dev/mem`. Use the venv Python: `sudo ~/alphabot2-venv/bin/python ws2812.py`.

Stop the web service before running a demo that drives the motors, or the two will fight over the pins:

```sh
sudo systemctl stop alphabot2-web    # start it again with: sudo systemctl start alphabot2-web
```

## Pin map (BCM)

| Part | Pins |
|---|---|
| Left motor | AIN1 12, AIN2 13, PWMA 6 |
| Right motor | BIN1 20, BIN2 21, PWMB 26 |
| IR obstacle sensors | right 16, left 19 (low = obstacle) |
| Ultrasonic | TRIG 22, ECHO 27 |
| Line sensors (TLC1543 ADC) | CS 5, CLK 25, ADDR 24, DOUT 23 |
| Joystick | center 7, A 8, B 9, C 10, D 11 (low = pressed) |
| Buzzer | 4 |
| IR remote receiver | 17 |
| RGB LEDs (4x WS2812) | 18 |
| Camera pan/tilt servos | PCA9685 at I2C `0x40`, channel 0 = pan, 1 = tilt |

## Troubleshooting

- **A wheel turns the wrong way:** swap `ain1`/`ain2` (left) or `bin1`/`bin2` (right) in `AlphaBot2.py` / `AlphaBot.py`.
- **Pi turns off when the motors start:** the cells are low. A Pi 4 plus motors draws a lot of current. Charge the cells, or power the Pi from USB-C while working at the desk (the motors still need the battery).
- **No `0x40` in `sudo i2cdetect -y 1`:** I2C is off or the board is not seated on the GPIO header.
- **Service logs:** `journalctl -u alphabot2-web -u alphabot2-camera -f`
