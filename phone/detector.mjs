const TILE_SIZE = 8;
const BLOCK = 4;
const BURST_GAP_MS = 100;
const HISTORY_MS = [50, 200, 500, 1000];
const REPEAT_MS = 600;

export class MotionDetector {
    constructor() {
        this.reset();
    }

    reset() {
        this.width = 0;
        this.height = 0;
        this.luma = this.previous = this.older = this.delta = null;
        this.blocks = null;
        this.history = [];
        this.lastEvent = -Infinity;
        this.moving = false;
        this.lastChange = -Infinity;
    }

    initialize(width, height) {
        this.reset();
        this.width = width;
        this.height = height;
        this.blockColumns = Math.floor(width / BLOCK);
        this.blocks = new Float32Array(this.blockColumns * Math.floor(height / BLOCK));
        this.luma = new Uint8Array(width * height);
        this.previous = new Uint8Array(width * height);
        this.older = new Uint8Array(width * height);
        this.delta = new Int16Array(width * height);
        this.histogram = new Uint32Array(511);
        this.columns = Math.ceil(width / TILE_SIZE);
        this.rows = Math.ceil(height / TILE_SIZE);
        this.changed = new Uint8Array(this.columns * this.rows);
    }

    // Compare consecutive crops, including while a motion event is in progress.
    update({image, now, sensitivity}) {
        const {data, width, height} = image;
        const first = width !== this.width || height !== this.height;
        if (first) this.initialize(width, height);

        let sum = 0;
        for (let i = 0; i < this.luma.length; i++) {
            const offset = i * 4;
            const value = (77 * data[offset] + 150 * data[offset + 1] + 29 * data[offset + 2]) >> 8;
            this.luma[i] = value;
            sum += value;
        }
        const average = sum / this.luma.length;
        const quality = average < 27 ? "dark" : average > 232 ? "bright" : "normal";
        this.compareFrames();
        this.measureBlocks();
        if (first) {
            this.older.set(this.previous);
            this.remember(now);
            return {ready: false, motion: false, quality};
        }

        const continuing = this.moving || now - this.lastChange < BURST_GAP_MS;
        const {exposure, noise} = this.frameStats();
        const fast = this.hasMotion(sensitivity, continuing, exposure, noise);
        const interval = fast ? 0 : this.matchHistory(now, sensitivity, noise);
        const changed = fast || interval !== null;
        // Suppressed frames must not postpone the next permitted event indefinitely.
        const elapsed = now - this.lastEvent;
        const motion = changed && (elapsed >= REPEAT_MS || (!continuing && (fast || elapsed >= 350)));
        if (motion) this.lastEvent = now;
        if (changed) {
            this.lastChange = now;
            // A stationary door in its new position must not match pre-move references.
            this.history.length = 0;
        }
        this.remember(now);
        this.moving = changed;
        return {ready: true, motion, quality, candidate: changed, interval, noise,
            suppressed: changed && !motion ? (continuing ? "burst" : "slow-repeat") : undefined};
    }

    remember(now) {
        const latest = this.history.at(-1);
        if (!latest || now - latest.time >= 40) {
            this.history.push({time: now, blocks: this.blocks.slice()});
        }
    }

    matchHistory(now, sensitivity, noise) {
        // Compare fixed snapshots by age, independent of camera FPS.
        const history = this.history;
        while (history.length && now - history[0].time > HISTORY_MS.at(-1) + 200) history.shift();
        let index = history.length - 1;
        for (const age of HISTORY_MS) {
            while (index >= 0 && now - history[index].time < age) index--;
            if (index < 0) break;
            const reference = history[index--];
            if (this.edgeMoved(reference.blocks, sensitivity, noise)) return Math.round(now - reference.time);
        }
        return null;
    }

    measureBlocks() {
        const {width, luma, blocks, blockColumns} = this;
        for (let i = 0; i < blocks.length; i++) {
            const start = BLOCK * (Math.floor(i / blockColumns) * width + i % blockColumns);
            let total = 0;
            for (let y = 0; y < BLOCK; y++) {
                const row = start + y * width;
                for (let x = 0; x < BLOCK; x++) total += luma[row + x];
            }
            blocks[i] = total / (BLOCK * BLOCK);
        }
    }

