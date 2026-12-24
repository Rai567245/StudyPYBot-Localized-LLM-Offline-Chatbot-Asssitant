"""Sidebar features: conversations, right-click menus, global search, tab badges, daily goal,
model chip, My snippets, note tags and sorting (mixed into StudyPYGUI)."""
import os
import tkinter as tk
from datetime import date
from tkinter import filedialog

from app.library import PRESET_TAGS, SessionStore, SnippetStore
from app.practice import CHALLENGES

GOALS = (("cards", "Review a card"), ("solved", "Solve a challenge"), ("chat", "Ask a question"))
SORTS = (("new", "Newest first"), ("old", "Oldest first"), ("az", "A to Z"), ("tag", "By tag"))


def _ui():
    from gui import main_window
    return main_window


def _bind_rec(widget, seq, fn):
    widget.bind(seq, fn, add="+")
    for child in widget.winfo_children():
        _bind_rec(child, seq, fn)


class SidebarMixin:
    def _sidebar_scroller(self, parent, bg):
        """The sidebar body scrolls, so long lists never get cut off on a short window."""
        cv = tk.Canvas(parent, bg=bg, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        inner = tk.Frame(cv, bg=bg)
        win = cv.create_window(0, 0, anchor="nw", window=inner)
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        self._side_cv = cv
        return inner

    # ------------------------------------------------------------------ setup
    def _init_sidebar_features(self):
        self.sess, self.snips = SessionStore(), SnippetStore()
        self.session_id = None
        if not self.sess.existed:
            try:
                history = self.controller.storage.load_history()
            except Exception:
                history = []
            self.sess.migrate(history, self.pinned)
        raw = getattr(self, "_notes_seen_raw", None)
        self.notes_seen = len(self.notes) if raw is None else int(raw)
        self.pr_filter, self.pr_topic, self.pr_expanded, self.note_sort = "all", None, False, "new"

    # ----------------------------------------------------------- small dialogs
    def _ask_text(self, title, initial, on_ok, hint=""):
        ui, t = _ui(), self.t
        win = self._popup(title)
        self._text(win, title, 1, weight="bold")
        if hint:
            self._text(win, hint, -1, "muted")
        var = tk.StringVar(value=initial)
        box = ui.RoundBox(win, t["bg"], t["entry"], t["hair"], radius=16, padx=12, pady=8)
        box.pack(fill="x", pady=8)
        ent = tk.Entry(box.inner, textvariable=var, bg=t["entry"], fg=t["txt"], bd=0, highlightthickness=0,
                       font=self.F(0), insertbackground=t["txt"], width=34)
        ent.pack(fill="x")

        def ok():
            value = var.get().strip()
            win.destroy()
            if value:
                on_ok(value)

        ent.bind("<Return>", lambda e: ok())
        ui.GlassButton(win, self, "Save", ok, primary=True, height=38, pad=24).pack(anchor="w", pady=(4, 0))
        ent.focus_set()
        ent.select_range(0, "end")

    def _pointer(self):
        return self.root.winfo_pointerx(), self.root.winfo_pointery()

    # ------------------------------------------------------- conversations
    def _session_context(self):
        """The last couple of exchanges of this conversation, so follow-ups make sense."""
        s = self.sess.get(self.session_id)
        if not s:
            return ""
        parts = [f"Q: {m['user'][:300]}\nA: {m['bot'][:350]}" for m in s["messages"][-2:]]
        return "\n".join(parts)[-1200:]

    def _session_record(self, cur):
        try:
            i = self.messages.index(cur)
        except ValueError:
            return
        if i < 1 or self.messages[i - 1]["role"] != "user":
            return
        self.session_id = self.sess.add_exchange(self.session_id, self.messages[i - 1]["text"], cur["text"])
        self._update_title()

    def _open_session(self, sid):
        s = self.sess.get(sid)
        if not s:
            return
        self._show_entries(s["messages"][-40:])
        self.session_id = sid
        self.active_topic = s["messages"][0]["user"] if s["messages"] else None
        self._update_title()
        self._refresh_recent()

    def open_topic(self, topic):
        """Palette and old links: open the conversation that contains this question."""
        for s in self.sess.ordered():
            if any(m["user"].strip() == topic for m in s["messages"]):
                self._open_session(s["id"])
                return
        self._open_topic_legacy(topic)

    def _toggle_session_pin(self, sid):
        s = self.sess.get(sid)
        if s:
            self.sess.set_pinned(sid, not s["pinned"])
            self._refresh_recent()

    def _rename_session(self, sid):
        s = self.sess.get(sid)
        if s:
            self._ask_text("Rename chat", s["title"], lambda v: (self.sess.rename(sid, v),
                                                                  self._update_title(), self._refresh_recent()))

    def _delete_session(self, sid):
        s, idx = self.sess.remove(sid)
        if s is None:
            return
        storage, old = self.controller.storage, None
        try:                                     # keep the older exchange list in step
            old = storage.load_history()
            new = list(old)
            for m in s["messages"]:
                for i in range(len(new) - 1, -1, -1):
                    if str(new[i].get("user", "")).strip() == m["user"].strip():
                        del new[i]
                        break
            storage.save_history(new)
        except Exception:
            old = None
        if sid == self.session_id:
            self.session_id = None
            self._update_title()
        self._refresh_recent()

        def undo():
            self.sess.restore(s, idx)
            if old is not None:
                try:
                    storage.save_history(old)
                except Exception:
                    pass
            self._refresh_recent()

        self.show_toast(f"Deleted “{s['title'][:30]}”", action=("Undo", undo))

    def _session_menu(self, event, sid):
        s = self.sess.get(sid)
        if not s:
            return
        rows = [("Rename…", None, lambda: self._rename_session(sid), False),
                ("Unpin" if s["pinned"] else "Pin to top", None, lambda: self._toggle_session_pin(sid), False),
                ("Tags…", None, lambda: self._tag_menu(sid), False),
                ("Delete", None, lambda: self._delete_session(sid), False)]
        self._dropdown(None, rows, at=(event.x_root, event.y_root))

    def _tag_menu(self, sid):
        s = self.sess.get(sid)
        if not s:
            return
        have = {t.lower() for t in s["tags"]}
        rows = [(tag, None, lambda x=tag: self._toggle_session_tag(sid, x), tag.lower() in have)
                for tag in self.sess.all_tags()]
        rows.append(("New tag…", None, lambda: self._ask_text(
            "New tag", "", lambda v: self._toggle_session_tag(sid, v.strip().lstrip("#")[:20])), False))
        self._dropdown(None, rows, at=self._pointer())

    def _toggle_session_tag(self, sid, tag):
        if tag:
            self.sess.toggle_tag(sid, tag)
            self._refresh_recent()

    # ---------------------------------------------------------- history list
    def _refresh_recent(self):
        hl = self.history_list
        if hl is None or not hl.winfo_exists():
            return
        for w in hl.winfo_children():
            w.destroy()
        t, q = self.t, self._search_query()

        def section(text):
            tk.Label(hl, text=text, font=self.F(-2, "bold"), fg=t["muted"], bg=t["side"]).pack(
                anchor="w", padx=14, pady=(6, 2))

        if q == "#":
            tags = self.sess.tag_counts()
            section("Tags")
            for tag, n in tags:
                self._result_row(hl, f"#{tag}  ({n})", lambda x=tag: self._set_search("#" + x))
            if not tags:
                tk.Label(hl, text="Right-click a chat to add tags", font=self.F(-1), fg=t["muted"],
                         bg=t["side"]).pack(anchor="w", padx=14, pady=8)
            return
        if q and not q.startswith("#"):
            self._render_global_search(hl, q, section)
            return
        sessions = self.sess.ordered(q)
        pinned = [s for s in sessions if s["pinned"]]
        others = [s for s in sessions if not s["pinned"]][:_ui().MAX_RECENT]
        if not pinned and not others:
            tk.Label(hl, text="No matches" if q else "Your chats will show up here", font=self.F(-1),
                     fg=t["muted"], bg=t["side"]).pack(anchor="w", padx=14, pady=8)
            return
        if pinned:
            section("Pinned")
            for s in pinned:
                self._session_row(hl, s)
            if others:
                section("Recent")
        for s in others:
            self._session_row(hl, s)

    def _set_search(self, text):
        self._search_text = text
        self._search_ph = False
        self.search_entry.delete(0, "end")
        self.search_entry.insert(0, text)
        self.search_entry.config(fg=self.t["txt"])
        self._refresh_recent()

    def _session_row(self, parent, s):
        ui, t = _ui(), self.t
        bg, sid = t["side"], s["id"]
        active = sid == self.session_id and self.mode == "chat"
        pinned = s["pinned"]
        base = t["soft"] if active else bg
        fg = t["accent"] if active else t["muted"]
        rb = ui.RoundBox(parent, bg, base, None, radius=14, padx=4, pady=0)
        rb.pack(fill="x", padx=4, pady=1)
        row = rb.inner
        title = " ".join(s["title"].split())
        short = title if len(title) <= 24 else title[:23].rstrip() + "…"
        if s["tags"]:
            tags = tk.Label(row, text="  ".join("#" + x for x in s["tags"])[:34], anchor="w", font=self.F(-3),
                            fg=t["muted"], bg=base, padx=10)
            tags.pack(side="bottom", fill="x", pady=(0, 4))
        lbl = tk.Label(row, text=short, anchor="w", font=self.F(-1, "bold" if active else "normal"),
                       fg=fg, bg=base, padx=10, pady=5, cursor="hand2")
        lbl.pack(side="left", fill="x", expand=True)
        dl = self.icon_label(row, "close", 8, base, base, padx=6, cursor="hand2")
        dl.pack(side="right")
        pn = self.icon_label(row, "pin", 9, t["accent"] if pinned else base, base, padx=5, cursor="hand2")
        pn.pack(side="right")
        hover = t["soft_hover"] if active else t["hover"]

        def enter():
            rb.set_colors(fill=hover)
            lbl.config(fg=t["txt"])
            dl.config(fg=t["muted"])
            pn.config(fg=t["accent"] if pinned else t["muted"])

        def leave():
            rb.set_colors(fill=base)
            lbl.config(fg=fg)
            dl.config(fg=base)
            pn.config(fg=t["accent"] if pinned else base)

        self._bind_tree(rb, enter, leave)
        dl.bind("<Enter>", lambda e: dl.config(fg=t["danger"]), add="+")
        dl.bind("<Leave>", lambda e: dl.config(fg=t["muted"]), add="+")
        lbl.bind("<Button-1>", lambda e: self._open_session(sid))
        dl.bind("<Button-1>", lambda e: self._delete_session(sid))
        pn.bind("<Button-1>", lambda e: self._toggle_session_pin(sid))
        for seq in ("<Button-3>", "<Button-2>"):
            _bind_rec(rb, seq, lambda e, x=sid: self._session_menu(e, x))
        ui.Tooltip(pn, "Unpin" if pinned else "Pin to top", lambda: self.t)
        ui.Tooltip(lbl, title + "\nRight-click for more", lambda: self.t)

    # --------------------------------------------------------- global search
    def _result_row(self, parent, title, command):
        ui, t = _ui(), self.t
        bg = t["side"]
        rb = ui.RoundBox(parent, bg, bg, None, radius=14, padx=4, pady=0)
        rb.pack(fill="x", padx=4, pady=1)
        flat = " ".join(title.split())
        lbl = tk.Label(rb.inner, text=flat if len(flat) <= 30 else flat[:29].rstrip() + "…", anchor="w",
                       font=self.F(-1), fg=t["muted"], bg=bg, padx=10, pady=5)
        lbl.pack(fill="x")
        self._bind_tree(rb, lambda: (rb.set_colors(fill=t["hover"]), lbl.config(fg=t["txt"])),
                        lambda: (rb.set_colors(fill=bg), lbl.config(fg=t["muted"])), command)

    def _render_global_search(self, hl, q, section):
        t, found = self.t, 0
        chats = self.sess.ordered(q)[:6]
        notes = [n for n in reversed(self.notes) if self._note_matches(n, q)][:5]
        try:
            cards = [c for c in self._cards_load() if q in (c["q"] + " " + c["a"]).lower()]
            cards += [(k, a) for k, a in self._load_deck() if q in (str(k) + " " + str(a)).lower()]
        except Exception:
            cards = []
        snippets = self.snips.search(q)[:5]
        if chats:
            section("Chats")
            for s in chats:
                self._result_row(hl, s["title"], lambda x=s["id"]: self._open_session(x))
        if notes:
            section("Notes")
            for n in notes:
                self._result_row(hl, n["q"] or "Saved answer", lambda: self._open_note_search(q))
        if cards:
            section("Study cards")
            for c in cards[:5]:
                title = c["q"] if isinstance(c, dict) else self._card_question(str(c[0]))
                self._result_row(hl, title, self.open_cards)
        if snippets:
            section("Snippets")
            for sn in snippets:
                self._result_row(hl, sn["name"], lambda c=sn["code"]: self.open_code(c))
        found = len(chats) + len(notes) + len(cards) + len(snippets)
        if not found:
            tk.Label(hl, text="No matches", font=self.F(-1), fg=t["muted"], bg=t["side"]).pack(
                anchor="w", padx=14, pady=8)

    def _open_note_search(self, q):
        self.open_notes()
        self.note_entry.delete(0, "end")
        self.note_entry.insert(0, q)
        self.note_entry.config(fg=self.t["txt"])
        self._note_ph, self._note_filter = False, q.lower()
        self._render_notes()

    # ------------------------------------------------------------ tab badges
    def _badge_for(self, mode):
        today = date.today()
        if mode == "cards":
            try:
                due = sum(1 for c in self._cards_load() if str(c.get("due", "")) <= today.isoformat())
                left = sum(1 for k, _a in self._load_deck() if k not in self.known)
            except Exception:
                return None
            return str(min(due, 99)) if due else ("" if left else None)
        if mode == "practice":
            ch = CHALLENGES[today.toordinal() % len(CHALLENGES)]
            return None if self.practice.get(ch["key"], {}).get("solved") else ""
        if mode == "notes":
            new = len(self.notes) - min(self.notes_seen, len(self.notes))
            return str(min(new, 99)) if new > 0 else None
        return None

    def _place_badge(self, cell, mode):
        if mode == self.mode:
            return
        text, t = self._badge_for(mode), self.t
        if text is None:
            return
        if text:
            badge = tk.Label(cell, text=text, font=self.F(-4, "bold"), fg=t["bg"], bg=t["accent"], padx=3, bd=0)
        else:
            badge = tk.Canvas(cell, width=9, height=9, bg=t["entry"], highlightthickness=0)
            badge.create_oval(1, 1, 8, 8, fill=t["accent"], outline="")
        badge.place(relx=1.0, x=-1, y=1, anchor="ne")
        badge.bind("<Button-1>", lambda e, m=mode: self._goto_mode(m))

    # ----------------------------------------------- daily goal + model chip
    def _goal_state(self):
        today = date.today().isoformat()
        if self.daily.get("date") != today:
            self.daily = {"date": today}
        return self.daily

    def _goal(self, key):
        d = self._goal_state()
        if d.get(key):
            return
        d[key] = True
        self._save_settings()
        if all(d.get(k) for k, _ in GOALS):
            self.show_toast("Daily goal complete. Great work!")
        self._rebuild_sidebar_only()

    def _build_goal_row(self, foot):
        ui, t = _ui(), self.t
        bg = t["side"]
        d = self._goal_state()
        done = [bool(d.get(k)) for k, _ in GOALS]
        box = ui.RoundBox(foot, bg, t["entry"], t["hair"], radius=16, padx=12, pady=8)
        box.pack(fill="x", padx=2, pady=(0, 8))
        top = tk.Frame(box.inner, bg=t["entry"])
        top.pack(fill="x")
        tk.Label(top, text="Daily goal", font=self.F(-2), fg=t["muted"], bg=t["entry"]).pack(side="left")
        tk.Label(top, text=f"{sum(done)} of {len(done)}", font=self.F(-2, "bold"), fg=t["txt"],
                 bg=t["entry"]).pack(side="right")
        bars = tk.Canvas(box.inner, height=6, bg=t["entry"], highlightthickness=0)
        bars.pack(fill="x", pady=(6, 6))

        def draw(_e=None):
            bars.delete("all")
            seg = (bars.winfo_width() - 8) / 3
            for i, ok in enumerate(done):
                x = i * (seg + 4)
                bars.create_rectangle(x, 0, x + seg, 6, fill=t["success"] if ok else t["soft"], outline="")

        bars.bind("<Configure>", draw)
        ui.Tooltip(bars, "\n".join(("✓ " if ok else "○ ") + label for ok, (_k, label) in zip(done, GOALS)),
                   lambda: self.t)
        mrow = tk.Frame(box.inner, bg=t["entry"])
        mrow.pack(fill="x")
        tk.Label(mrow, text="AI model", font=self.F(-2), fg=t["muted"], bg=t["entry"]).pack(side="left")
        name = "Loading…" if self.model_loading else self.model_name
        name = name if len(name) <= 22 else name[:21] + "…"
        chip = tk.Label(mrow, text=name + " ▾", font=self.F(-2, "bold"), fg=t["accent"], bg=t["entry"],
                        cursor="hand2")
        chip.pack(side="right")
        self._model_chip = chip
        chip.bind("<Button-1>", lambda e: self._model_menu(chip))
        ui.Tooltip(chip, "Switch the AI model", lambda: self.t)

    # -------------------------------------------------------------- snippets
    def _code_save(self):
        code = self.code_editor.get("1.0", "end-1c")
        if not code.strip():
            self.show_toast("Nothing to save yet")
            return
        self._ask_text("Save snippet", self.snips.suggest_name(code), lambda v: self._snippet_add(v, code),
                       hint="It will appear under My snippets in the sidebar.")

    def _snippet_add(self, name, code):
        self.snips.add(name, code)
        self.show_toast(f"Saved “{name[:30]}” to My snippets")
        if self.mode == "code":
            self._rebuild_sidebar_only()

    def _build_snippets_section(self, parent):
        t, bg = self.t, self.t["side"]
        tk.Label(parent, text="My snippets", font=self.F(-1, "bold"), fg=t["muted"], bg=bg).pack(
            anchor="w", padx=14, pady=(0, 4))
        items = list(reversed(self.snips.items))
        if not items:
            tk.Label(parent, text="Press Save to keep code here", font=self.F(-1), fg=t["muted"], bg=bg).pack(
                anchor="w", padx=14, pady=4)
            return
        for sn in items[:3]:
            self._snippet_row(parent, sn)
        if len(items) > 3:
            more = self._hover_label(parent, f"Show all ({len(items)})", lambda: None, self.F(-1), t["muted"], bg,
                                     t["hover"], padx=10, pady=5, anchor="w")
            more.pack(fill="x", padx=4)
            more.bind("<Button-1>", lambda e: self._dropdown(None, [
                (x["name"], None, lambda c=x["code"]: (self._code_set(c), self.code_editor.focus_set()), False)
                for x in items], at=(e.x_root, e.y_root)))

    def _snippet_row(self, parent, sn):
        ui, t = _ui(), self.t
        bg = t["side"]
        rb = ui.RoundBox(parent, bg, bg, None, radius=14, padx=4, pady=0)
        rb.pack(fill="x", padx=4, pady=1)
        name = sn["name"]
        lbl = tk.Label(rb.inner, text=name if len(name) <= 26 else name[:25] + "…", anchor="w", font=self.F(-1),
                       fg=t["muted"], bg=bg, padx=10, pady=5)
        lbl.pack(fill="x")
        self._bind_tree(rb, lambda: (rb.set_colors(fill=t["hover"]), lbl.config(fg=t["txt"])),
                        lambda: (rb.set_colors(fill=bg), lbl.config(fg=t["muted"])),
                        lambda c=sn["code"]: (self._code_set(c), self.code_editor.focus_set()))
        for seq in ("<Button-3>", "<Button-2>"):
            _bind_rec(rb, seq, lambda e, x=sn: self._snippet_menu(e, x))
        ui.Tooltip(lbl, "Right-click for more", lambda: self.t)

    def _snippet_menu(self, event, sn):
        rows = [("Rename…", None, lambda: self._ask_text("Rename snippet", sn["name"], lambda v: (
            self.snips.rename(sn, v), self._rebuild_sidebar_only())), False),
                ("Save as file…", None, lambda: self._snippet_to_file(sn), False),
                ("Delete", None, lambda: self._snippet_delete(sn), False)]
        self._dropdown(None, rows, at=(event.x_root, event.y_root))

    def _snippet_delete(self, sn):
        idx = self.snips.remove(sn)
        self._rebuild_sidebar_only()
        self.show_toast(f"Deleted “{sn['name'][:30]}”",
                        action=("Undo", lambda: (self.snips.restore(sn, idx), self._rebuild_sidebar_only())))

    def _snippet_to_file(self, sn):
        path = filedialog.asksaveasfilename(parent=self.root, title="Save snippet", defaultextension=".py",
                                            initialfile=sn["name"].replace(" ", "_")[:30] + ".py",
                                            filetypes=[("Python", "*.py"), ("All files", "*.*")])
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(sn["code"] if sn["code"].endswith("\n") else sn["code"] + "\n")
                self.show_toast(f"Saved {os.path.basename(path)}")
            except OSError as exc:
                self.show_toast(f"Couldn't save: {exc}")

    # ------------------------------------------------------------ note tags
    def _note_matches(self, n, q):
        if not q:
            return True
        words = q.lower().split()
        tags = [t.lower() for t in n.get("tags", [])]
        for w in words:
            if w.startswith("#") and len(w) > 1:
                if not any(w[1:] in t for t in tags):
                    return False
            elif w not in (n["q"] + " " + n["a"] + " " + " ".join(tags)).lower():
                return False
        return True

    def _note_meta(self, n):
        tags = "   " + "  ".join("#" + x for x in n.get("tags", [])) if n.get("tags") else ""
        return n.get("ts", "") + tags

    def _sorted_notes(self, notes):
        mode = self.note_sort
        if mode == "old":
            return list(notes)
        if mode == "az":
            return sorted(notes, key=lambda n: (n["q"] or "~").lower())
        if mode == "tag":
            return sorted(reversed(notes), key=lambda n: (min([x.lower() for x in n.get("tags", [])] or ["~"])))
        return list(reversed(notes))

    def _sort_menu(self, anchor):
        rows = [(label, None, lambda k=key: self._set_note_sort(k), key == self.note_sort) for key, label in SORTS]
        self._dropdown(anchor, rows)

    def _set_note_sort(self, key):
        self.note_sort = key
        label = dict(SORTS)[key]
        self.note_sort_lbl.config(text=f"{label} ▾")
        self._render_notes()

    def _note_tag_menu(self, note):
        have = {x.lower() for x in note.get("tags", [])}
        used = {x for n in self.notes for x in n.get("tags", [])}
        names = PRESET_TAGS + sorted(used - set(PRESET_TAGS), key=str.lower)
        rows = [(tag, None, lambda x=tag: self._toggle_note_tag(note, x), tag.lower() in have) for tag in names]
        rows.append(("New tag…", None, lambda: self._ask_text(
            "New tag", "", lambda v: self._toggle_note_tag(note, v.strip().lstrip("#")[:20])), False))
        self._dropdown(None, rows, at=self._pointer())

    def _toggle_note_tag(self, note, tag):
        if not tag:
            return
        tags = note.setdefault("tags", [])
        match = next((x for x in tags if x.lower() == tag.lower()), None)
        if match:
            tags.remove(match)
        else:
            tags.append(tag)
        self._notes_save()
        self._render_notes()