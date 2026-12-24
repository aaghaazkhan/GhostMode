const MAX_PENDING_MS = 1000;

// Keep only the newest unsent motion while a request is in flight.
export class TriggerQueue {
    constructor({send, allowed}) {
        this.send = send;
        this.allowed = allowed;
    }

    clear() {
        this.pendingAt = undefined;
    }

    cancel() {
        this.clear();
        this.active?.abort();
        this.active = undefined;
    }

    async submit(kind) {
        if (!this.allowed(kind)) return;
        if (this.active) {
            if (kind === "motion") this.pendingAt = performance.now();
            return;
        }

        let next = kind;
        while (next) {
            const controller = new AbortController();
            this.active = controller;
            try {
                await this.send(next, controller);
            } finally {
                // A stopped pairing may already have been replaced by a new one.
                if (this.active === controller) {
                    this.active = undefined;
                    const pendingAt = this.pendingAt;
                    this.clear();
                    next = pendingAt !== undefined && performance.now() - pendingAt <= MAX_PENDING_MS
                        && this.allowed("motion") ? "motion" : undefined;
                } else {
                    next = undefined;
                }
            }
        }
    }
}
