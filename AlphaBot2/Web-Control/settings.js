// Settings panel: driving feel sliders, saved on the robot (/settings) and applied live.
(function () {
    var C = window.Controls;
    var FIELDS = [
        { key: "min_power", label: "MIN POWER", unit: "%", step: 1,
          hint: "Power at the slightest stick push. Raise it if the motors only hum." },
        { key: "cruise_power", label: "CRUISE POWER", unit: "%", step: 1,
          hint: "Power at full stick." },
        { key: "boost_power", label: "BOOST POWER", unit: "%", step: 1,
          hint: "Power at full stick with RT / Shift held." },
        { key: "curve", label: "STICK CURVE", step: 0.1, digits: 1,
          hint: "1 = linear. Higher = finer control near the center." },
        { key: "turn", label: "TURN RATE", step: 0.05, percent: true,
          hint: "How sharply the left stick steers." },
        { key: "dead_zone", label: "DEAD ZONE", step: 0.01, percent: true,
          hint: "Stick travel ignored around the center." },
        { key: "camera_speed", label: "CAMERA SPEED", step: 1,
          hint: "How fast the right stick moves the camera." }
    ];

    var panel = document.getElementById("settings");
    var body = document.getElementById("settings-body");
    var status = document.getElementById("settings-status");
    var graph = document.getElementById("settings-graph");
    var values = {}, defaults = {}, inputs = {}, pending = {}, saveTimer = null;

    function fmt(field, v) {
        if (field.percent) return Math.round(v * 100) + "%";
        if (field.digits) return v.toFixed(field.digits);
        return Math.round(v) + (field.unit || "");
    }

    function build(limits) {
        body.innerHTML = "";
        FIELDS.forEach(function (f) {
            var row = document.createElement("label");
            row.className = "setting";
            row.innerHTML = '<span class="name">' + f.label + '</span><span class="value"></span>' +
                '<input type="range"><small>' + f.hint + "</small>";
            var input = row.querySelector("input");
            input.min = limits[f.key][0];
            input.max = limits[f.key][1];
            input.step = f.step;
            input.value = values[f.key];
            row.querySelector(".value").textContent = fmt(f, values[f.key]);
            input.addEventListener("input", function () {
                var v = parseFloat(input.value);
                values[f.key] = v;
                row.querySelector(".value").textContent = fmt(f, v);
                apply();
                pending[f.key] = v;
                scheduleSave();
            });
            inputs[f.key] = { input: input, row: row, field: f };
            body.appendChild(row);
        });
    }

    function refreshInputs() {
        Object.keys(inputs).forEach(function (k) {
            inputs[k].input.value = values[k];
            inputs[k].row.querySelector(".value").textContent = fmt(inputs[k].field, values[k]);
        });
    }

    function apply() {
        Object.keys(C.settings).forEach(function (k) { if (k in values) C.settings[k] = values[k]; });
        drawGraph();
    }

    function scheduleSave() {
        status.textContent = "...";
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 300);
    }

    function save() {
        var body = JSON.stringify(pending);
        pending = {};
        fetch("/settings", { method: "POST", body: body })
            .then(function (r) { return r.json(); })
            .then(function () { status.textContent = "SAVED"; })
            .catch(function () { status.textContent = "SAVE FAILED"; });
    }

    // Stick position (x) to motor power (y), for cruise and boost.
    function drawGraph() {
        var ctx = graph.getContext("2d"), dpr = window.devicePixelRatio || 1;
        var w = graph.clientWidth, h = graph.clientHeight;
        graph.width = w * dpr; graph.height = h * dpr;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, w, h);
        ctx.strokeStyle = "rgba(61,255,122,0.25)";
        ctx.lineWidth = 1;
        ctx.strokeRect(0.5, 0.5, w - 1, h - 1);
        var dz = values.dead_zone, curve = values.curve;
        function plot(maxDuty, color) {
            var min = Math.min(values.min_power, maxDuty);
            ctx.strokeStyle = color;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            for (var i = 0; i <= 100; i++) {
                var stick = i / 100;
                var v = stick < dz ? 0 : (stick - dz) / (1 - dz);
                var duty = v < 0.01 ? 0 : min + (maxDuty - min) * Math.pow(v, curve);
                var x = stick * (w - 2) + 1, y = h - 1 - duty / 100 * (h - 2);
                if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            }
            ctx.stroke();
        }
        plot(Math.max(values.cruise_power, values.boost_power), "rgba(61,255,122,0.35)");
        plot(values.cruise_power, "#3dff7a");
    }

    function load() {
        return fetch("/settings")
            .then(function (r) { return r.json(); })
            .then(function (d) {
                values = d.controls;
                defaults = d.defaults;
                build(d.limits);
                apply();
            });
    }

    function toggle(open) {
        panel.hidden = open === undefined ? !panel.hidden : !open;
        if (!panel.hidden) drawGraph();
    }

    document.getElementById("btn-settings").onclick = function () { toggle(); };
    document.getElementById("settings-close").onclick = function () { toggle(false); };
    document.getElementById("settings-reset").onclick = function () {
        Object.keys(defaults).forEach(function (k) { values[k] = defaults[k]; pending[k] = defaults[k]; });
        refreshInputs();
        apply();
        scheduleSave();
    };
    window.addEventListener("keydown", function (e) {
        if (e.code === "Escape") toggle(false);
    });

    load().then(function () { if (location.hash === "#setup") toggle(true); })
        .catch(function () { setTimeout(load, 2000); });
})();
