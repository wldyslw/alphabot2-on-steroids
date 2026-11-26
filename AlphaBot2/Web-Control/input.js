// Driving input: Xbox controller (Gamepad API, "standard" layout) with keyboard fallback.
// Publishes window.Controls for the HUD and sends /drive at 20 Hz while a source is active.
(function () {
    var SEND_INTERVAL_MS = 50;
    var HOLD_TO_SET_HOME_MS = 1500;
    var KEYBOARD_IDLE_MS = 1000;
    var KEEPALIVE_MS = 200;   // resend an unchanged command this often; robot stops after 500 ms of silence

    var BTN = { A: 0, B: 1, Y: 3, RT: 7 };
    var AX = { LX: 0, LY: 1, RX: 2, RY: 3 };

    var C = window.Controls = {
        secure: window.isSecureContext && !!navigator.getGamepads,
        source: null,          // "pad" | "kbd" | null
        padName: "",
        estop: false,
        boost: 0,
        cmd: { left: 0, right: 0, pan: 0, tilt: 0, beep: false },
        // Replaced by the robot's saved values (settings.js); same defaults as the server.
        settings: { min_power: 8, cruise_power: 55, boost_power: 100, curve: 2.0, turn: 0.7, dead_zone: 0.15 },
        onAction: function () {}   // set by the HUD: (name) => void
    };

    var keys = {};
    var lastKeyTime = 0;
    var inFlight = false;
    var lastSent = "", lastSentAt = 0;
    var yDownAt = 0, yHandled = false;

    function deadZone(v) {
        var a = Math.abs(v || 0), dz = C.settings.dead_zone;
        return a < dz ? 0 : Math.sign(v) * (a - dz) / (1 - dz);
    }

    function toDuty(v, maxDuty) {
        if (Math.abs(v) < 0.01) return 0;
        var min = Math.min(C.settings.min_power, maxDuty);
        var shaped = Math.pow(Math.abs(v), C.settings.curve);
        return Math.round(Math.sign(v) * (min + (maxDuty - min) * shaped));
    }

    function findPad() {
        if (!C.secure) return null;
        var pads = navigator.getGamepads();
        for (var i = 0; i < pads.length; i++) if (pads[i] && pads[i].connected) return pads[i];
        return null;
    }

    function readPad(pad) {
        var b = pad.buttons;
        var pressed = function (i) { return !!(b[i] && b[i].pressed); };

        var y = pressed(BTN.Y);
        var now = performance.now();
        if (y && !yDownAt) { yDownAt = now; yHandled = false; }
        if (y && !yHandled && now - yDownAt > HOLD_TO_SET_HOME_MS) { yHandled = true; C.onAction("sethome"); }
        if (!y && yDownAt) { if (!yHandled) C.onAction("home"); yDownAt = 0; }

        return {
            x: deadZone(pad.axes[AX.LX]), y: deadZone(pad.axes[AX.LY]),
            pan: deadZone(pad.axes[AX.RX]), tilt: deadZone(pad.axes[AX.RY]),
            boost: b[BTN.RT] ? b[BTN.RT].value : 0,
            beep: pressed(BTN.A), stop: pressed(BTN.B)
        };
    }

    function readKeyboard() {
        var k = function (code) { return keys[code] ? 1 : 0; };
        return {
            x: k("KeyD") - k("KeyA"), y: k("KeyS") - k("KeyW"),
            pan: k("ArrowRight") - k("ArrowLeft"), tilt: k("ArrowDown") - k("ArrowUp"),
            boost: k("ShiftLeft") || k("ShiftRight"),
            beep: !!keys.Space, stop: !!keys.KeyB
        };
    }

    function send() {
        var body = JSON.stringify(C.cmd), now = performance.now();
        if (inFlight || (body === lastSent && now - lastSentAt < KEEPALIVE_MS)) return;
        inFlight = true;
        lastSent = body;
        lastSentAt = now;
        fetch("/drive", { method: "POST", body: body })
            .catch(function () {})
            .then(function () { inFlight = false; });
    }

    function tick() {
        var pad = findPad();
        C.padName = pad ? pad.id : "";
        var padInput = pad ? readPad(pad) : null;
        var input = null;
        // Recent key activity wins; key release keeps sending zeros for a moment so the robot stops at once.
        if (performance.now() - lastKeyTime < KEYBOARD_IDLE_MS) { input = readKeyboard(); C.source = "kbd"; }
        else if (padInput) { input = padInput; C.source = "pad"; }
        else { C.source = null; return; }
        if (document.hidden) return;   // the robot's safety stop takes over

        if (input.stop) C.estop = true;
        else if (C.estop && input.x === 0 && input.y === 0) C.estop = false;

        var throttle = -input.y, turn = input.x * C.settings.turn;
        var left = throttle + turn, right = throttle - turn;
        var biggest = Math.max(1, Math.abs(left), Math.abs(right));
        left /= biggest; right /= biggest;
        if (C.estop) left = right = 0;

        C.boost = input.boost;
        var cruise = C.settings.cruise_power;
        var maxDuty = cruise + (Math.max(cruise, C.settings.boost_power) - cruise) * input.boost;
        C.cmd = {
            left: toDuty(left, maxDuty), right: toDuty(right, maxDuty),
            pan: input.pan, tilt: input.tilt, beep: input.beep
        };
        send();
    }

    var KEYS = ["KeyW", "KeyA", "KeyS", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
                "ShiftLeft", "ShiftRight", "Space", "KeyB"];
    window.addEventListener("keydown", function (e) {
        if (e.target.tagName === "INPUT") return;
        if (e.code === "KeyH" && !e.repeat) C.onAction(e.shiftKey ? "sethome" : "home");
        if (KEYS.indexOf(e.code) < 0) return;
        e.preventDefault();
        keys[e.code] = true;
        lastKeyTime = performance.now();
    });
    window.addEventListener("keyup", function (e) {
        if (KEYS.indexOf(e.code) < 0) return;
        keys[e.code] = false;
        lastKeyTime = performance.now();
    });
    window.addEventListener("blur", function () { keys = {}; });

    setInterval(tick, SEND_INTERVAL_MS);
})();
