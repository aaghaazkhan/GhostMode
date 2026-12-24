/* JavaScript for Automation, run by macOS osascript. */
function run([action, pid, title]) {
    const events = Application("System Events");
    const apps = events.applicationProcesses.whose({backgroundOnly: false})();

    if (action === "list") {
        const rows = [];
        for (const app of apps) {
            const titles = app.windows().map(window => window.name());
            for (const name of titles) {
                if (name && titles.indexOf(name) === titles.lastIndexOf(name)) {
                    rows.push([app.unixId(), name, app.name()]);
                }
            }
        }
        return JSON.stringify(rows);
    }

    if (action === "focus") {
        const app = apps.find(process => process.unixId() === Number(pid));
        if (!app) return false;
        const matches = app.windows().filter(window => window.name() === title);
        if (matches.length !== 1) return false;
        const window = matches[0];
        const minimized = window.attributes.byName("AXMinimized");
        if (minimized.exists() && minimized.value()) minimized.value = false;
        app.frontmost = true;
        window.actions.byName("AXRaise").perform();
        const focused = app.attributes.byName("AXFocusedWindow").value();
        return app.frontmost() && focused && focused.name() === title;
    }

    const finder = apps.find(app => app.bundleIdentifier() === "com.apple.finder");
    if (!finder) return false;
    finder.frontmost = true;
    for (const app of apps) {
        if (app.unixId() !== finder.unixId() && app.visible()) app.visible = false;
    }
    for (const window of finder.windows()) {
        const minimized = window.attributes.byName("AXMinimized");
        if (minimized.exists()) minimized.value = true;
    }
    return finder.frontmost();
}
