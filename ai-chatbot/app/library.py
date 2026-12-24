"""Saved conversations (with titles, pins and tags) and saved code snippets."""
import json
import os
import re
import time
import uuid

SESSIONS_PATH = os.path.join("data", "chat_sessions.json")
SNIPPETS_PATH = os.path.join("data", "snippets.json")
PRESET_TAGS = ["Basics", "Loops", "Functions", "Lists", "Classes", "Errors"]

_TITLE_RULES = [
    (r"^(?:can|could|would|will) you (?:please )?(?:explain|describe|teach me|tell me about|help me understand|"
     r"help me with) (?:me )?(.+)", "Explaining {}"),
    (r"^(?:please )?(?:explain|describe) (?:to me )?(.+)", "Explaining {}"),
    (r"^what are (?:the )?(.+)", "What are {}"),
    (r"^what(?:'s| is) (?:an? |the )?(.+)", "What is {}"),
    (r"^how (?:do|can|should|would) (?:i|you|we) (.+)", "How to {}"),
]


def make_title(text):
    """A short readable title from the first question."""
    s = re.sub(r"```.*", "", " ".join(str(text).split()), flags=re.S).strip(" \"'")
    if not s:
        return "Code question"
    s = s.rstrip("?.!: ")
    for pattern, fmt in _TITLE_RULES:
        found = re.match(pattern, s, re.I)
        if found:
            s = fmt.format(found.group(1).strip())
            break
    s = s[:1].upper() + s[1:]
    if len(s) > 48:
        s = (s[:47].rsplit(" ", 1)[0] if " " in s[:47] else s[:47]) + "…"
    return s or "Chat"


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else None
    except (OSError, ValueError):
        return None


def _write(path, data):
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


class SessionStore:
    def __init__(self, path=SESSIONS_PATH):
        self.path = path
        data = _read(path)
        self.existed = data is not None
        self.sessions = [s for s in (data or []) if isinstance(s, dict) and isinstance(s.get("messages"), list)]

    def save(self):
        _write(self.path, self.sessions)

    def get(self, sid):
        return next((s for s in self.sessions if s["id"] == sid), None) if sid else None

    def _new(self, user, now):
        return {"id": uuid.uuid4().hex[:12], "title": make_title(user), "created": now, "updated": now,
                "pinned": False, "tags": [], "messages": []}

    def migrate(self, history, pinned):
        """Turn the old one-question-per-entry history into conversations (one each)."""
        latest = {}
        for entry in history:
            user = str(entry.get("user", "")).strip()
            if user:
                latest.pop(user, None)
                latest[user] = str(entry.get("bot", ""))
        base = time.time() - 60 * len(latest)
        for i, (user, bot) in enumerate(latest.items()):
            s = self._new(user, base + 60 * i)
            s["pinned"] = user in set(pinned)
            s["messages"].append({"user": user, "bot": bot})
            self.sessions.append(s)
        self.save()

    def add_exchange(self, sid, user, bot):
        now = time.time()
        s = self.get(sid)
        if s is None:
            s = self._new(user, now)
            self.sessions.append(s)
        s["messages"].append({"user": user, "bot": bot})
        s["updated"] = now
        self.save()
        return s["id"]

    def drop_last_exchange(self, sid, user):
        s = self.get(sid)
        if s and s["messages"] and s["messages"][-1]["user"].strip() == user.strip():
            s["messages"].pop()
            if not s["messages"]:
                self.sessions.remove(s)
            self.save()

    def rename(self, sid, title):
        s = self.get(sid)
        if s and title.strip():
            s["title"] = title.strip()[:80]
            self.save()

    def set_pinned(self, sid, value):
        s = self.get(sid)
        if s:
            s["pinned"] = bool(value)
            self.save()

    def toggle_tag(self, sid, tag):
        s = self.get(sid)
        if not s:
            return False
        tags = s.setdefault("tags", [])
        match = next((x for x in tags if x.lower() == tag.lower()), None)
        if match:
            tags.remove(match)
        else:
            tags.append(tag)
        self.save()
        return match is None

    def remove(self, sid):
        s = self.get(sid)
        if s is None:
            return None, 0
        idx = self.sessions.index(s)
        self.sessions.remove(s)
        self.save()
        return s, idx

    def restore(self, session, idx):
        self.sessions.insert(min(idx, len(self.sessions)), session)
        self.save()

    def clear(self):
        self.sessions = []
        self.save()

    def all_tags(self):
        used = {t for s in self.sessions for t in s.get("tags", [])}
        return PRESET_TAGS + sorted(used - set(PRESET_TAGS), key=str.lower)

    def tag_counts(self):
        counts = {}
        for s in self.sessions:
            for t in s.get("tags", []):
                counts[t] = counts.get(t, 0) + 1
        return sorted(counts.items(), key=lambda kv: kv[0].lower())

    def search(self, query):
        words = query.split()
        tags = [w[1:].lower() for w in words if w.startswith("#") and len(w) > 1]
        text = " ".join(w for w in words if not w.startswith("#")).lower()
        found = []
        for s in self.sessions:
            have = [t.lower() for t in s.get("tags", [])]
            if tags and not all(any(x in t for t in have) for x in tags):
                continue
            if text:
                hay = s["title"] + " " + " ".join(m["user"] + " " + m["bot"] for m in s["messages"])
                if text not in hay.lower():
                    continue
            found.append(s)
        return found

    def ordered(self, query=""):
        return sorted(self.search(query) if query else self.sessions, key=lambda s: s.get("updated", 0), reverse=True)


class SnippetStore:
    def __init__(self, path=SNIPPETS_PATH):
        self.path = path
        self.items = [x for x in (_read(path) or []) if isinstance(x, dict) and x.get("code")]

    def save(self):
        _write(self.path, self.items)

    @staticmethod
    def suggest_name(code):
        for line in code.splitlines():
            line = line.strip()
            if line.startswith("#") and len(line) > 2:
                return line.lstrip("# ").strip()[:40]
            found = re.match(r"(?:def|class)\s+(\w+)", line)
            if found:
                return found.group(1)
        first = next((ln.strip() for ln in code.splitlines() if ln.strip()), "Snippet")
        return first[:30]

    def add(self, name, code):
        item = {"id": uuid.uuid4().hex[:10], "name": name.strip()[:60] or "Snippet", "code": code,
                "ts": time.strftime("%b %d, %Y")}
        self.items.append(item)
        self.save()
        return item

    def rename(self, item, name):
        if name.strip():
            item["name"] = name.strip()[:60]
            self.save()

    def remove(self, item):
        idx = self.items.index(item)
        self.items.remove(item)
        self.save()
        return idx

    def restore(self, item, idx):
        self.items.insert(min(idx, len(self.items)), item)
        self.save()

    def search(self, query):
        q = query.lower()
        return [x for x in reversed(self.items) if q in x["name"].lower() or q in x["code"].lower()]