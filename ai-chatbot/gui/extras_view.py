"""Tutor mode chip, click-to-rename title, Up next card, activity heatmap, backup and restore,
keyboard shortcuts (mixed into StudyPYGUI)."""
import os
import tkinter as tk
import zipfile
from datetime import date, timedelta
from tkinter import filedialog, messagebox

from app.practice import CHALLENGES
from app.tutor_modes import LEVELS, MODES, chip_label

BACKUP_FILES = ("chat_sessions.json", "conversations.json", "notes.json", "my_cards.json", "snippets.json",
                "ui_settings.json", "config.json", "model_choice.json")
SHORTCUTS = (
    ("Enter", "Send your message"), ("Shift+Enter", "New line in the message box"),
    ("Up arrow", "Bring back your last message"), ("Ctrl+P", "Command palette"),
    ("Ctrl+N", "New chat"), ("Ctrl+K", "Search chats"),
    ("Ctrl+Enter", "Run code or check a Practice answer"), ("Alt+Left / Right", "Step through the Visualizer"),
    ("Esc", "Exit the Visualizer or clear the search"),
    ("Space", "Show the answer on a study card"), ("Enter on a card", "Mark the card as learned"),
    ("Left arrow on a card", "Review the card again"),
)


def _ui():
    from gui import main_window
    return main_window


