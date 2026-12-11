# Everything fits (Kasim features + my(V old classmate) features + priority/urgent warnings)
# Keeps male voice as default but female voice is just male voice with a different accent


import tkinter as tk
from tkinter import font as tkfont
import cv2
import threading
import time
import queue
import os
from tkinter import filedialog
from PIL import Image, ImageTk
from ultralytics import YOLO
from narration2 import make_sentence, speak
from location import describe_locations, make_location_sentence
from speaker import Speaker
import reading_mode
import menu as menu_mod

OCR_ENGINE = "easyocr"
DEFAULT_UNDER_PRICE = "15"
from priority import prioritize, urgent_message, set_focus

# --- THEME & CONFIG ---
MODEL_PATH, FPS_CAP, FEED_W, FEED_H = "yolo26n.pt", 30, 720, 480
BG, PANEL_BG, ACCENT, ACCENT_DIM, BORDER, TEXT, TEXT_DIM, DANGER, SUCCESS = \
    "#0d0f14", "#13161e", "#00e5ff", "#00838f", "#1e2230", "#e8eaf0", "#5c6070", "#ff4757", "#2ed573"

# Colorblind-friendly theme (Okabe-Ito palette). Status colors differ in brightness as well as hue,
# so danger (orange) vs. success (yellow) never relies on a red/green distinction.
THEMES = {
    "default": dict(BG=BG, PANEL_BG=PANEL_BG, ACCENT=ACCENT, ACCENT_DIM=ACCENT_DIM, BORDER=BORDER,
                    TEXT=TEXT, TEXT_DIM=TEXT_DIM, DANGER=DANGER, SUCCESS=SUCCESS),
    "colorblind": dict(BG="#0d0f14", PANEL_BG="#1b2540", ACCENT="#56B4E9", ACCENT_DIM="#2E8BC9",
                       BORDER="#7f8fb8", TEXT="#ffffff", TEXT_DIM="#aab0c4",
                       DANGER="#D55E00", SUCCESS="#F0E442"),
}

# Bounding-box colors (BGR) from the Okabe-Ito palette, used when colorblind mode is on
CB_BOX_COLORS = [(0, 159, 230), (233, 180, 86), (115, 158, 0), (66, 228, 240),
                 (178, 114, 0), (0, 94, 213), (167, 121, 204)]

class YOLOApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("YOLO Vision Narrator")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)

        # Control flags and Audio state
        self.narration_on, self.paused, self.running = True, False, True
        self.voice_speed, self.voice_index = 160, 1
        self.colorblind, self.C = False, THEMES["default"]

        self.voice_speed, self.voice_index = 160, 1 
        self.colorblind, self.C = False, THEMES["default"]
        
        self.stream = cv2.VideoCapture(0)
        self.latest_labels, self.latest_message, self.annotated = [], "", None
        self.yolo_lock = threading.Lock()
        self._latest_raw = None

        self.fps_counter, self.fps_display, self.fps_time = 0, 0, time.time()

        # Menu reader state. OCR runs in a worker; results come back through scan_results
        # and are handled in _gui_loop (Tkinter is not thread-safe).
        self.speaker = Speaker(speak)
        self.menu_session = menu_mod.MenuSession()
        self.scan_results = queue.Queue()
        self.scanning = False

        self._build_ui()
        threading.Thread(target=self._load_model, daemon=True).start()
        self._gui_loop()

    def _load_model(self):
        self.model = YOLO(MODEL_PATH)
        threading.Thread(target=self._yolo_loop, daemon=True).start()

    def _yolo_loop(self):
        # Using self.running to prevent "core dumped" on exit
        while self.running:
            if self.paused:
                time.sleep(0.05)
                continue
            with self.yolo_lock:
                raw = self._latest_raw
            if raw is None:
                time.sleep(0.01)
                continue

            results = self.model(raw, verbose=False)
            labels = [self.model.names[int(box.cls[0])] for box in results[0].boxes]

        ##### Kasim added for Location
            height, width = raw.shape[:2]
            items = describe_locations(results[0], self.model.names, width, height)
        ##### Priority: rank by class importance, distance, and user focus objects
            items = prioritize(items)
            message = make_location_sentence(items)
            alert = urgent_message(items)   # e.g. "Warning, car ahead, close" or None
         #####
            annotated = self._draw_boxes(raw, results[0]) if self.colorblind else results[0].plot()

            with self.yolo_lock:
                # Show the warning in the NARRATION panel when there is one
                self.annotated, self.latest_labels, self.latest_message = annotated, labels, (alert or message)

            # Narration style from GUI.py: heard only when objects are introduced
            # (Terminal printing is removed to follow your instructions)
            # Routine narration is dropped while speech is playing or a reply is waiting
            if self.narration_on:
                if alert:
                    speak(alert, rate=self.voice_speed, voice_index=self.voice_index, urgent=True)
                else:
                    speak(message, rate=self.voice_speed, voice_index=self.voice_index)

    def _gui_loop(self):
        self._handle_scan_results()
        if not self.paused:
            ret, frame = self.stream.read()
            if ret:
                with self.yolo_lock:
                    self._latest_raw = frame.copy()
                    display = self.annotated if self.annotated is not None else frame
                    labels, message = list(self.latest_labels), self.latest_message

                rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
                img = Image.fromarray(rgb).resize((FEED_W, FEED_H), Image.LANCZOS)
                self._imtk = ImageTk.PhotoImage(image=img)
                self.canvas.itemconfig(self._canvas_img_id, image=self._imtk)

                self.fps_counter += 1
                now = time.time()
                if now - self.fps_time >= 1.0:
                    self.fps_display, self.fps_counter, self.fps_time = self.fps_counter, 0, now
                self.fps_label.config(text=f"FPS: {self.fps_display}")

                unique = list(dict.fromkeys(labels))
                self.narration_var.set(message or "Waiting…")
                self.objects_var.set("\n".join(f"• {l}" for l in unique) if unique else "—")
                self.count_var.set(f"Objects : {len(labels)} | Unique : {len(unique)}")

        self.root.after(max(1, int(1000 / FPS_CAP)), self._gui_loop)

    def _build_ui(self):
        title_font = tkfont.Font(family="Courier New", size=12, weight="bold")
        narr_font = tkfont.Font(family="Courier New", size=10, weight="bold")
        status_font = self.status_font = tkfont.Font(family="Courier New", size=8)
        self.sections = []
        btn_font = tkfont.Font(family="Courier New", size=9, weight="bold")

        header = tk.Frame(self.root, bg=BG, pady=5)
        header.pack(fill="x", padx=16)
        tk.Label(header, text="◈ YOLO VISION NARRATOR", font=title_font, fg=ACCENT, bg=BG).pack(side="left")
        self.fps_label = tk.Label(header, text="FPS: --", font=status_font, fg=TEXT_DIM, bg=BG)
        self.fps_label.pack(side="right", padx=4)

        main_row = tk.Frame(self.root, bg=BG)
        main_row.pack(padx=16, pady=(0, 5))

        feed_wrapper = tk.Frame(main_row, bg=BORDER, highlightthickness=1)
        feed_wrapper.pack(side="left")
        self.canvas = tk.Canvas(feed_wrapper, width=FEED_W, height=FEED_H, bg="#08090d", highlightthickness=0)
        self.canvas.pack()
        self._canvas_img_id = self.canvas.create_image(0, 0, anchor="nw")

        # Sidebar width set to 240 to fit all controls perfectly
        right = tk.Frame(main_row, bg=BG, width=240)
        right.pack(side="left", fill="y", padx=(12, 0))
        right.pack_propagate(False)

        def section(title, pady_int=2):
            f = tk.Frame(right, bg=PANEL_BG, highlightthickness=1, highlightbackground=BORDER)
            f.pack(fill="x", pady=(0, 5), ipady=pady_int)
            lbl = tk.Label(f, text=title, font=status_font, fg=ACCENT_DIM, bg=PANEL_BG)
            lbl.pack(anchor="w", padx=6, pady=(2, 2))
            self.sections.append((f, lbl))
            return f

        # Compacted sections for layout consistency
        narr_sec = section("▸ NARRATION")
        self.narration_var = tk.StringVar(value="Waiting…")
        tk.Label(narr_sec, textvariable=self.narration_var, font=narr_font, fg=TEXT, bg=PANEL_BG, wraplength=210, justify="left").pack(anchor="w", padx=8)

        obj_sec = section("▸ DETECTED")
        self.objects_var = tk.StringVar(value="—")
        tk.Label(obj_sec, textvariable=self.objects_var, font=status_font, fg=TEXT, bg=PANEL_BG, justify="left").pack(anchor="w", padx=8)

        count_sec = section("▸ STATS")
        self.count_var = tk.StringVar(value="Objects : 0 | Unique : 0")
        tk.Label(count_sec, textvariable=self.count_var, font=status_font, fg=TEXT, bg=PANEL_BG).pack(anchor="w", padx=8)

        # Priority: user types objects to hear about first, e.g. "chair, door"
        prio_sec = section("▸ PRIORITY OBJECTS")
        prio_row = tk.Frame(prio_sec, bg=PANEL_BG)
        prio_row.pack(fill="x", padx=8, pady=1)
        self.prio_entry = tk.Entry(prio_row, font=status_font, bg=BG, fg=TEXT, insertbackground=TEXT,
                                   relief="flat", highlightthickness=1, highlightbackground=BORDER)
        self.prio_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self.prio_entry.bind("<Return>", lambda e: self._apply_priority())
        tk.Button(prio_row, text="SET", command=self._apply_priority, font=status_font,
                  bg=ACCENT_DIM, fg=BG, relief="flat").pack(side="left", padx=(4, 0))
        self.prio_var = tk.StringVar(value="none (e.g. chair, door)")
        tk.Label(prio_sec, textvariable=self.prio_var, font=status_font, fg=TEXT_DIM, bg=PANEL_BG,
                 wraplength=210, justify="left").pack(anchor="w", padx=8)

        ctrl_sec = section("▸ CONTROLS")
        self.pause_btn = tk.Button(ctrl_sec, text="⏸ PAUSE", command=self._toggle_pause, font=btn_font, bg=ACCENT, fg=BG, relief="flat")
        self.pause_btn.pack(fill="x", padx=8, pady=1)
        self.narr_btn = tk.Button(ctrl_sec, text="🔊 NARR: ON", command=self._toggle_narration, font=btn_font, bg=ACCENT_DIM, fg=BG, relief="flat")
        self.narr_btn.pack(fill="x", padx=8, pady=1)

        # Audio Settings Section
        audio_sec = section("▸ AUDIO SETTINGS", pady_int=5)
        tk.Label(audio_sec, text="Voice Speed", font=status_font, fg=TEXT, bg=PANEL_BG).pack(anchor="w", padx=8)

        self.speed_scale = tk.Scale(audio_sec, from_=100, to=300, orient="horizontal",
                                    bg=PANEL_BG, fg=ACCENT, troughcolor=BG,
                                    highlightthickness=1, highlightbackground=BORDER,
                                    command=self._update_speed, showvalue=False, bd=0)
        self.speed_scale.set(self.voice_speed)
        self.speed_scale.pack(fill="x", padx=10)

        self.speed_label = tk.Label(audio_sec, text=str(self.voice_speed), font=btn_font, fg=ACCENT, bg=PANEL_BG)
        self.speed_label.pack()

        # Male and Female buttons
        v_frame = tk.Frame(audio_sec, bg=PANEL_BG)
        v_frame.pack(fill="x", padx=10, pady=2)
        self.m_btn = tk.Button(v_frame, text="MALE", command=lambda: self._set_voice(0),
                               font=btn_font, bg=PANEL_BG, fg=TEXT,
                               highlightthickness=1, highlightbackground=TEXT, relief="flat")
        self.m_btn.pack(side="left", expand=True, fill="x", padx=2)

        self.f_btn = tk.Button(v_frame, text="FEMALE", command=lambda: self._set_voice(1),
                               font=btn_font, bg=ACCENT_DIM, fg=BG,
                               highlightthickness=1, highlightbackground=ACCENT, relief="flat")
        self.f_btn.pack(side="left", expand=True, fill="x", padx=2)

        self.cb_btn = tk.Button(ctrl_sec, text="◐ COLORBLIND: OFF", command=self._toggle_colorblind, font=btn_font, bg=ACCENT_DIM, fg=BG, relief="flat")
        self.cb_btn.pack(fill="x", padx=8, pady=1)

        tk.Button(ctrl_sec, text="✕ QUIT", command=self._quit, font=btn_font, bg=DANGER, fg=BG, relief="flat").pack(fill="x", padx=8, pady=1)

        # Menu reader bar (below the camera feed so the sidebar layout is unchanged)
        menu_box = tk.Frame(self.root, bg=PANEL_BG, highlightthickness=1, highlightbackground=BORDER)
        menu_box.pack(fill="x", padx=16, pady=(0, 8))
        menu_title = tk.Label(menu_box, text="▸ MENU READER", font=status_font, fg=ACCENT_DIM, bg=PANEL_BG)
        menu_title.pack(anchor="w", padx=6, pady=(2, 2))
        self.sections.append((menu_box, menu_title))

        row1 = tk.Frame(menu_box, bg=PANEL_BG)
        row1.pack(fill="x", padx=6, pady=2)
        self.open_btn = tk.Button(row1, text="📂 OPEN MENU PHOTO", command=self._open_menu_photo,
                                  font=btn_font, bg=ACCENT, fg=BG, relief="flat")
        self.open_btn.pack(side="left", padx=2)
        self.cam_scan_btn = tk.Button(row1, text="📷 SCAN CAMERA", command=self._scan_camera,
                                      font=btn_font, bg=ACCENT_DIM, fg=BG, relief="flat")
        self.cam_scan_btn.pack(side="left", padx=2)
        tk.Button(row1, text="📖 READ MENU", command=self._ask_read_menu, font=btn_font,
                  bg=ACCENT_DIM, fg=BG, relief="flat").pack(side="left", padx=2)
        self.menu_status_var = tk.StringVar(value="No menu loaded")
        tk.Label(row1, textvariable=self.menu_status_var, font=status_font, fg=TEXT, bg=PANEL_BG).pack(side="left", padx=8)

        row2 = tk.Frame(menu_box, bg=PANEL_BG)
        row2.pack(fill="x", padx=6, pady=2)
        self.item_var = tk.StringVar(value="")
        self.item_menu = tk.OptionMenu(row2, self.item_var, "")
        self.item_menu.config(font=btn_font, bg=PANEL_BG, fg=TEXT, highlightthickness=1,
                              highlightbackground=BORDER, relief="flat", width=22)
        self.item_menu["menu"].config(bg=PANEL_BG, fg=TEXT)
        self.item_menu.pack(side="left", padx=2)
        tk.Button(row2, text="💲 FIND PRICE", command=self._ask_find_price, font=btn_font,
                  bg=ACCENT_DIM, fg=BG, relief="flat").pack(side="left", padx=2)
        tk.Label(row2, text="Under $", font=status_font, fg=TEXT, bg=PANEL_BG).pack(side="left", padx=(12, 0))
        self.under_var = tk.StringVar(value=DEFAULT_UNDER_PRICE)
        tk.Entry(row2, textvariable=self.under_var, width=6, font=btn_font, bg=BG, fg=TEXT,
                 insertbackground=TEXT, relief="flat").pack(side="left", padx=2)
        tk.Button(row2, text="WHAT'S UNDER", command=self._ask_under, font=btn_font,
                  bg=ACCENT_DIM, fg=BG, relief="flat").pack(side="left", padx=2)

        self.answer_var = tk.StringVar(value="—")
        tk.Label(menu_box, textvariable=self.answer_var, font=narr_font, fg=TEXT, bg=PANEL_BG,
                 wraplength=940, justify="left").pack(anchor="w", padx=8, pady=(2, 4))

    # ---------------- Menu reader ----------------
    def _open_menu_photo(self):
        path = filedialog.askopenfilename(title="Open menu photo",
                                          filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp"), ("All files", "*.*")])
        if path:
            # A chosen photo is assumed to be one clear page, so no page cropping
            self._start_scan(lambda: reading_mode.load_image(path), os.path.basename(path), find_page=False)

    def _scan_camera(self):
        with self.yolo_lock:
            frame = None if self._latest_raw is None else self._latest_raw.copy()
        if frame is None:
            self._answer("No camera frame available.")
            return
        self._start_scan(lambda: frame, "camera", find_page=True)

    def _start_scan(self, get_image, source, find_page):
        if self.scanning:
            self._answer("A scan is already running.")
            return
        self.scanning = True
        self.open_btn.config(state="disabled")
        self.cam_scan_btn.config(state="disabled")
        self.menu_status_var.set(self.menu_session.scanning(source))
        threading.Thread(target=self._scan_worker, args=(get_image, source, find_page), daemon=True).start()

    def _scan_worker(self, get_image, source, find_page):
        # Background thread: never touches Tkinter, only puts one result on the queue
        try:
            scan = reading_mode.scan_image(get_image(), OCR_ENGINE, source=source, find_page=find_page)
            # Keep the whole scan (text, boxes, confidence) paired with the menu built from it
            self.scan_results.put(("ok", (scan, menu_mod.build_menu(scan.lines, source=source))))
        except ImportError:
            self.scan_results.put(("error", f"OCR not installed (pip install {OCR_ENGINE})."))
        except Exception as e:
            print(f"[SCAN ERROR]: {e}")
            self.scan_results.put(("error", "Scan failed."))

    def _handle_scan_results(self):
        try:
            kind, payload = self.scan_results.get_nowait()
        except queue.Empty:
            return
        self.scanning = False
        self.open_btn.config(state="normal")
        self.cam_scan_btn.config(state="normal")
        if kind == "ok":
            scan, new_menu = payload
            message = self.menu_session.offer(new_menu, scan)
        else:
            message = self.menu_session.failed(payload)
        current = self.menu_session.menu
        self.menu_status_var.set(f"Current menu: {current.source} ({len(current.items)} items)"
                                 if current else "No menu loaded")
        self._refresh_item_choices()
        self._answer(message)

    def _refresh_item_choices(self):
        current = self.menu_session.menu
        names, seen = [], set()
        for item in (current.items if current else []):
            key = item.name.strip().lower()
            if key not in seen:          # one entry per name; find_price reports conflicts
                seen.add(key)
                names.append(item.name)
        dropdown = self.item_menu["menu"]
        dropdown.delete(0, "end")
        for name in names:
            dropdown.add_command(label=name, command=lambda n=name: self.item_var.set(n))
        if self.item_var.get() not in names:
            self.item_var.set(names[0] if names else "")

    def _current_menu(self):
        if self.menu_session.menu is None:
            self._answer("No menu loaded. Open a menu photo first.")
        return self.menu_session.menu

    def _ask_read_menu(self):
        current = self._current_menu()
        if current:
            self._answer(menu_mod.read_menu(current))

    def _ask_find_price(self):
        current = self._current_menu()
        if current:
            name = self.item_var.get()
            self._answer(menu_mod.find_price(current, name) if name else "Choose an item first.")

    def _ask_under(self):
        current = self._current_menu()
        if not current:
            return
        limit = menu_mod.parse_limit(self.under_var.get())
        if limit is None:
            self._answer("Type a price like 15 or 12.50.")
            return
        self._answer(menu_mod.items_under(current, limit))

    def _answer(self, text):
        # Show and speak. reply() goes ahead of any waiting background narration, and
        # force=True lets the user hear the same answer again right away.
        self.answer_var.set(text)
        if self.narration_on:
            self.speaker.reply(text, rate=self.voice_speed, voice_index=self.voice_index, force=True)
    def _apply_priority(self):
        # Reads the entry box and tells priority.py which objects to boost
        text = self.prio_entry.get()
        set_focus(text)
        names = ", ".join(w.strip().lower() for w in text.split(",") if w.strip())
        self.prio_var.set(f"focus: {names}" if names else "none (e.g. chair, door)")

    def _update_speed(self, val):
        self.voice_speed = int(float(val))
        self.speed_label.config(text=str(self.voice_speed))

    def _set_voice(self, idx):
        # Switches voice index and updates button visuals
        self.voice_index = idx
        if idx == 0:
            self.m_btn.config(bg=ACCENT_DIM, fg=BG, highlightbackground=ACCENT)
            self.f_btn.config(bg=PANEL_BG, fg=TEXT, highlightbackground=TEXT)
        else:
            self.f_btn.config(bg=ACCENT_DIM, fg=BG, highlightbackground=ACCENT)
            self.m_btn.config(bg=PANEL_BG, fg=TEXT, highlightbackground=TEXT)

    def _toggle_pause(self):
        self.paused = not self.paused
        self.pause_btn.config(text="▶ RESUME" if self.paused else "⏸ PAUSE", bg=self.C["SUCCESS"] if self.paused else self.C["ACCENT"])

    def _toggle_narration(self):
        self.narration_on = not self.narration_on
        if not self.narration_on:
            self.speaker.clear()  # muted: nothing already waiting gets spoken
        self.narr_btn.config(text="🔊 NARRATION: ON" if self.narration_on else "🔇 NARRATION: OFF", bg=self.C["ACCENT_DIM"] if self.narration_on else self.C["BORDER"])

    def _toggle_colorblind(self):
        self.colorblind = not self.colorblind
        new = THEMES["colorblind" if self.colorblind else "default"]
        # Map every color in the current theme to its counterpart in the new one
        mapping = {self.C[k].lower(): new[k] for k in new}
        self._recolor(self.root, mapping)
        self.C = new
        # Sidebar: thicker borders, bright section titles and bold text, so the change isn't color-only
        for frame, title in self.sections:
            frame.config(highlightthickness=3 if self.colorblind else 1)
            title.config(fg=new["ACCENT"] if self.colorblind else new["ACCENT_DIM"])
        self.status_font.configure(weight="bold" if self.colorblind else "normal")
        self.cb_btn.config(text="◐ COLORBLIND: ON" if self.colorblind else "◐ COLORBLIND: OFF")

    def _recolor(self, widget, mapping):
        for opt in ("bg", "fg", "highlightbackground", "troughcolor", "insertbackground"):
        #for opt in ("bg", "fg", "highlightbackground", "troughcolor"):
            try:
                cur = str(widget.cget(opt)).lower()
            except tk.TclError:
                continue
            if cur in mapping:
                widget.config(**{opt: mapping[cur]})
        for child in widget.winfo_children():
            self._recolor(child, mapping)

    def _draw_boxes(self, raw, result):
        # Colorblind-safe replacement for results.plot(): Okabe-Ito colors, thick boxes, high-contrast labels
        img = raw.copy()
        for box in result.boxes:
            cls = int(box.cls[0])
            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
            color = CB_BOX_COLORS[cls % len(CB_BOX_COLORS)]
            label = f"{self.model.names[cls]} {float(box.conf[0]):.2f}"
            cv2.rectangle(img, (x1, y1), (x2, y2), color, 3)
            (tw, th), bl = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
            top = max(y1 - th - bl - 4, 0)
            cv2.rectangle(img, (x1, top), (x1 + tw + 6, top + th + bl + 4), color, -1)
            text_color = (0, 0, 0) if sum(color) > 300 else (255, 255, 255)
            cv2.putText(img, label, (x1 + 3, top + th + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, text_color, 2)
        return img

    def _quit(self):
        # Proper shutdown sequence to prevent core dump
        self.running = False
        self.speaker.stop()
        time.sleep(0.2) # Wait for YOLO thread to exit
        self.stream.release()
        self.root.destroy()

    def on_close(self):
        self._quit()

if __name__ == "__main__":
    root = tk.Tk()
    app = YOLOApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
