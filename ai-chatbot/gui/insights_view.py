"""Grounded answers with sources, the mistake journal, the weekly report, and small links between
features (mixed into StudyPYGUI)."""
import json
import tkinter as tk
from datetime import date, timedelta
from tkinter import filedialog

from app.followups import FOLLOW_UP_PROMPTS
from app.knowledge import KnowledgeIndex, reference_text
from app.mistakes import MistakeJournal, parse_error
from app.practice import CHALLENGES, SOLUTIONS


def _ui():
    from gui import main_window
    return main_window


class InsightsMixin:
    def _init_insights(self):
        self.mistakes, self.kb_index = MistakeJournal(), KnowledgeIndex()
        self._pending_sources, self._mode_once, self._pr_last = [], None, None
        self.sess.auto_tag_all()

    # ------------------------------------------------ answers from your material
    def _collect_sources(self):
        out = []
        try:
            with open(self.controller.config_path, encoding="utf-8") as f:
                kb = json.load(f).get("knowledge_base", {})
            for group, items in kb.items():
                if group != "casual_greetings" and isinstance(items, dict):
                    for q, a in items.items():
                        out.append({"kind": "Knowledge", "title": str(q), "text": str(a), "ref": ("kb", str(q))})
        except Exception:
            pass
        for n in self.notes:
            out.append({"kind": "Note", "title": n["q"] or "Saved answer", "text": n["a"], "ref": ("note", n["q"])})
        try:
            for c in self._cards_load():
                out.append({"kind": "Card", "title": c["q"], "text": c["a"], "ref": ("card", c["q"])})
            for key, answer in self._load_deck():
                out.append({"kind": "Study card", "title": self._card_question(str(key)), "text": str(answer),
                            "ref": ("deck", key)})
        except Exception:
            pass
        for sn in self.snips.items:
            out.append({"kind": "Snippet", "title": sn["name"], "text": sn["code"], "ref": ("snippet", sn["id"])})
        for name, about, code in _ui().LESSONS:
            out.append({"kind": "Lesson", "title": name, "text": about + " " + code, "ref": ("lesson", name)})
        for ch in CHALLENGES:
            out.append({"kind": "Practice", "title": ch["title"],
                        "text": f"{ch['task']} {ch['signature']} {SOLUTIONS[ch['key']]}", "ref": ("practice", ch["key"])})
        return out

    def _find_sources(self, msg):
        """(hits, reference text) for a question. Code and follow-up buttons don't use references."""
        if "```" in msg or msg.strip() in FOLLOW_UP_PROMPTS:
            return [], ""
        self.kb_index.rebuild(self._collect_sources())
        hits = self.kb_index.search(msg)
        return hits, reference_text(hits)

    def _show_sources(self, box, m):
        hits = m.get("sources") or []
        if not hits:
            return
        ui, t = _ui(), self.t
        row = tk.Frame(box, bg=t["entry"])
        row.pack(anchor="w", pady=(8, 0))
        tk.Label(row, text="From your material", font=self.F(-2), fg=t["muted"], bg=t["entry"]).pack(
            side="left", padx=(0, 8))
        for h in hits:
            chip = ui.RoundBox(row, t["entry"], t["soft"], None, radius=13, padx=4, pady=3)
            chip.pack(side="left", padx=(0, 6))
            title = h["title"] if len(h["title"]) <= 24 else h["title"][:23].rstrip() + "…"
            lbl = tk.Label(chip.inner, text=f"{h['kind']}: {title}", font=self.F(-2, "bold"), fg=t["muted"],
                           bg=t["soft"], padx=8)
            lbl.pack()
            self._bind_tree(chip, lambda l=lbl: l.config(fg=t["txt"]), lambda l=lbl: l.config(fg=t["muted"]),
                            lambda r=h["ref"]: self._open_source(r))

    def _open_source(self, ref):
        kind, key = ref
        if kind == "note":
            self._open_note_search(key or "")
        elif kind in ("kb", "deck"):
            self.open_cards()
        elif kind == "card":
            self.open_my_cards()
        elif kind == "snippet":
            sn = next((x for x in self.snips.items if x["id"] == key), None)
            if sn:
                self.open_code(sn["code"])
        elif kind == "lesson":
            self.open_path()
        elif kind == "practice":
            self.open_practice(key)

    # ------------------------------------------------------- mistake journal
    def _log_mistake(self, kind, stderr="", timed_out=False, challenge=None):
        if challenge is not None and not str(stderr).strip() and not timed_out:
            self.mistakes.add(kind, "WrongAnswer", None, "Some tests failed", topic=challenge["topic"])
            return
        etype, line, msg = parse_error(stderr, timed_out)
        self.mistakes.add(kind, etype, line, msg, challenge["topic"] if challenge else None)

    def _weak_topic(self):
        counts = self.mistakes.counts(7)
        if not counts:
            return None
        etype, n = counts[0]
        return self.mistakes.topic_of(etype, 7), etype, n

    def _practise_topic(self, topic):
        pool = [c for c in CHALLENGES if c["topic"] == topic] or CHALLENGES
        todo = [c for c in pool if not self.practice.get(c["key"], {}).get("solved")]
        self.open_practice((todo or pool)[0]["key"])

    def _progress_mistakes(self, body):
        ui, t = _ui(), self.t
        tk.Label(body, text="Mistake journal", font=self.F(1, "bold"), fg=t["txt"], bg=t["bg"], anchor="w").pack(
            fill="x", pady=(8, 6))
        box = ui.RoundBox(body, t["bg"], t["entry"], t["hair"], radius=18, padx=18, pady=12)
        box.pack(fill="x", pady=(0, 10))
        counts = self.mistakes.counts(30)[:5]
        if not counts:
            tk.Label(box.inner, text="Nothing logged yet. Errors from the Playground, the Visualizer and Practice "
                                     "show up here, so you can spot the ones you repeat.", font=self.F(-1),
                     fg=t["muted"], bg=t["entry"], anchor="w", justify="left", wraplength=620).pack(fill="x")
            return
        grid = tk.Frame(box.inner, bg=t["entry"])
        grid.pack(fill="x")
        grid.columnconfigure(3, weight=1)
        top = counts[0][1]
        for i, (etype, n) in enumerate(counts):
            tk.Label(grid, text=etype, font=self.F(0, "bold"), fg=t["txt"], bg=t["entry"], anchor="w").grid(
                row=i, column=0, sticky="w", pady=5)
            bar = tk.Canvas(grid, width=150, height=8, bg=t["entry"], highlightthickness=0)
            bar.grid(row=i, column=1, padx=14)
            bar.create_rectangle(0, 0, 150, 8, fill=t["soft"], outline="")
            bar.create_rectangle(0, 0, max(8, 150 * n / top), 8, fill=t["danger"], outline="")
            tk.Label(grid, text=f"{n}×", font=self.F(-1), fg=t["muted"], bg=t["entry"]).grid(row=i, column=2)
            topic = self.mistakes.topic_of(etype)
            link = tk.Label(grid, text=f"Practise {topic}", font=self.F(-1, "bold"), fg=t["accent"], bg=t["entry"],
                            cursor="hand2")
            link.grid(row=i, column=3, sticky="e")
            link.bind("<Button-1>", lambda e, x=topic: self._practise_topic(x))
        last = self.mistakes.items[-1]
        where = f", line {last['line']}" if last.get("line") else ""
        tk.Label(box.inner, text=f"Latest: {last['type']}{where} ({last['kind']}) on {last['day']}",
                 font=self.F(-1), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x", pady=(8, 0))
        clear = tk.Label(box.inner, text="Clear journal", font=self.F(-1), fg=t["muted"], bg=t["entry"],
                         cursor="hand2", anchor="w")
        clear.pack(anchor="w", pady=(6, 0))
        clear.bind("<Button-1>", lambda e: (self.mistakes.clear(), self._render_progress()))

    # --------------------------------------------------------- weekly report
    def _weekly_report(self):
        today = date.today()
        start = today - timedelta(days=today.weekday())
        days = [(start + timedelta(days=i)).isoformat() for i in range((today - start).days + 1)]
        counts = [self._activity_count(d) for d in days]
        solved = [c["title"] for c in CHALLENGES if self.practice.get(c["key"], {}).get("on", "") >= start.isoformat()]
        week = [x for x in self.mistakes.items if x["day"] >= start.isoformat()]
        tally = {}
        for x in week:
            tally[x["type"]] = tally.get(x["type"], 0) + 1
        top = max(tally.items(), key=lambda kv: kv[1]) if tally else None
        facts = [f"Active on {sum(1 for n in counts if n)} of {len(days)} days, {sum(counts)} actions",
                 f"Study streak: {self._streak()} day(s)",
                 "Challenges solved: " + (f"{len(solved)} ({', '.join(solved)})" if solved else "none yet"),
                 f"Mistakes logged: {len(week)}" + (f", most often {top[0]} ({top[1]}×)" if top else ""),
                 f"Lessons done: {len(self.lessons_done)} of {len(_ui().LESSONS)}"]
        tips = []
        if top:
            tips.append(f"Practise {self.mistakes.topic_of(top[0], 7)} to cut down on {top[0]}s.")
        if sum(1 for n in counts if n) < 3 and len(days) >= 4:
            tips.append("Try for three study days a week. Short sessions count.")
        if not solved:
            ch = CHALLENGES[today.toordinal() % len(CHALLENGES)]
            tips.append(f"Solve a challenge this week. Today's is “{ch['title']}”.")
        if not tips:
            tips.append("Good week. Try a challenge from a topic you haven't touched yet.")
        return f"Week of {start.strftime('%b %d')}", facts, tips

    def _weekly_report_text(self):
        title, facts, tips = self._weekly_report()
        return (f"# StudyPYBot weekly report\n\n{title}\n\n" + "\n".join(f"- {f}" for f in facts)
                + "\n\n## Suggestions\n\n" + "\n".join(f"- {x}" for x in tips) + "\n")

    def _progress_week(self, body):
        ui, t = _ui(), self.t
        title, facts, tips = self._weekly_report()
        tk.Label(body, text="This week", font=self.F(1, "bold"), fg=t["txt"], bg=t["bg"], anchor="w").pack(
            fill="x", pady=(8, 6))
        box = ui.RoundBox(body, t["bg"], t["entry"], t["hair"], radius=18, padx=18, pady=12)
        box.pack(fill="x", pady=(0, 10))
        tk.Label(box.inner, text=title, font=self.F(-1), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x")
        for f in facts:
            tk.Label(box.inner, text=f, font=self.F(0), fg=t["txt"], bg=t["entry"], anchor="w", justify="left",
                     wraplength=640).pack(fill="x", pady=2)
        tk.Label(box.inner, text="Suggestions", font=self.F(-1, "bold"), fg=t["muted"], bg=t["entry"],
                 anchor="w").pack(fill="x", pady=(8, 2))
        for x in tips:
            tk.Label(box.inner, text="•  " + x, font=self.F(0), fg=t["txt"], bg=t["entry"], anchor="w",
                     justify="left", wraplength=640).pack(fill="x", pady=2)
        links = tk.Frame(box.inner, bg=t["entry"])
        links.pack(anchor="w", pady=(8, 0))
        for text, fn in (("Copy report", self._copy_report), ("Export as Markdown…", self._export_report)):
            lbl = tk.Label(links, text=text, font=self.F(-1, "bold"), fg=t["accent"], bg=t["entry"], cursor="hand2")
            lbl.pack(side="left", padx=(0, 16))
            lbl.bind("<Button-1>", lambda e, f=fn: f())

    def _copy_report(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self._weekly_report_text())
        self.show_toast("Report copied")

    def _export_report(self):
        today = date.today()
        path = filedialog.asksaveasfilename(parent=self.root, title="Export weekly report", defaultextension=".md",
                                            initialfile=f"studypybot-week-{today.isoformat()}.md",
                                            filetypes=[("Markdown", "*.md"), ("All files", "*.*")])
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self._weekly_report_text())
                self.show_toast("Report saved")
            except OSError as exc:
                self.show_toast(f"Couldn't save: {exc}")

    # ------------------------------------------------------- feature links
    def _save_chat_code(self, code):
        name = self.snips.suggest_name(code)
        self.snips.add(name, code)
        self.show_toast(f"Saved “{name[:30]}” to My snippets")
        if self.mode == "code":
            self._rebuild_sidebar_only()

    def _practice_help(self):
        info = self._pr_last
        if not info:
            return
        ch = info["ch"]
        msg = f"My code for “{ch['title']}” doesn't pass. Please help me debug it.\n\n```python\n{info['code'].strip()}\n```\n"
        if info["fails"]:
            msg += "\nTests that fail:\n" + "\n".join(
                f"- {call} should give {exp} but gave {got or 'an error'}" for call, exp, got in info["fails"][:4])
        if info["error"].strip():
            msg += "\nError: " + info["error"].strip().splitlines()[-1]
        self._mode_once = "debug"
        self.new_chat()
        self.root.after(150, lambda: self.send_message(msg))