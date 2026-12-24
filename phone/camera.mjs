import {MotionDetector} from "./detector.mjs";

const WIDTH = 96;
const HEIGHT = 64;
const DEFAULT_REGION = {x: 0.2, y: 0.08, width: 0.6, height: 0.84};

export class DoorCamera {
    constructor({video, overlay, onStatus, onMotion, onWakeLock, detector = new MotionDetector()}) {
        this.video = video;
        this.overlay = overlay;
        this.onStatus = onStatus;
        this.onMotion = onMotion;
        this.onWakeLock = onWakeLock;
        this.detector = detector;
        this.sampling = document.createElement("canvas");
        this.sampling.width = WIDTH;
        this.sampling.height = HEIGHT;
        this.context = this.sampling.getContext("2d", {willReadFrequently: true});
        this.context.imageSmoothingQuality = "high";
        this.region = {...DEFAULT_REGION};
        this.sensitivity = Number(document.getElementById("sensitivity").value);
        this.allowed = false;
        this.generation = 0;
        this.state = "idle";
        this.lastVideoTime = -1;
    }

    async start() {
        if (this.stream || this.state === "starting") return;
        if (!navigator.mediaDevices?.getUserMedia) {
            this.stop("This browser needs trusted HTTPS to use the camera.", "camera-error");
            return;
        }
        const generation = ++this.generation;
        this.report("starting", "Waiting for camera permission…");
        try {
            const stream = await navigator.mediaDevices.getUserMedia({
                audio: false,
                video: {
                    facingMode: {ideal: "environment"}, width: {ideal: 640}, height: {ideal: 480},
                    frameRate: {ideal: 60},
                },
            });
            if (generation !== this.generation || document.hidden) {
                stream.getTracks().forEach(track => track.stop());
                return;
            }
            this.stream = stream;
            this.video.muted = true;
            this.video.srcObject = stream;
            stream.getVideoTracks()[0].addEventListener("ended", () => {
                if (this.stream === stream) this.stop("Camera disconnected. Start it again.", "camera-error");
            });
            this.video.parentElement.hidden = false;
            await this.video.play();
            if (generation !== this.generation) return;
            this.drawRegion(this.region);
            this.resetDetector();
            this.watchFrames(generation);
            void this.keepAwake(generation);
        } catch (error) {
            if (generation !== this.generation) return;
            let message = "Camera unavailable. Close other camera apps and start again.";
            if (this.stream) message = "Camera preview could not start. Tap Start camera to retry.";
            else if (error.name === "NotAllowedError") {
                message = "Camera permission denied. Allow it in browser settings, then start again.";
            }
            this.stop(message, "camera-error");
        }
    }

    stop(message = "Camera off.", state = "idle") {
        this.generation++;
        clearInterval(this.stallTimer);
        this.cancelFrame?.();
        this.cancelFrame = undefined;
        this.stream?.getTracks().forEach(track => track.stop());
        this.stream = undefined;
        this.video.srcObject = null;
        this.video.parentElement.hidden = true;
        void this.wakeLock?.release().catch(() => {});
        this.wakeLock = undefined;
        this.onWakeLock("");
        this.detector.reset();
        this.report(state, message);
    }

    async keepAwake(generation) {
        try {
            if (!navigator.wakeLock) throw new Error("Wake lock unavailable");
            const lock = await navigator.wakeLock.request("screen");
            if (generation !== this.generation) {
                await lock.release();
                return;
            }
            this.wakeLock = lock;
            this.onWakeLock("Screen wake lock active.");
            lock.addEventListener("release", () => {
                if (generation === this.generation) this.onWakeLock("Keep this screen awake manually.");
            });
        } catch {
            if (generation === this.generation) this.onWakeLock("Keep this screen awake manually.");
        }
    }

    report(state, message) {
        if (state === this.state && message === this.message) return;
        this.state = state;
        this.message = message;
        this.onStatus(state, message);
    }

    setAllowed(allowed) {
        if (allowed === this.allowed) return;
        this.allowed = allowed;
        if (this.stream) this.resetDetector();
    }

    resetDetector() {
        this.detector.reset();
        this.lastVideoTime = -1;
        this.lastFrameAt = performance.now();
        if (this.allowed) {
            this.report("starting", "Waiting for camera frames.");
        } else {
            this.report("idle", "Waiting for the computer to arm.");
        }
    }

    watchFrames(generation) {
        const video = this.video;
        const useVideoFrames = typeof video.requestVideoFrameCallback === "function";
        const schedule = callback => useVideoFrames
            ? video.requestVideoFrameCallback(callback) : requestAnimationFrame(callback);
        const next = (_time, metadata) => {
            if (generation !== this.generation) return;
            id = schedule(next);
            this.sample(metadata?.mediaTime ?? video.currentTime);
        };
        let id = schedule(next);
        this.cancelFrame = () => {
            if (useVideoFrames) video.cancelVideoFrameCallback(id);
            else cancelAnimationFrame(id);
        };
        // A stalled video stops producing callbacks, so check independently.
        this.stallTimer = setInterval(() => {
            if (this.allowed && performance.now() - this.lastFrameAt > 2000 && this.state !== "camera-error") {
                this.detector.reset();
                this.report("camera-error", "Camera stalled. Waiting for frames; pause and restart if it persists.");
            }
        }, 500);
    }

    sample(videoTime) {
        if (!this.allowed || document.hidden || this.video.readyState < 2 || videoTime === this.lastVideoTime) return;
        const now = performance.now();
        if (this.state === "camera-error") this.resetDetector();
        this.lastVideoTime = videoTime;
        this.lastFrameAt = now;
        const {videoWidth, videoHeight} = this.video;
        const {x, y, width, height} = this.region;
        const {width: sampleWidth, height: sampleHeight} = this.sampling;
        this.context.drawImage(this.video, x * videoWidth, y * videoHeight,
            width * videoWidth, height * videoHeight, 0, 0, sampleWidth, sampleHeight);
        const detection = this.detector.update({
            image: this.context.getImageData(0, 0, sampleWidth, sampleHeight),
            now, sensitivity: this.sensitivity,
        });
        if (detection.ready) {
            const quality = {dark: " Add steady light.", bright: " Reduce glare.", normal: ""};
            this.report("watching", `Watching for motion in the box.${quality[detection.quality] || ""}`);
        }
        if (detection.motion) this.onMotion(detection);
    }

    setRegion(region) {
        this.region = region;
        this.drawRegion(region);
        if (this.stream) this.resetDetector();
    }

    drawRegion({x, y, width, height}) {
        const canvas = this.overlay;
        const context = canvas.getContext("2d");
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.lineWidth = 3;
        const box = [x * canvas.width, y * canvas.height, width * canvas.width, height * canvas.height];
        context.save();
        context.fillStyle = "rgb(0 0 0 / .45)";
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.clearRect(...box);
        context.strokeStyle = "#a8e4ba";
        context.strokeRect(...box);
        context.restore();
    }
}
