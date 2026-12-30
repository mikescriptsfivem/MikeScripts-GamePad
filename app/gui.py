"""MikeScript Gamepad, the app.

The engine thread owns all device and virtual-pad work; this file only reads
snapshots and edits the profile. Run with ``--demo`` to try it without a stick.
"""

from __future__ import annotations

import json
import sys
import tkinter as tk
import tkinter.font as tkfont
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from bridge import __version__
from bridge.calibration import CalibrationStore, user_dir
from bridge.devices import axis_label, find_layout, identify_brand
from bridge.engine import Engine
from bridge.games import GAMES, get_game
from bridge.input import DemoBackend, PygameBackend
from bridge.library import DEFAULT_PROFILE, PROFILES_DIR, best_profile, discover_profiles
from bridge.mapper import effective_deadzone, stick_position, trigger_position
from bridge.curves import shape_stick, shape_trigger
from bridge.profile import (
    STICK_TARGETS, ButtonMap, HatMap, Profile, ProfileError, write_json,
)
from bridge.wizard import SetupWizard, apply_wizard, auto_map, moves_for, tuned_axis, yaw_map

BG, PANEL, RAISED, LINE = "#0f1318", "#171d25", "#222b36", "#2d3846"
TEXT, DIM, FAINT = "#e8edf3", "#98a5b5", "#5d6b7c"
LIVE, WARN, STOP = "#38d39f", "#ffb547", "#ff6b6b"

AXIS_ROWS = ["LEFT_X", "LEFT_Y", "RT", "LT", "RT_LT_SPLIT", "YAW", "RIGHT_X", "RIGHT_Y"]
BUTTON_ROWS = ["A", "B", "X", "Y", "LB", "RB", "RT_FULL", "LT_FULL", "LS", "RS",
               "BACK", "START", "GUIDE", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT",
               "PRECISION"]
SHORT = {"LEFT_X": "LS X", "LEFT_Y": "LS Y", "RIGHT_X": "RS X", "RIGHT_Y": "RS Y",
         "RT_LT_SPLIT": "RT/LT", "YAW": "LB/RB", "RT_FULL": "RT", "LT_FULL": "LT",
         "DPAD_UP": "D-up", "DPAD_DOWN": "D-dn", "DPAD_LEFT": "D-lt", "DPAD_RIGHT": "D-rt",
         "PRECISION": "Fine"}


class Btn(tk.Label):
    """A flat button that looks the same on every Windows theme."""

    def __init__(self, parent, text, command, bg=RAISED, fg=TEXT, font="ui", **kw):
        super().__init__(parent, text=text, bg=bg, fg=fg, font=font, padx=12, pady=6,
                         cursor="hand2", takefocus=1, highlightthickness=1,
                         highlightbackground=bg, highlightcolor=LIVE, **kw)
        self._cmd = command
        self.bind("<Button-1>", lambda e: command())
        self.bind("<Return>", lambda e: command())
        self.bind("<space>", lambda e: command())

    def paint(self, bg, fg=TEXT):
        if self["bg"] != bg or self["fg"] != fg:
            self.config(bg=bg, fg=fg, highlightbackground=bg)


