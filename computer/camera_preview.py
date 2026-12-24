import asyncio
from io import BytesIO
from threading import Lock
from time import monotonic

DEFAULT_REGION = {"x": 0.2, "y": 0.08, "width": 0.6, "height": 0.84}


class CameraPreview:
    def __init__(self):
        self.lock = Lock()
        self.active = False
        self.editing = False
        self.frame = None
        self.region = None
        self.revision = 0

    def settings(self):
        with self.lock:
            return {"preview": self.active, "editing_region": self.editing,
                    "region": self.region, "region_revision": self.revision}

    def accept(self, frame):
        with self.lock:
            if self.active:
                self.frame = frame

    async def open(self, *, edit: bool):
        try:
            import tkinter as tk
            from PIL import Image, ImageTk
        except ImportError as exc:
            raise RuntimeError("Camera preview needs Python Tk support and Pillow from requirements.txt.") from exc

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            raise RuntimeError(f"Could not open the camera preview. {exc}") from exc
        window.title("GhostMode · Detection area" if edit else "GhostMode · Camera preview")
        window.configure(padx=16, pady=16, bg="#101820")
        tk.Label(window, text="(o-o)  GHOSTMODE", bg="#101820", fg="#90dfc2").pack(pady=(0, 8))
        caption = tk.StringVar(value="Start the camera on your phone, then leave it mounted.")
        tk.Label(window, textvariable=caption, bg="#101820", fg="#c2eae1", wraplength=370).pack(pady=(0, 12))
        canvas = tk.Canvas(window, width=360, height=260, bg="black", highlightthickness=0,
                           cursor="crosshair" if edit else "arrow")
        canvas.pack(fill="both", expand=True)
        image_item = canvas.create_image(0, 0, anchor="nw")
        outline = canvas.create_rectangle(0, 0, 0, 0, outline="#90dfc2", width=3)
        anchor = None
        image = None
        previous = None
        selected = None
        source = None
        viewport = (0, 0, 1, 1)
        rendered_size = None
        closed = False

        def close():
            nonlocal closed
            closed = True

        def draw_box(region):
            if region is None:
                canvas.itemconfigure(outline, state="hidden")
                return
            left, top, width, height = viewport
            x, y, right, bottom = region
            canvas.coords(outline, left + x * width, top + y * height,
                          left + right * width, top + bottom * height)
            canvas.itemconfigure(outline, state="normal")

        def saved_box():
            with self.lock:
                region = self.region or DEFAULT_REGION
            if region:
                x, y = region["x"], region["y"]
                return x, y, x + region["width"], y + region["height"]
            return None

        def point(event):
            left, top, width, height = viewport
            return (min(1, max(0, (event.x - left) / width)),
                    min(1, max(0, (event.y - top) / height)))

        def start(event):
            nonlocal anchor
            left, top, width, height = viewport
            if image is not None and left <= event.x < left + width and top <= event.y < top + height:
                anchor = point(event)

        def drag(event):
            if anchor:
                draw_box((*anchor, *point(event)))

        def finish(event):
            nonlocal anchor, selected
            if anchor is None:
                return
            end = point(event)
            left, right = sorted((anchor[0], end[0]))
            top, bottom = sorted((anchor[1], end[1]))
            anchor = None
            if right - left >= .12 and bottom - top >= .12:
                selected = (left, top, right, bottom)
                draw_box(selected)
                save.config(state="normal")
            else:
                selected = None
                save.config(state="disabled")
                caption.set("Draw a larger box along the door's moving edge.")
                draw_box(saved_box())

        def commit():
            if selected is not None:
                with self.lock:
                    x, y, right, bottom = selected
                    self.region = {"x": x, "y": y, "width": right - x, "height": bottom - y}
                    self.revision += 1
                close()

        def refresh():
            nonlocal image, previous, source, viewport, rendered_size
            with self.lock:
                frame = self.frame
            changed = False
            if frame is not None and frame is not previous:
                previous = frame
                try:
                    with Image.open(BytesIO(frame), formats=["PNG"]) as decoded:
                        source = decoded.convert("RGB")
                    changed = True
                except (ValueError, OSError):
                    pass
            size = canvas.winfo_width(), canvas.winfo_height()
            if source is not None and (changed or size != rendered_size):
                if image is None:
                    caption.set("Draw a box along the door's moving edge, then apply it."
                                if edit else "Live camera preview")
                scale = min(size[0] / source.width, size[1] / source.height)
                width, height = max(1, round(source.width * scale)), max(1, round(source.height * scale))
                left, top = (size[0] - width) // 2, (size[1] - height) // 2
                viewport = left, top, width, height
                rendered_size = size
                image = ImageTk.PhotoImage(source.resize((width, height), Image.Resampling.BILINEAR), master=window)
                canvas.coords(image_item, left, top)
                canvas.itemconfigure(image_item, image=image)
                if anchor is None:
                    draw_box(selected or saved_box())

        if edit:
            canvas.bind("<ButtonPress-1>", start)
            canvas.bind("<B1-Motion>", drag)
            canvas.bind("<ButtonRelease-1>", finish)
            save = tk.Button(window, text="Apply detection box", command=commit, state="disabled")
            save.pack(pady=(12, 0))
        else:
            tk.Button(window, text="Close preview", command=close).pack(pady=(12, 0))
        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Escape>", lambda _: close())
        with self.lock:
            self.active = True
            self.editing = edit
        try:
            # Keep refresh in the lifetime of this window, without a dangling Tk timer.
            next_refresh = 0.0
            while not closed:
                window.update()
                if not closed and monotonic() >= next_refresh:
                    refresh()
                    next_refresh = monotonic() + 0.1
                await asyncio.sleep(0.02)
        finally:
            with self.lock:
                self.active = False
                self.editing = False
                self.frame = None
            window.destroy()
