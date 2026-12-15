# Everything fits (Kasim features + my(V old classmate) features + priority/urgent warnings)
# Keeps male voice as default but female voice is just male voice with a different accent


import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
import cv2
import threading
import time
import queue
import os
from tkinter import filedialog
from PIL import Image, ImageTk
from ultralytics import YOLO
from narration2 import speak, stop_speaking, warm_up
from announcer import Announcer
from location import describe_locations, make_location_sentence
from speaker import Speaker
import reading_mode
import document
import menu as menu_mod

OCR_ENGINE = "easyocr"
DEFAULT_UNDER_PRICE = "15"
from priority import prioritize, urgent_message, set_focus

# --- THEME & CONFIG ---
MODEL_PATH, FPS_CAP, FEED_W, FEED_H = "yolo26n.pt", 30, 720, 480
SIDEBAR_W, MIN_W, MIN_H = 250, 820, 460     # sidebar width; smallest window
SCREEN_MARGIN = 140                         # screen height kept free for the taskbar and title bar
SCROLL_STYLE = "Dark.Vertical.TScrollbar"
NARRATION_LINES, DOC_LINES = 4, 8          # heights of the scrolling text boxes, in lines
READ_LABEL, STOP_LABEL = "🔊 READ TEXT", "■ STOP READING"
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

        # Control flags and Audio state
        self.narration_on, self.paused, self.running = True, False, True
        self.voice_speed, self.voice_index = 160, 1
        self.colorblind, self.C = False, THEMES["default"]

        self.stream = cv2.VideoCapture(0)
        self.latest_labels, self.latest_message, self.annotated = [], "", None
        self.yolo_lock = threading.Lock()
        self._latest_raw = None

        self.fps_counter, self.fps_display, self.fps_time = 0, 0, time.time()

        # Document reader state. OCR runs in a worker; results come back through scan_results
        # and are handled in _gui_loop (Tkinter is not thread-safe).
        self.speaker = Speaker(speak, stop_speaking)
        self.announcer = Announcer()   # decides what background narration is new enough to say
        threading.Thread(target=warm_up, daemon=True).start()   # starts the speech process early
        self.menu_session = menu_mod.MenuSession()
        self.document, self.document_source = None, ""
        self.scan_results = queue.Queue()
        self.scanning = False

        self._build_ui()
        self._fit_window()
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

            # Only news is spoken (new objects, moves, approaching objects, hazard reminders);
            # see announcer.py. Goes through the Speaker so this loop never waits for speech.
            # Routine narration is dropped while speech is playing or a reply is waiting; a
            # warning cuts off routine narration but never a menu answer. Anything not sent
            # is worked out again from the next frame instead of being queued.
            now = time.time()
            spoken, urgent = self.announcer.update(items, now)
            if spoken and self.narration_on:
                kw = dict(rate=self.voice_speed, voice_index=self.voice_index, force=True)
                sent = (self.speaker.urgent(spoken, urgent=True, **kw) if urgent
                        else self.speaker.routine(spoken, **kw))
                if sent:
                    self.announcer.commit(now)

    def _gui_loop(self):
        self._handle_scan_results()
        if self.read_btn_reading and not self.speaker.reading():
            self._set_read_button(False)          # finished, stopped, or replaced
        if not self.paused:
            ret, frame = self.stream.read()
            if ret:
                with self.yolo_lock:
                    self._latest_raw = frame.copy()
                    display = self.annotated if self.annotated is not None else frame
                    labels, message = list(self.latest_labels), self.latest_message
                self._show_frame(display)

                self.fps_counter += 1
                now = time.time()
                if now - self.fps_time >= 1.0:
                    self.fps_display, self.fps_counter, self.fps_time = self.fps_counter, 0, now
                self.fps_label.config(text=f"FPS: {self.fps_display}")

                unique = list(dict.fromkeys(labels))
                self._set_text(self.narration_text, message or "Waiting…")
                self.objects_var.set("\n".join(f"• {l}" for l in unique) if unique else "—")
                self.count_var.set(f"Objects : {len(labels)} | Unique : {len(unique)}")

        self.root.after(max(1, int(1000 / FPS_CAP)), self._gui_loop)

    def _show_frame(self, frame):
        # Fits the frame inside the feed area (which grows and shrinks with the window),
        # keeping its proportions, centred
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 10 or ch < 10:
            cw, ch = FEED_W, FEED_H
        fh, fw = frame.shape[:2]
        scale = min(cw / fw, ch / fh)
        size = (max(1, int(fw * scale)), max(1, int(fh * scale)))
        rgb = cv2.cvtColor(cv2.resize(frame, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        self._imtk = ImageTk.PhotoImage(image=Image.fromarray(rgb))
        self.canvas.itemconfig(self._canvas_img_id, image=self._imtk)
        self.canvas.coords(self._canvas_img_id, cw // 2, ch // 2)

    def _set_text(self, widget, text):
        # Read-only text box: replaced only when the text changes, so its scroll position holds
        if getattr(widget, "shown", None) == text:
            return
        widget.shown = text
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.config(state="disabled")

    def _text_box(self, parent, height, font, bg):
        """A read-only, word-wrapped text box with its own scrollbar. Returns (frame, text)."""
        frame = tk.Frame(parent, bg=parent.cget("bg"))
        text = tk.Text(frame, height=height, width=1, wrap="word", font=font, fg=TEXT, bg=bg,
                       relief="flat", highlightthickness=0, padx=4, pady=2, state="disabled")
        bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview, style=SCROLL_STYLE)
        text.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return frame, text

    def _collapsible(self, parent, title, font, open_=False):
        """A section title that shows or hides the body below it when clicked. Returns the body."""
        title_btn = tk.Button(parent, font=font, fg=ACCENT_DIM, bg=PANEL_BG, activebackground=PANEL_BG,
                              activeforeground=ACCENT, relief="flat", bd=0, anchor="w", cursor="hand2")
        title_btn.pack(fill="x", padx=6, pady=(2, 2))
        body = tk.Frame(parent, bg=PANEL_BG)

        def show(is_open):
            body.is_open = is_open
            title_btn.config(text=("▾ " if is_open else "▸ ") + title)
            if is_open:
                body.pack(fill="both", expand=True, padx=2, pady=(0, 4))
            else:
                body.pack_forget()

        title_btn.config(command=lambda: show(not body.is_open))
        body.show, body.title_btn = show, title_btn
        show(open_)
        self.sections.append((parent, title_btn))
        return body

    def _build_ui(self):
        title_font = tkfont.Font(family="Courier New", size=12, weight="bold")
        narr_font = tkfont.Font(family="Courier New", size=10, weight="bold")
        status_font = self.status_font = tkfont.Font(family="Courier New", size=8)
        doc_font = tkfont.Font(family="Courier New", size=10)
        self.sections = []
        btn_font = tkfont.Font(family="Courier New", size=9, weight="bold")

        # Window grows and shrinks: the camera feed takes the spare room, the sidebar scrolls
        self.root.resizable(True, True)
        self.root.minsize(MIN_W, MIN_H)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = tk.Frame(self.root, bg=BG, pady=5)
        header.grid(row=0, column=0, sticky="ew", padx=16)
        tk.Label(header, text="◈ YOLO VISION NARRATOR", font=title_font, fg=ACCENT, bg=BG).pack(side="left")
        self.fps_label = tk.Label(header, text="FPS: --", font=status_font, fg=TEXT_DIM, bg=BG)
        self.fps_label.pack(side="right", padx=4)

        self._style_scrollbars(self.C)
        main_row = self.main_row = tk.Frame(self.root, bg=BG)
        main_row.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 5))
        main_row.columnconfigure(0, weight=1)
        main_row.rowconfigure(0, weight=1)

        feed_wrapper = tk.Frame(main_row, bg=BORDER, highlightthickness=1)
        feed_wrapper.grid(row=0, column=0, sticky="nsew")
        self.canvas = tk.Canvas(feed_wrapper, width=FEED_W, height=FEED_H, bg="#08090d", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self._canvas_img_id = self.canvas.create_image(FEED_W // 2, FEED_H // 2, anchor="center")

        # Sidebar: fixed width, scrolls up and down when the window is too short for it
        side = tk.Frame(main_row, bg=BG, width=SIDEBAR_W)
        side.grid(row=0, column=1, sticky="ns", padx=(12, 0))
        side.pack_propagate(False)
        self.side_canvas = tk.Canvas(side, bg=BG, highlightthickness=0)
        side_bar = ttk.Scrollbar(side, orient="vertical", command=self.side_canvas.yview, style=SCROLL_STYLE)
        self.side_canvas.configure(yscrollcommand=side_bar.set)
        side_bar.pack(side="right", fill="y")
        self.side_canvas.pack(side="left", fill="both", expand=True)
        right = tk.Frame(self.side_canvas, bg=BG)
        side_window = self.side_canvas.create_window(0, 0, window=right, anchor="nw")
        self.sidebar = right
        right.bind("<Configure>", lambda e: self.side_canvas.configure(scrollregion=self.side_canvas.bbox("all")))
        self.side_canvas.bind("<Configure>", lambda e: self.side_canvas.itemconfigure(side_window, width=e.width))
        side.bind("<Enter>", lambda e: self.root.bind_all("<MouseWheel>", self._wheel_sidebar))
        side.bind("<Leave>", lambda e: self.root.unbind_all("<MouseWheel>"))

        def section(title, pady_int=2):
            f = tk.Frame(right, bg=PANEL_BG, highlightthickness=1, highlightbackground=BORDER)
            f.pack(fill="x", pady=(0, 5), ipady=pady_int)
            lbl = tk.Label(f, text=title, font=status_font, fg=ACCENT_DIM, bg=PANEL_BG)
            lbl.pack(anchor="w", padx=6, pady=(2, 2))
            self.sections.append((f, lbl))
            return f

        # Narration: fixed height, scrolls inside, so long sentences don't push the rest down
        narr_sec = section("▸ NARRATION")
        narr_box, self.narration_text = self._text_box(narr_sec, NARRATION_LINES, narr_font, PANEL_BG)
        narr_box.pack(fill="x", padx=4)
        self._set_text(self.narration_text, "Waiting…")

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
                 wraplength=SIDEBAR_W - 40, justify="left").pack(anchor="w", padx=8)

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

        # Document reader: below the feed, closed until its title is clicked
        doc_box = tk.Frame(self.root, bg=PANEL_BG, highlightthickness=1, highlightbackground=BORDER)
        doc_box.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))
        self.doc_body = body = self._collapsible(doc_box, "DOCUMENT READER", btn_font)

        row1 = tk.Frame(body, bg=PANEL_BG)
        row1.pack(fill="x", padx=6, pady=2)
        self.open_btn = tk.Button(row1, text="📂 OPEN IMAGE", command=self._open_image,
                                  font=btn_font, bg=ACCENT, fg=BG, relief="flat")
        self.open_btn.pack(side="left", padx=2)
        self.cam_scan_btn = tk.Button(row1, text="📷 SCAN CAMERA", command=self._scan_camera,
                                      font=btn_font, bg=ACCENT_DIM, fg=BG, relief="flat")
        self.cam_scan_btn.pack(side="left", padx=2)
        self.read_btn = tk.Button(row1, text=READ_LABEL, command=self._read_text, font=btn_font,
                                  bg=ACCENT_DIM, fg=BG, relief="flat", width=len(STOP_LABEL))
        self.read_btn.pack(side="left", padx=2)
        self.read_btn_reading = False
        self.doc_status_var = tk.StringVar(value="Open an image or scan the camera to read printed text.")
        status = tk.Label(row1, textvariable=self.doc_status_var, font=status_font, fg=TEXT, bg=PANEL_BG,
                          justify="left", anchor="w")
        status.pack(side="left", padx=8, fill="x", expand=True)
        status.bind("<Configure>", lambda e: status.config(wraplength=max(100, e.width)))

        text_box, self.doc_text = self._text_box(body, DOC_LINES, doc_font, BG)
        text_box.pack(fill="both", expand=True, padx=8, pady=(2, 4))
        self._set_text(self.doc_text, "")

        # Menu tools (prices) work on the same scan; kept out of the way for testing
        tools_box = tk.Frame(body, bg=PANEL_BG, highlightthickness=1, highlightbackground=BORDER)
        tools_box.pack(fill="x", padx=6, pady=(0, 2))
        self.tools_body = tools = self._collapsible(tools_box, "MENU TOOLS (TESTING)", status_font)

        row2 = tk.Frame(tools, bg=PANEL_BG)
        row2.pack(fill="x", padx=6, pady=2)
        tk.Button(row2, text="📖 READ MENU", command=self._ask_read_menu, font=btn_font,
                  bg=ACCENT_DIM, fg=BG, relief="flat").pack(side="left", padx=2)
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
        self.menu_status_var = tk.StringVar(value="No menu loaded")
        tk.Label(tools, textvariable=self.menu_status_var, font=status_font, fg=TEXT_DIM,
                 bg=PANEL_BG).pack(anchor="w", padx=8)
        self.answer_var = tk.StringVar(value="—")
        answer = tk.Label(tools, textvariable=self.answer_var, font=narr_font, fg=TEXT, bg=PANEL_BG,
                          justify="left", anchor="w")
        answer.pack(fill="x", padx=8, pady=(2, 4))
        answer.bind("<Configure>", lambda e: answer.config(wraplength=max(100, e.width)))

    def _fit_window(self):
        # Opens tall enough to show the whole sidebar when the screen has room; smaller
        # screens get a scrolling sidebar instead
        self.root.update_idletasks()
        spare = self.sidebar.winfo_reqheight() - self.main_row.winfo_reqheight()
        room = self.root.winfo_screenheight() - SCREEN_MARGIN    # taskbar and title bar
        height = min(self.root.winfo_reqheight() + max(0, spare), room)
        self.root.geometry(f"{self.root.winfo_reqwidth()}x{max(MIN_H, height)}+40+10")

    def _style_scrollbars(self, colors):
        # Dark scrollbars to match the theme (the plain Windows ones are bright white)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(SCROLL_STYLE, background=colors["BORDER"], troughcolor=colors["BG"],
                        bordercolor=colors["BG"], lightcolor=colors["BORDER"], darkcolor=colors["BORDER"],
                        arrowcolor=colors["TEXT_DIM"], gripcount=0)
        style.map(SCROLL_STYLE, background=[("active", colors["ACCENT_DIM"])])

    def _wheel_sidebar(self, event):
        # Text boxes scroll themselves; elsewhere the wheel scrolls the whole sidebar
        if isinstance(event.widget, tk.Text):
            return
        if self.side_canvas.yview() != (0.0, 1.0):
            self.side_canvas.yview_scroll(int(-event.delta / 120), "units")

    # ---------------- Document reader ----------------
    def _open_image(self):
        path = filedialog.askopenfilename(title="Open image",
                                          filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.webp"), ("All files", "*.*")])
        if path:
            # A chosen photo is assumed to be one clear page, so no page cropping
            self._start_scan(lambda: reading_mode.load_image(path), os.path.basename(path), find_page=False)

    def _scan_camera(self):
        with self.yolo_lock:
            frame = None if self._latest_raw is None else self._latest_raw.copy()
        if frame is None:
            self._say("No camera frame available.", self.doc_status_var)
            return
        self._start_scan(lambda: frame, "camera", find_page=True)

    def _start_scan(self, get_image, source, find_page):
        if self.scanning:
            self._say("A scan is already running.", self.doc_status_var)
            return
        self.scanning = True
        self.open_btn.config(state="disabled")
        self.cam_scan_btn.config(state="disabled")
        still = f" Still showing text from {self.document_source}." if self.document else ""
        self.doc_status_var.set(f"Scanning {source}…{still}")
        threading.Thread(target=self._scan_worker, args=(get_image, source, find_page), daemon=True).start()

    def _scan_worker(self, get_image, source, find_page):
        # Background thread: never touches Tkinter, only puts one result on the queue.
        # One OCR pass serves both the text reader and the menu tools.
        try:
            scan = reading_mode.scan_image(get_image(), OCR_ENGINE, source=source, find_page=find_page)
            doc = document.build_document(scan.lines)
            self.scan_results.put(("ok", (scan, doc, menu_mod.build_menu(scan.lines, source=source))))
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
        still = f" Still showing text from {self.document_source}." if self.document else ""
        if kind == "ok":
            scan, doc, new_menu = payload
            self.menu_status_var.set(self.menu_session.offer(new_menu, scan))
            if doc.blocks:
                # A scan with no readable text never replaces the text already shown
                self.document, self.document_source = doc, scan.source
                self._set_text(self.doc_text, doc.text())
                self.doc_text.yview_moveto(0)
                rows = sum(len(b.rows) for b in doc.blocks)
                unclear = f" {doc.skipped} unclear lines left out." if doc.skipped else ""
                message = f"Text found in {scan.source}: {rows} lines.{unclear} Press Read Text to hear it."
            else:
                message = "No readable text found." + still
        else:
            message = payload + still
        current = self.menu_session.menu
        if current:
            self.menu_status_var.set(f"Current menu: {current.source} ({len(current.items)} items)")
        self._refresh_item_choices()
        self._say(message, self.doc_status_var)

    def _read_text(self):
        if self.speaker.reading():
            self.speaker.stop_reading()
            self._set_read_button(False)
            self.doc_status_var.set("Stopped reading.")
            return
        if self.document is None:
            self._say("No text yet. Open an image or scan the camera first.", self.doc_status_var)
            return
        if not self.narration_on:
            self.doc_status_var.set("Narration is off: turn it on to hear the text.")
            return
        self.speaker.read(self.document.chunks(), rate=self.voice_speed, voice_index=self.voice_index, force=True)
        self._set_read_button(True)
        self.doc_status_var.set(f"Reading text from {self.document_source}…")

    def _set_read_button(self, reading):
        self.read_btn_reading = reading
        self.read_btn.config(text=STOP_LABEL if reading else READ_LABEL)

    # ---------------- Menu tools (testing) ----------------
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
            self._answer("No menu loaded. Open an image of a menu first.")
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
        self._say(text, self.answer_var)

    def _say(self, text, var=None):
        # Show and speak. reply() goes ahead of any waiting background narration, and
        # force=True lets the user hear the same answer again right away.
        if var is not None:
            var.set(text)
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
        self._style_scrollbars(new)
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
