// Fighter-jet style HUD drawn on a full-screen canvas over the camera stream.
(function () {
    var HUD = "#3dff7a", DIM = "rgba(61,255,122,0.45)", WARN = "#ff4d3d";
    var FONT = '"Share Tech Mono", ui-monospace, Menlo, monospace';
    var POLL_MS = 100, LINK_LOST_MS = 1500;
    var PROXIMITY_CM = 20, CPU_HOT_C = 75, BATT_LOW_V = 6.6;

    var canvas = document.getElementById("hud");
    var ctx = canvas.getContext("2d");
    var video = document.getElementById("video");
    var W = 0, H = 0, S = 1;

    var data = null, lastOk = 0, latency = null, polling = false;
    var flash = { text: "", until: 0 };
    var C = window.Controls;

    // ---------- data ----------

    function poll() {
        if (polling) return;
        polling = true;
        var t0 = performance.now();
        fetch("/state", { cache: "no-store" })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                data = d;
                probeDirect(d.video_hosts);
                lastOk = performance.now();
                var rtt = lastOk - t0;
                latency = latency == null ? rtt : latency * 0.8 + rtt * 0.2;
            })
            .catch(function () {})
            .then(function () { polling = false; });
    }
    setInterval(poll, POLL_MS);

    // Video source. Over HTTPS (tailscale serve) it must be same-origin under /video, since
    // browsers block http images on https pages. Over HTTP, try the Pi's own addresses first:
    // through the SSH tunnel the Pi spends a lot of CPU encrypting video.
    var HTTPS = location.protocol === "https:";
    var pageVideo = HTTPS ? "/video/" : "http://" + location.hostname + ":8080/";
    var videoBase = pageVideo, probed = false;
    function startVideo() {
        video.src = videoBase + "?action=stream&t=" + Date.now();
    }
    function probeDirect(hosts) {
        if (probed || HTTPS || !hosts) return;
        probed = true;
        var candidates = hosts.filter(function (h) { return h !== location.hostname; });
        (function next(i) {
            if (i >= candidates.length) return;
            var ctrl = new AbortController(), timer = setTimeout(function () { ctrl.abort(); }, 1500);
            var base = "http://" + candidates[i] + ":8080/";
            fetch(base, { mode: "no-cors", signal: ctrl.signal })
                .then(function () { clearTimeout(timer); videoBase = base; startVideo(); })
                .catch(function () { clearTimeout(timer); next(i + 1); });
        })(0);
    }
    video.onerror = function () {
        videoBase = pageVideo;
        setTimeout(startVideo, 2000);
    };
    startVideo();

    function post(url) { return fetch(url, { method: "POST" }); }
    function showFlash(text) { flash = { text: text, until: performance.now() + 2000 }; }

    C.onAction = function (name) {
        if (name === "home") post("/home/go").then(function () { showFlash("CAMERA HOME"); });
        if (name === "sethome") post("/home/set").then(function () { showFlash("HOME SET"); });
    };
    document.getElementById("btn-home").onclick = function () { C.onAction("home"); };
    document.getElementById("btn-sethome").onclick = function () { C.onAction("sethome"); };
    document.getElementById("btn-stop").onclick = function () {
        C.estop = true;
        post("/stop");
        showFlash("ALL STOP");
    };

    // ---------- helpers ----------

    var DEG_PER_US = 0.09;   // servo pulse 500..2500 us = -90..+90 deg
    function pulseToDeg(p) { return (p - 1500) * DEG_PER_US; }
    function signed(v, digits) {
        var n = Math.round(Math.abs(v)).toString();
        while (n.length < digits) n = "0" + n;
        return (v < 0 ? "-" : "+") + n;
    }
    function hdg3(d) {
        var n = Math.round(((d % 360) + 360) % 360).toString();
        return ("00" + n).slice(-3);
    }
    function blink(hz) { return Math.floor(performance.now() / (500 / (hz || 1))) % 2 === 0; }

    function style(color, width) {
        ctx.strokeStyle = ctx.fillStyle = ctx.shadowColor = color || HUD;
        ctx.lineWidth = (width || 1.5) * S;
    }
    function text(str, x, y, align, size, color) {
        style(color);
        ctx.font = Math.round((size || 15) * S) + "px " + FONT;
        ctx.textAlign = align || "left";
        ctx.textBaseline = "middle";
        ctx.fillText(str, x, y);
    }
    function line(x1, y1, x2, y2) {
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    }
    function poly(points, close) {
        ctx.beginPath();
        ctx.moveTo(points[0], points[1]);
        for (var i = 2; i < points.length; i += 2) ctx.lineTo(points[i], points[i + 1]);
        if (close) ctx.closePath();
        ctx.stroke();
    }

    // ---------- instruments ----------

    function headingTape(hdg) {
        var cx = W / 2, y = 44 * S, width = Math.min(W * 0.45, 520 * S), ppd = width / 60;
        ctx.save();
        ctx.beginPath(); ctx.rect(cx - width / 2, y - 30 * S, width, 60 * S); ctx.clip();
        style(HUD);
        for (var d = Math.ceil((hdg - 32) / 5) * 5; d <= hdg + 32; d += 5) {
            var x = cx + (d - hdg) * ppd;
            var major = d % 10 === 0;
            line(x, y, x, y - (major ? 12 : 6) * S);
            if (major) text(hdg3(d), x, y - 22 * S, "center", 14);
        }
        ctx.restore();
        style(HUD);
        poly([cx - 7 * S, y + 10 * S, cx, y + 2 * S, cx + 7 * S, y + 10 * S]);
        poly([cx - 26 * S, y + 16 * S, cx + 26 * S, y + 16 * S, cx + 26 * S, y + 38 * S, cx - 26 * S, y + 38 * S], true);
        text(hdg3(hdg), cx, y + 27 * S, "center", 16);
    }

    function pitchLadder(pitch) {
        var cx = W / 2, cy = H / 2, ppd = (H * 0.5) / 30;
        var halfW = Math.min(W * 0.17, 200 * S), halfH = H * 0.3;
        ctx.save();
        ctx.beginPath(); ctx.rect(cx - halfW - 50 * S, cy - halfH, 2 * (halfW + 50 * S), 2 * halfH); ctx.clip();
        for (var a = -90; a <= 90; a += 10) {
            if (Math.abs(a - pitch) > 32) continue;
            var y = cy + (pitch - a) * ppd;
            style(a === 0 ? HUD : DIM);
            ctx.setLineDash(a < 0 ? [8 * S, 6 * S] : []);
            var gap = 40 * S, len = a === 0 ? halfW + 30 * S : halfW;
            var tick = (a > 0 ? 8 : -8) * S;
            line(cx - len, y, cx - gap, y);
            line(cx + gap, y, cx + len, y);
            ctx.setLineDash([]);
            if (a !== 0) {
                line(cx - len, y, cx - len, y + tick);
                line(cx + len, y, cx + len, y + tick);
                text(String(Math.abs(a)), cx - len - 8 * S, y, "right", 13, DIM);
                text(String(Math.abs(a)), cx + len + 8 * S, y, "left", 13, DIM);
            }
        }
        ctx.restore();
        style(HUD, 2);
        poly([cx - 46 * S, cy, cx - 18 * S, cy, cx - 9 * S, cy + 11 * S, cx, cy,
              cx + 9 * S, cy + 11 * S, cx + 18 * S, cy, cx + 46 * S, cy]);
        ctx.beginPath(); ctx.arc(cx, cy, 2 * S, 0, Math.PI * 2); ctx.fill();
    }

    // Vertical scrolling tape. side: -1 = left of screen, +1 = right.
    function tape(side, value, opts) {
        var x = side < 0 ? Math.max(W * 0.13, 110 * S) : Math.min(W * 0.87, W - 110 * S);
        var cy = H / 2, height = H * 0.42, ppu = height / opts.window;
        var inner = -side;                      // direction toward screen center
        var v = value == null ? opts.idle : value;
        var color = opts.warn ? WARN : HUD;

        ctx.save();
        ctx.beginPath(); ctx.rect(x - 70 * S, cy - height / 2, 140 * S, height); ctx.clip();
        style(DIM);
        line(x, cy - height / 2, x, cy + height / 2);
        var first = Math.ceil((v - opts.window / 2) / opts.step) * opts.step;
        for (var u = first; u <= v + opts.window / 2; u += opts.step) {
            if (u < opts.min || u > opts.max) continue;
            var y = cy - (u - v) * ppu;
            var major = u % opts.label === 0;
            style(major ? HUD : DIM);
            line(x, y, x + inner * (major ? 12 : 6) * S, y);
            if (major) text(String(u), x - inner * 10 * S, y, side < 0 ? "right" : "left", 13, DIM);
        }
        ctx.restore();

        var bx = x + inner * 16 * S, bw = 66 * S, bh = 26 * S;
        var tipX = x + inner * 6 * S, far = bx + inner * bw;
        style(color, 1.8);
        poly([tipX, cy, bx, cy - bh / 2, far, cy - bh / 2, far, cy + bh / 2, bx, cy + bh / 2], true);
        text(value == null ? "---" : opts.format(value), (bx + far) / 2, cy, "center", 18, color);
        text(opts.title, x, cy - height / 2 - 16 * S, "center", 15, color);
        if (opts.sub) text(opts.sub, x, cy + height / 2 + 18 * S, "center", 14, HUD);
    }

    function lineArray(values) {
        var width = Math.min(W * 0.3, 280 * S), barW = width / 5 - 8 * S, h = 42 * S;
        var x0 = W / 2 - width / 2, y = H - 88 * S;
        var any = values && values.some(function (v) { return v > 0; });
        text("TRK", W / 2, y - h - 14 * S, "center", 13, any ? HUD : DIM);
        for (var i = 0; i < 5; i++) {
            var x = x0 + i * (width / 5) + 4 * S;
            style(DIM, 1);
            ctx.strokeRect(x, y - h, barW, h);
            if (any) {
                var f = Math.min(1, values[i] / 1023);
                style(HUD);
                ctx.globalAlpha = 0.25 + 0.6 * f;
                ctx.fillRect(x, y - h * f, barW, h * f);
                ctx.globalAlpha = 1;
            }
        }
        if (!any) text("NO DATA", W / 2, y - h / 2, "center", 13, DIM);
    }

    function obstacleMarks(left, right) {
        if (!blink(2)) return;
        if (left) text("◀ OBST", 24 * S, H / 2, "left", 24, WARN);
        if (right) text("OBST ▶", W - 24 * S, H / 2, "right", 24, WARN);
    }

    function block(lines, x, y, align) {
        for (var i = 0; i < lines.length; i++) {
            var l = lines[i];
            if (l) text(l[0], x, y + i * 21 * S, align, 15, l[1] || HUD);
        }
    }

    function fmtUptime(sec) {
        var h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
        return h + ":" + ("0" + m).slice(-2) + ":" + ("0" + s).slice(-2);
    }

    // ---------- frame ----------

    function draw() {
        requestAnimationFrame(draw);
        var dpr = window.devicePixelRatio || 1;
        if (canvas.width !== Math.round(innerWidth * dpr) || canvas.height !== Math.round(innerHeight * dpr)) {
            canvas.width = Math.round(innerWidth * dpr);
            canvas.height = Math.round(innerHeight * dpr);
        }
        W = innerWidth; H = innerHeight; S = Math.max(0.7, Math.min(W, H) / 800);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, W, H);
        ctx.shadowBlur = 6 * S;

        var now = performance.now();
        var link = data && now - lastOk < LINK_LOST_MS;
        var m = (data && data.motion) || { pan: 1500, tilt: 1500, left: 0, right: 0 };
        var home = (data && data.home) || { pan: 1500, tilt: 1500 };
        var sn = (data && data.sensors) || {};
        var sys = sn.system || {};
        var batt = link ? sn.battery : null;
        var battLow = !!(batt && !batt.saturated && batt.volts < BATT_LOW_V);
        var battLine = !batt ? ["BATT --", DIM]
            : batt.saturated ? ["BATT OK >" + batt.above.toFixed(1) + "V"]
            : ["BATT " + batt.volts.toFixed(2) + "V " + batt.percent + "%", battLow ? WARN : HUD];

        // Angles are relative to the saved home position: home is heading 000, level horizon.
        var hdg = (home.pan - m.pan) * DEG_PER_US, pitch = (home.tilt - m.tilt) * DEG_PER_US;
        var zeroPan = -pulseToDeg(home.pan), zeroTilt = -pulseToDeg(home.tilt);
        var dist = link ? sn.distance : null;
        var near = dist != null && dist < PROXIMITY_CM;
        var cmd = C.cmd;

        headingTape(hdg);
        pitchLadder(pitch);
        tape(-1, Math.round((m.left + m.right) / 2), {
            title: "SPD", min: -100, max: 100, window: 100, step: 5, label: 20, idle: 0,
            format: function (v) { return signed(v, 2); },
            sub: "L" + signed(m.left, 2) + " R" + signed(m.right, 2)
        });
        tape(1, dist, {
            title: "RNG", min: 0, max: 400, window: 100, step: 5, label: 20, idle: 0, warn: near,
            format: function (v) { return Math.round(v) + ""; }, sub: "CM"
        });
        lineArray(link ? sn.line : null);
        if (link) obstacleMarks(sn.obstacle_left, sn.obstacle_right);

        var ctrl = C.source === "pad" ? C.padName.replace(/\s*\(.*$/, "").slice(0, 20).toUpperCase()
                 : C.source === "kbd" ? "KEYBOARD" : "----";
        block([
            link ? ["LINK  " + Math.round(latency) + " MS"] : ["LINK  LOST", WARN],
            ["CTRL  " + ctrl, C.source ? HUD : DIM],
            C.estop ? ["MODE  ESTOP", WARN] : ["MODE  ARMED"],
            ["THR   " + (C.boost > 0.05 ? "BOOST " + Math.round(C.boost * 100) + "%" : "CRUISE")],
            C.secure ? null : ["PAD   NEEDS HTTPS OR LOCALHOST", DIM]
        ], 24 * S, 30 * S, "left");

        var t = new Date();
        block([
            [t.toTimeString().slice(0, 8)],
            ["CPU " + (sys.cpu_temp != null ? sys.cpu_temp.toFixed(1) + "C" : "--"), sys.cpu_temp > CPU_HOT_C ? WARN : HUD],
            ["WIFI " + (sys.wifi_dbm != null ? sys.wifi_dbm + " DBM" : "--")],
            ["LOAD " + (sys.load != null ? sys.load.toFixed(2) : "--")],
            ["UP " + (sys.uptime != null ? fmtUptime(sys.uptime) : "--")],
            sys.undervoltage ? ["PWR LOW", WARN] : ["PWR OK"],
            battLine
        ], W - 24 * S, 30 * S, "right");

        block([
            ["CAM   P" + signed(hdg, 3) + " T" + signed(pitch, 3)],
            ["ZERO  P" + signed(zeroPan, 3) + " T" + signed(zeroTilt, 3), DIM],
            ["JOY   " + (sn.joystick && sn.joystick.length ? sn.joystick.join(" ").toUpperCase() : "----"), DIM],
            cmd.beep ? ["HORN", WARN] : null
        ], 24 * S, H - 84 * S, "left");

        var cautions = [];
        if (!link) cautions.push("LINK LOST");
        if (C.estop) cautions.push("ESTOP");
        if (near) cautions.push("PROXIMITY");
        if (link && (sn.obstacle_left || sn.obstacle_right)) cautions.push("OBSTACLE");
        if (battLow) cautions.push("BATT LOW");
        if (sys.undervoltage) cautions.push("LOW VOLTAGE");
        if (sys.cpu_temp > CPU_HOT_C) cautions.push("CPU HOT");
        if (!video.naturalWidth) cautions.push("NO VIDEO");
        if (cautions.length && blink(1)) {
            var msg = cautions.join("  ·  ");
            ctx.font = Math.round(17 * S) + "px " + FONT;
            var w = ctx.measureText(msg).width + 28 * S, y = 118 * S;
            style(WARN, 1.8);
            ctx.strokeRect(W / 2 - w / 2, y - 15 * S, w, 30 * S);
            text(msg, W / 2, y, "center", 17, WARN);
        }

        if (now < flash.until) text(flash.text, W / 2, H / 2 + H * 0.2, "center", 22, HUD);
    }
    requestAnimationFrame(draw);
})();
