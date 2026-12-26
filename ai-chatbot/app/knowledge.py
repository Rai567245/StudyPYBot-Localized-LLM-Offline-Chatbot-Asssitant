"""Finds the learner's own checked material (notes, cards, snippets, lessons, solutions) for a question."""
import math
import re

_STOP = set("a an the is are was were be been to of in on for and or it its this that these those with as at by from "
            "how what why when where which who do does did can could would should will i you my me we our your about "
            "use using used please explain show tell give example python code write make get".split())


def _stem(word):
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text):
    return [_stem(w) for w in re.findall(r"[a-z_][a-z0-9_]*", str(text).lower()) if w not in _STOP and len(w) > 1]


class KnowledgeIndex:
    def __init__(self):
        self.docs, self.idf = [], {}

    def rebuild(self, sources):
        """sources: dicts with kind, title, text and ref (what to open when it is clicked)."""
        self.docs, df = [], {}
        for s in sources:
            title, body = set(tokens(s["title"])), set(tokens(s["text"]))
            if not (title or body):
                continue
            self.docs.append({**s, "title_tokens": title, "vocab": title | body})
            for t in title | body:
                df[t] = df.get(t, 0) + 1
        n = max(1, len(self.docs))
        self.idf = {t: math.log(1 + n / c) for t, c in df.items()}

    def search(self, query, k=3):
        q = set(tokens(query))
        if not q:
            return []
        found, seen = [], set()
        for d in self.docs:
            hit = q & d["vocab"]
            if not hit:
                continue
            in_title = hit & d["title_tokens"]
            if len(hit) < 2 and not in_title:               # one stray word is not enough
                continue
            score = sum(self.idf[t] * (2.0 if t in d["title_tokens"] else 1.0) for t in hit)
            score *= len(hit) / len(q) ** 0.5
            found.append((score, d))
        found.sort(key=lambda x: -x[0])
        out = []
        for score, d in found:
            key = re.sub(r"[^a-z0-9 ]", "", d["title"].lower()).strip()      # same title = same item
            if key in seen or score < 1.2:
                continue
            seen.add(key)
            out.append({"kind": d["kind"], "title": d["title"], "text": d["text"], "ref": d["ref"], "score": score})
            if len(out) == k:
                break
        return out


def reference_text(hits, limit=1100):
    """The text handed to the model as reference material."""
    parts, used = [], 0
    for h in hits:
        part = f"[{h['kind']}] {h['title']}: {' '.join(h['text'].split())[:380]}"
        if used + len(part) > limit:
            break
        parts.append(part)
        used += len(part)
    return "\n".join(parts)