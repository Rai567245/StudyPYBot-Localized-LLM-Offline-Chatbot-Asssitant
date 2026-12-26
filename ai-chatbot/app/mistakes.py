"""A journal of the errors you hit, to spot patterns and suggest practice."""
import json
import os
import re
import time
from datetime import date, timedelta

PATH = os.path.join("data", "mistakes.json")

# Which Practice topic helps most with each kind of error.
PRACTICE_TOPIC = {
    "IndexError": "Lists", "KeyError": "Dictionaries", "TypeError": "Strings", "ValueError": "Strings",
    "AttributeError": "Strings", "NameError": "Loops", "ZeroDivisionError": "Conditions",
    "SyntaxError": "Conditions", "IndentationError": "Conditions", "RecursionError": "Loops",
    "Timeout": "Loops", "EOFError": "Strings",
}


def parse_error(stderr, timed_out=False):
    """(error type, line number or None, short message) from a Python traceback."""
    if timed_out:
        return "Timeout", None, "Ran too long"
    lines = [ln for ln in str(stderr).strip().splitlines() if ln.strip()]
    last = lines[-1] if lines else ""
    found = re.match(r"([A-Za-z_][\w.]*)(?::\s*(.*))?$", last)
    kind = found.group(1).split(".")[-1] if found else "Error"
    nums = re.findall(r'File "<string>", line (\d+)', str(stderr))
    return kind, (int(nums[-1]) if nums else None), ((found.group(2) or "") if found else last)[:120]


class MistakeJournal:
    def __init__(self, path=PATH):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.items = [x for x in data if isinstance(x, dict) and "type" in x] if isinstance(data, list) else []
        except (OSError, ValueError):
            self.items = []

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.items[-300:], f, indent=1)
        except OSError:
            pass

    def add(self, kind, error_type, line=None, message="", topic=None):
        self.items.append({"ts": time.time(), "day": date.today().isoformat(), "kind": kind, "type": error_type,
                           "line": line, "msg": message, "topic": topic or PRACTICE_TOPIC.get(error_type, "Loops")})
        self.items = self.items[-300:]
        self.save()

    def since(self, days):
        cutoff = (date.today() - timedelta(days=days - 1)).isoformat()
        return [x for x in self.items if x["day"] >= cutoff]

    def counts(self, days=30):
        tally = {}
        for x in self.since(days):
            tally[x["type"]] = tally.get(x["type"], 0) + 1
        return sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))

    def topic_of(self, error_type, days=30):
        for x in reversed(self.since(days)):
            if x["type"] == error_type:
                return x["topic"]
        return PRACTICE_TOPIC.get(error_type, "Loops")

    def clear(self):
        self.items = []
        self.save()