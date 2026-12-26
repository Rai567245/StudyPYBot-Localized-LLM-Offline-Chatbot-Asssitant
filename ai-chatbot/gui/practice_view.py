"""Practice tab and Progress screen (mixed into StudyPYGUI)."""
import re
import tkinter as tk
from datetime import date
from tkinter import ttk

from ai.error_explainer import explain
from app.practice import CHALLENGES, SOLUTIONS, build_runner, read_report

def _ui():
    from gui import main_window          # imported late to avoid a circular import
    return main_window

class PracticeMixin:
    def _challenge(self):
        return next((c for c in CHALLENGES if c["key"] == self.practice_key), CHALLENGES[0])

    def _record(self, key):
        return self.practice.setdefault(key, {"solved": False, "fails": 0, "hints": 0, "code": ""})

    def _solved_count(self):
        return sum(1 for c in CHALLENGES if self.practice.get(c["key"], {}).get("solved"))

    def _practice_stash(self):
        ed = getattr(self, "pr_editor", None)
        try:
            if ed is not None and ed.winfo_exists():
                self._record(self.practice_key)["code"] = ed.get("1.0", "end-1c")[:8000]
        except tk.TclError:
            pass

    def open_practice(self, key=None):
        self._practice_stash()
        if key:
            self.practice_key = key
        self._enter_mode("practice")

    def open_progress(self):
        self._practice_stash()
        self._enter_mode("progress")

    # ---- views ----
    def _build_practice_views(self):
        bg = self.t["bg"]
        self.practice_view = tk.Frame(self.body, bg=bg)
        self.progress_view = tk.Frame(self.body, bg=bg)
        self.progress_scroll = _ui().ScrollFrame(self.progress_view, bg, max_w=760)
        self.progress_scroll.pack(fill="both", expand=True)
        self.pr_editor = None
        self._pr_job = None

    def _render_practice(self):
        ui, t, bg = _ui(), self.t, self.t["bg"]
        fs, mono = self.font_size, self.mono_font
        ch, rec = self._challenge(), self._record(self.practice_key)
        for w in self.practice_view.winfo_children():
            w.destroy()
        wrap = tk.Frame(self.practice_view, bg=bg)
        wrap.pack(fill="both", expand=True, padx=24, pady=(12, 14))

        bar = tk.Frame(wrap, bg=bg)
        bar.pack(fill="x")
        self.pr_check_btn = ui.GlassButton(bar, self, "Check", self._practice_check, primary=True,
                                           height=38, icon="check", pad=24)
        self.pr_check_btn.pack(side="right", padx=(4, 0))
        for label, fn in (("Solution", self._practice_solution), ("Hint", self._practice_hint),
                          ("Reset", self._practice_reset)):
            ui.GlassButton(bar, self, label, fn, primary=False, height=38, pad=18,
                           font=self.F(-1, "bold")).pack(side="right", padx=4)
        tk.Label(bar, text=ch["title"] + ("  ✓" if rec["solved"] else ""), font=self.F(2, "bold"),
                 fg=t["txt"], bg=bg).pack(side="left")
        tk.Label(wrap, text=f"{ch['task']}  Write the function {ch['signature']}.", font=self.F(0),
                 fg=t["muted"], bg=bg, anchor="w", justify="left", wraplength=640).pack(fill="x", pady=(4, 10))

        obox = ui.RoundBox(wrap, bg, t["code_bg"], t["border"], radius=18, padx=0, pady=0)
        obox.pack(side="bottom", fill="x", pady=(10, 0))
        head = tk.Frame(obox.inner, bg=t["code_head"])
        head.pack(fill="x")
        tk.Label(head, text="Results", font=self.F(-2, "bold"), fg=t["muted"], bg=t["code_head"],
                 padx=14, pady=6).pack(side="left")
        self.pr_status = tk.Label(head, text="", font=self.F(-2), fg=t["muted"], bg=t["code_head"], padx=14)
        self.pr_status.pack(side="right")
        self.pr_help = tk.Label(head, text="Ask the bot for help", font=self.F(-2, "bold"), fg=t["accent"],
                                bg=t["code_head"], padx=10, cursor="hand2")
        self.pr_help.bind("<Button-1>", lambda e: self._practice_help())
        self.pr_out = tk.Text(obox.inner, wrap="word", font=(mono, fs - 1), height=8, bg=t["code_bg"],
                              fg=t["code_fg"], bd=0, highlightthickness=0, padx=14, pady=10, width=20)
        self.pr_out.pack(fill="x")
        for tag, color in (("ok", "success"), ("err", "danger"), ("dim", "muted")):
            self.pr_out.tag_configure(tag, foreground=t[color])
        self._pr_write([("Press Check to test your function.", "dim")])
        for i, hint in enumerate(ch["hints"][:rec["hints"]]):
            self._pr_write([(f"\nHint {i + 1}: {hint}", "")], clear=False)

        ebox = ui.RoundBox(wrap, bg, t["code_bg"], t["border"], radius=18, padx=0, pady=0)
        ebox.pack(fill="both", expand=True)
        gutter = tk.Text(ebox.inner, width=4, font=(mono, fs), bg=t["code_head"], fg=t["muted"], bd=0,
                         highlightthickness=0, padx=10, pady=10, takefocus=0, cursor="arrow", state="disabled")
        gutter.pack(side="left", fill="y")
        vsb = ttk.Scrollbar(ebox.inner, orient="vertical", style="Chat.Vertical.TScrollbar")
        vsb.pack(side="right", fill="y")
        ed = tk.Text(ebox.inner, wrap="none", font=(mono, fs), bg=t["code_bg"], fg=t["code_fg"], bd=0,
                     highlightthickness=0, padx=12, pady=10, insertbackground=t["txt"], undo=True,
                     selectbackground=t["select"], selectforeground=t["txt"], height=5)
        ed.pack(side="left", fill="both", expand=True)
        self.pr_editor, self.pr_gutter = ed, gutter
        vsb.configure(command=ed.yview)

        def yscroll(a, b):
            vsb.set(a, b)
            gutter.yview_moveto(a)

        ed.configure(yscrollcommand=yscroll)
        for tag in ("kw", "str", "num", "bi", "fn", "com"):
            ed.tag_configure("syn_" + tag, foreground=t["syn_" + tag])
        ed.tag_configure("errline", background=ui._mix(t["code_bg"], t["danger"], 0.22))
        ed.tag_raise("sel")
        ed.insert("1.0", rec["code"] or self._starter(ch))
        ed.edit_reset()
        ed.bind("<KeyRelease>", lambda e: self._pr_changed())
        ed.bind("<<Paste>>", lambda e: self.root.after(10, self._pr_changed))
        ed.bind("<Tab>", lambda e: (ed.insert("insert", "    "), "break")[1])
        ed.bind("<Return>", self._pr_return)
        ed.bind("<Control-Return>", lambda e: (self._practice_check(), "break")[1])
        self._pr_changed()
        ed.focus_set()

    @staticmethod
    def _starter(ch):
        return f"def {ch['signature']}:\n    pass  # your code here\n"

    def _pr_return(self, _e):
        ed = self.pr_editor
        before = ed.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", before).group(0) + ("    " if before.rstrip().endswith(":") else "")
        ed.insert("insert", "\n" + indent)
        ed.see("insert")
        self._pr_changed()
        return "break"

    def _pr_changed(self):
        ed, g = self.pr_editor, self.pr_gutter
        if not ed.winfo_exists():
            return
        if ed.edit_modified():
            ed.tag_remove("errline", "1.0", "end")
            ed.edit_modified(False)
        n = int(ed.index("end-1c").split(".")[0])
        g.config(state="normal")
        g.delete("1.0", "end")
        g.insert("1.0", "\n".join(str(i) for i in range(1, n + 1)))
        g.config(state="disabled")
        g.yview_moveto(ed.yview()[0])
        self._highlight_editor(ed)

    def _pr_write(self, parts, clear=True):
        out = self.pr_out
        out.config(state="normal")
        if clear:
            out.delete("1.0", "end")
        for text, tag in parts:
            out.insert("end", text, tag)
        out.config(state="disabled")

    # ---- actions ----
    def _practice_hint(self):
        ch, rec = self._challenge(), self._record(self.practice_key)
        if rec["hints"] >= len(ch["hints"]):
            self.show_toast("No more hints for this one")
            return
        self._pr_write([(f"\nHint {rec['hints'] + 1}: {ch['hints'][rec['hints']]}", "")], clear=False)
        rec["hints"] += 1
        self.pr_out.see("end")
        self._save_settings()

    def _practice_solution(self):
        ch, rec = self._challenge(), self._record(self.practice_key)
        if not rec["solved"] and rec["fails"] < 2:
            self.show_toast("Press Check at least twice before looking at the solution")
            return
        self._pr_write([("One possible solution. Try typing it yourself instead of pasting.\n\n", "dim"),
                        (SOLUTIONS[ch["key"]], "")])

    def _practice_reset(self):
        self.pr_editor.delete("1.0", "end")          # Ctrl+Z brings it back
        self.pr_editor.insert("1.0", self._starter(self._challenge()))
        self._pr_changed()

    def _practice_check(self):
        if self._pr_job is not None:
            return
        ch = self._challenge()
        self._practice_stash()
        self.pr_editor.tag_remove("errline", "1.0", "end")
        self.pr_editor.edit_modified(False)
        self.pr_help.pack_forget()
        self._pr_write([("Checking…", "dim")])
        self.pr_status.config(text="Checking…", fg=self.t["warn"])
        code = self.pr_editor.get("1.0", "end-1c")
        self._pr_job = self._exec_async(build_runner(code, ch), lambda res: self._practice_done(ch, res))

    def _practice_done(self, ch, res):
        self._pr_job = None
        printed, report = read_report(res.get("out", ""))
        results = report["results"] if report else []
        passed = sum(1 for r in results if r[1])
        solved = passed == len(ch["tests"])
        rec = self._record(ch["key"])
        if solved:
            if not rec["solved"]:
                self.session["solved"] += 1
                rec["on"] = date.today().isoformat()
                self._goal("solved")
            rec["solved"] = True
        else:
            rec["fails"] += 1
            err_text = (report["error"] if report else res.get("err", "")) or next((r[4] for r in results if r[4]), "")
            self._log_mistake("Practice", err_text, bool(res.get("timeout")), challenge=ch)
        self._log_activity()
        if self.mode != "practice":
            return
        self._rebuild_sidebar_only()
        if self.practice_key != ch["key"]:
            return
        parts, error = [], report["error"] if report else res.get("err", "")
        for call, ok, expected, got, err in results:
            parts.append((f"{'✓' if ok else '✗'} {call}", "ok" if ok else "err"))
            if not ok:
                parts.append((f"   expected {expected}, got {got or 'an error'}", "dim"))
            parts.append(("\n", ""))
            error = error or err
        timed_out = bool(res.get("timeout"))
        if error or timed_out or not report:
            text, line = explain(error, timed_out)
            if error:
                parts.append(("\n" + error.strip() + "\n", "err"))
            parts.append(("\n" + text, ""))
            if line:
                self.pr_editor.tag_add("errline", f"{line}.0", f"{line + 1}.0")
        if printed.strip():
            parts.append(("\n\nYour code printed:\n" + printed.strip()[:1500], "dim"))
        if not solved:
            self._pr_last = {"ch": ch, "code": self.pr_editor.get("1.0", "end-1c"), "error": error or "",
                             "fails": [(r[0], r[2], r[3]) for r in results if not r[1]]}
            self.pr_help.pack(side="right")
        self._pr_write(parts)
        self.pr_status.config(text="Solved" if solved else f"{passed} of {len(ch['tests'])} tests passed",
                              fg=self.t["success" if solved else "danger"])
        if solved:
            self.show_toast("Challenge solved!")

    # ---- sidebar ----
    def _build_practice_body(self, parent):
        ui, t = _ui(), self.t
        bg = t["side"]
        solved = self._solved_count()
        card = ui.RoundBox(parent, bg, t["entry"], t["hair"], radius=18, padx=14, pady=12)
        card.pack(fill="x", padx=4, pady=(0, 10))
        top = tk.Frame(card.inner, bg=t["entry"])
        top.pack(fill="x")
        left = tk.Frame(top, bg=t["entry"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="Practice", font=self.F(-2), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x")
        tk.Label(left, text=f"{solved} of {len(CHALLENGES)} solved", font=self.F(1, "bold"), fg=t["txt"],
                 bg=t["entry"], anchor="w").pack(fill="x", pady=(2, 0))
        ring = tk.Canvas(top, width=46, height=46, bg=t["entry"], highlightthickness=0)
        ring.pack(side="right")
        ring.create_oval(5, 5, 41, 41, outline=t["soft"], width=4)
        if solved:
            ring.create_arc(5, 5, 41, 41, start=90, extent=-min(359.9, 360 * solved / len(CHALLENGES)),
                            style="arc", outline=t["success"], width=4)
        ring.create_text(23, 23, text=f"{solved}/{len(CHALLENGES)}", fill=t["txt"], font=self.F(-4, "bold"))

        bar = tk.Frame(parent, bg=bg)
        bar.pack(fill="x", padx=4, pady=(0, 8))
        for key, label in (("all", "All"), ("todo", "To do"), ("done", "Done")):
            active = self.pr_filter == key
            fill = t["soft"] if active else bg
            chip = ui.RoundBox(bar, bg, fill, None, radius=12, padx=2, pady=2)
            chip.pack(side="left", padx=(0, 4))
            lbl = tk.Label(chip.inner, text=label, font=self.F(-2, "bold"), fg=t["accent" if active else "muted"],
                           bg=fill, padx=8)
            lbl.pack()
            if not active:
                self._bind_tree(chip, lambda l=lbl: l.config(fg=t["txt"]), lambda l=lbl: l.config(fg=t["muted"]),
                                lambda k=key: self._set_practice_filter(k=k))
        topic = self._hover_label(bar, f"{self.pr_topic or 'All topics'} ▾", lambda: None, self.F(-2), t["muted"],
                                  bg, t["hover"], padx=6, pady=3)
        topic.pack(side="right")
        topic.bind("<Button-1>", lambda e: self._topic_menu(topic))

        def keep(c):
            rec = self.practice.get(c["key"], {})
            if self.pr_filter == "todo" and rec.get("solved"):
                return False
            if self.pr_filter == "done" and not rec.get("solved"):
                return False
            return self.pr_topic in (None, c["topic"])

        shown = [c for c in CHALLENGES if keep(c)]
        visible = shown if self.pr_expanded else shown[:8]
        if not shown:
            tk.Label(parent, text="Nothing here yet", font=self.F(-1), fg=t["muted"], bg=bg).pack(
                anchor="w", padx=14, pady=8)
        for ch in visible:
            active = ch["key"] == self.practice_key
            fill = t["soft"] if active else bg
            row = ui.RoundBox(parent, bg, fill, None, radius=14, padx=4, pady=0)
            row.pack(fill="x", padx=4, pady=1)
            mark = "✓" if self.practice.get(ch["key"], {}).get("solved") else "○"
            tk.Label(row.inner, text=f"{mark}   {ch['title']}", anchor="w", font=self.F(-1),
                     fg=t["txt" if active else "muted"], bg=fill, padx=10, pady=5).pack(fill="x")
            self._bind_tree(row, click=lambda k=ch["key"]: self.open_practice(k))
        if len(shown) > 8:
            more = self._hover_label(parent, "Show less" if self.pr_expanded else f"Show {len(shown) - 8} more",
                                     lambda: None, self.F(-1), t["muted"], bg, t["hover"], padx=10, pady=5,
                                     anchor="w")
            more.pack(fill="x", padx=4)
            more.bind("<Button-1>", lambda e: self._set_practice_filter(expanded=not self.pr_expanded))

    def _set_practice_filter(self, k=None, topic="keep", expanded=None):
        if k is not None:
            self.pr_filter = k
        if topic != "keep":
            self.pr_topic = topic
        if expanded is not None:
            self.pr_expanded = expanded
        self._rebuild_sidebar_only()

    def _topic_menu(self, anchor):
        topics = []
        for c in CHALLENGES:
            if c["topic"] not in topics:
                topics.append(c["topic"])
        rows = [("All topics", None, lambda: self._set_practice_filter(topic=None), self.pr_topic is None)]
        rows += [(x, None, lambda v=x: self._set_practice_filter(topic=v), self.pr_topic == x) for x in topics]
        self._dropdown(anchor, rows)

    def _build_progress_body(self, parent):
        ui, t = _ui(), self.t
        card = ui.RoundBox(parent, t["side"], t["entry"], t["hair"], radius=18, padx=14, pady=12)
        card.pack(fill="x", padx=4)
        tk.Label(card.inner, text="Study streak", font=self.F(-2), fg=t["muted"], bg=t["entry"],
                 anchor="w").pack(fill="x")
        tk.Label(card.inner, text=f"{self._streak()} day(s)", font=self.F(1, "bold"), fg=t["txt"],
                 bg=t["entry"], anchor="w").pack(fill="x", pady=(2, 0))

    # ---- progress screen ----
    def _render_progress(self):
        ui, t = _ui(), self.t
        self.progress_scroll.clear()
        body = self.progress_scroll.body

        def section(title, rows):
            tk.Label(body, text=title, font=self.F(1, "bold"), fg=t["txt"], bg=t["bg"],
                     anchor="w").pack(fill="x", pady=(8, 6))
            box = ui.RoundBox(body, t["bg"], t["entry"], t["hair"], radius=18, padx=18, pady=10)
            box.pack(fill="x", pady=(0, 10))
            box.inner.columnconfigure(0, weight=1)
            for i, (name, value) in enumerate(rows):
                tk.Label(box.inner, text=name, font=self.F(0), fg=t["muted"], bg=t["entry"]).grid(
                    row=i, column=0, sticky="w", pady=4)
                tk.Label(box.inner, text=value, font=self.F(0, "bold"), fg=t["txt"], bg=t["entry"]).grid(
                    row=i, column=1, sticky="e")

        best, total = self.quiz_best
        section("Overview", [
            ("Study streak", f"{self._streak()} day(s)"),
            ("Challenges solved", f"{self._solved_count()} of {len(CHALLENGES)}"),
            ("Lessons done", f"{len(self.lessons_done)} of {len(ui.LESSONS)}"),
            ("Cards you know", str(len(self.known))),
            ("Focus time", f"{self.focus_min} min"),
            ("Best quiz score", f"{best}/{total}" if total else "No quiz yet"),
            ("Saved notes", str(len(self.notes)))])
        topics = {}
        for c in CHALLENGES:
            topics.setdefault(c["topic"], []).append(self.practice.get(c["key"], {}))
        self._progress_heatmap(body)
        self._progress_week(body)
        self._progress_mistakes(body)
        section("Challenges by topic", [
            (name, f"{sum(1 for r in recs if r.get('solved'))} of {len(recs)}") for name, recs in topics.items()])
        weak = [c for c in CHALLENGES if self.practice.get(c["key"], {}).get("fails")
                and not self.practice[c["key"]].get("solved")]
        section("Needs practice", [(c["title"], c["topic"]) for c in weak]
                or [("Nothing yet. Failed checks you haven't solved show up here.", "")])