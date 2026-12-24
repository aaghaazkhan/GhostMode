import {DoorCamera} from "./camera.mjs";
import {TriggerQueue} from "./triggers.mjs";

const find = id => document.getElementById(id);
const connection = find("connection");
const testButton = find("test");
const result = find("result");
let code = "";
let computerMode = "offline";
let heartbeatRequest;
let previewEnabled = false;
let previewBusy = false;
let regionRevision = 0;
const previewCanvas = document.createElement("canvas");
let paired = false;

const startCamera = find("start-camera");
const pauseCamera = find("pause-camera");
const cameraStatus = find("camera-status");
const triggers = new TriggerQueue({
    send: sendTrigger,
    allowed: kind => kind === "motion"
        ? computerMode === "running" && camera.allowed && Boolean(camera.stream) && !document.hidden
        : ["running", "setup"].includes(computerMode),
});
const camera = new DoorCamera({
    video: find("preview"),
    overlay: find("region"),
    onStatus: (state, message) => {
        if (state !== "watching") triggers.clear();
        if (cameraStatus.textContent !== message) cameraStatus.textContent = message;
        updateButtons();
    },
    onMotion: () => void trigger("motion"),
    onWakeLock: message => { find("wake-lock").textContent = message; },
});

function updateButtons() {
    const cameraActive = Boolean(camera.stream) || camera.state === "starting";
    startCamera.disabled = !["setup", "paused", "running"].includes(computerMode) || cameraActive;
    pauseCamera.disabled = !cameraActive;
    testButton.textContent = "Test window switch";
    testButton.disabled = !["setup", "running"].includes(computerMode) || Boolean(triggers.active);
}

function showConnection(mode, message, editingRegion = false) {
    computerMode = mode;
    if (connection.textContent !== message) connection.textContent = message;
    camera.setAllowed(mode === "running" && !editingRegion);
    updateButtons();
}

async function request(path, message, controller) {
    const timeout = setTimeout(() => controller.abort(), 2500);
    try {
        const response = await fetch(`/api/${path}`, {
            method: "POST",
            headers: {"Content-Type": "application/json", Authorization: `Bearer ${code}`},
            body: JSON.stringify(message),
            signal: controller.signal,
            redirect: "error",
        });
        return {ok: response.ok, status: response.status, body: await response.json()};
    } finally {
        clearTimeout(timeout);
    }
}

function unpair() {
    code = "";
    paired = false;
    previewEnabled = false;
    regionRevision = 0;
    heartbeatRequest?.abort();
    triggers.cancel();
    heartbeatRequest = undefined;
    showConnection("offline", "Pairing expired. Scan the current QR from GhostMode to reconnect.");
    camera.stop();
}

async function heartbeat() {
    if (!code || heartbeatRequest) return;
    const controller = new AbortController();
    heartbeatRequest = controller;
    try {
        const response = await request("heartbeat", {state: camera.state}, controller);
        if (heartbeatRequest !== controller) return;
        if (response.status === 401) return unpair();
        if (!response.ok) throw new Error("Heartbeat failed");
        const {mode, preview, editing_region, region, region_revision} = response.body;
        previewEnabled = Boolean(preview);
        if (region_revision !== regionRevision) {
            triggers.clear();
            if (region) camera.setRegion(region);
            regionRevision = region_revision;
        }
        paired = true;
        const message = mode === "setup" ? "Paired. You can test the switch now. Automatic switching starts after setup." :
            mode === "running" ? "Paired. Computer connected." : `Paired. Computer ${mode}.`;
        showConnection(mode, message, editing_region);
    } catch {
        if (heartbeatRequest === controller) {
            previewEnabled = false;
            showConnection("offline", paired ? "Paired. Reconnecting to the computerâ€¦" :
                "Connecting to the computer. Retryingâ€¦");
        }
    } finally {
        if (heartbeatRequest === controller) heartbeatRequest = undefined;
    }
}

async function sendPreview() {
    const {video, stream} = camera;
    if (!previewEnabled || previewBusy || !code || !stream || document.hidden || video.readyState < 2) return;
    const {videoWidth, videoHeight} = video;
    if (!videoWidth || !videoHeight) return;
    const sessionCode = code;
    const scale = Math.min(1, 360 / Math.max(videoWidth, videoHeight));
    previewCanvas.width = Math.max(1, Math.round(videoWidth * scale));
    previewCanvas.height = Math.max(1, Math.round(videoHeight * scale));
    previewCanvas.getContext("2d").drawImage(video, 0, 0, previewCanvas.width, previewCanvas.height);
    previewBusy = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2000);
    try {
        const image = await new Promise(resolve => previewCanvas.toBlob(resolve, "image/png"));
        if (image && previewEnabled && code === sessionCode && camera.stream === stream && !document.hidden) {
            await fetch("/api/preview", {method: "POST", body: image, signal: controller.signal,
                headers: {Authorization: `Bearer ${sessionCode}`, "Content-Type": "image/png"}});
        }
    } catch {
        // The next frame will replace this one.
    } finally {
        clearTimeout(timeout);
        previewBusy = false;
    }
}

const triggerMessages = {
    received: "Connection test received. Finish setup on the computer.",
    setup: "Finish setup on the computer to enable window switching.",
    target: "Focused the target window.",
    fallback: "Focused the fallback window.",
    desktop: "Requested Show Desktop.",
    failed: "Window switch failed. Check status on the computer.",
    cooldown: "Ignored during cooldown.",
    paused: "Computer paused.",
    stopped: "Computer stopped.",
};

async function sendTrigger(kind, controller) {
    testButton.disabled = true;
    try {
        const response = await request("trigger", {kind}, controller);
        if (triggers.active !== controller) return;
        if (!response.ok) {
            if (response.status === 401) unpair();
            result.textContent = "Trigger rejected. Check the computer.";
            return;
        }
        const outcome = response.body.result;
        result.textContent = triggerMessages[outcome] || "Check status on the computer.";
        if (kind === "test" && computerMode === "setup") void heartbeat();
    } catch {
        if (triggers.active === controller) result.textContent = "Trigger not confirmed. Check the computer.";
    }
}

async function trigger(kind) {
    await triggers.submit(kind);
    updateButtons();
}

testButton.addEventListener("click", () => void trigger("test"));
startCamera.addEventListener("click", () => void camera.start());
pauseCamera.addEventListener("click", () => {
    camera.stop();
    void heartbeat();
});
find("sensitivity").addEventListener("input", event => {
    camera.sensitivity = Number(event.target.value);
    find("sensitivity-value").value = camera.sensitivity;
});

function releaseCamera() {
    if (camera.stream || camera.state === "starting") {
        camera.stop("Camera off. Start it again when you are ready.");
    }
    void heartbeat();
}

document.addEventListener("visibilitychange", () => {
    if (document.hidden) releaseCamera();
    else void heartbeat();
});
window.addEventListener("pagehide", releaseCamera);
window.addEventListener("online", () => void heartbeat());
setInterval(heartbeat, 750);
setInterval(() => void sendPreview(), 400);

function connectFromQr() {
    const token = location.hash.slice(1);
    if (!/^[A-Za-z0-9_-]{22}$/.test(token)) return;
    if (code) unpair();
    history.replaceState(null, "", location.pathname + location.search);
    code = token;
    showConnection("offline", "Connecting to the computer?");
    void heartbeat();
}
connectFromQr();
window.addEventListener("hashchange", connectFromQr);