class App:
    def __init__(self, root: tk.Tk, backend, demo=False) -> None:
        self.root = root
        self.demo = demo
        self.store = CalibrationStore(user_dir() / "demo.json" if demo else None)
        self.engine = Engine(backend, store=self.store)
        self.profile = Profile()
        self.path: Path | None = None
        self.dirty = False
        self.listening: dict | None = None
        self.wizard: SetupWizard | None = None
        self.wizard_key: int | None = None
        self.tune: object | None = None
        self.auto_picked = False
        self.snap: dict = {}
        self.notice = ""
        self._live_sig = None

        root.title("MikeScript Gamepad")
        root.configure(bg=BG)
        root.geometry("1180x760")
        root.minsize(1080, 700)
        self._styles()
        self._build()
        self._reload_profiles()
        self._load_session()
        root.bind("<Escape>", lambda e: self._cancel_listen())
        root.bind("<Delete>", lambda e: self._clear_listened())
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.engine.start()
        self._tick()

    # ================= construction =================
    def _styles(self) -> None:
        fam = next((f for f in ("Segoe UI", "Inter", "Liberation Sans", "DejaVu Sans")
                    if f in tkfont.families()), "TkDefaultFont")
        # Negative sizes are pixels, so text always fits the drawn parts. Keep the
        # Font objects: Tk drops a named font when its Python object is collected.
        self.fonts = [
            tkfont.Font(self.root, name=name, family=fam, size=-px, weight=weight)
            for name, px, weight in (("ui", 13, "normal"), ("small", 12, "normal"),
                                     ("bold", 13, "bold"), ("head", 18, "bold"),
                                     ("big", 24, "bold"))]
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=TEXT,
                    arrowcolor=DIM, bordercolor=LINE, lightcolor=RAISED, darkcolor=RAISED,
                    padding=5)
        s.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", RAISED)], selectforeground=[("readonly", TEXT)])
        s.configure("Horizontal.TScale", background=PANEL, troughcolor=RAISED, bordercolor=PANEL,
                    lightcolor=LIVE, darkcolor=LIVE)
        s.configure("Vertical.TScrollbar", background=RAISED, troughcolor=PANEL, bordercolor=PANEL,
                    arrowcolor=DIM, lightcolor=RAISED, darkcolor=RAISED)
        for opt, val in (("background", RAISED), ("foreground", TEXT),
                         ("selectBackground", LINE), ("selectForeground", TEXT)):
            self.root.option_add(f"*TCombobox*Listbox.{opt}", val)

    def _label(self, parent, text="", font="ui", fg=TEXT, **kw) -> tk.Label:
        return tk.Label(parent, text=text, font=font, fg=fg, bg=parent["bg"], anchor="w",
                        justify="left", **kw)

    def _build(self) -> None:
        top = tk.Frame(self.root, bg=BG, padx=16, pady=12)
        top.pack(fill="x")
        self._label(top, "MikeScript Gamepad", "head").pack(side="left")
        self.start_btn = Btn(top, "Start bridge", self._toggle, LIVE, BG, "bold")
        self.start_btn.pack(side="right")
        Btn(top, "Save as", self._save_as).pack(side="right", padx=8)
        self.save_btn = Btn(top, "Save", self._save)
        self.save_btn.pack(side="right")
        self.profile_cb = ttk.Combobox(top, state="readonly", width=46, font="ui")
        self.profile_cb.pack(side="right", padx=8)
        self.profile_cb.bind("<<ComboboxSelected>>", self._pick_profile)

        foot = tk.Frame(self.root, bg=PANEL, padx=16, pady=7)
        foot.pack(side="bottom", fill="x")
        self.status = self._label(foot, "", "small", DIM)
        self.status.pack(side="left")
        self.rate = self._label(foot, "", "small", DIM)
        self.rate.pack(side="right")

        body = tk.Frame(self.root, bg=BG, padx=16)
        body.pack(fill="both", expand=True, pady=(0, 12))
        left = tk.Frame(body, bg=PANEL, width=330, padx=14, pady=12)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        self._build_live(left)

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        tabs = tk.Frame(right, bg=BG)
        tabs.pack(fill="x")
        self.pages, self.tab_btns = {}, {}
        for name in ("Setup", "Map", "Tune"):
            b = Btn(tabs, name, lambda n=name: self.show(n), BG, DIM, "bold")
            b.pack(side="left")
            self.tab_btns[name] = b
            self.pages[name] = tk.Frame(right, bg=PANEL, padx=18, pady=16)
        self._build_setup(self.pages["Setup"])
        self._build_map(self.pages["Map"])
        self._build_tune(self.pages["Tune"])
        self.page = ""
        self.show("Setup")

    def show(self, name: str) -> None:
        if name == self.page:
            return
        self._cancel_listen()
        self.engine.cancel_probe()
        for n, f in self.pages.items():
            f.pack_forget()
            self.tab_btns[n].paint(PANEL if n == name else BG, TEXT if n == name else DIM)
        self.pages[name].pack(fill="both", expand=True)
        self.page = name
        if name == "Tune":
            self._fill_tune_list()

    # ---- left column ----
    def _build_live(self, f) -> None:
        self._label(f, "Your device", "bold").pack(anchor="w")
        self.device_cb = ttk.Combobox(f, state="readonly", font="ui")
        self.device_cb.pack(fill="x", pady=(6, 2))
        self.device_cb.bind("<<ComboboxSelected>>", self._pick_device)
        self.device_note = self._label(f, "", "small", DIM, wraplength=300)
        self.device_note.pack(anchor="w")
        self.pad = tk.Canvas(f, bg=PANEL, highlightthickness=0, width=300, height=186)
        self.pad.pack(side="bottom", pady=(4, 0))
        self._label(f, "What the game sees", "bold").pack(side="bottom", anchor="w")
        self.live = tk.Canvas(f, bg=PANEL, highlightthickness=0, height=100)
        self.live.pack(fill="both", expand=True, pady=(6, 6))
        self._draw_pad()

    def _draw_pad(self) -> None:
        c = self.pad
        self.pad_items = {}
        # sticks as plots: this is a precision tool, so show position, not a picture
        for key, x in (("L", 8), ("R", 206)):
            c.create_oval(x, 44, x + 86, 130, outline=LINE, fill=BG)
            c.create_line(x + 43, 48, x + 43, 126, fill=LINE)
            c.create_line(x + 4, 87, x + 82, 87, fill=LINE)
            self.pad_items["dz" + key] = c.create_oval(0, 0, 0, 0, outline=FAINT, dash=(2, 3))
            self.pad_items["dot" + key] = c.create_oval(0, 0, 0, 0, fill=LIVE, outline="")
            self.pad_items["txt" + key] = c.create_text(x + 43, 140, fill=DIM, font="small")
        for key, x in (("LT", 8), ("RT", 206)):
            c.create_rectangle(x, 8, x + 86, 18, fill=BG, outline=LINE)
            self.pad_items["bar" + key] = c.create_rectangle(x, 8, x, 18, fill=LIVE, outline="")
            c.create_text(x, 29, text=key, anchor="w", fill=DIM, font="small")
            self.pad_items["num" + key] = c.create_text(x + 86, 29, anchor="e", fill=DIM, font="small")
        spots = {"Y": (150, 58), "X": (132, 76), "B": (168, 76), "A": (150, 94),
                 "LB": (118, 16), "RB": (182, 16), "LS": (118, 120), "RS": (182, 120),
                 "BACK": (132, 36), "START": (168, 36), "GUIDE": (150, 120),
                 "DPAD_UP": (150, 146), "DPAD_LEFT": (128, 160), "DPAD_RIGHT": (172, 160),
                 "DPAD_DOWN": (150, 174)}
        glyph = {"BACK": "View", "START": "Menu", "GUIDE": "Xb", "DPAD_UP": "▲", "DPAD_DOWN": "▼",
                 "DPAD_LEFT": "◀", "DPAD_RIGHT": "▶"}
        for name, (x, y) in spots.items():
            w = 15 if name in ("BACK", "START", "LB", "RB", "LS", "RS") else 10
            self.pad_items["b" + name] = c.create_rectangle(x - w, y - 8, x + w, y + 8,
                                                            fill=BG, outline=LINE)
            self.pad_items["t" + name] = c.create_text(x, y, text=glyph.get(name, name), fill=DIM,
                                                       font="small")

    # ---- setup page ----
    def _build_setup(self, f) -> None:
        self.wiz_title = self._label(f, "Set up your stick", "big", wraplength=700)
        self.wiz_title.pack(anchor="w")
        self.wiz_text = self._label(f, "", "ui", DIM, wraplength=700)
        self.wiz_text.pack(anchor="w", pady=(8, 14))
        self.wiz_bar = tk.Canvas(f, bg=PANEL, height=8, highlightthickness=0)
        self.wiz_bar.pack(fill="x")
        self.wiz_axes = tk.Canvas(f, bg=PANEL, highlightthickness=0, height=250)
        self.wiz_axes.pack(fill="both", expand=True, pady=14)
        row = tk.Frame(f, bg=PANEL)
        row.pack(anchor="w")
        self.wiz_go = Btn(row, "Start guided setup", self._wizard_button, LIVE, BG, "bold")
        self.wiz_go.pack(side="left")
        self.wiz_alt = Btn(row, "Auto-map instead", self._wizard_alt)
        self.wiz_alt.pack(side="left", padx=8)
        self._wizard_idle()

    def _wizard_idle(self, title="Set up your stick", text=None) -> None:
        self.wizard = None
        self.engine.record(None)
        self.wiz_title.config(text=title)
        self.wiz_text.config(text=text or (
            "Takes about 30 seconds. It measures where your stick really rests, how much it "
            "jitters and how far each control travels, then learns each control as you move it. "
            "The result is saved for this exact unit and used by every profile."))
        self.wiz_go.config(text="Start guided setup")
        self.wiz_alt.config(text="Auto-map instead")
        self.wiz_bar.delete("all")
        self.wiz_axes.delete("all")

    def _wizard_button(self) -> None:
        if self.wizard is None:
            slots = self.snap.get("slots") or [None]
            if slots[0] is None:
                self.notice = "Plug in your stick first."
                return
            self.wizard = SetupWizard(len(slots[0].axes), moves_for(self.profile.game))
            self.wizard_key = slots[0].key
            wiz, key = self.wizard, self.wizard_key

            def feed(devices, now):
                dev = next((d for d in devices if d.key == key), None)
                if dev is not None:
                    wiz.feed(dev.axes, now)
            self.engine.record(feed)
        else:
            self.wizard.next()

    def _wizard_alt(self) -> None:
        if self.wizard is not None:
            self._wizard_idle()
            return
        slots = self.snap.get("slots") or [None]
        if slots[0] is None:
            self.notice = "Plug in your stick first."
            return
        if self.dirty and not messagebox.askyesno(
                "Auto-map", "Replace the current mapping? Unsaved changes are lost."):
            return
        game = self.profile.game if self.profile.game != "generic" else "gta5_air"
        p, sure = auto_map(slots[0], game)
        self._use_profile(p, None)
        self._mark_dirty()
        self.notice = ("Auto-mapped from the known layout of this model." if sure else
                       "Auto-mapped, but this model isn't in the list. Check the throttle and "
                       "twist, or run guided setup.")
        self.show("Map")

    def _tick_wizard(self) -> None:
        w = self.wizard
        if w is None:
            return
        if self.wizard_key not in [d[0] for d in self.snap["devices"]]:
            self._wizard_idle("Stick unplugged", "Plug it back in and start again.")
            return
        if w.state == "done":
            guid = next(d[3] for d in self.snap["devices"] if d[0] == self.wizard_key)
            self.store.set(guid, w.cals)
            self.engine.calibration_changed()
            apply_wizard(w, self.profile)
            self._push()
            done = sum(c is not None for c in w.cals)
            self._wizard_idle("Setup complete", (
                f"Calibrated {done} axes and mapped {len(w.found)} controls. Next: check your "
                "buttons on the Map page, then press Start bridge. Save keeps the mapping; "
                "the calibration is already stored."))
            return
        self.wiz_title.config(text=w.prompt)
        detail = {
            "rest": "Measuring rest position and sensor noise.",
            "sweep": "Hit every end stop. The bars fill as each axis is covered. Press Next when done.",
            "release": "Checking where the stick settles after being moved.",
            "move": f"Control {min(w.index + 1, len(w.moves))} of {len(w.moves)}. "
                    "Skip anything your stick doesn't have.",
        }[w.state]
        self.wiz_text.config(text=(w.warning + " " if w.warning else "") + detail)
        self.wiz_go.config(text={"sweep": "Next", "move": "Skip this one"}.get(w.state, "Hold still"))
        self.wiz_alt.config(text="Cancel")
        c = self.wiz_bar
        c.delete("all")
        width = max(1, c.winfo_width())
        c.create_rectangle(0, 0, width, 8, fill=RAISED, outline="")
        c.create_rectangle(0, 0, width * w.progress, 8, fill=LIVE, outline="")
        c = self.wiz_axes
        c.delete("all")
        dev = next((d for d in self.snap["slots"] if d and d.key == self.wizard_key), None)
        if dev is None:
            return
        found = {a: t for t, (a, _) in w.found.items()}
        for i, (v, t) in enumerate(zip(dev.axes, w.travelled)):
            y = 8 + i * 27
            c.create_text(0, y + 7, text=self._axis_name(dev, i), anchor="w", fill=TEXT, font="ui")
            x0, x1 = 170, max(300, c.winfo_width() - 150)
            c.create_rectangle(x0, y + 2, x1, y + 12, fill=RAISED, outline="")
            c.create_rectangle(x0, y + 2, x0 + (x1 - x0) * min(1, t), y + 12, fill="#24705a", outline="")
            px = x0 + (x1 - x0) * (v + 1) / 2
            c.create_rectangle(px - 2, y - 1, px + 2, y + 15, fill=LIVE, outline="")
            note = self.game.label(found[i]) if i in found else (
                "" if w.state != "move" or w.cals[i] else "not used")
            c.create_text(x1 + 12, y + 7, text=note, anchor="w", fill=LIVE if i in found else FAINT,
                          font="small")

    # ---- map page ----
    def _build_map(self, f) -> None:
        head = tk.Frame(f, bg=PANEL)
        head.pack(fill="x", pady=(0, 10))
        self.map_hint = self._label(head, "", "ui", DIM, wraplength=440)
        self.map_hint.pack(side="left")
        self.game_cb = ttk.Combobox(head, state="readonly", width=27, font="ui",
                                    values=[g.name for g in GAMES.values()])
        self.game_cb.pack(side="right")
        self.game_cb.bind("<<ComboboxSelected>>", self._pick_game)
        self._label(head, "Game", "ui", DIM).pack(side="right", padx=6)
        cols = tk.Frame(f, bg=PANEL)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure((0, 1), weight=1, uniform="c")
        self.rows = {}
        a, b = tk.Frame(cols, bg=PANEL), tk.Frame(cols, bg=PANEL)
        a.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        b.grid(row=0, column=1, sticky="nsew")
        self._label(a, "Sticks, triggers and rudder", "bold").pack(anchor="w", pady=(0, 6))
        for t in AXIS_ROWS + ["DPAD"]:
            self._map_row(a, t)
        self._label(b, "Buttons", "bold").pack(anchor="w", pady=(0, 6))
        for t in BUTTON_ROWS:
            self._map_row(b, t)

    def _map_row(self, parent, target) -> None:
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=1)
        chip = tk.Label(row, text=SHORT.get(target, "D-pad" if target == "DPAD" else
                                            target.title() if len(target) > 2 else target),
                        bg=RAISED, fg=DIM, font="small", width=6, pady=2)
        chip.pack(side="left")
        name = self._label(row, "", "small")
        name.pack(side="left", padx=8)
        src = tk.Label(row, bg=BG, fg=TEXT, font="small", width=17, anchor="w", padx=8, pady=3,
                       cursor="hand2", takefocus=1, highlightthickness=1, highlightbackground=BG,
                       highlightcolor=LIVE)
        src.pack(side="right")
        src.bind("<Button-1>", lambda e: self._listen(target))
        src.bind("<Return>", lambda e: self._listen(target))
        src.bind("<Button-3>", lambda e: self._unmap(target))
        self.rows[target] = (chip, name, src)

    # mapping lookups -------------------------------------------------
    def _find(self, target):
        p = self.profile
        if target == "YAW":
            return [b for b in p.axis_buttons if {b.negative, b.positive} == {"LB", "RB"}]
        if target == "DPAD":
            return list(p.hats)
        return [a for a in p.axes if a.target == target] + \
               [b for b in p.buttons if b.target == target]

    def _axis_name(self, dev, i) -> str:
        lab = axis_label(dev, i) if dev else ""
        return f"Axis {i}  {lab}" if lab else f"Axis {i}"

    def _describe(self, m) -> str:
        slots = self.snap.get("slots") or []
        dev = slots[m.device] if m.device < len(slots) else None
        many = f"#{m.device + 1} " if self.profile.slot_count() > 1 else ""
        if isinstance(m, HatMap):
            return f"{many}POV hat {m.source}"
        if isinstance(m, ButtonMap):
            return f"{many}Button {m.source}"
        return many + self._axis_name(dev, m.source).replace("  ", " · ")

    def _refresh_map(self) -> None:
        out = self.snap.get("out")
        for target, (chip, name, src) in self.rows.items():
            name.config(text=self.game.label(target))
            maps = self._find(target)
            if self.listening and self.listening["target"] == target:
                src.config(text="Move or press…", fg=BG, bg=WARN)
            else:
                text = " + ".join(self._describe(m) for m in maps) or "Not set"
                src.config(text=text, bg=BG, fg=TEXT if maps else FAINT)
            chip.config(bg="#24705a" if out and self._active(out, target, maps) else RAISED,
                        fg=TEXT if maps else DIM)

    def _active(self, out, target, maps) -> bool:
        if not maps:
            return False
        b = out.buttons
        return {
            "LEFT_X": abs(out.lx) > 0, "LEFT_Y": abs(out.ly) > 0, "RIGHT_X": abs(out.rx) > 0,
            "RIGHT_Y": abs(out.ry) > 0, "RT": out.rt > 0, "LT": out.lt > 0,
            "RT_LT_SPLIT": out.rt > 0 or out.lt > 0, "YAW": bool(b & {"LB", "RB"}),
            "RT_FULL": out.rt >= 1, "LT_FULL": out.lt >= 1,
            "DPAD": any(x.startswith("DPAD") for x in b),
        }.get(target, target in b)

    # listening -------------------------------------------------------
    def _listen(self, target) -> None:
        if self.listening and self.listening["target"] == target:
            self._cancel_listen()
            return
        box = {"target": target, "base": {}, "hit": None}

        def watch(devices, now):
            if box["hit"]:
                return
            for d in devices:
                if d.key not in box["base"]:
                    box["base"][d.key] = (list(d.axes), list(d.buttons))
                    continue
                axes0, down = box["base"][d.key]
                want_axis = target in AXIS_ROWS
                want_btn = target in BUTTON_ROWS or target in ("RT", "LT")
                if want_btn:
                    for i, pressed in enumerate(d.buttons):
                        if pressed and i < len(down) and not down[i]:
                            box["hit"] = ("button", d.key, i, 0.0, 0.0)
                            return
                    down[:] = d.buttons
                if want_axis:
                    moves = [abs(v - v0) for v, v0 in zip(d.axes, axes0)]
                    if moves and max(moves) > 0.5:
                        i = moves.index(max(moves))
                        box["hit"] = ("axis", d.key, i, axes0[i], d.axes[i])
                        return
                if target == "DPAD":
                    for i, h in enumerate(d.hats):
                        if h != (0, 0):
                            box["hit"] = ("hat", d.key, i, 0.0, 0.0)
                            return
        self.listening = box
        self.engine.record(watch)

    def _cancel_listen(self) -> None:
        if self.listening:
            self.listening = None
            self.engine.record(None)

    def _clear_listened(self) -> None:
        if self.listening:
            t = self.listening["target"]
            self._cancel_listen()
            self._unmap(t)

    def _unmap(self, target) -> None:
        gone = self._find(target)
        if not gone:
            return
        for name in ("axes", "buttons", "axis_buttons", "hats"):
            setattr(self.profile, name,
                    [m for m in getattr(self.profile, name) if not any(m is g for g in gone)])
        self._push()

    def _slot_for(self, key: int) -> int | None:
        """The profile slot of a physical device, added if it's new to this profile."""
        slots = self.snap["slots"]
        for i, d in enumerate(slots):
            if d is not None and d.key == key:
                return i
        info = next((d for d in self.snap["devices"] if d[0] == key), None)
        if info is None:
            return None
        p = self.profile
        while len(p.devices) < p.slot_count():
            i = len(p.devices)
            d = slots[i] if i < len(slots) else None
            p.devices.append({"id": d.vidpid, "name_contains": d.name} if d else {})
        p.devices.append({"id": info[2], "name_contains": info[1]})
        return len(p.devices) - 1

    def _finish_listen(self) -> None:
        if not self.listening or not self.listening["hit"]:
            return
        target = self.listening["target"]
        kind, key, idx, start, end = self.listening["hit"]
        old = self._find(target)
        self._cancel_listen()
        slot = self._slot_for(key)
        if slot is None:
            return
        p = self.profile
        self._unmap(target)
        if kind == "button":
            if target in ("RT", "LT"):
                target += "_FULL"
                self._unmap(target)
            p.buttons.append(ButtonMap(idx, target, slot))
        elif kind == "hat":
            p.hats.append(HatMap(idx, "DPAD", slot))
        elif target == "YAW":
            p.axis_buttons.append(yaw_map(idx, bool(old and old[0].invert), slot))
        else:
            m = next((a for a in old if hasattr(a, "expo")), None)
            if m is None:
                m = tuned_axis(idx, target, p.game, invert=target.endswith("_Y"))
            m.source, m.device = idx, slot
            if target in ("RT", "LT") and abs(start) > 0.6:
                m.min, m.max, m.invert = (1.0, -1.0, False) if start > 0 else (-1.0, 1.0, False)
            p.axes.append(m)
        self._push()

    # ---- tune page ----
    SLIDERS = [
        ("deadzone", "Stick deadzone", 0, 0.2, "Ignores jitter at rest. Auto uses your calibration."),
        ("anti_deadzone", "Cancel game deadzone", 0, 0.4,
         "Skips the part of the range the game ignores."),
        ("expo", "Softness near centre", 0, 0.9, "Finer control around centre, same full travel."),
        ("smoothing", "Jitter filter", 0, 1, "Steadies slow moves. Fast moves pass straight through."),
        ("sensitivity", "Sensitivity", 0.2, 2, ""),
        ("outer_deadzone", "Reach full early", 0, 0.2, "Hits 100% just before the end stop."),
    ]

    def _build_tune(self, f) -> None:
        side = tk.Frame(f, bg=PANEL, width=150)
        side.pack(side="left", fill="y", padx=(0, 16))
        self._label(side, "Control", "bold").pack(anchor="w", pady=(0, 6))
        self.tune_list = tk.Frame(side, bg=PANEL)
        self.tune_list.pack(fill="x")
        ctl = tk.Frame(f, bg=PANEL, width=262)
        ctl.pack(side="right", fill="y", padx=(16, 0))
        ctl.pack_propagate(False)
        mid = tk.Frame(f, bg=PANEL)
        mid.pack(side="left", fill="both", expand=True)
        self.tune_title = self._label(mid, "", "head")
        self.tune_title.pack(anchor="w")
        self.graph = tk.Canvas(mid, bg=BG, highlightthickness=0)
        self.graph.pack(fill="both", expand=True, pady=(8, 6))
        self.graph_note = self._label(mid, "", "small", DIM, wraplength=310)
        self.graph_note.pack(anchor="w")
        self.sliders = {}
        holder = tk.Frame(ctl, bg=PANEL)
        holder.pack(fill="x")
        for name, label, lo, hi, tip in self.SLIDERS:
            box = tk.Frame(holder, bg=PANEL)
            head = tk.Frame(box, bg=PANEL)
            head.pack(fill="x")
            self._label(head, label).pack(side="left")
            val = self._label(head, "", "small", LIVE)
            val.pack(side="right")
            sc = ttk.Scale(box, from_=lo, to=hi, command=lambda v, n=name: self._slide(n, float(v)))
            sc.pack(fill="x")
            if tip:
                self._label(box, tip, "small", FAINT, wraplength=250).pack(anchor="w")
            self.sliders[name] = (box, sc, val)
        row = tk.Frame(ctl, bg=PANEL)
        row.pack(fill="x", pady=(2, 6))
        self.invert_btn = Btn(row, "Invert", self._toggle_invert)
        self.invert_btn.pack(side="left")
        self.auto_btn = Btn(row, "Auto deadzone", self._auto_deadzone)
        self.auto_btn.pack(side="left", padx=6)
        self.mode_btn = Btn(ctl, "", self._toggle_mode)
        self.probe_btn = Btn(ctl, "Find the game's deadzone", self._probe)
        self._filling = False

    def _tunables(self):
        return list(self.profile.axes) + list(self.profile.axis_buttons)

    def _target_of(self, m) -> str:
        if hasattr(m, "target"):
            return m.target
        return "YAW" if {m.negative, m.positive} == {"LB", "RB"} else f"{m.negative}/{m.positive}"

    def _fill_tune_list(self) -> None:
        for w in self.tune_list.winfo_children():
            w.destroy()
        items = self._tunables()
        if not any(m is self.tune for m in items):
            self.tune = items[0] if items else None
        for m in items:
            on = m is self.tune
            Btn(self.tune_list, self.game.label(self._target_of(m)), lambda m=m: self._pick_tune(m),
                RAISED if on else PANEL, TEXT if on else DIM, anchor="w", width=16,
                wraplength=140, justify="left").pack(fill="x", pady=1)
        self._fill_sliders()

    def _pick_tune(self, m) -> None:
        self.tune = m
        self.engine.cancel_probe()
        self._fill_tune_list()

    def _cal_of(self, m):
        slots = self.snap.get("slots") or []
        dev = slots[m.device] if m.device < len(slots) else None
        cals = self.store.get(dev.guid) if dev else []
        return cals[m.source] if m.source < len(cals) else None

    def _fill_sliders(self) -> None:
        m = self.tune
        self._filling = True
        for box, _, _ in self.sliders.values():
            box.pack_forget()
        for name, (box, sc, val) in self.sliders.items():
            if m is None or not hasattr(m, name) or not self._slider_applies(m, name):
                continue
            box.pack(fill="x", pady=(0, 7))
            v = getattr(m, name)
            auto = name == "deadzone" and v is None
            v = effective_deadzone(m, self._cal_of(m)) if auto else v
            sc.set(v)
            val.config(text=(f"{v:.2f}×" if name == "sensitivity" else f"{v * 100:.1f}%")
                       + ("  auto" if auto else ""))
        self._filling = False
        self.tune_title.config(text=self.game.label(self._target_of(m)) if m else
                               "Nothing mapped yet. Run Setup or use the Map page.")
        self.invert_btn.paint(LIVE if m and m.invert else RAISED, BG if m and m.invert else TEXT)
        self.mode_btn.pack_forget()
        self.probe_btn.pack_forget()
        if m is not None and hasattr(m, "mode"):
            pulse = m.mode == "pulse"
            self.mode_btn.config(text="Proportional taps: on" if pulse else "Proportional taps: off")
            self.mode_btn.paint(LIVE if pulse else RAISED, BG if pulse else TEXT)
            self.mode_btn.pack(anchor="w", pady=4)
        elif m is not None and m.target in STICK_TARGETS:
            self.probe_btn.pack(anchor="w", pady=4)

    @staticmethod
    def _slider_applies(m, name) -> bool:
        if getattr(m, "mode", "") == "switch":
            return name == "smoothing"
        return True

    def _slide(self, name, v) -> None:
        if self._filling or self.tune is None or not hasattr(self.tune, name):
            return
        setattr(self.tune, name, round(v, 3))
        self._mark_dirty()
        val = self.sliders[name][2]
        val.config(text=f"{v:.2f}×" if name == "sensitivity" else f"{v * 100:.1f}%")

    def _toggle_invert(self) -> None:
        if self.tune is not None:
            self.tune.invert = not self.tune.invert
            self._mark_dirty()
            self._fill_sliders()

    def _auto_deadzone(self) -> None:
        if self.tune is not None:
            self.tune.deadzone = None
            self._mark_dirty()
            self._fill_sliders()

    def _toggle_mode(self) -> None:
        self.tune.mode = "switch" if self.tune.mode == "pulse" else "pulse"
        self._mark_dirty()
        self._fill_sliders()

    def _probe(self) -> None:
        if self.snap.get("probe"):
            self.engine.cancel_probe()
            return
        if not self.engine.driving:
            self.notice = "Press Start bridge first, so the game receives the test signal."
            return
        self.engine.start_probe(self.tune.target)

    def _tick_probe(self) -> None:
        p = self.snap.get("probe")
        if not p:
            self.probe_btn.config(text="Find the game's deadzone")
            return
        if p["done"]:
            self.engine.cancel_probe()
            if p["value"] >= 0.449:
                self.notice = "No button was pressed, so the setting was left alone."
                return
            v = round(max(0.0, p["value"] - 0.005), 3)   # stay just inside it
            pair = STICK_TARGETS[:2] if p["target"].startswith("LEFT") else STICK_TARGETS[2:]
            for a in self.profile.axes:
                if a.target in pair:
                    a.anti_deadzone = v
            self._mark_dirty()
            self._fill_sliders()
            self.notice = f"Game deadzone set to {v * 100:.1f}% for both axes of that stick."
            return
        self.probe_btn.config(text=(f"Switch to the game… {p['wait']:.0f}" if p["wait"] > 0 else
                                    f"{p['value'] * 100:.1f}%  press any stick button when it moves"))

    def _draw_graph(self) -> None:
        g, m = self.graph, self.tune
        g.delete("all")
        w, h = g.winfo_width(), g.winfo_height()
        if m is None or w < 60:
            return
        pad = 26
        size = min(w, h) - 2 * pad
        x0, y0 = (w - size) / 2, (h - size) / 2
        X = lambda v: x0 + v * size
        Y = lambda v: y0 + size - v * size
        for i in range(5):
            q = i / 4
            g.create_line(X(q), Y(0), X(q), Y(1), fill=LINE)
            g.create_line(X(0), Y(q), X(1), Y(q), fill=LINE)
        g.create_text(X(0.5), Y(0) + 14, text="how far you move it", fill=DIM, font="small")
        g.create_text(X(0) - 14, Y(0.5), text="what the pad sends", fill=DIM, font="small", angle=90)
        cal = self._cal_of(m)
        dz = effective_deadzone(m, cal)
        target = self._target_of(m)
        game_dz = self.game.left_deadzone if target in ("LEFT_X", "LEFT_Y") else 0
        if game_dz:
            g.create_rectangle(X(0), Y(game_dz), X(1), Y(0), fill="#33242a", outline="")
            g.create_text(X(1) - 6, Y(game_dz / 2), text="the game ignores this zone", anchor="e",
                          fill=STOP, font="small")
        slots = self.snap.get("slots") or []
        dev = slots[m.device] if m.device < len(slots) else None
        raw = dev.axes[m.source] if dev and m.source < len(dev.axes) else None
        if hasattr(m, "mode"):
            f = (lambda v: shape_stick(v, dz, 0, m.expo)) if m.mode == "pulse" else \
                (lambda v: 1.0 if v >= m.threshold else 0.0)
            pos = None if raw is None else abs(stick_position(raw, m, cal))
            note = ("LB / RB are on/off buttons. Taps are timed so the average matches this curve."
                    if m.mode == "pulse" else "Fully on past the threshold, off below it.")
        elif target in ("RT", "LT"):
            f = lambda v: shape_trigger(v, dz, m.outer_deadzone, m.expo, m.sensitivity, m.anti_deadzone)
            pos = None if raw is None else trigger_position(raw, m, cal)
            note = "Idle is on the left, full on the right."
        else:
            f = lambda v: shape_stick(v, dz, m.outer_deadzone, m.expo, m.sensitivity, 1.0, m.anti_deadzone)
            pos = None if raw is None else abs(stick_position(raw, m, cal))
            first = next((i / 200 for i in range(201) if f(i / 200) > game_dz), 1.0)
            note = f"The game starts responding at {first * 100:.1f}% of stick travel."
        pts = []
        for i in range(101):
            pts += [X(i / 100), Y(f(i / 100))]
        g.create_line(*pts, fill=LIVE, width=2)
        if pos is not None:
            x, y = X(pos), Y(f(pos))
            g.create_line(x, Y(0), x, y, fill=FAINT, dash=(2, 3))
            g.create_oval(x - 5, y - 5, x + 5, y + 5, fill=TEXT, outline="")
        if cal is None:
            note += " Not calibrated: run Setup."
        self.graph_note.config(text=note)

    # ================= profiles & session =================
    @property
    def game(self):
        return get_game(self.profile.game)

    def _reload_profiles(self) -> None:
        self.profiles, bad = discover_profiles()
        self.profile_cb["values"] = [p.name for _, p in self.profiles]
        if bad:
            self.notice = "Skipped a broken profile. " + bad[0]

    def _use_profile(self, p: Profile, path: Path | None) -> None:
        self._cancel_listen()
        self.profile, self.path, self.dirty, self.tune = p, path, False, None
        self.profile_cb.set(p.name)
        self.game_cb.set(self.game.name)
        self.engine.set_profile(p)
        self._refresh_save()
        if self.page == "Tune":
            self._fill_tune_list()

    def _pick_profile(self, _e=None) -> None:
        i = self.profile_cb.current()
        if self.dirty and not messagebox.askyesno("Switch profile", "Discard unsaved changes?"):
            self.profile_cb.set(self.profile.name)
            return
        path = self.profiles[i][0]
        try:
            self._use_profile(Profile.load(path), path)
            self.auto_picked = True
        except (OSError, ProfileError) as exc:
            messagebox.showerror("Can't load profile", f"{path.name}: {exc}")

    def _pick_game(self, _e=None) -> None:
        new = list(GAMES.values())[self.game_cb.current()]
        self.profile.game = new.key
        for a in self.profile.axes:
            if a.target in ("LEFT_X", "LEFT_Y"):
                a.anti_deadzone = new.left_deadzone
        self._push()

    def _push(self) -> None:
        """The mapping changed: hand it to the engine."""
        self.engine.set_profile(self.profile)
        self._mark_dirty()
        if self.page == "Tune":
            self._fill_tune_list()

    def _mark_dirty(self) -> None:
        self.dirty = True
        self._refresh_save()

    def _refresh_save(self) -> None:
        self.save_btn.config(text="Save *" if self.dirty else "Save")

    def _save(self) -> None:
        if self.path is None:
            self._save_as()
            return
        self._write(self.path)

    def _save_as(self) -> None:
        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        name = filedialog.asksaveasfilename(initialdir=PROFILES_DIR, defaultextension=".json",
                                            filetypes=[("Profile", "*.json")])
        if name:
            path = Path(name)
            self.profile.name = path.stem.replace("_", " ")
            self._write(path)

    def _write(self, path: Path) -> None:
        slots = self.snap.get("slots") or []
        if not self.profile.devices and slots and slots[0]:
            self.profile.devices = [{"id": slots[0].vidpid, "name_contains": slots[0].name}]
        try:
            self.profile.save(path)
        except OSError as exc:
            messagebox.showerror("Couldn't save", str(exc))
            return
        self.path, self.dirty = path, False
        self._refresh_save()
        self._reload_profiles()
        self.profile_cb.set(self.profile.name)
        self.notice = f"Saved {path.name}."

    def _load_session(self) -> None:
        try:
            last = Path(json.loads((user_dir() / "session.json").read_text("utf-8"))["profile"])
            if self.demo:
                raise ValueError
            self._use_profile(Profile.load(last), last)
            self.auto_picked = True
            return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            self._use_profile(Profile.load(DEFAULT_PROFILE), DEFAULT_PROFILE)
        except (OSError, ProfileError):
            self._use_profile(Profile(name="New profile"), None)

    # ================= live updates =================
    def _pick_device(self, _e=None) -> None:
        i = self.device_cb.current()
        devs = self.snap.get("devices") or []
        if 0 <= i < len(devs):
            self.engine.set_device(devs[i][0])
            self.wizard and self._wizard_idle()

    def _toggle(self) -> None:
        self.notice = ""
        self.engine.set_drive(not self.engine.driving)

    def _tick(self) -> None:
        try:
            self._update()
        finally:
            self.root.after(33, self._tick)     # one bad frame must not freeze the app

    def _update(self) -> None:
        s = self.snap = self.engine.snapshot()
        slots = s["slots"]
        main = slots[0] if slots else None
        names = [d[1] for d in s["devices"]]
        if list(self.device_cb["values"]) != names:
            self.device_cb["values"] = names
        self.device_cb.set(main.name if main else "No device connected")
        if main and not self.auto_picked:
            self.auto_picked = True
            best = best_profile(self.profiles, main.name, main.vidpid)
            if best and not self.dirty:
                self._use_profile(best[1], best[0])

        if main:
            lay = find_layout(main.name, main.vidpid, len(main.axes))
            cal = any(self.store.get(main.guid))
            note = identify_brand(main.name) + (", calibrated" if cal else ", not calibrated yet")
            if len(slots) > 1:
                note += f". {sum(d is not None for d in slots)} of {len(slots)} devices connected"
            if lay and lay.note:
                note += ". " + lay.note
        else:
            note = "Plug in your stick. It appears here by itself."
        if self.device_note["text"] != note:
            self.device_note.config(text=note)

        self._draw_live(main)
        self._update_pad(s)
        self._finish_listen()
        if self.page == "Setup":
            self._tick_wizard()
        elif self.page == "Map":
            self.map_hint.config(text=(
                "Move or press the control you want. Esc cancels, Delete clears." if self.listening
                else "Click a control, then move or press it on your stick. Right-click clears."))
            self._refresh_map()
        elif self.page == "Tune":
            self._tick_probe()
            self._draw_graph()

        on = s["driving"]
        self.start_btn.config(text="Stop bridge" if on else "Start bridge")
        self.start_btn.paint(STOP if on else LIVE, BG)
        text = s["error"] or self.notice or (
            "Bridge is live. The game sees an Xbox controller." if on else
            "Bridge is off. The game sees nothing yet.")
        self.status.config(text=text, fg=STOP if s["error"] else WARN if self.notice else
                           LIVE if on else DIM)
        self.rate.config(text=f"{s['hz']:.0f} updates/s   v{__version__}")

    def _draw_live(self, dev) -> None:
        c = self.live
        c.delete("all")
        if dev is None:
            return
        w = max(200, c.winfo_width())
        y = 2
        for i, v in enumerate(dev.axes):
            c.create_text(0, y + 8, text=self._axis_name(dev, i), anchor="w", fill=DIM, font="small")
            x0, x1 = 138, w - 50
            mid = (x0 + x1) / 2
            c.create_rectangle(x0, y + 4, x1, y + 12, fill=BG, outline="")
            px = x0 + (x1 - x0) * (v + 1) / 2
            c.create_rectangle(min(mid, px), y + 4, max(mid, px), y + 12, fill=LIVE, outline="")
            c.create_line(mid, y + 2, mid, y + 14, fill=FAINT)
            c.create_text(w, y + 8, text=f"{v:+.3f}", anchor="e", fill=TEXT, font="small")
            y += 20
        y += 6
        per = 10
        step = (w - 2) / per
        for i, on in enumerate(dev.buttons):
            bx, by = (i % per) * step, y + (i // per) * 22
            c.create_rectangle(bx, by, bx + step - 4, by + 18, fill=LIVE if on else BG,
                               outline="" if on else LINE)
            c.create_text(bx + step / 2 - 2, by + 9, text=str(i), fill=BG if on else DIM, font="small")
        y += ((len(dev.buttons) + per - 1) // per) * 22 + 10
        if dev.hats:
            arrows = {(0, 0): "centred", (0, 1): "up", (0, -1): "down", (-1, 0): "left", (1, 0): "right",
                      (1, 1): "up right", (-1, 1): "up left", (1, -1): "down right", (-1, -1): "down left"}
            c.create_text(0, y, anchor="w", fill=DIM, font="small",
                          text="POV hat: " + ", ".join(arrows.get(tuple(h), str(h)) for h in dev.hats))

    def _update_pad(self, s) -> None:
        c, it, out = self.pad, self.pad_items, s["out"]
        dz = self.game.left_deadzone
        for key, x, vx, vy in (("L", 8, out.lx, out.ly), ("R", 206, out.rx, out.ry)):
            cx, cy = x + 43 + vx * 38, 87 - vy * 38
            c.coords(it["dot" + key], cx - 5, cy - 5, cx + 5, cy + 5)
            c.itemconfig(it["txt" + key], text=f"{vx:+.2f}  {vy:+.2f}")
            r = 38 * dz if key == "L" else 0
            c.coords(it["dz" + key], x + 43 - r, 87 - r, x + 43 + r, 87 + r)
        for key, x, v in (("LT", 8, out.lt), ("RT", 206, out.rt)):
            c.coords(it["bar" + key], x, 8, x + 86 * v, 18)
            c.itemconfig(it["num" + key], text=f"{v * 100:.0f}%")
        for name in ("A", "B", "X", "Y", "LB", "RB", "LS", "RS", "BACK", "START", "GUIDE",
                     "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"):
            on = name in out.buttons
            c.itemconfig(it["b" + name], fill=LIVE if on else BG)
            c.itemconfig(it["t" + name], fill=BG if on else DIM)

    def close(self) -> None:
        if self.dirty:
            ans = messagebox.askyesnocancel("Unsaved changes", "Save your mapping before closing?")
            if ans is None:
                return
            if ans:
                self._save()
                if self.dirty:
                    return
        if self.path and not self.demo:
            try:
                write_json(user_dir() / "session.json", {"profile": str(self.path)})
            except OSError:
                pass
        self.engine.stop()
        self.engine.join(1.5)
        self.root.destroy()


def log_error(*exc) -> None:
    """There is no console under pythonw, so failures go to a file."""
    try:
        path = user_dir() / "error.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(traceback.format_exception(*exc)), encoding="utf-8")
    except OSError:
        pass
    if sys.stderr:
        traceback.print_exception(*exc)


def main() -> None:
    demo = "--demo" in sys.argv
    sys.excepthook = log_error
    root = tk.Tk()
    root.report_callback_exception = log_error
    App(root, DemoBackend() if demo else PygameBackend(), demo)
    root.mainloop()


if __name__ == "__main__":
    main()
