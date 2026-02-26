// ── State ──
let timestamps = [];
let bpmValues = [];
let selectedRange = 300; // seconds (default 5 min), null = all
let socket = null;
const alertSettings = {
    enabled: false,
    upper: 150,
    lower: 50,
    cooldown: 15,
    lastAlertTime: 0
};

// ── Helpers ──
function toLocalStr(date) {
    // "YYYY-MM-DD HH:MM:SS.mmm" — no timezone suffix so Plotly treats as local
    const y = date.getFullYear();
    const mo = String(date.getMonth() + 1).padStart(2, "0");
    const d = String(date.getDate()).padStart(2, "0");
    const h = String(date.getHours()).padStart(2, "0");
    const mi = String(date.getMinutes()).padStart(2, "0");
    const s = String(date.getSeconds()).padStart(2, "0");
    const ms = String(date.getMilliseconds()).padStart(3, "0");
    return `${y}-${mo}-${d} ${h}:${mi}:${s}.${ms}`;
}

// ── Init ──
document.addEventListener("DOMContentLoaded", () => {
    initChart();
    initSocket();
    loadHistory();
    setupControls();

    // Redraw chart every second (avoids extendTraces + relayout conflicts)
    setInterval(redrawChart, 1000);
});

// ───────────────────────────────────────────
//  Chart
// ───────────────────────────────────────────
function initChart() {
    const trace = {
        x: [],
        y: [],
        type: "scatter",
        mode: "lines",
        line: { color: "#ff4757", width: 2 },
        name: "Heart Rate",
        hovertemplate: "%{y} BPM<br>%{x|%H:%M:%S}<extra></extra>"
    };

    const layout = getLayout();

    const config = {
        responsive: true,
        displayModeBar: true,
        modeBarButtonsToRemove: ["lasso2d", "select2d"],
        displaylogo: false
    };

    Plotly.newPlot("chart", [trace], layout, config);
}

function getLayout() {
    const layout = {
        paper_bgcolor: "#1a1a2e",
        plot_bgcolor: "#1a1a2e",
        font: { color: "#8888aa", size: 12 },
        xaxis: {
            type: "date",
            gridcolor: "#252540",
            linecolor: "#252540",
            tickformat: "%H:%M:%S"
        },
        yaxis: {
            title: { text: "BPM", font: { size: 14 } },
            gridcolor: "#252540",
            linecolor: "#252540"
        },
        margin: { t: 20, r: 20, b: 40, l: 50 },
        showlegend: false
    };

    if (timestamps.length > 0 && selectedRange !== null) {
        const now = new Date();
        const start = new Date(now.getTime() - selectedRange * 1000);
        layout.xaxis.range = [toLocalStr(start), toLocalStr(now)];
        layout.xaxis.autorange = false;
    } else {
        layout.xaxis.autorange = true;
    }

    return layout;
}

function redrawChart() {
    Plotly.react("chart", [{
        x: timestamps,
        y: bpmValues,
        type: "scatter",
        mode: "lines",
        line: { color: "#ff4757", width: 2 },
        name: "Heart Rate",
        connectgaps: false,
        hovertemplate: "%{y} BPM<br>%{x|%H:%M:%S}<extra></extra>"
    }], getLayout(), {
        responsive: true,
        displayModeBar: true,
        modeBarButtonsToRemove: ["lasso2d", "select2d"],
        displaylogo: false
    });
}

// ───────────────────────────────────────────
//  WebSocket
// ───────────────────────────────────────────
function initSocket() {
    socket = io();

    socket.on("hr_data", (data) => {
        const ts = toLocalStr(new Date(data.timestamp * 1000));
        timestamps.push(ts);
        bpmValues.push(data.bpm);

        // Update BPM display
        document.getElementById("current-bpm").textContent = data.bpm;

        // Check alerts
        checkAlert(data.bpm);
    });

    socket.on("ble_status", (data) => {
        updateStatus(data);
    });
}

// ───────────────────────────────────────────
//  History
// ───────────────────────────────────────────
function loadHistory() {
    fetch("/api/readings")
        .then((r) => r.json())
        .then((data) => {
            if (data.length === 0) return;

            timestamps = data.map((d) => toLocalStr(new Date(d.timestamp * 1000)));
            bpmValues = data.map((d) => d.bpm);

            // Show latest BPM
            document.getElementById("current-bpm").textContent =
                data[data.length - 1].bpm;
        })
        .catch((err) => console.error("Failed to load history:", err));
}

// ───────────────────────────────────────────
//  Status
// ───────────────────────────────────────────
function updateStatus(data) {
    const dot = document.getElementById("status-dot");
    const text = document.getElementById("status-text");

    switch (data.status) {
        case "connected":
            dot.className = "status-dot connected";
            text.textContent = "Connected to " + data.device;
            break;
        case "scanning":
            dot.className = "status-dot scanning";
            text.textContent = "Scanning for Polar H10...";
            break;
        case "disconnected":
            dot.className = "status-dot disconnected";
            text.textContent = "Disconnected";
            break;
        case "not_found":
            dot.className = "status-dot disconnected";
            text.textContent = "Polar H10 not found. Retrying...";
            break;
        case "error":
            dot.className = "status-dot disconnected";
            text.textContent = "Error: " + data.message;
            break;
    }
}

// ───────────────────────────────────────────
//  Controls
// ───────────────────────────────────────────
function setupControls() {
    // Range buttons
    document.querySelectorAll(".range-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const val = btn.dataset.range;
            selectedRange = val === "all" ? null : parseInt(val);

            document.querySelectorAll(".range-btn").forEach((b) =>
                b.classList.remove("active")
            );
            btn.classList.add("active");

            redrawChart();
        });
    });

    // Alert controls
    document.getElementById("alert-toggle").addEventListener("change", (e) => {
        alertSettings.enabled = e.target.checked;
    });
    document.getElementById("upper-threshold").addEventListener("change", (e) => {
        alertSettings.upper = parseInt(e.target.value) || 150;
    });
    document.getElementById("lower-threshold").addEventListener("change", (e) => {
        alertSettings.lower = parseInt(e.target.value) || 50;
    });
    document.getElementById("alert-cooldown").addEventListener("change", (e) => {
        alertSettings.cooldown = parseInt(e.target.value) || 15;
    });
}

// ───────────────────────────────────────────
//  Voice Alerts
// ───────────────────────────────────────────
function checkAlert(bpm) {
    if (!alertSettings.enabled) return;

    const now = Date.now() / 1000;
    if (now - alertSettings.lastAlertTime < alertSettings.cooldown) return;

    let message = null;
    if (bpm > alertSettings.upper) {
        message = "Heart rate above " + alertSettings.upper + ". Currently " + bpm + ".";
    } else if (bpm < alertSettings.lower) {
        message = "Heart rate below " + alertSettings.lower + ". Currently " + bpm + ".";
    }

    if (message) {
        const utterance = new SpeechSynthesisUtterance(message);
        utterance.rate = 1.0;
        utterance.pitch = 1.0;
        utterance.volume = 1.0;
        window.speechSynthesis.speak(utterance);
        alertSettings.lastAlertTime = now;
    }
}