class ExtrasMixin:
    # ---------------------------------------------------------- tutor mode
    def _paint_mode_chip(self):
        lbl = getattr(self, "_mode_lbl", None)
        if lbl is None or not lbl.winfo_exists():
            return
        lbl.config(text=chip_label(self.tutor_mode, self.tutor_level) + " ▾",
                   fg=self.t["txt"] if self.tutor_mode == "explain" and self.tutor_level == "intermediate"
                   else self.t["accent"])

    def _mode_menu(self, anchor):
        if self._menu is not None:
            self._close_menu()
            return
        rows = [("Mode", None, None, False)]
        rows += [(name, desc, lambda k=key: self._set_tutor(mode=k), key == self.tutor_mode)
                 for key, name, desc, _x in MODES]
        rows.append(("Level", None, None, False))
        rows += [(name, desc, lambda k=key: self._set_tutor(level=k), key == self.tutor_level)
                 for key, name, desc, _x in LEVELS]
        self._dropdown(anchor, rows)

    def _set_tutor(self, mode=None, level=None):
        self.tutor_mode = mode or self.tutor_mode
        self.tutor_level = level or self.tutor_level
        self._paint_mode_chip()
        self._fit_title()
        self._save_settings()
        self.show_toast("Tutor: " + chip_label(self.tutor_mode, self.tutor_level))

    # ------------------------------------------------------- rename by click
    def _rename_current(self):
        if self.mode == "chat" and self.sess.get(self.session_id):
            self._rename_session(self.session_id)

    # --------------------------------------------------------------- up next
    def _up_next(self):
        today = date.today()
        try:
            due = sum(1 for c in self._cards_load() if str(c.get("due", "")) <= today.isoformat())
            left = sum(1 for k, _a in self._load_deck() if k not in self.known)
        except Exception:
            due = left = 0
        if due:
            return "Review", f"{due} card{'s' if due != 1 else ''} due", "Keep your memory fresh", self.open_my_cards
        weak = self._weak_topic()
        if weak and weak[2] >= 3:
            topic, etype, n = weak
            return ("Practise", topic, f"{n} {etype}s this week", lambda x=topic: self._practise_topic(x))
        retry = [(rec.get("fails", 0), c) for c in CHALLENGES for rec in [self.practice.get(c["key"], {})]
                 if rec.get("fails") and not rec.get("solved")]
        if retry:
            c = max(retry, key=lambda x: x[0])[1]
            return "Try again", c["title"], "You've started this one", lambda k=c["key"]: self.open_practice(k)
        lesson = next((n for n, _a, _c in _ui().LESSONS if n not in set(self.lessons_done)), None)
        if lesson:
            return "Next lesson", lesson, "Open the learning path", self.open_path
        ch = CHALLENGES[today.toordinal() % len(CHALLENGES)]
        if not self.practice.get(ch["key"], {}).get("solved"):
            return "Today's challenge", ch["title"], ch["topic"], self.open_challenge
        if left:
            return "Study cards", f"{left} to learn", "Open study cards", self.open_cards
        return "All caught up", "Ask me anything", "Or start a quiz", self._open_quiz

    def _build_upnext(self, parent):
        ui, t = _ui(), self.t
        bg = t["side"]
        label, title, sub, command = self._up_next()
        card = ui.RoundBox(parent, bg, t["entry"], t["hair"], radius=16, padx=14, pady=9)
        card.pack(fill="x", padx=4, pady=(0, 12))
        for text, font, color in ((f"Up next  ·  {label}", self.F(-2), "muted"), (title, self.F(0, "bold"), "txt"),
                                  (sub, self.F(-2), "muted")):
            tk.Label(card.inner, text=text, font=font, fg=t[color], bg=t["entry"], anchor="w").pack(fill="x")
        self._bind_tree(card, lambda: card.set_colors(fill=t["hover"], outline=t["accent"]),
                        lambda: card.set_colors(fill=t["entry"], outline=t["hair"]), command)

    # ------------------------------------------------------------- activity
    def _log_activity(self, n=1):
        key = date.today().isoformat()
        self.activity[key] = self.activity.get(key, 0) + n
        self._save_settings()

    def _activity_count(self, day):
        return self.activity.get(day, 0) or (1 if day in self.days else 0)

    def _progress_heatmap(self, body):
        ui, t = _ui(), self.t
        tk.Label(body, text="Activity", font=self.F(1, "bold"), fg=t["txt"], bg=t["bg"], anchor="w").pack(
            fill="x", pady=(8, 6))
        box = ui.RoundBox(body, t["bg"], t["entry"], t["hair"], radius=18, padx=18, pady=14)
        box.pack(fill="x", pady=(0, 10))
        weeks, size, gap = 12, 15, 4
        today = date.today()
        start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
        cv = tk.Canvas(box.inner, width=weeks * (size + gap), height=7 * (size + gap), bg=t["entry"],
                       highlightthickness=0)
        cv.pack(anchor="w")
        info = tk.Label(box.inner, text="", font=self.F(-1), fg=t["muted"], bg=t["entry"], anchor="w")
        info.pack(fill="x", pady=(10, 0))
        cells = {}

        def shade(n):
            if n <= 0:
                return t["soft"]
            return ui._mix(t["soft"], t["success"], 0.3 if n < 3 else 0.55 if n < 6 else 0.8 if n < 11 else 1.0)

        for col in range(weeks):
            for row in range(7):
                d = start + timedelta(days=col * 7 + row)
                if d > today:
                    continue
                x, y = col * (size + gap), row * (size + gap)
                cv.create_rectangle(x, y, x + size, y + size, fill=shade(self._activity_count(d.isoformat())),
                                    outline="")
                cells[(col, row)] = d

        def hover(e):
            d = cells.get((e.x // (size + gap), e.y // (size + gap)))
            if d:
                n = self._activity_count(d.isoformat())
                info.config(text=f"{d.strftime('%a %b %d')}: {n} action{'s' if n != 1 else ''}")

        cv.bind("<Motion>", hover)
        week = [self._activity_count((today - timedelta(days=i)).isoformat()) for i in range(7)]
        info.config(text=f"Last 7 days: {sum(week)} actions on {sum(1 for n in week if n)} days. "
                         "Hover a square for details.")

    # ------------------------------------------------------ backup / restore
    def _backup_data(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Back up my data", defaultextension=".zip",
                                            initialfile=f"studypybot-backup-{date.today().isoformat()}.zip",
                                            filetypes=[("Zip file", "*.zip")])
        if not path:
            return
        self._save_settings()
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                count = 0
                for name in BACKUP_FILES:
                    p = os.path.join("data", name)
                    if os.path.isfile(p):
                        z.write(p, name)
                        count += 1
            self.show_toast(f"Backed up {count} files to {os.path.basename(path)}")
        except OSError as exc:
            self.show_toast(f"Couldn't back up: {exc}")

    def _restore_data(self):
        path = filedialog.askopenfilename(parent=self.root, title="Restore from backup",
                                          filetypes=[("Zip file", "*.zip")])
        if not path:
            return
        try:
            with zipfile.ZipFile(path) as z:
                names = [n for n in z.namelist() if n in BACKUP_FILES]
                if not names:
                    self.show_toast("That doesn't look like a StudyPYBot backup")
                    return
                if not messagebox.askyesno(
                        "Restore from backup",
                        "This replaces your current chats, notes, cards, snippets and settings with the backup, "
                        "then closes the app.\n\nYour current data is saved first as data/before-restore.zip. "
                        "Continue?", parent=self.root):
                    return
                with zipfile.ZipFile(os.path.join("data", "before-restore.zip"), "w", zipfile.ZIP_DEFLATED) as safe:
                    for name in BACKUP_FILES:
                        p = os.path.join("data", name)
                        if os.path.isfile(p):
                            safe.write(p, name)
                for name in names:                       # only known file names, never paths from the zip
                    with open(os.path.join("data", name), "wb") as f:
                        f.write(z.read(name))
        except (OSError, zipfile.BadZipFile) as exc:
            self.show_toast(f"Couldn't restore: {exc}")
            return
        self._restored = True                            # stop the app saving over the restored files
        messagebox.showinfo("Restore complete", "Your backup is restored. StudyPYBot will close now. "
                                                "Start it again to load it.", parent=self.root)
        self.root.destroy()

    # ------------------------------------------------------------- shortcuts
    def _shortcuts_sheet(self):
        t = self.t
        win = self._popup("Keyboard shortcuts")
        self._text(win, "Keyboard shortcuts", 1, weight="bold")
        grid = tk.Frame(win, bg=t["bg"])
        grid.pack(fill="x", pady=(8, 0))
        for i, (keys, what) in enumerate(SHORTCUTS):
            tk.Label(grid, text=keys, font=self.F(-1, "bold"), fg=t["txt"], bg=t["bg"], anchor="w", width=20).grid(
                row=i, column=0, sticky="w", pady=3)
            tk.Label(grid, text=what, font=self.F(-1), fg=t["muted"], bg=t["bg"], anchor="w").grid(
                row=i, column=1, sticky="w", padx=(8, 0))