    edgeMoved(baseline, sensitivity, noise) {
        // Look for a consistent change in contrast along a 12-pixel boundary.
        // Comparing neighbors cancels brightness shifts across the whole box.
        const {blocks, blockColumns: cols} = this;
        const threshold = Math.max(5, 12 - sensitivity * 0.11) + noise * 1.25;
        const span = noise >= 4 ? 3 : 2;
        const delta = i => blocks[i] - baseline[i];
        const aligned = (i, across, along) => {
            const first = delta(i) - delta(i + across);
            if (Math.abs(first) < threshold) return false;
            const sign = Math.sign(first);
            for (let j = 1; j <= span; j++) {
                const k = i + j * along;
                if (sign * (delta(k) - delta(k + across)) < threshold) return false;
            }
            return true;
        };
        for (let i = 0; i < blocks.length; i++) {
            const x = i % cols;
            if (x + 1 < cols && i + span * cols < blocks.length && aligned(i, 1, cols)) return true;
            if (x + span < cols && i + cols < blocks.length && aligned(i, cols, 1)) return true;
        }
        return false;
    }

    compareFrames() {
        const {luma, width, height, previous, older, delta, histogram} = this;
        histogram.fill(0);
        for (let y = 1; y < height; y++) {
            for (let x = 1; x < width; x++) {
                const i = y * width + x;
                // Smooth grain over 2x2 pixels and use just two prior frames as the baseline.
                const value = (luma[i] + luma[i - 1] + luma[i - width] + luma[i - width - 1]) >> 2;
                delta[i] = value - ((previous[i] + older[i]) >> 1);
                older[i] = previous[i];
                previous[i] = value;
                histogram[delta[i] + 255]++;
            }
        }
    }

    frameStats() {
        const {width, height, histogram} = this;
        // The median change tracks exposure. Its median absolute deviation estimates noise.
        const half = Math.ceil((width - 1) * (height - 1) / 2);
        let center = 0;
        let count = 0;
        while (count + histogram[center] < half) count += histogram[center++];
        const exposure = center - 255;
        let noise = 0;
        count = histogram[center];
        while (count < half) {
            noise++;
            count += (histogram[center - noise] || 0) + (histogram[center + noise] || 0);
        }

        return {exposure, noise};
    }

    hasMotion(sensitivity, continuing, exposure, noise) {
        const {width, height, delta, columns, rows, changed} = this;
        // Weaker evidence can extend an existing burst but can't start a new one.
        const threshold = (13 - sensitivity * 0.12 + Math.min(noise, 10) * 1.6) * (continuing ? 0.82 : 1);
        const support = threshold * 0.65;
        changed.fill(0);
        for (let y = 3; y < height - 2; y++) {
            for (let x = 3; x < width - 2; x++) {
                const i = y * width + x;
                const difference = delta[i] - exposure;
                if (Math.abs(difference) < threshold) continue;
                // Grain rarely changes three aligned samples in the same direction.
                const sign = Math.sign(difference);
                const across = sign * (delta[i - 2] - exposure) >= support
                    && sign * (delta[i + 2] - exposure) >= support;
                const down = sign * (delta[i - 2 * width] - exposure) >= support
                    && sign * (delta[i + 2 * width] - exposure) >= support;
                if (!across && !down) continue;
                // A moving boundary changes both brightness and the local edge.
                const edge = Math.max(
                    Math.abs(delta[i] - delta[i - 2]), Math.abs(delta[i] - delta[i + 2]),
                    Math.abs(delta[i] - delta[i - 2 * width]), Math.abs(delta[i] - delta[i + 2 * width]),
                );
                if (edge < threshold) continue;
                changed[Math.floor(y / TILE_SIZE) * columns + Math.floor(x / TILE_SIZE)]++;
            }
        }

        // Require spatial agreement in the same frame instead of delaying for a second frame.
        const minimum = continuing ? 3 : Math.round(10 - sensitivity * 0.07);
        let pairs = 0;
        for (let i = 0; i < columns * rows; i++) {
            if (changed[i] < minimum) continue;
            if (i % columns && changed[i - 1] >= minimum) pairs++;
            if (i >= columns && changed[i - columns] >= minimum) pairs++;
        }
        return pairs >= (sensitivity < 30 ? 3 : 1);
    }
}
