"""Builds data/train.jsonl from material you have already checked.

Run from the project folder:   python train/build_dataset.py
Add your own examples to data/extra_train.jsonl, one JSON object per line:
{"question": "What is a tuple?", "answer": "A tuple is ..."}
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai.error_explainer import HINTS
from ai.model_catalog import SYSTEM_INSTRUCTION
from app.practice import CHALLENGES, SOLUTIONS

OUT = os.path.join("data", "train.jsonl")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def pairs():
    kb = read_json(os.path.join("data", "config.json"), {}).get("knowledge_base", {})
    for group in kb.values():
        if isinstance(group, dict):
            for q, a in group.items():
                yield str(q), str(a)
    notes = read_json(os.path.join("data", "notes.json"), [])
    for n in notes.get("notes", []) if isinstance(notes, dict) else notes:
        if isinstance(n, dict):
            yield str(n.get("q", "")), str(n.get("a", ""))
    cards = read_json(os.path.join("data", "my_cards.json"), [])
    for c in cards if isinstance(cards, list) else []:
        if isinstance(c, dict):
            yield str(c.get("q", "")), str(c.get("a", ""))
    for ch in CHALLENGES:
        yield (f"Write a Python function: {ch['task']} Use this signature: {ch['signature']}",
               "Here is one way to write it:\n\n```python\n" + SOLUTIONS[ch["key"]].strip() + "\n```")
    for name, (what, tip) in HINTS.items():
        yield f"What does a {name} mean in Python and how do I fix it?", f"{what} {tip}"
    try:
        with open(os.path.join("data", "extra_train.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    row = json.loads(line)
                    yield str(row["question"]), str(row["answer"])
    except (OSError, ValueError, KeyError):
        pass


def main():
    seen, rows = set(), []
    for q, a in pairs():
        q, a = q.strip(), a.strip()[:1500]
        if len(q) < 3 or len(a) < 10 or q.lower() in seen:
            continue
        seen.add(q.lower())
        rows.append({"messages": [{"role": "system", "content": SYSTEM_INSTRUCTION},
                                  {"role": "user", "content": q}, {"role": "assistant", "content": a}]})
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"Wrote {len(rows)} examples to {OUT}")
    if len(rows) < 100:
        print("That's a small set. It can teach the format and your wording, but not new Python knowledge.\n"
              "Add more checked question and answer pairs to data/extra_train.jsonl for better results.")


if __name__ == "__main__":
    main()