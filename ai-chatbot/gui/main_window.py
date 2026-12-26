"""StudyPYBot GUI - "Aurora Glass" edition (Tkinter).

Drop-in replacement for gui/main_window.py. The public interface is unchanged:
    StudyPYGUI(root, controller)

It only relies on what your controller already exposes:
    controller.get_streaming_response(text)   -> generator of text chunks
    controller.export_history()
    controller.config_path
    controller.storage.load_history()         -> list of {"user": str, "bot": str}
    controller.storage.save_history(list)

Design
    Tkinter cannot blur what is behind a widget, so the glassmorphism look is built
    the way design tools fake it: a soft aurora gradient backdrop, floating frosted
    panels with a soft shadow and a light edge highlight, translucent-looking cards,
    and gradient buttons. This needs Pillow (pip install pillow). Without Pillow the
    app still works and falls back to a flat, clean version of the same layout.

UI preferences, window size and study-card progress are stored in data/ui_settings.json
(config.json is never modified).
"""

import builtins  # noqa: F401  (kept for parity with earlier versions)
import base64
import bisect
import colorsys
import io
import json
import keyword
import os
import queue
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk, font as tkfont, messagebox, filedialog
from ai.error_explainer import explain
from gui.practice_view import PracticeMixin
from gui.visualizer_view import VisualizerMixin
from gui.sidebar_features import SidebarMixin
from gui.extras_view import ExtrasMixin
from gui.insights_view import InsightsMixin
from app.tutor_modes import LEVEL_KEYS, MODE_KEYS, style_text
from app.practice import CHALLENGES as CHALLENGE_SET
from app.followups import FOLLOW_UPS
from ai.model_catalog import all_models, get_model, is_downloaded

try:                                    # optional: enables the full glass effect
    from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageOps, ImageTk
    HAVE_PIL = True
except Exception:                       # pragma: no cover
    HAVE_PIL = False

SETTINGS_PATH = os.path.join("data", "ui_settings.json")
NOTES_PATH = os.path.join("data", "notes.json")
LOGO_PATH = os.path.join("data", "logo.png")      # optional: drop your own logo here to override the badge

# ---- layout -----------------------------------------------------------------
MARGIN = 16                 # gap between window edge and the glass panels
GAP = 14                    # gap between the two panels
PANEL_PAD = 14              # room around a panel for its shadow
PANEL_INSET = 10            # content inset inside a panel
PANEL_RADIUS = 26
SIDEBAR_W = 280
SIDEBAR_COLLAPSED_W = 76
MAX_COLUMN_W = 860          # max width of the chat column / input box
MAX_RECENT = 10
MAX_LOAD = 40
RUN_TIMEOUT = 10
RUN_OUTPUT_LIMIT = 6000
SEARCH_PLACEHOLDER = "Search everything…"

# (badge, title, description, prompt). Prompts hit the knowledge base in config.json.
SUGGESTIONS = [
    ("Py", "What is Python?", "A quick overview of the language", "What is Python?"),
    ("for", "For loops", "Repeat code over a sequence", "How to use a for loop"),
    ("[ ]", "Lists", "Store collections of items", "What is a list?"),
    ("→|", "Indentation", "Why spacing matters in Python", "Explain indentation"),
]

ICONS = {
    "menu": ("\uE700", "☰"), "more": ("\uE712", "⋯"), "add": ("\uE710", "＋"), "history": ("\uE81C", "↺"),
    "export": ("\uE896", "⇩"), "save": ("\uE74E", "⭳"), "theme": ("\uE706", "◐"),
    "settings": ("\uE713", "⚙"), "close": ("\uE711", "✕"), "copy": ("\uE8C8", "⧉"),
    "check": ("\uE73E", "✓"), "down": ("\uE70D", "↓"), "search": ("\uE721", "⌕"),
    "cards": ("\uE82F", "✦"), "chat": ("\uE8BD", "✉"),
    "play": ("\uE768", "▶"), "stop": ("\uE71A", "■"), "refresh": ("\uE72C", "↻"),
    "star": ("\uE734", "☆"), "starfill": ("\uE735", "★"), "pin": ("\uE718", "⚲"),
    "code": ("\uE943", "⌨"), "practice": ("\uE9D5", "☑"), "notes": ("\uE8A5", "▤"),
}

MY_CARDS_PATH = os.path.join("data", "my_cards.json")
REVIEW_DAYS = [0, 1, 3, 7, 14, 30]          # wait after each correct answer in a row
LESSONS = [
    ("Variables", "Store a value and print it.", 'name = "Ada"\nprint("Hi", name)\n# Try: add an age variable'),
    ("Conditions", "Choose what runs with if / else.", 'age = 17\nif age >= 18:\n    print("adult")\nelse:\n    print("minor")\n# Try: add an elif'),
    ("Loops", "Repeat work with for.", 'for i in range(1, 6):\n    print(i * i)\n# Try: print only even squares'),
    ("Lists", "Keep many values in order.", 'pets = ["cat", "dog"]\npets.append("fish")\nprint(pets)\n# Try: sort the list'),
    ("Functions", "Name a block of code and reuse it.", 'def area(w, h):\n    return w * h\n\nprint(area(3, 4))\n# Try: write perimeter(w, h)'),
    ("Dictionaries", "Look values up by key.", 'ages = {"Ana": 20}\nages["Ben"] = 22\nfor k, v in ages.items():\n    print(k, v)\n# Try: find the oldest'),
]
DEFAULT_CODE = 'print("Hello, StudyPYBot!")\n'
EXAMPLES = [
    ("Hello, world", 'print("Hello, world!")\n'),
    ("Loops", 'for i in range(1, 6):\n    print(i, "squared is", i ** 2)\n'),
    ("Lists", 'fruits = ["apple", "banana", "cherry"]\nfruits.append("mango")\nfor f in fruits:\n'
              '    print(f.upper())\nprint(len(fruits), "fruits")\n'),
    ("Functions", 'def greet(name, punctuation="!"):\n    return "Hello, " + name + punctuation\n\n'
                  'print(greet("Python"))\nprint(greet("StudyPYBot", "?"))\n'),
    ("Dictionaries", 'scores = {"ana": 90, "ben": 72}\nscores["cy"] = 85\n'
                     'for name, score in scores.items():\n    print(name, score)\nprint(max(scores, key=scores.get))\n'),
    ("Classes", 'class Dog:\n    def __init__(self, name):\n        self.name = name\n\n'
                '    def bark(self):\n        return self.name + " says woof!"\n\nprint(Dog("Rex").bark())\n'),
]
NOTES_PLACEHOLDER = "Search notes"

# Python logo silhouette (Simple Icons, CC0), rasterised to a 192px alpha mask. "Python" is a trademark
# of the Python Software Foundation; this is used only to label a Python study tool.
PY_MARK_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAMAAAADACAAAAAB3tzPbAAAOlklEQVR42u1de5CU1ZX/nXNvDyPzyAzvxzg4KCBmRJQQXIj4"
    "SCUkmNpAjCkrMZJd1pRxrU2Mm8e6K7puyD4SNVXrYrExvjZrTESjJoaQ0ojBEAoNIrjIM4OAPIanA8PA9L3n7B893dM9jPF7"
    "NN1fV3Frihp6uvs7v3se97zuvYT4g5jUZ36tGzZyeNPwYUMG1dcMrB6QsgyIcydPdHUePXRgf/vuPfvaj7jMh4yKFuPhcb+A"
    "WT0AGjF2wvjxo0c11P75t5/saN/Ttm1z29uHARj4MgMgVgFqW6dNu7Clpuc1gYLQ85MZmv0hyr52cOMfXlh5FMS+jACIPTD2"
    "qlmXNgGAihLR+32hQlVBBgB2LP3xK0WAEHkYoP76pcdVVdLOi4Ya4tJeVV+aAxgqC/lMGHrHdlV1zmu04dOiuvxywJRl+umW"
    "d1SdE40znFddVA9bcvotxr6gmvYaezivG6aVHIHBzL2aFi3KSOuJ60uMwODyTk1rsYYTvbWkCBjnHlSnxRvi9O9KiICMeaUP"
    "/SKxEXyudLbI4MYC+fFpUVUXiyXiO1vBJWIAndUmPu/Rqtp5LC4bnK6pKtGKZnFtngCJ6prbpjWNuvhvXlT1sWzR7SUSIoOn"
    "JSdBXjtvyj52zs44CMR3NFEphIhQ366SU95D00GWmdgajHkrDoK03lcSFhjMyNGvXj6BquxfUhh3xEfXA5FDgyM4xxyeA5Ny"
    "YYjnh3+d6s7+JZ3acidLdNZK49xSsMDivpwRle4JZPLjg5p3YgiRk19FsKShP6FozjLa0+ub8oNCpc6liM4CpmmNQiUAMLT3"
    "1zWFPCd6LY550EEfDE8Ph5ZU1PWqWnsfcLo/TozqcQFOPwdgzur9PdX3j6l4CjYGp18HYPOIbIEWitBYxMr1DC4FgN7lkjF9"
    "QIHWiV4ZL09THR5/nMWbpXm25mmx0fNnaqkD9Fjeh+rdKeG8LNe/VgkqCYCR1v8SsRmpMZz++hxfjgxJSE+iui1vtXW6uBow"
    "1hoA39J4SZa0PnL6fYk+ANTp69cMBAC+Ypn6uOmJCADihtLGT17S9to213xJK4TLIBKxcwFG0NKSSe6WRf5tEcyAqALM5dFf"
    "W25LVtEPPwPgDIAzAMpihVQ1uNNLCQTAxFTRHBD1wQWPKGEAFCdnVWlQqkjGPstKyeKAbgnz7uOaQB0IE3QOLK8OUEw7EsZe"
    "5etNX6nLdFqEA0DEEAHi5UnQHQl2Pw9l7r89x75X6sSrAFwzoCrWMulHR/hU48A+lJLvOuYFMCqBAJBxHgNap140fsSggfG8"
    "fDUmrAwaf++1rg9ZemL/zjdW/P4QOEDymAxQffVD27TkIxMTGzyh/ecG9jx46amNIfbUCfDD588bD8Dl9SfFyQKEHl6d7ccc"
    "8Ij583+2YBP/WcNABjW371X1xejjiMqBx9+jjUHSoh039VncC406q//k6oXDnbBNoJtKlnzdA4sLu8K4MMNg7/nVBU5tYp1s"
    "o+7LT3I+D7hA/Ict+3ouVZjMQTb9mUclzx3mfPrPWX5VmpMe4qTSX/jnvBQs5y06zS9OdCkkfli34OPOnAKAtOH5sc4mn34Q"
    "6w8/oNwXAOv/tlYE/QD75rtylSHOKcCC2enKoB8wcvPEbCaZs/R/eIGvFPpBWrUg63Fzzyt2kQFVCgAYuWZiT2DOPS/Mn+IM"
    "KmdI6pae+eaMv137T1pRKS6D6wZ7ygEw+qUmqSgA5Af19OYwAPiqWxQVNvTzmdiGARi9aoKayqKfaXqLcE6Jv6hSYQwgN+CT"
    "6AFAvuHjlAwGaPAgjjAbkgHA+MgQScYacBIEoCoIBMZfNAplOICPJkWCDgFQfCAQB2TQhzLTD4/plBAbuguA0JBAQiSYCQIY"
    "rCM/mAwvgrEZSqgbFYgcwgwIwCBMrkmECigf3wAljBkcKCHPmNQoBAZhGhKhAoI3d5MwLgrWPUs6uBUMhmBqMiRIsQwGwMyA"
    "+WSPqSAwSXVrMgAYvwRCLnVl4ArEh6FgQsvoRBRbPX6/joVp6nkBHWPGJOOJGa3GJ4EBoPvAgH4h6BZXQssoEAOTkARX1JvV"
    "z7EjGRR4NxBJ9fkgViRCBVTx90Iw+ldDfFByBK0g9jwuCQC8XbTCeJK6W8NUZVsBRmNTAgB4u+4bRmDkttHBQ0PCBHjG6Pry"
    "A/Dm4LXHVdmd940QoS1jTLUyziZffvqP/uVmI8RYPDBUXX/4cDDGlN0IOXPw6pXGw7p/uCpM6y9pajQYo8tMvni7fuYK62HT"
    "sxb6UEuqoAmMEWUmn82DMzYYB+smPYFwjTyKJjCGlk2HVZyyeW32jUfZw7pxzzeEbmwZCYuGIixCGkWPmImxctET3ojAuguf"
    "bwrf+z4MlmrjcUCEou5CPf7WC8+sAowHw33s8SGh6ScMgbVnxRICYobfs2Pvwa5wPPAde7Zt3gnAiCfjcOt/2Ci91/WwtioG"
    "+cbgTy+99Pr24xG/wYp4Mt6NvWeORkjOEmpgOXJZwxtz/NnHXu4CEKkNUFUcmJ0f+JV/bPTRqqPVFrU7VKLt/9Vj940DYEzE"
    "JkZiYwHU3bhBIx4x4HVrtVVBlK48b+ind22EgXgQUwQrJKoAJl/7+XPgI7fuG7biIq3+dvfXnoRRD7LqozlTNaMu/MiVkwEf"
    "JzFLNn0ykvf7m/m7jHoQe4f6ia3nDqsJJ8Nc1zhqeAqAi7VxQsS6rijyc/9XxToQe98we+70UVHNgDLFK42mxeJYWPlVb++8"
    "m9mBxY/423lnAyoaobOJipDTP5m2OBxefu74jvUK4/mr3x4GDy5XdUHRKRbtITng7L3fsV5h3cTFl8GZspZGjsJiT9j5/8Vt"
    "GfrnPtTgTJmr+/vB2BVO7Xn7PBKFdTc93eDL3Bul2AvGjjCJRVX89WEWWPeVB0TKX1jbBcYu5eBKIGbxS9bDuLmLfPnLOoTt"
    "IDRsGxTYlxA6MPEwhGXi6poE9CYoXbyW6d0dwc2Q0vcOshClHquVJNB/ZAeYdUvgAo2Yvf9NHuxv+1ASelsUbYeJCetDpDEe"
    "ftcoS9PtkoTCuOBNNQysC+wFmO5HSED6zbqEFMZfBViwIW0CFqVo1WYS9sPnJaM1xGA1lBVv7wyoxYrnwGBcV++TwAChPW9C"
    "WE33+oAAjC6HwONzmggBEqzuNMogrA4GQGjPRihry5SkdCa8AAJDsTqYM6HY1MnKuHRAIiQI1r0IAUPwRkcgZ0KxBQxgSiKK"
    "gvBYv5EEDKX96wMuZTsBKM5PSmH/F2oABgxWBpzTgwAEIxJS2JefZ7pVoPhtICUgdAGktj4RCiy0bh1lAAhWHQjmUStQeEBS"
    "WY3ok2KQ4YA5slyT0W0QRoLSS7JNfyAsIaow+j1WbOYsAI9ft5tKa92lhzOKywDUvLsElSVDYvY+lyG5x/ws9pXVeiz4cYfV"
    "HADP65ZSJbFAzcnFPYtvzw4OLEQlqbHQU1tNPgBvVj3FFcQCcv/WZxeT0re7qGIMkeefrM/Odw8A4a13VQwLlDrvyM025+zS"
    "91+2vlIY8C9v55pjswBU9Yv7TEUg8Hb1PSbn/+fcUOGdnznBFbCRQ7jjBte7LZ3zgK38rEu+HqjSDZt6GZAfCDj7/KeOGJdw"
    "+YH58rP5ypofyTj7m8vesEn2itQZN++HNn+SC0IxZ96c8QNn4JKpCuLIbvroYwX09zlXwnPnrY/f/mmbOVTiFOnTaDIbd4Ek"
    "BVRhmI8+sLCjkP6+B2MI8atzL7n+6vH9FO840lma73+3TpBoHACw8akftaGvkvYlVD1jzZpvTZ520bghtYXRr08dC/9s114U"
    "0e88uG3tytcdjPj+wRVONTsAoAF9ZpxOOJBWv3VO4OqM8OapPr6PpdItAGAl2Ok2IsSkKieKoXgdxVFgJtJ+G2v6L1Rnbujq"
    "P60SclhfFC/3Pe2ifZ8sUPypC2OFIuwoPN2tAtJ9mh9wegEQaq+QwBxQu3vTaY+q+p56XNzxeOlPPY6uff2sGfYkEqcDoY7V"
    "i9K/eebA1DMAzgA4A6C8o0xdh5mTK4txIJktD/k93aZF6LsrBwBhs3/52iO1F8xsQezCii0H/Z3ffbAdAGo+e9c5pS4NxXfm"
    "vP5pMmCstQYYuixv80akKyxKboUEB2atTZF3znmy+z+9KmZGueQAlG/ekkprT7bBnLj+GGslAfBm1ZMm3ftfu+3BeOXFUgNQ"
    "PFqQ8lP6n7wOQi0FgEibbnLD6B8KInfRt96h3AsnTv99ZEr+cIx8hVLnvoKPK3Xt7n3hQAk4wHg7VsLllNxg/re1lQAAYW0s"
    "JagpvHySNJU7D8lgQwnuI1OsiHHjE3lzUYH/Q9TS3NPIr7Tv/8IfFBQagNAft1OcAsh1BWUG1jmpHqHy+rujpej6sfj3ONdb"
    "+/SUPAeMuW5n9q5gr3NL4poxzu2KcQWr0zXVOTrZ4uGsM+Rla3VpGscM7o/FAv3lQBhr2BgLLMw5c2m9sUS+MfPQfRLDIXW6"
    "ZmbPV41fkqPf6ZpUlMRWFJ4Zf82SdIzmS2+w7Jl1HQPHf2JOTTYcUNHpr5as1cHg+9odKyTI/pMLBrr1a6W7Jh1k8bNYCNSl"
    "RcWlpZf++0saHBLbn2s63uX0kn8uvz4EU9KeNyLzI5Ui1Qmc6r0o9fVIRPimj8uE7PSfuBmlv96JDK6IfJ5C4fT/cWqJ5Sdn"
    "i+q+d1IlDgRxqkfvrC5XftAAFz+tGlmQfFrVPTqhjAlaMsDlz4iqC38pq6S9auejU4Cy7qpmBi75zz2q6lxwmySZS1a23H0e"
    "YMqdHzcMDLnhlx2qKukAjBCfdqqq7zzyqbOKQX4R2MfkgeYrZ81ozoQlxO/xraqqZAD4jS8vfeVI/90nZQAAkBEBaibPvGzy"
    "yB7XDCBkW50UCs3e7Z3e+trvVm4UwECKEX5R0ZRBPYDaCZdMvrBl6IB+33Nk19Z1a9e3eRSNehT12kViyohEXXPLeWPOHtlY"
    "X1OdMuK6jx87sn/Xzm3b2/Z6ADAkWrzQ9/8BxLEnI/9FwLUAAAAASUVORK5CYII="
)

ACCENTS = {                     # name: (dark-theme colour, light-theme colour)
    "White": ("#ffffff", "#1f2937"),
    "Blue": ("#8ab4f8", "#1a73e8"),
    "Green": ("#81c995", "#188038"),
    "Purple": ("#c58af9", "#8430ce"),
    "Orange": ("#fdba74", "#c2570c"),
    "Pink": ("#ff9ccf", "#c2185b"),
}

SYNTAX = {
    "dark": {"kw": "#ff7b72", "str": "#a5d6ff", "com": "#8b949e", "num": "#79c0ff",
             "bi": "#d2a8ff", "fn": "#ffa657"},
    "light": {"kw": "#cf222e", "str": "#0a3069", "com": "#6e7781", "num": "#0550ae",
              "bi": "#8250df", "fn": "#953800"},
}

PY_KEYWORDS = set(keyword.kwlist)
PY_BUILTINS = {"print", "len", "range", "int", "str", "float", "list", "dict", "set", "tuple", "input",
               "open", "sum", "min", "max", "sorted", "enumerate", "zip", "map", "filter", "bool", "type",
               "isinstance", "abs", "round", "reversed", "any", "all", "super", "object", "format"}
PY_LANGS = {"", "python", "py", "python3"}

TOKEN_RE = re.compile(
    r'(?P<comment>#[^\n]*)'
    r'|(?P<string>[rRbBfFuU]{0,2}(?:"""[\s\S]*?(?:"""|\Z)|\'\'\'[\s\S]*?(?:\'\'\'|\Z)'
    r'|"(?:\\.|[^"\\\n])*(?:"|(?=\n)|\Z)|\'(?:\\.|[^\'\\\n])*(?:\'|(?=\n)|\Z)))'
    r'|(?P<number>\b\d[\d_]*(?:\.\d+)?\b)'
    r'|(?P<name>[A-Za-z_]\w*)')

FENCE_RE = re.compile(r"```([\w+-]*)[ \t]*\n?")
INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*\s][^*\n]*?\*)")
BULLET_RE = re.compile(r"^\s*[-*]\s+(.*)$")
NUM_RE = re.compile(r"^\s*(\d{1,2})[.)]\s+(.*)$")
HEAD_RE = re.compile(r"^(#{1,3})\s+(.*)$")
_KEEP = object()


# ============================================================== colour helpers
def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(c):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in c)


def _mix(a, b, k):
    """Blend colour a towards colour b by fraction k (both '#rrggbb')."""
    ca, cb = _rgb(a), _rgb(b)
    return _hex([x + (y - x) * k for x, y in zip(ca, cb)])


def _hue_shift(color, degrees):
    r, g, b = [v / 255 for v in _rgb(color)]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    r, g, b = colorsys.hsv_to_rgb((h + degrees / 360.0) % 1.0, s, v)
    return _hex((r * 255, g * 255, b * 255))


def _lum(h):
    r, g, b = _rgb(h)
    return 0.299 * r + 0.587 * g + 0.114 * b


def build_theme(dark, accent, clean=False):
    d, l = ACCENTS.get(accent, ACCENTS["Blue"])
    acc = d if dark else l
    th = {"accent": acc, "accent2": _hue_shift(acc, 38), "toast_accent": d}
    if dark:
        panel = _mix("#0f1226", acc, 0.05)
        th.update(
            backdrop="#080a1a", bg=panel, side=_mix("#11142b", acc, 0.075),
            txt="#eef0fa", muted="#9aa1c2", danger="#ff8f8a", success="#7fe0a6", warn="#ffd479",
            accent_fg="#0b0e1c", code_fg="#dfe3f5",
            accent_hover=_mix(acc, "#000000", 0.10) if _lum(acc) > 235 else _mix(acc, "#ffffff", 0.22))
        th.update(
            entry=_mix(panel, "#ffffff", 0.055), hover=_mix(panel, "#ffffff", 0.11),
            border=_mix(panel, "#ffffff", 0.15), hair=_mix(panel, "#ffffff", 0.08),
            soft=_mix(panel, acc, 0.26), soft_hover=_mix(panel, acc, 0.36), select=_mix(panel, acc, 0.5),
            toast_bg=_mix(panel, "#ffffff", 0.15), toast_fg="#eef0fa")
        th.update(code_bg=_mix(th["entry"], "#000000", 0.38), code_head=_mix(th["entry"], "#000000", 0.18),
                  code_inline=_mix(th["entry"], "#ffffff", 0.09))
    else:
        panel = _mix("#f8f9ff", acc, 0.03)
        th.update(
            backdrop="#e4eafb", bg=panel, side=_mix("#f1f3fc", acc, 0.05),
            txt="#1b1f33", muted="#5b6283", danger="#d93025", success="#188038", warn="#c26a00",
            accent_fg="#ffffff", accent_hover=_mix(acc, "#000000", 0.14), code_fg="#24292f")
        th.update(
            entry=_mix(panel, "#ffffff", 0.75), hover=_mix(panel, acc, 0.09),
            border=_mix(panel, "#1b2140", 0.14), hair=_mix(panel, "#1b2140", 0.08),
            soft=_mix(panel, acc, 0.16), soft_hover=_mix(panel, acc, 0.24), select=_mix(panel, acc, 0.3),
            toast_bg="#262b45", toast_fg="#ffffff")
        th.update(code_bg=_mix(th["entry"], "#1b2140", 0.045), code_head=_mix(th["entry"], "#1b2140", 0.09),
                  code_inline=_mix(th["entry"], "#1b2140", 0.07))
    if clean:                                   # flat, neutral surfaces: no tinted backdrop, no gradients
        th["accent2"] = acc
        if dark:
            th.update(backdrop="#14161b", bg="#14161b", side="#101216", entry="#1b1e25", hover="#242832",
                      border="#2c313c", hair="#23272f", txt="#ecedf1", muted="#9097a5",
                      toast_bg="#2a2e38", toast_fg="#ecedf1")
            base, k_soft = th["bg"], (0.20, 0.30, 0.45)
            th.update(code_bg=_mix(th["entry"], "#000000", 0.32), code_head=_mix(th["entry"], "#000000", 0.14),
                      code_inline=_mix(th["entry"], "#ffffff", 0.08))
        else:
            th.update(backdrop="#ffffff", bg="#ffffff", side="#f6f7f9", entry="#f4f5f8", hover="#eceef2",
                      border="#dde0e6", hair="#e8eaef", txt="#1a1d24", muted="#5f6673",
                      toast_bg="#262b36", toast_fg="#ffffff")
            base, k_soft = th["bg"], (0.13, 0.20, 0.28)
            th.update(code_bg=_mix(th["entry"], "#1a1d24", 0.045), code_head=_mix(th["entry"], "#1a1d24", 0.09),
                      code_inline=_mix(th["entry"], "#1a1d24", 0.07))
        th.update(soft=_mix(base, acc, k_soft[0]), soft_hover=_mix(base, acc, k_soft[1]),
                  select=_mix(base, acc, k_soft[2]))
    for k, v in SYNTAX["dark" if dark else "light"].items():
        th["syn_" + k] = v
    return th


def _round_pts(x1, y1, x2, y2, r):
    return [x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y1 + r,
            x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1]


# ================================================================ Pillow toolkit
if HAVE_PIL:
    def _aa_rr(size, box, radius, ss=2):
        """Anti-aliased rounded-rectangle mask ('L')."""
        W, H = size
        x1, y1, x2, y2 = box
        m = Image.new("L", (W * ss, H * ss), 0)
        ImageDraw.Draw(m).rounded_rectangle((x1 * ss, y1 * ss, x2 * ss - 1, y2 * ss - 1),
                                            radius=max(radius, 0) * ss, fill=255)
        return m.resize((W, H), Image.LANCZOS) if ss > 1 else m

    def _grad(size, c1, c2, horizontal=False):
        g = Image.linear_gradient("L")
        if horizontal:
            g = g.rotate(90)
        return ImageOps.colorize(g.resize(size, Image.BILINEAR), black=c1, white=c2)

    def _diag(size, c1, c2):
        return Image.blend(_grad(size, c1, c2), _grad(size, c1, c2, True), 0.5)

    def render_backdrop(w, h, dark, accent):
        """Soft aurora: dark/light gradient with big blurred colour orbs (drawn small, scaled up)."""
        sw, sh = max(w // 4, 80), max(h // 4, 80)
        d, l = ACCENTS.get(accent, ACCENTS["Blue"])
        if max(_rgb(d)) - min(_rgb(d)) < 20:
            d = "#8ab4f8"
        if dark:
            c0, c1 = _mix("#060816", d, 0.05), _mix("#120a26", d, 0.08)
            orbs = [(0.06, 0.04, 0.42, d, 0.62), (0.98, 0.97, 0.46, _hue_shift(d, 75), 0.58),
                    (0.84, 0.06, 0.26, _hue_shift(d, -70), 0.34), (0.08, 0.99, 0.30, _hue_shift(d, 150), 0.26)]
        else:
            c0, c1 = "#dfe8fc", "#f6e6fa"
            pale = _mix(d, "#ffffff", 0.2)
            orbs = [(0.06, 0.04, 0.42, pale, 0.65), (0.98, 0.97, 0.46, _hue_shift(pale, 75), 0.6),
                    (0.84, 0.06, 0.26, _hue_shift(pale, -70), 0.4), (0.08, 0.99, 0.30, _hue_shift(pale, 150), 0.35)]
        img = _diag((sw, sh), c0, c1)
        big = max(sw, sh)
        for cx, cy, rr, color, alpha in orbs:
            r = rr * big
            m = Image.new("L", (sw, sh), 0)
            ImageDraw.Draw(m).ellipse((cx * sw - r, cy * sh - r, cx * sw + r, cy * sh + r),
                                      fill=int(255 * alpha))
            m = m.filter(ImageFilter.GaussianBlur(r * 0.55))
            img.paste(Image.new("RGB", (sw, sh), color), (0, 0), m)
        return img.resize((w, h), Image.BICUBIC)

    def render_plate(backdrop, rect, dark, tint, tint2):
        """Frosted panel: backdrop crop + soft shadow + glass fill + light edge highlight."""
        x, y, w, h = rect
        pad, radius = PANEL_PAD, PANEL_RADIUS
        W2, H2 = w + 2 * pad, h + 2 * pad
        region = backdrop.crop((x - pad, y - pad, x - pad + W2, y - pad + H2)).convert("RGB")
        if region.size != (W2, H2):
            region = region.resize((W2, H2))
        blur = region.filter(ImageFilter.GaussianBlur(16))
        outer = _aa_rr((W2, H2), (pad, pad, pad + w, pad + h), radius)
        shadow_a = 0.55 if dark else 0.20
        shadow_rgb = (0, 0, 0) if dark else (45, 55, 110)
        sh = _aa_rr((W2, H2), (pad, pad + 6, pad + w, pad + h + 6), radius, ss=1)
        sh = sh.filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * shadow_a))
        region.paste(Image.new("RGB", (W2, H2), shadow_rgb), (0, 0), sh)
        glass = Image.blend(_grad((W2, H2), tint, tint2), blur, 0.03 if dark else 0.04)
        region.paste(glass, (0, 0), outer)
        inner = _aa_rr((W2, H2), (pad + 1, pad + 1, pad + w - 1, pad + h - 1), radius - 1)
        ring = ImageChops.subtract(outer, inner)
        diag = ImageOps.invert(_diag((W2, H2), "#000000", "#ffffff").convert("L"))
        hi, lo = (0.34, 0.06) if dark else (0.55, 0.10)
        alpha = diag.point(lambda v: int(255 * (lo + (hi - lo) * v / 255)))
        ring_rgb = (255, 255, 255) if dark else (70, 80, 140)
        if not dark:
            alpha = alpha.point(lambda v: int(v * 0.35))
        region.paste(Image.new("RGB", (W2, H2), ring_rgb), (0, 0), ImageChops.multiply(ring, alpha))
        return region

    def pill_image(w, h, c1, c2, ring, bg, gloss=False):
        """Fully rounded (pill) button face on page colour `bg`."""
        mask = _aa_rr((w, h), (0, 0, w, h), h // 2, ss=3)
        img = Image.new("RGB", (w, h), bg)
        img.paste(_grad((w, h), c1, c2, True), (0, 0), mask)
        if gloss:
            g = Image.linear_gradient("L").rotate(180).resize((w, h), Image.BILINEAR)
            g = g.point(lambda v: int(max(0, v - 120) * 0.30))
            img.paste(Image.new("RGB", (w, h), (255, 255, 255)), (0, 0), ImageChops.multiply(g, mask))
        if ring:
            inner = _aa_rr((w, h), (1, 1, w - 1, h - 1), h // 2 - 1, ss=3)
            img.paste(Image.new("RGB", (w, h), ring), (0, 0), ImageChops.subtract(mask, inner))
        return img

    _TILES = {}

    def corner_tiles(r, fill, outline, bg):
        """Four anti-aliased r x r corner images (tl, tr, bl, br) for a rounded box."""
        key = (r, fill, outline, bg)
        if key not in _TILES:
            n = 2 * r
            mask = _aa_rr((n, n), (0, 0, n, n), r, ss=4)
            img = Image.new("RGB", (n, n), bg)
            img.paste(Image.new("RGB", (n, n), fill), (0, 0), mask)
            if outline:
                inner = _aa_rr((n, n), (1, 1, n - 1, n - 1), max(r - 1, 0), ss=4)
                img.paste(Image.new("RGB", (n, n), outline), (0, 0), ImageChops.subtract(mask, inner))
            boxes = ((0, 0, r, r), (r, 0, n, r), (0, r, r, n), (r, r, n, n))
            _TILES[key] = [ImageTk.PhotoImage(img.crop(b)) for b in boxes]
        return _TILES[key]

    def circle_image(size, glow, bg, c1, c2):
        """Gradient disc (optionally with a soft accent glow) on page colour `bg`."""
        S = size + 2 * glow
        img = Image.new("RGB", (S, S), bg)
        if glow:
            m = Image.new("L", (S, S), 0)
            off = glow // 3
            ImageDraw.Draw(m).ellipse((glow, glow + off, glow + size, glow + size + off), fill=150)
            img.paste(Image.new("RGB", (S, S), c1), (0, 0), m.filter(ImageFilter.GaussianBlur(glow * 0.7)))
        ss = 3
        mask = Image.new("L", (S * ss, S * ss), 0)
        ImageDraw.Draw(mask).ellipse((glow * ss, glow * ss, (glow + size) * ss - 1, (glow + size) * ss - 1), fill=255)
        img.paste(_diag((S, S), c1, c2), (0, 0), mask.resize((S, S), Image.LANCZOS))
        return img


# ================================================================== widgets
class RoundBox(tk.Frame):
    """A frame with rounded corners. Put children in `.inner`."""

    def __init__(self, parent, page_bg, fill, outline=None, radius=14, padx=14, pady=10):
        super().__init__(parent, bg=page_bg)
        self.page_bg, self.fill, self.outline, self.radius = page_bg, fill, outline, radius
        self._tiles = ()
        self.cv = tk.Canvas(self, bg=page_bg, highlightthickness=0, bd=0)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)
        self.inner = tk.Frame(self, bg=fill)
        keep = int(radius * 0.3) + 1          # the content frame is a rectangle: stay clear of the corner arcs
        self.inner.pack(fill="both", expand=True, padx=max(padx, keep), pady=max(pady, keep))
        self.cv.bind("<Configure>", lambda e: self._draw())

    def _draw(self):
        cv = self.cv
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 6 or h < 6:
            return
        r = max(min(self.radius, (h - 2) // 2, (w - 2) // 2), 1)
        if not HAVE_PIL or r < 3:
            cv.create_polygon(_round_pts(1, 1, w - 1, h - 1, r), smooth=True, fill=self.fill,
                              outline=self.outline or self.fill)
            return
        f, o = self.fill, self.outline
        # body: three overlapping rectangles, then anti-aliased corner tiles, then 1px edges
        cv.create_rectangle(r, 0, w - r, h, fill=f, outline="")
        cv.create_rectangle(0, r, r, h - r, fill=f, outline="")
        cv.create_rectangle(w - r, r, w, h - r, fill=f, outline="")
        tl, tr, bl, br = corner_tiles(r, f, o, self.page_bg)
        self._tiles = (tl, tr, bl, br)
        cv.create_image(0, 0, anchor="nw", image=tl)
        cv.create_image(w - r, 0, anchor="nw", image=tr)
        cv.create_image(0, h - r, anchor="nw", image=bl)
        cv.create_image(w - r, h - r, anchor="nw", image=br)
        if o:
            cv.create_rectangle(r, 0, w - r, 1, fill=o, outline="")
            cv.create_rectangle(r, h - 1, w - r, h, fill=o, outline="")
            cv.create_rectangle(0, r, 1, h - r, fill=o, outline="")
            cv.create_rectangle(w - 1, r, w, h - r, fill=o, outline="")

    def set_page(self, bg):
        self.page_bg = bg
        self.config(bg=bg)
        self.cv.config(bg=bg)
        self._draw()

    def set_colors(self, fill=None, outline=_KEEP):
        if fill is not None:
            self.fill = fill
            self.inner.config(bg=fill)
            self._recolor(self.inner, fill)
        if outline is not _KEEP:
            self.outline = outline
        self._draw()

    def _recolor(self, widget, bg):
        for c in widget.winfo_children():
            if isinstance(c, RoundBox):
                c.set_page(bg)                 # nested box keeps its own fill
            elif isinstance(c, (tk.Label, tk.Frame, tk.Canvas)):
                try:
                    c.config(bg=bg)
                except tk.TclError:
                    pass
                self._recolor(c, bg)


class GlassPanel(tk.Frame):
    """A panel. In glass mode it floats on a frosted plate; in clean mode it is a flat docked surface.
    Content goes in `.inner`."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.cv = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1)
        self.inner = tk.Frame(self, bg=bg)
        self.pad, self.inset = PANEL_PAD, PANEL_INSET
        self.rect, self._key, self._photo = None, None, None

    def set_rect(self, x, y, w, h):
        self.rect = (x, y, w, h)
        p = self.pad
        self.place(x=x - p, y=y - p, width=w + 2 * p, height=h + 2 * p)
        o = p + self.inset
        self.inner.place(x=o, y=o, width=max(w - 2 * self.inset, 10), height=max(h - 2 * self.inset, 10))

    def paint(self, gui, tint, key, backdrop):
        if key == self._key:
            return
        self._key = key
        t = gui.t
        self.cv.delete("all")
        self.config(bg=tint)
        self.inner.config(bg=tint)
        if gui.clean:
            self.cv.config(bg=tint)
            return
        x, y, w, h = self.rect
        if HAVE_PIL and backdrop is not None:
            img = render_plate(backdrop, self.rect, gui.dark, tint, tint)
            self._photo = ImageTk.PhotoImage(img)
            self.cv.create_image(0, 0, anchor="nw", image=self._photo)
        else:
            self.cv.config(bg=t["backdrop"])
            p = PANEL_PAD
            self.cv.create_polygon(_round_pts(p, p, p + w, p + h, PANEL_RADIUS), smooth=True,
                                   fill=tint, outline=t["border"])


class GlassButton(tk.Canvas):
    """Pill button with a gradient face (primary) or a glass face (ghost); text drawn on the canvas."""

    def __init__(self, parent, gui, text, command, primary=True, height=42, icon=None, fill_x=False,
                 font=None, pad=26):
        super().__init__(parent, bg=parent.cget("bg"), height=height, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.gui, self.text, self.command, self.primary, self.icon_name = gui, text, command, primary, icon
        self.font = font or gui.F(0, "bold")
        self._hover, self._photos = False, {}
        f = tkfont.Font(root=gui.root, font=self.font)
        self._tw = f.measure(text) if text else 0
        self._iw = 18 if icon else 0
        self._gap = 8 if (text and icon) else 0
        if not fill_x:
            self.config(width=self._tw + self._iw + self._gap + 2 * pad)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self.command())

    def _set_hover(self, v):
        self._hover = v
        self._draw()

    def _draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return
        g, t = self.gui, self.gui.t
        self.delete("all")
        if self.primary:
            c1, c2 = ((t["accent_hover"], _mix(t["accent2"], "#ffffff", 0.2)) if self._hover
                      else (t["accent"], t["accent2"]))
            ring, ink = None, t["accent_fg"]
            if g.clean:
                c2 = c1
        else:
            c1 = c2 = t["hover"] if self._hover else t["entry"]
            ring, ink = (t["accent"] if self._hover else t["border"]), t["txt"]
        bg = self.cget("bg")
        if HAVE_PIL:
            key = (w, h, c1, c2, ring, bg)
            photo = self._photos.get(key)
            if photo is None:
                photo = ImageTk.PhotoImage(pill_image(w, h, c1, c2, ring, bg, gloss=self.primary and not g.clean))
                self._photos = {key: photo}
            self.create_image(0, 0, anchor="nw", image=photo)
        else:
            self.create_polygon(_round_pts(1, 1, w - 1, h - 1, h // 2), smooth=True, fill=c1,
                                outline=ring or c1)
        total = self._iw + self._gap + self._tw
        x = (w - total) / 2
        if self.icon_name:
            glyph, fam = g.icon(self.icon_name)
            self.create_text(x + self._iw / 2, h / 2, text=glyph, font=(fam, 12), fill=ink)
            x += self._iw + self._gap
        if self.text:
            self.create_text(x, h / 2, text=self.text, font=self.font, fill=ink, anchor="w")


class Tooltip:
    """Small hover tooltip (full chat titles, icon-only buttons)."""

    blocked = False        # True while a dropdown is open, so tips don't cover it
    current = None

    @classmethod
    def hide_current(cls):
        if cls.current is not None:
            cls.current._hide()

    def __init__(self, widget, text, theme_getter):
        self.widget, self.text, self.theme = widget, text, theme_getter
        self.tip = None
        self.job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._hide()
        self.job = self.widget.after(450, self._show)

    def _show(self):
        if self.tip or not self.text or Tooltip.blocked:
            return
        Tooltip.current = self
        t = self.theme()
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, bg=t["toast_bg"], fg=t["toast_fg"], padx=10, pady=6,
                 bd=0, wraplength=360, justify="left", font=("Segoe UI", 9)).pack()

    def _hide(self, _e=None):
        try:
            if self.job:
                self.widget.after_cancel(self.job)
        except tk.TclError:
            pass
        self.job = None
        if Tooltip.current is self:
            Tooltip.current = None
        if self.tip:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
            self.tip = None


class ScrollFrame(tk.Frame):
    """Vertically scrollable, centred column (used by the Notes view)."""

    def __init__(self, parent, bg, max_w=860, on_width=None):
        super().__init__(parent, bg=bg)
        self.max_w, self.on_width, self.col_w, self._job = max_w, on_width, 700, None
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                 style="Chat.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg, padx=8, pady=12)
        self.win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", self._on_canvas)
        self.body.bind("<Configure>", self._on_body)

    def _on_canvas(self, e):
        cw = max(min(e.width - 24, self.max_w), 200)
        self.canvas.coords(self.win, max((e.width - cw) // 2, 0), 0)
        self.canvas.itemconfigure(self.win, width=cw)
        changed = abs(cw - self.col_w) > 2
        self.col_w = cw
        self._on_body()
        if changed and self.on_width:
            if self._job:
                self.after_cancel(self._job)
            self._job = self.after(150, self.on_width)

    def _on_body(self, _e=None):
        try:
            h = max(self.body.winfo_reqheight(), self.canvas.winfo_height())
            if str(self.canvas.itemcget(self.win, "height")) != str(h):
                self.canvas.itemconfigure(self.win, height=h)
            self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))
        except tk.TclError:
            pass

    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def scroll_to(self, widget):
        self.update_idletasks()
        total = max(self.body.winfo_height(), 1)
        self.canvas.yview_moveto(max(0.0, (widget.winfo_y() - 6) / total))


# ====================================================================== app
class StudyPYGUI(PracticeMixin, VisualizerMixin, SidebarMixin, ExtrasMixin, InsightsMixin):
    def __init__(self, root, controller):
        self.root = root
        self.controller = controller

        s = self._load_settings()
        self.dark = bool(s["dark"])
        self.font_size = int(s["font_size"])
        self.sidebar_open = bool(s["sidebar_open"])
        self.accent = s["accent"] if s["accent"] in ACCENTS else "White"
        self.known = set(s["known_cards"])
        self.surface = s["surface"] if s["surface"] in ("clean", "glass") else "clean"
        self.divider = None
        self.pinned = [str(x) for x in s["pinned"]]
        self.daily = s.get("daily") if isinstance(s.get("daily"), dict) else {}
        self._notes_seen_raw, self.notes_seen = s.get("notes_seen"), 0
        tutor = s.get("tutor") if isinstance(s.get("tutor"), dict) else {}
        self.tutor_mode = tutor.get("mode") if tutor.get("mode") in MODE_KEYS else "explain"
        self.tutor_level = tutor.get("level") if tutor.get("level") in LEVEL_KEYS else "intermediate"
        act = s.get("activity") if isinstance(s.get("activity"), dict) else {}
        self.activity = {str(k): int(v) for k, v in act.items() if isinstance(v, (int, float))}
        self._restored = False
        self.code_buffer = s["code"]
        saved = s.get("practice") if isinstance(s.get("practice"), dict) else {}
        self.practice = {k: {"solved": False, "fails": 0, "hints": 0, "code": "", **v}
                         for k, v in saved.items() if isinstance(v, dict)}
        self.practice_key, self.pr_editor = "reverse", None
        self.focus_min = int(s["focus_min"]) if str(s.get("focus_min", 0)).isdigit() else 0
        self.model_loading, self._menu = False, None
        self.session, self._focus_base, self._chips = {"asked": 0, "solved": 0, "cards": 0}, None, None
        self.lessons_done = [str(x) for x in s.get("lessons") or []]
        today = date.today().isoformat()          # one entry per day the app is opened
        self.days = sorted({str(d) for d in s["days"]} | {today})[-400:]
        self._focus_left, self._focus_job, self._focus_lbl = 0, None, None
        self.quiz_best = [int(x) for x in s["quiz_best"]]
        self.notes = self._notes_load()
        self._init_sidebar_features()
        self._init_insights()
        self._note_filter, self._note_ph, self._note_cards = "", True, {}
        self.study_sub, self.quiz = "cards", None
        self._pal = None
        self._pal_sel, self._pal_shown, self._pal_items = 0, [], []
        self._code_st, self._code_hl_job, self._gutter_n = None, None, 0
        self.notes_list = None

        self.mode = "chat"            # "chat" or "cards"
        self.messages = []
        self.running = False
        self.stop_event = threading.Event()
        self.run_q = None
        self.cur = None
        self.status_kind = "ready"
        self.active_topic = None
        self.msg_texts = []
        self.deck, self.card_i, self.revealed = [], 0, False
        self.sent_history, self._hist_idx, self._hist_draft = [], None, ""
        self._run_confirmed = False
        self._running_code = False
        self._code_n = 0
        self._theme_cache = {}
        self._ls_cache = {}
        self._img_cache = {}
        self._mark = None
        self._icon_photo = None
        self._col_w = 700
        self._poll_job = None
        self._refit_job = None
        self._layout_job = None
        self._toast = None
        self._toast_job = None
        self._settings_win = None
        self._search_text = ""
        self._search_ph = True
        self._down_visible = False
        self._input_shown = True
        self._bd_key, self._bd_img, self._bd_photo = None, None, None
        self._last_size = (0, 0)
        self.history_list = None
        self.side_panel = self.main_panel = None

        fams = set(tkfont.families(self.root))
        self.ui_font = next((f for f in ("Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue",
                                         "Ubuntu", "Arial") if f in fams), "Helvetica")
        self.mono_font = next((f for f in ("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono",
                                           "Courier New") if f in fams), "Courier")
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
        self.model_name = self._read_model_name()
        self._load_prompt_history()

        root.title("StudyPYBot")
        m = re.match(r"^(\d{3,4})x(\d{3,4})$", str(s["size"]))
        root.geometry(f"{m.group(1)}x{m.group(2)}" if m else "1180x780")
        root.minsize(760, 560)

        self.style = ttk.Style(root)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self.backdrop = tk.Canvas(root, highlightthickness=0, bd=0, bg=self.t["backdrop"])
        self.backdrop.place(x=0, y=0, relwidth=1, relheight=1)

        self._build()
        self._bind_shortcuts()
        root.bind("<Configure>", self._on_root_config)
        root.bind_all("<MouseWheel>", self._on_wheel)
        root.bind_all("<Button-4>", self._on_wheel)
        root.bind_all("<Button-5>", self._on_wheel)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.input.focus_set()

    # ------------------------------------------------------------------ helpers
    @property
    def clean(self):
        return self.surface == "clean"

    @property
    def t(self):
        key = (self.dark, self.accent, self.clean)
        if key not in self._theme_cache:
            self._theme_cache[key] = build_theme(*key)
        return self._theme_cache[key]

    def F(self, delta=0, weight="normal"):
        return (self.ui_font, self.font_size + delta, weight)

    def icon(self, name):
        glyph, fallback = ICONS[name]
        return (glyph, self.icon_font) if self.icon_font else (fallback, self.ui_font)

    def icon_label(self, parent, name, size, fg, bg, **kw):
        glyph, fam = self.icon(name)
        return tk.Label(parent, text=glyph, font=(fam, size), fg=fg, bg=bg, **kw)

    def _load_settings(self):
        data = {"dark": True, "font_size": 11, "sidebar_open": True, "accent": "White",
                "known_cards": [], "size": "", "surface": "clean", "accent_ver": 0,
                "pinned": [], "code": DEFAULT_CODE, "quiz_best": [0, 0], "days": [], "lessons": [], "practice": {}, "focus_min": 0}
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                data.update(json.load(f))
        except Exception:
            pass
        if data.get("accent_ver") != 2:          # v2: white is the new default accent
            data["accent"], data["accent_ver"] = "White", 2
        if data["font_size"] not in (10, 11, 13):
            data["font_size"] = 11
        if not isinstance(data["known_cards"], list):
            data["known_cards"] = []
        if not isinstance(data["pinned"], list):
            data["pinned"] = []
        if not isinstance(data["code"], str):
            data["code"] = DEFAULT_CODE
        qb = data["quiz_best"]
        data["quiz_best"] = list(qb) if isinstance(qb, list) and len(qb) == 2 else [0, 0]
        if not isinstance(data["days"], list):
            data["days"] = []
        return data

    def _save_settings(self):
        if getattr(self, "_restored", False):      # a backup was just restored; don't overwrite it
            return
        try:
            os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
            size = ""
            if self.root.state() == "normal":
                size = f"{self.root.winfo_width()}x{self.root.winfo_height()}"
            code = self._code_text()
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                self._practice_stash()
                json.dump({"tutor": {"mode": self.tutor_mode, "level": self.tutor_level},
                           "activity": dict(sorted(self.activity.items())[-140:]), "daily": self.daily, "notes_seen": self.notes_seen, "focus_min": self.focus_min, "practice": self.practice, "lessons": self.lessons_done, "days": self.days, "pinned": self.pinned, "code": code[:20000], "quiz_best": list(self.quiz_best),
                           "dark": self.dark, "font_size": self.font_size,
                           "sidebar_open": self.sidebar_open, "accent": self.accent,
                           "known_cards": sorted(self.known), "size": size,
                           "surface": self.surface, "accent_ver": 2}, f, indent=2)
        except Exception:
            pass

    def _read_model_name(self):
        try:
            return self.controller.model.model_id.split("/")[-1]
        except Exception:
            pass
        try:
            with open(self.controller.config_path, encoding="utf-8") as f:
                return json.load(f)["model_settings"]["name"]
        except Exception:
            return "Local model"

    def _load_prompt_history(self):
        try:
            seen = []
            for e in self.controller.storage.load_history():
                u = str(e.get("user", "")).strip()
                if u:
                    if u in seen:
                        seen.remove(u)
                    seen.append(u)
            self.sent_history = seen[-50:]
        except Exception:
            self.sent_history = []

    def _on_close(self):
        self._save_settings()
        self.stop_event.set()
        self.root.destroy()

    def _inside(self, widget):
        try:
            x, y = widget.winfo_pointerxy()
            c = widget.winfo_containing(x, y)
        except Exception:
            return False
        while c is not None:
            if c is widget:
                return True
            c = c.master
        return False

    def _bind_tree(self, root, enter=None, leave=None, click=None):
        """Bind hover/click on a widget and all its children without enter/leave flicker."""
        def walk(w):
            if enter:
                w.bind("<Enter>", lambda e: enter(), add="+")
            if leave:
                w.bind("<Leave>", lambda e: None if self._inside(root) else leave(), add="+")
            if click:
                w.bind("<Button-1>", lambda e: click(), add="+")
                try:
                    w.config(cursor="hand2")
                except tk.TclError:
                    pass
            for c in w.winfo_children():
                walk(c)
        walk(root)

    def _hover_label(self, parent, text, command, font, fg, bg, hover_bg,
                     padx=10, pady=6, hover_fg=None, anchor="center"):
        lbl = tk.Label(parent, text=text, font=font, fg=fg, bg=bg, padx=padx, pady=pady,
                       cursor="hand2", anchor=anchor)
        lbl.bind("<Enter>", lambda e: lbl.config(bg=hover_bg, fg=hover_fg or fg))
        lbl.bind("<Leave>", lambda e: lbl.config(bg=bg, fg=fg))
        if command:
            lbl.bind("<Button-1>", lambda e: command())
        return lbl

    def _action_btn(self, parent, icon, text, command, bg):
        """Small 'icon + text' button (Copy)."""
        t = self.t
        f = tk.Frame(parent, bg=bg)
        f.icon_lbl = self.icon_label(f, icon, self.font_size - 2, t["muted"], bg)
        f.icon_lbl.pack(side="left", padx=(8, 5), pady=4)
        f.text_lbl = tk.Label(f, text=text, font=self.F(-2), fg=t["muted"], bg=bg)
        f.text_lbl.pack(side="left", padx=(0, 10))

        def paint(color, fg):
            for w in (f, f.icon_lbl, f.text_lbl):
                w.config(bg=color)
            f.icon_lbl.config(fg=fg)
            f.text_lbl.config(fg=fg)

        self._bind_tree(f, lambda: paint(t["hover"], t["txt"]), lambda: paint(bg, t["muted"]), command)
        return f

    def _circle(self, size, glow, bg, c1=None, c2=None):
        """Cached gradient-disc PhotoImage (None without Pillow)."""
        if not HAVE_PIL:
            return None
        t = self.t
        c1, c2 = c1 or t["accent"], c2 or t["accent2"]
        if self.clean:
            c2 = c1
        key = ("circle", size, glow, bg, c1, c2)
        if key not in self._img_cache:
            self._img_cache[key] = ImageTk.PhotoImage(circle_image(size, glow, bg, c1, c2))
        return self._img_cache[key]

    def _mark_mask(self):
        if self._mark is None and HAVE_PIL:
            try:
                self._mark = Image.open(io.BytesIO(base64.b64decode(PY_MARK_B64))).convert("L")
            except Exception:
                self._mark = False
        return self._mark or None

    def _badge_image(self, size, bg):
        """PIL image: accent disc with the Python mark (or data/logo.png when present)."""
        t = self.t
        if os.path.exists(LOGO_PATH):
            try:
                ss = 3
                im = Image.open(LOGO_PATH).convert("RGBA").resize((size * ss, size * ss), Image.LANCZOS)
                disc = Image.new("L", (size * ss, size * ss), 0)
                ImageDraw.Draw(disc).ellipse((0, 0, size * ss - 1, size * ss - 1), fill=255)
                base = Image.new("RGB", (size * ss, size * ss), bg)
                base.paste(im.convert("RGB"), (0, 0), ImageChops.multiply(im.getchannel("A"), disc))
                return base.resize((size, size), Image.LANCZOS)
            except Exception:
                pass
        c2 = t["accent"] if self.clean else t["accent2"]
        img = circle_image(size, 0, bg, t["accent"], c2)
        mark = self._mark_mask()
        if mark is not None:
            m = int(size * 0.58)
            img.paste(Image.new("RGB", (m, m), t["accent_fg"]), ((size - m) // 2, (size - m) // 2),
                      mark.resize((m, m), Image.LANCZOS))
        return img

    def _logo(self, parent, size, bg, glow=False):
        """Round badge with the Python logo ('Py' text when Pillow is missing)."""
        t = self.t
        cv = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        photo = None
        if HAVE_PIL:
            key = ("logo", size, bg, self.dark, self.accent, self.clean)
            if key not in self._img_cache:
                self._img_cache[key] = ImageTk.PhotoImage(self._badge_image(size, bg))
            photo = self._img_cache[key]
        if photo is not None:
            cv.create_image(0, 0, anchor="nw", image=photo)
        else:
            cv.create_oval(1, 1, size - 1, size - 1, fill=t["accent"], outline=t["accent"])
            cv.create_text(size // 2, size // 2, text="Py", fill=t["accent_fg"],
                           font=(self.ui_font, max(int(size * 0.34), 8), "bold"))
        return cv

    def _set_window_icon(self):
        """Use the badge as the window / taskbar icon."""
        if not HAVE_PIL:
            return
        try:
            size = 64
            badge = self._badge_image(size, self.t["bg"]).convert("RGBA")
            disc = Image.new("L", (size * 4, size * 4), 0)
            ImageDraw.Draw(disc).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
            badge.putalpha(disc.resize((size, size), Image.LANCZOS))
            self._icon_photo = ImageTk.PhotoImage(badge)
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    # ------------------------------------------------------------ window layout
    def _root_size(self):
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if w <= 1 or h <= 1:
            m = re.match(r"^(\d+)x(\d+)", self.root.geometry())
            w, h = (int(m.group(1)), int(m.group(2))) if m else (1180, 780)
        return w, h

    def _on_root_config(self, e):
        if e.widget is not self.root:
            return
        size = (e.width, e.height)
        if size == self._last_size:
            return
        self._last_size = size
        if self._layout_job:
            self.root.after_cancel(self._layout_job)
        self._layout_job = self.root.after(90, self._relayout)

    def _relayout(self, force=False):
        """Place the two panels. Clean: docked, flat. Glass: floating on a gradient backdrop."""
        self._layout_job = None
        if self.side_panel is None:
            return
        t = self.t
        W, H = self._root_size()
        if W < 300 or H < 300:
            return
        sw = SIDEBAR_W if self.sidebar_open else SIDEBAR_COLLAPSED_W
        if self.clean:
            self.side_panel.pad, self.side_panel.inset = 0, 8      # breathing room inside the sidebar
            self.main_panel.pad = self.main_panel.inset = 0
            side_rect = (0, 0, sw, H)
            main_rect = (sw + 1, 0, max(W - sw - 1, 240), H)
            if self._bd_key is not None or force:
                self.backdrop.delete("all")
                self._bd_key = None
            self.backdrop.config(bg=t["bg"])
            if self.divider is not None:
                self.divider.place(x=sw, y=0, width=1, height=H)
                self.divider.lift()
        else:
            for p in (self.side_panel, self.main_panel):
                p.pad, p.inset = PANEL_PAD, PANEL_INSET
            side_rect = (MARGIN, MARGIN, sw, H - 2 * MARGIN)
            mx = MARGIN + sw + GAP
            main_rect = (mx, MARGIN, max(W - mx - MARGIN, 240), H - 2 * MARGIN)
            bd_key = (W, H, self.dark, self.accent)
            if HAVE_PIL and (force or self._bd_key != bd_key):
                self._bd_img = render_backdrop(W, H, self.dark, self.accent)
                self._bd_photo = ImageTk.PhotoImage(self._bd_img)
                self.backdrop.delete("all")
                self.backdrop.create_image(0, 0, anchor="nw", image=self._bd_photo)
                self._bd_key = bd_key
            elif not HAVE_PIL:
                self.backdrop.config(bg=t["backdrop"])
        for panel, rect, tint in ((self.side_panel, side_rect, t["side"]),
                                  (self.main_panel, main_rect, t["bg"])):
            panel.set_rect(*rect)
            panel.paint(self, tint, (rect, self._bd_key, tint, self.accent, self.dark, self.surface),
                        self._bd_img)

    # -------------------------------------------------------------------- build
    def _build(self):
        """(Re)build the whole UI. Used at start-up and for theme / font / accent changes."""
        draft = self._get_draft() if hasattr(self, "input") and self.input.winfo_exists() else ""
        self.code_buffer = self._code_text()
        self._practice_stash()
        for name in ("side_panel", "main_panel", "divider"):
            w = getattr(self, name, None)
            if w is not None:
                w.destroy()

        t = self.t
        self.root.configure(bg=t["backdrop"])
        self.backdrop.config(bg=t["backdrop"])
        self._style_scrollbar()
        self._ls_cache, self._img_cache = {}, {}
        body_font = tkfont.Font(root=self.root, family=self.ui_font, size=self.font_size)
        self.char_w = max(body_font.measure("0"), 1)

        self.side_panel = GlassPanel(self.root, t["side"])
        self.main_panel = GlassPanel(self.root, t["bg"])
        self.sidebar, self.main = self.side_panel.inner, self.main_panel.inner
        self.divider = tk.Frame(self.root, bg=t["border"]) if self.clean else None
        self._bd_key = None
        self._relayout(force=True)

        self._build_sidebar()
        self._build_main()

        self.msg_texts = []
        for m in self.messages:
            self._render_message(m)
        self._refresh_empty_state()
        self._refresh_recent()
        self._update_title()
        self._set_window_icon()
        if draft:
            self.input.insert("1.0", draft)
            self._on_input_change()

    def _style_scrollbar(self):
        t = self.t
        name = "Chat.Vertical.TScrollbar"
        self.style.layout(name, [("Vertical.Scrollbar.trough", {
            "sticky": "ns",
            "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        self.style.configure(name, background=t["border"], troughcolor=t["bg"], bordercolor=t["bg"],
                             lightcolor=t["border"], darkcolor=t["border"], gripcount=0, width=8)
        self.style.map(name, background=[("active", t["muted"]), ("pressed", t["muted"])])

    # ------------------------------------------------------------------ sidebar
    def _icon_btn(self, parent, icon, tip, command, bg, size=12, pad=9):
        """Small rounded icon button with hover state and tooltip."""
        t = self.t
        rb = RoundBox(parent, bg, bg, None, radius=12, padx=pad, pady=6)
        ic = self.icon_label(rb.inner, icon, size, t["muted"], bg)
        ic.pack()

        def enter():
            rb.set_colors(fill=t["hover"])
            ic.config(fg=t["txt"])

        def leave():
            rb.set_colors(fill=bg)
            ic.config(fg=t["muted"])

        self._bind_tree(rb, enter, leave, command)
        Tooltip(rb, tip, lambda: self.t)
        Tooltip(ic, tip, lambda: self.t)
        return rb

    def _rail_btn(self, parent, icon, tip, command, active):
        """Icon-only tab button for the collapsed sidebar."""
        t = self.t
        bg = t["side"]
        base = t["soft"] if active else bg
        rb = RoundBox(parent, bg, base, None, radius=16, padx=0, pady=0)
        rb.pack(padx=6, pady=2, fill="x")
        ic = self.icon_label(rb.inner, icon, 13, t["accent"] if active else t["muted"], base, width=3, pady=6)
        ic.pack()
        if not active:
            self._bind_tree(rb, lambda: (rb.set_colors(fill=t["hover"]), ic.config(fg=t["txt"])),
                            lambda: (rb.set_colors(fill=bg), ic.config(fg=t["muted"])), command)
        Tooltip(rb, tip, lambda: self.t)
        Tooltip(ic, tip, lambda: self.t)
        return rb

    def _seg_cell(self, parent, col, icon, label, active, command, pad=0):
        """One segment of the tab switch."""
        t = self.t
        base = t["soft"] if active else t["entry"]
        fg = t["accent"] if active else t["muted"]
        cell = RoundBox(parent, t["entry"], base, None, radius=13, padx=1, pady=7)
        cell.grid(row=0, column=col, sticky="ew")
        row = tk.Frame(cell.inner, bg=base)
        row.pack()
        if icon:
            self.icon_label(row, icon, 11, fg, base).pack(side="left", padx=(0, 7))
        tk.Label(row, text=label, font=self.F(-3 if not icon else -1, "bold"), fg=fg, bg=base,
                 padx=pad).pack(side="left")
        if not active:
            self._bind_tree(cell, lambda: cell.set_colors(fill=t["hover"]),
                            lambda: cell.set_colors(fill=base), command)
        return cell

    def _build_sidebar(self):
        t, sb, open_ = self.t, self.sidebar, self.sidebar_open
        bg = t["side"]
        self.history_list = self.study_box = self.notes_list = self._side_cv = None

        # ---- footer (packed first so the body can expand above it) ----
        foot = tk.Frame(sb, bg=bg)
        foot.pack(side="bottom", fill="x", padx=4, pady=(0, 2))
        tk.Frame(foot, height=1, bg=t["hair"]).pack(fill="x", pady=(0, 10))
        if open_:
            self._build_goal_row(foot)
            prow = tk.Frame(foot, bg=bg)
            prow.pack(fill="x")
            av = tk.Canvas(prow, width=34, height=34, bg=bg, highlightthickness=0)
            photo = self._circle(34, 0, bg, t["soft_hover"], t["soft"])
            if photo is not None:
                av.create_image(0, 0, anchor="nw", image=photo)
            else:
                av.create_oval(1, 1, 33, 33, fill=t["soft"], outline=t["soft"])
            av.create_text(17, 17, text="S", fill=t["accent"], font=(self.ui_font, 12, "bold"))
            av.pack(side="left", padx=(2, 0))
            who = tk.Frame(prow, bg=bg)
            who.pack(side="left", padx=10)
            tk.Label(who, text="Study Guest", font=self.F(0, "bold"), bg=bg, fg=t["txt"]).pack(anchor="w")
            tk.Label(who, text="Offline · View progress", font=self.F(-3), bg=bg, fg=t["muted"]).pack(anchor="w")
            for w in (av, who, *who.winfo_children()):
                w.configure(cursor="hand2")
                w.bind("<Button-1>", lambda e: self.open_progress())
            self._icon_btn(prow, "settings", "Settings", self.open_settings, bg).pack(side="right")
            self._icon_btn(prow, "theme", "Switch theme", self.toggle_theme, bg).pack(side="right")
        else:
            self._icon_btn(foot, "star", "My progress", self.open_progress, bg, pad=15).pack(pady=(0, 2))
            self._icon_btn(foot, "theme", "Switch theme", self.toggle_theme, bg, pad=15).pack(pady=(0, 2))
            self._icon_btn(foot, "settings", "Settings", self.open_settings, bg, pad=15).pack()

        # ---- brand row ----
        top = tk.Frame(sb, bg=bg)
        top.pack(fill="x", padx=4, pady=(2, 12))
        burger = self._icon_btn(top, "menu", "Collapse sidebar" if open_ else "Expand sidebar",
                                self.toggle_sidebar, bg)
        if open_:
            self._logo(top, 32, bg).pack(side="left", padx=(2, 10))
            tk.Label(top, text="StudyPYBot", font=self.F(2, "bold"), fg=t["txt"], bg=bg).pack(side="left")
            burger.pack(side="right")
        else:
            burger.pack()

        # ---- primary action ----
        nb = GlassButton(sb, self, "New chat" if open_ else "", self.new_chat, primary=True, height=42,
                         icon="add", fill_x=True)
        nb.pack(fill="x", padx=4, pady=(0, 12))
        if not open_:
            Tooltip(nb, "New chat (Ctrl+N)", lambda: self.t)

        # ---- tab switch, then the matching body ----
        tabs = [("Chats", "chat", "chat"), ("Study", "cards", "cards"), ("Code", "code", "code"),
                ("Practice", "practice", "practice"),
                ("Notes", "notes", "notes")]
        if open_:
            seg = RoundBox(sb, bg, t["entry"], t["hair"], radius=17, padx=4, pady=4)
            seg.pack(fill="x", padx=4, pady=(0, 14))
            seg.inner.columnconfigure(tuple(range(len(tabs))), weight=1, uniform="seg")
            for i, (label, _icon, mode) in enumerate(tabs):
                cell = self._seg_cell(seg.inner, i, None, label, self.mode == mode, lambda m=mode: self._goto_mode(m))
                self._place_badge(cell, mode)
            body = self._sidebar_scroller(sb, bg)
            {"chat": self._build_chats_body, "cards": self._build_study_body,
             "code": self._build_code_body, "notes": self._build_notes_body,
             "practice": self._build_practice_body, "progress": self._build_progress_body}[self.mode](body)
        else:
            tips = {"chat": "Chats", "cards": "Study", "code": "Playground", "notes": "Notes", "practice": "Practice"}
            for _label, icon, mode in tabs:
                self._rail_btn(sb, icon, tips[mode], lambda m=mode: self._goto_mode(m), self.mode == mode)

    def _build_chats_body(self, parent):
        t = self.t
        bg = t["side"]
        sbx = RoundBox(parent, bg, t["entry"], t["hair"], radius=18, padx=12, pady=7)
        sbx.pack(fill="x", padx=4, pady=(0, 14))
        self.icon_label(sbx.inner, "search", 10, t["muted"], t["entry"]).pack(side="left", padx=(0, 8))
        self.search_entry = tk.Entry(sbx.inner, bg=t["entry"], fg=t["muted"], bd=0, highlightthickness=0,
                                     font=self.F(-1), insertbackground=t["txt"])
        self.search_entry.pack(side="left", fill="x", expand=True)
        if self._search_text:
            self.search_entry.insert(0, self._search_text)
            self.search_entry.config(fg=t["txt"])
            self._search_ph = False
        else:
            self._show_search_placeholder()
        self.search_entry.bind("<FocusIn>", lambda e: (self._search_focus_in(), sbx.set_colors(outline=t["accent"])))
        self.search_entry.bind("<FocusOut>", lambda e: (self._search_focus_out(), sbx.set_colors(outline=t["hair"])))
        self.search_entry.bind("<KeyRelease>", self._search_changed)
        self.search_entry.bind("<Control-k>", lambda e: "break")
        self.search_entry.bind("<Escape>", lambda e: (self._clear_search(), "break")[1])

        self._build_upnext(parent)
        head = tk.Frame(parent, bg=bg)
        head.pack(fill="x", padx=4, pady=(0, 2))
        tk.Label(head, text="History", font=self.F(-1, "bold"), fg=t["muted"], bg=bg).pack(side="left", padx=(10, 0))
        self._icon_btn(head, "export", "Export history to a text file", self.export_history, bg,
                       size=10, pad=7).pack(side="right")
        self._icon_btn(head, "history", "Load all saved chats into the window", self.load_history_to_chat, bg,
                       size=10, pad=7).pack(side="right")
        self.history_list = tk.Frame(parent, bg=bg)
        self.history_list.pack(fill="both", expand=True)

    def toggle_sidebar(self):
        self.sidebar_open = not self.sidebar_open
        self._save_settings()
        self._rebuild_sidebar_only()
        self._relayout()

    # search box helpers
    def _show_search_placeholder(self):
        self.search_entry.delete(0, "end")
        self.search_entry.insert(0, SEARCH_PLACEHOLDER)
        self.search_entry.config(fg=self.t["muted"])
        self._search_ph = True

    def _search_focus_in(self):
        if self._search_ph:
            self.search_entry.delete(0, "end")
            self.search_entry.config(fg=self.t["txt"])
            self._search_ph = False

    def _search_focus_out(self):
        if not self.search_entry.get():
            self._show_search_placeholder()

    def _search_changed(self, _e):
        if not self._search_ph:
            self._search_text = self.search_entry.get()
            self._refresh_recent()

    def _clear_search(self):
        self._search_text = ""
        self._show_search_placeholder()
        self._refresh_recent()
        self.input.focus_set()

    def focus_search(self):
        if self.mode != "chat":
            self._leave_cards()
        if not self.sidebar_open:
            self.toggle_sidebar()
        self.search_entry.focus_set()

    def _search_query(self):
        return "" if self._search_ph else self._search_text.strip().lower()

    # recent chats
    def _refresh_recent_legacy(self):
        hl = self.history_list
        if hl is None or not hl.winfo_exists():
            return
        for w in hl.winfo_children():
            w.destroy()
        t, q = self.t, self._search_query()
        try:
            history = self.controller.storage.load_history()
        except Exception:
            history = []
        seen = []
        for entry in reversed(history):
            topic = str(entry.get("user", "")).strip()
            if topic and topic not in seen:
                seen.append(topic)

        def match(x):
            return not q or q in x.lower()

        pinned = [p for p in self.pinned if p in seen and match(p)]
        others = [x for x in seen if x not in self.pinned and match(x)][:MAX_RECENT]
        if not pinned and not others:
            tk.Label(hl, text="No matches" if q else "Your chats will show up here",
                     font=self.F(-1), fg=t["muted"], bg=t["side"]).pack(anchor="w", padx=14, pady=8)
            return

        def section(text):
            tk.Label(hl, text=text, font=self.F(-2, "bold"), fg=t["muted"], bg=t["side"]).pack(
                anchor="w", padx=14, pady=(6, 2))

        if pinned:
            section("Pinned")
            for x in pinned:
                self._recent_row(hl, x)
            if others:
                section("Recent")
        for x in others:
            self._recent_row(hl, x)

    def toggle_pin(self, topic):
        if topic in self.pinned:
            self.pinned.remove(topic)
        else:
            self.pinned.insert(0, topic)
        self._save_settings()
        self._refresh_recent()

    def _recent_row(self, parent, topic):
        t = self.t
        bg = t["side"]
        active = topic == self.active_topic and self.mode == "chat"
        pinned = topic in self.pinned
        base = t["soft"] if active else bg
        fg = t["accent"] if active else t["muted"]
        rb = RoundBox(parent, bg, base, None, radius=14, padx=4, pady=0)
        rb.pack(fill="x", padx=4, pady=1)
        row = rb.inner
        flat = " ".join(topic.split())
        short = flat if len(flat) <= 24 else flat[:23].rstrip() + "…"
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
        pn.bind("<Enter>", lambda e: pn.config(fg=t["txt"]), add="+")
        pn.bind("<Leave>", lambda e: pn.config(fg=t["accent"] if pinned else t["muted"]), add="+")
        lbl.bind("<Button-1>", lambda e: self.open_topic(topic))
        dl.bind("<Button-1>", lambda e: self.delete_topic(topic))
        pn.bind("<Button-1>", lambda e: self.toggle_pin(topic))
        Tooltip(pn, "Unpin" if pinned else "Pin to top", lambda: self.t)
        if flat != short:
            Tooltip(lbl, flat, lambda: self.t)

    # study tab
    def _build_study_body(self, parent):
        self.study_box = tk.Frame(parent, bg=self.t["side"])
        self.study_box.pack(fill="both", expand=True)
        self._refresh_study()

    def _progress_bar(self, parent, frac, bg, track):
        cv = tk.Canvas(parent, height=8, bg=bg, highlightthickness=0)

        def draw(_e=None):
            cv.delete("all")
            w = cv.winfo_width()
            if w < 12:
                return
            cv.create_line(4, 4, w - 4, 4, width=6, capstyle="round", fill=track)
            if frac > 0:
                cv.create_line(4, 4, max(8, 4 + (w - 8) * frac), 4, width=6, capstyle="round",
                               fill=self.t["accent"])

        cv.bind("<Configure>", draw)
        return cv

    def _refresh_study(self):
        box = getattr(self, "study_box", None)
        if self.mode != "cards" or box is None or not box.winfo_exists():
            return
        for w in box.winfo_children():
            w.destroy()
        t = self.t
        bg = t["side"]
        deck, n = self.deck, len(self.deck)
        learned = sum(1 for k, _ in deck if k in self.known)
        card = RoundBox(box, bg, t["entry"], t["hair"], radius=18, padx=14, pady=12)
        card.pack(fill="x", padx=4, pady=(0, 14))
        ci = card.inner
        tk.Label(ci, text="Progress", font=self.F(-2), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x")
        tk.Label(ci, text=f"{learned} of {n} learned", font=self.F(1, "bold"), fg=t["txt"], bg=t["entry"],
                 anchor="w").pack(fill="x", pady=(2, 8))
        self._progress_bar(ci, learned / n if n else 0, t["entry"], t["border"]).pack(fill="x")
        tk.Label(box, text="Cards", font=self.F(-1, "bold"), fg=t["muted"], bg=bg).pack(
            anchor="w", padx=14, pady=(0, 4))
        for i, (key, _) in enumerate(deck):
            self._study_row(box, i, key)

    def _study_row(self, parent, i, key):
        t = self.t
        bg = t["side"]
        active = i == self.card_i
        base = t["soft"] if active else bg
        rb = RoundBox(parent, bg, base, None, radius=14, padx=4, pady=0)
        rb.pack(fill="x", padx=4, pady=1)
        row = rb.inner
        if key in self.known:
            st = self.icon_label(row, "check", 10, t["success"], base, width=2, padx=6)
        else:
            st = tk.Label(row, text="○", font=self.F(-1), fg=t["muted"], bg=base, width=2, padx=6)
        st.pack(side="left")
        q = self._card_question(key)
        short = q if len(q) <= 27 else q[:26].rstrip() + "…"
        lbl = tk.Label(row, text=short, anchor="w", font=self.F(-1, "bold" if active else "normal"),
                       fg=t["accent"] if active else t["muted"], bg=base, pady=5)
        lbl.pack(side="left", fill="x", expand=True)
        hover = t["soft_hover"] if active else t["hover"]
        fg = t["accent"] if active else t["muted"]
        self._bind_tree(rb, lambda: (rb.set_colors(fill=hover), lbl.config(fg=t["txt"])),
                        lambda: (rb.set_colors(fill=base), lbl.config(fg=fg)),
                        lambda: self.goto_card(i))
        if len(q) > 27:
            Tooltip(lbl, q, lambda: self.t)

    def goto_card(self, i):
        self.card_i, self.revealed = i, False
        self.study_sub = "cards"
        self._update_title()
        self._render_card()

    # --------------------------------------------------------------------- main
    def _build_main(self):
        t = self.t
        bg = t["bg"]
        header = tk.Frame(self.main, bg=bg)
        header.pack(fill="x")
        hin = tk.Frame(header, bg=bg)
        hin.pack(fill="x", padx=18, pady=(14, 8))
        self._hin = hin
        self._title_full = "New chat"
        more = self.icon_label(hin, "more", 15, t["muted"], bg, padx=8, pady=0, cursor="hand2")
        more.bind("<Enter>", lambda e: more.config(fg=t["txt"]))
        more.bind("<Leave>", lambda e: more.config(fg=t["muted"]))
        more.bind("<Button-1>", lambda e: self._header_menu(more))
        more.pack(side="right", padx=(8, 0))
        Tooltip(more, "Learning path, cards, focus timer and more", lambda: self.t)

        self._focus_lbl = tk.Label(hin, font=self.F(-1, "bold"), fg=t["warn"], bg=bg, cursor="hand2")
        self._focus_lbl.bind("<Button-1>", lambda e: self.toggle_focus())
        Tooltip(self._focus_lbl, "Click to stop the focus timer", lambda: self.t)

        pill = RoundBox(hin, bg, t["entry"], t["hair"], radius=18, padx=12, pady=5)
        pill.pack(side="right")
        self._pill = pill
        self.status_dot = tk.Canvas(pill.inner, width=10, height=10, bg=t["entry"], highlightthickness=0)
        self.status_dot.pack(side="left", padx=(0, 7))
        self.status_lbl = tk.Label(pill.inner, text="", font=self.F(-1, "bold"), fg=t["txt"], bg=t["entry"])
        self.status_lbl.pack(side="left")
        self._model_lbl = tk.Label(pill.inner, text="  " + self.model_name, font=self.F(-2), fg=t["muted"],
                                   bg=t["entry"])
        self._model_lbl.pack(side="left")
        self._bind_tree(pill, click=lambda: self._model_menu(pill))
        Tooltip(pill, "Click to switch the AI model", lambda: self.t)
        mode_chip = RoundBox(hin, bg, t["entry"], t["hair"], radius=18, padx=12, pady=5)
        mode_chip.pack(side="right", padx=(0, 8))
        self._mode_lbl = tk.Label(mode_chip.inner, text="", font=self.F(-1, "bold"), fg=t["txt"], bg=t["entry"])
        self._mode_lbl.pack()
        self._mode_chip = mode_chip
        self._bind_tree(mode_chip, click=lambda: self._mode_menu(mode_chip))
        Tooltip(mode_chip, "Tutor mode and level", lambda: self.t)
        self._paint_mode_chip()

        self.title_lbl = tk.Label(hin, text="New chat", font=self.F(3, "bold"), fg=t["txt"], bg=bg, anchor="w")
        self.title_lbl.pack(side="left", fill="x", expand=True)
        self.title_lbl.bind("<Button-1>", lambda e: self._rename_current())
        hin.bind("<Configure>", lambda e: self._fit_title())

        if self.clean:
            tk.Frame(self.main, height=1, bg=t["hair"]).pack(fill="x")
        self._build_input()          # packed to the bottom before the expanding body
        self.body = tk.Frame(self.main, bg=bg)
        self.body.pack(fill="both", expand=True)
        self._build_welcome()
        self._refresh_today()
        self._build_chat_view()
        self.cards_view = tk.Frame(self.body, bg=bg)
        self.cards_scroll = ScrollFrame(self.cards_view, bg, max_w=760)
        self.cards_scroll.pack(fill="both", expand=True)
        self._build_code_view()
        self._build_notes_view()
        self._build_practice_views()
        self.set_status(self.status_kind)
        self._focus_paint()

    def _update_title(self):
        fixed = {"cards": "Quiz" if self.study_sub == "quiz" else "Study cards", "code": "Playground",
                 "notes": "Notes", "practice": "Practice", "progress": "My progress"}
        if self.mode in fixed:
            self._title_full = fixed[self.mode]
            self._fit_title()
            return
        current = self.sess.get(self.session_id) if getattr(self, "sess", None) else None
        if current is not None:
            self._title_full = current["title"]
            self._fit_title()
            return
        first = next((m["text"] for m in self.messages if m["role"] == "user"), "")
        flat = " ".join(first.split())
        self._title_full = "New chat" if not flat else flat[:140]
        self._fit_title()

    def _fit_title(self):
        """Shorten the title to the free space, and drop the model name when the header is narrow."""
        hin = getattr(self, "_hin", None)
        if hin is None or not hin.winfo_exists():
            return
        width = hin.winfo_width()
        narrow = width < 780
        if narrow == self._model_lbl.winfo_ismapped():
            if narrow:
                self._model_lbl.pack_forget()
            else:
                self._model_lbl.pack(side="left")
            self.root.after_idle(self._fit_title)
        right = sum(w.winfo_reqwidth() + 10 for w in hin.winfo_children()
                    if w is not self.title_lbl and w.winfo_ismapped())
        avail = max(120, width - right - 24)
        f, text = tkfont.Font(font=self.F(3, "bold")), self._title_full
        if f.measure(text) > avail:
            while len(text) > 1 and f.measure(text + "…") > avail:
                text = text[:-1]
            text = text.rstrip() + "…"
        self.title_lbl.config(text=text, cursor="hand2" if self.mode == "chat" and getattr(self, "sess", None)
                              and self.sess.get(self.session_id) else "")

    def _close_menu(self):
        menu = getattr(self, "_menu", None)
        if menu is not None:
            for seq, fid in menu.binds:
                self.root.unbind(seq, fid)
            menu.destroy()
        self._menu = None
        Tooltip.blocked = False

    def _dropdown(self, anchor, rows, at=None):
        """Dropdown under `anchor`. rows: (title, subtitle or None, command, is_selected)."""
        self._close_menu()
        Tooltip.hide_current()
        Tooltip.blocked = True
        t = self.t
        win = tk.Toplevel(self.root, bg=t["border"])
        win.overrideredirect(True)
        box = tk.Frame(win, bg=t["entry"])
        box.pack(padx=1, pady=1)
        for k, (title, sub, fn, selected) in enumerate(rows):
            if fn is None:                                   # a section heading, not clickable
                tk.Label(box, text=title, font=self.F(-2, "bold"), fg=t["muted"], bg=t["entry"], anchor="w").pack(
                    fill="x", padx=18, pady=(10 if k else 8, 2))
                continue
            row = tk.Frame(box, bg=t["entry"])
            row.pack(fill="x", padx=6, pady=(6 if k == 0 else 0, 6 if k == len(rows) - 1 else 0))
            head = tk.Frame(row, bg=t["entry"])
            head.pack(fill="x")
            lbl = tk.Label(head, text=title, font=self.F(-1, "bold" if sub else "normal"), fg=t["txt"],
                           bg=t["entry"], anchor="w", width=0 if sub else 24)
            lbl.pack(side="left", padx=(12, 6), pady=(7, 0 if sub else 7))
            parts = [row, head, lbl]
            if selected:
                tick = tk.Label(head, text="✓", font=self.F(-1, "bold"), fg=t["success"], bg=t["entry"])
                tick.pack(side="right", padx=(6, 12))
                parts.append(tick)
            if sub:
                note = tk.Label(row, text=sub, font=self.F(-2), fg=t["muted"], bg=t["entry"], anchor="w",
                                justify="left", wraplength=360)
                note.pack(fill="x", padx=12, pady=(0, 7))
                parts.append(note)

            def paint(color, widgets=parts):
                for w in widgets:
                    w.config(bg=color)

            self._bind_tree(row, lambda p=paint: p(t["hover"]), lambda p=paint: p(t["entry"]),
                            lambda f=fn: (self._close_menu(), self.root.after(10, f)))
        win.update_idletasks()
        if at is not None:
            x, y = at
            x = min(x, win.winfo_screenwidth() - win.winfo_reqwidth() - 8)
            y = min(y, win.winfo_screenheight() - win.winfo_reqheight() - 8)
        else:
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            ax, ay = anchor.winfo_rootx(), anchor.winfo_rooty()
            x = ax + anchor.winfo_width() - w                  # right edges line up
            if x < self.root.winfo_rootx():                    # anchor near the left edge (the sidebar)
                x = ax
            x = min(x, win.winfo_screenwidth() - w - 8)
            below = win.winfo_screenheight() - (ay + anchor.winfo_height() + 8) - 8
            if h > below and ay - 8 > below:                   # not enough room below: open upward
                y = max(8, ay - h - 8)
            else:
                y = ay + anchor.winfo_height() + 8
            y = max(8, min(y, win.winfo_screenheight() - h - 8))
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.binds = []
        self._menu = win

        def arm():                  # after the click that opened the menu is fully handled
            if self._menu is win:
                win.binds = [(seq, self.root.bind(seq, lambda e: self._close_menu(), add="+"))
                             for seq in ("<Button-1>", "<Escape>", "<Configure>")]

        self.root.after(60, arm)

    def _header_menu(self, anchor):
        """Dropdown with the secondary header actions."""
        if self._menu is not None:
            self._close_menu()
            return
        running = bool(self._focus_job)
        items = [("Learning path", self.open_path), ("My cards", self.open_my_cards),
                 ("My progress", self.open_progress),
                 ("Switch AI model", lambda: self._model_menu(self._pill)),
                 ("Stop focus timer" if running else "Start 25-minute focus", self.toggle_focus),
                 ("Keyboard shortcuts", self._shortcuts_sheet),
                 ("Save chat as Markdown", self.save_chat)]
        self._dropdown(anchor, [(label, None, fn, False) for label, fn in items])

    def _model_menu(self, anchor):
        if self._menu is not None:
            self._close_menu()
            return
        current = getattr(self.controller.model, "model_id", None)
        rows = []
        for m in all_models():
            state = "Downloaded" if is_downloaded(m["id"]) else f"Needs a {m['download']} download"
            rows.append((m["name"], f"{m['note']}\n{state}  ·  needs about {m['ram']} of RAM",
                         lambda i=m["id"]: self._switch_model(i), m["id"] == current))
        self._dropdown(anchor, rows)

    def _switch_model(self, model_id):
        spec = get_model(model_id)
        if model_id == getattr(self.controller.model, "model_id", None):
            return
        if self.running or self.model_loading:
            self.show_toast("Wait for the current answer or model to finish first")
            return
        if not is_downloaded(model_id) and not messagebox.askyesno(
                "Switch AI model",
                f"{spec['name']} needs a one-time download of about {spec['download']}.\n\n"
                "You need an internet connection for that. Continue?", parent=self.root):
            return
        self.model_loading = True
        self.set_status("loading")
        self.show_toast(f"Loading {spec['name']}. The app stays usable while it loads.")
        box = {}
        threading.Thread(target=lambda: box.update(res=self.controller.switch_model(model_id)),
                         daemon=True).start()

        def poll():
            if "res" in box:
                self._model_switched(spec, *box["res"])
            else:
                self.root.after(250, poll)

        poll()

    def _model_switched(self, spec, ok, message):
        self.model_loading = False
        self._rebuild_sidebar_only()
        self.model_name = self._read_model_name()
        self._model_lbl.config(text="  " + self.model_name)
        self._fit_title()
        self.set_status("ready")
        if ok:
            self.show_toast(f"Now using {spec['name']}")
        else:
            self.show_toast(f"Couldn't load {spec['name']}. Check your internet for the first download. ({message[:80]})")

    def set_status(self, kind):
        t = self.t
        color, text = {
            "ready": (t["success"], "Ready"),
            "thinking": (t["warn"], "Thinking…"),
            "error": (t["danger"], "Something went wrong"),
            "loading": (t["warn"], "Loading model…"),
        }[kind]
        self.status_kind = kind
        self.status_dot.delete("all")
        self.status_dot.create_oval(1, 1, 9, 9, fill=color, outline=color)
        self.status_lbl.config(text=text)

    # welcome / empty state
    def _build_welcome(self):
        t = self.t
        bg = t["bg"]
        self.welcome = tk.Frame(self.body, bg=bg)
        center = tk.Frame(self.welcome, bg=bg)
        center.place(relx=0.5, rely=0.5, anchor="center")

        self._logo(center, 62, bg).pack(pady=(0, 14))
        tk.Label(center, text="What do you want to learn today?", font=(self.ui_font, 22, "bold"),
                 fg=t["txt"], bg=bg).pack()
        tk.Label(center, text="Ask any Python question, or start with one of these.",
                 font=self.F(0), fg=t["muted"], bg=bg).pack(pady=(5, 20))

        self.today_row = tk.Frame(center, bg=bg)
        self.today_row.pack(fill="x", pady=(0, 6))
        self.today_note = tk.Label(center, text="", font=self.F(-1), fg=t["muted"], bg=bg)
        self.today_note.pack(pady=(0, 14))
        grid = tk.Frame(center, bg=bg)
        grid.pack()
        grid.columnconfigure((0, 1), uniform="chips")
        for i, (badge, title, desc, prompt) in enumerate(SUGGESTIONS):
            self._chip(grid, badge, title, desc, prompt).grid(row=i // 2, column=i % 2, padx=6, pady=6,
                                                             sticky="nsew")

    def _today_card(self, parent, label, title, sub, command):
        t = self.t
        box = RoundBox(parent, t["bg"], t["entry"], t["border"], radius=20, padx=16, pady=12)
        for text, font, color, pady in ((label, self.F(-2), "muted", 0), (title, self.F(0, "bold"), "txt", (3, 0)),
                                        (sub, self.F(-1), "muted", (2, 0))):
            tk.Label(box.inner, text=text, font=font, fg=t[color], bg=t["entry"], anchor="w").pack(
                fill="x", pady=pady)
        self._bind_tree(box,
                        lambda: box.set_colors(fill=t["hover"], outline=t["accent"]),
                        lambda: box.set_colors(fill=t["entry"], outline=t["border"]), command)
        return box

    def _refresh_today(self):
        """Today's plan: what to review, today's challenge and the next lesson."""
        row = self.today_row
        for w in row.winfo_children():
            w.destroy()
        today = date.today().isoformat()
        try:
            left = sum(1 for k, _a in self._load_deck() if k not in self.known)
            due = sum(1 for c in self._cards_load() if str(c.get("due", "")) <= today)
        except Exception:
            left = due = 0
        challenge = CHALLENGE_SET[date.today().toordinal() % len(CHALLENGE_SET)]
        solved = self.practice.get(challenge["key"], {}).get("solved")
        lesson = next((name for name, _a, _c in LESSONS if name not in set(self.lessons_done)), None)
        cards = (
            ("Review", f"{left} card{'s' if left != 1 else ''} to learn" if left else "All cards learned",
             f"{due} of your cards due" if due else "Open study cards", self.open_cards),
            ("Today's challenge", challenge["title"], "Solved today" if solved else challenge["topic"],
             self.open_challenge),
            ("Next lesson", lesson or "All lessons done", "Open learning path" if lesson else "Nice work",
             self.open_path),
        )
        row.columnconfigure((0, 1, 2), uniform="today", weight=1)
        for i, (label, title, sub, fn) in enumerate(cards):
            self._today_card(row, label, title, sub, fn).grid(row=0, column=i, padx=6, sticky="nsew")
        streak, mins = self._streak(), self.focus_min
        note = []
        if streak:
            note.append(f"{streak}-day streak")
        if mins:
            note.append(f"{mins} min focused")
        self.today_note.config(text="  ·  ".join(note))

    def _chip(self, parent, badge, title, desc, prompt):
        t = self.t
        box = RoundBox(parent, t["bg"], t["entry"], t["border"], radius=22, padx=20, pady=14)
        b = RoundBox(box.inner, t["entry"], t["soft"], None, radius=12, padx=11, pady=3)
        b.pack(anchor="w")
        tk.Label(b.inner, text=badge, font=(self.mono_font, self.font_size - 1, "bold"), fg=t["accent"],
                 bg=t["soft"]).pack()
        tk.Label(box.inner, text=title, font=self.F(1, "bold"), bg=t["entry"], fg=t["txt"],
                 anchor="w").pack(fill="x", pady=(12, 0))
        tk.Label(box.inner, text=desc, font=self.F(-1), bg=t["entry"], fg=t["muted"],
                 anchor="w").pack(fill="x", pady=(3, 0), padx=(0, 28))
        self._bind_tree(box,
                        lambda: box.set_colors(fill=t["hover"], outline=t["accent"]),
                        lambda: box.set_colors(fill=t["entry"], outline=t["border"]),
                        lambda: self.send_message(prompt))
        return box

    def _refresh_empty_state(self):
        self._show_view()

    def _show_view(self):
        """Show exactly one view: welcome, chat, study cards / quiz, playground or notes."""
        for w in (self.welcome, self.chat_wrap, self.cards_view, self.code_view, self.notes_view,
                  self.practice_view, self.progress_view):
            w.pack_forget()
        if self.mode != "chat":
            if self._input_shown:
                self.input_area.pack_forget()
                self._input_shown = False
            view = {"cards": self.cards_view, "code": self.code_view, "notes": self.notes_view,
                    "practice": self.practice_view, "progress": self.progress_view}[self.mode]
            view.pack(fill="both", expand=True)
            if self.mode == "cards":
                self.root.focus_set()          # keyboard shortcuts (Space, Enter, 1-4) need focus on the window
                self._render_study()
            elif self.mode == "notes":
                self._render_notes()
            elif self.mode == "practice":
                self._render_practice()
            elif self.mode == "progress":
                self.root.focus_set()
                self._render_progress()
            else:
                self.code_editor.focus_set()
            return
        if not self._input_shown:
            self.input_area.pack(side="bottom", fill="x", before=self.body)
            self._input_shown = True
        if self.messages:
            self.chat_wrap.pack(fill="both", expand=True)
        else:
            self._refresh_today()
            self.welcome.pack(fill="both", expand=True)

    # chat view
    def _build_chat_view(self):
        t = self.t
        self.chat_wrap = tk.Frame(self.body, bg=t["bg"])
        self.canvas = tk.Canvas(self.chat_wrap, bg=t["bg"], highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self.chat_wrap, orient="vertical", command=self.canvas.yview,
                                 style="Chat.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self._on_yscroll)
        self.vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.msgs = tk.Frame(self.canvas, bg=t["bg"], padx=8, pady=14)
        self.msgs_win = self.canvas.create_window((0, 0), window=self.msgs, anchor="nw")
        self.canvas.bind("<Configure>", self._on_canvas_config)
        self.msgs.bind("<Configure>", self._on_msgs_config)

        self.down_btn = tk.Canvas(self.chat_wrap, width=40, height=40, bg=t["bg"], highlightthickness=0,
                                  cursor="hand2")
        self.down_btn.create_oval(2, 2, 38, 38, fill=t["entry"], outline=t["border"])
        glyph, fam = self.icon("down")
        self.down_btn.create_text(20, 20, text=glyph, font=(fam, 11), fill=t["txt"])
        self.down_btn.bind("<Button-1>", lambda e: self._scroll_bottom())
        self._down_visible = False

    def _on_yscroll(self, first, last):
        self.vsb.set(first, last)
        show = float(last) < 0.97
        if show != self._down_visible:
            self._down_visible = show
            if show:
                self.down_btn.place(relx=1.0, rely=1.0, x=-26, y=-12, anchor="se")
                tk.Misc.lift(self.down_btn)
            else:
                self.down_btn.place_forget()

    def _on_canvas_config(self, e):
        cw = max(min(e.width - 24, MAX_COLUMN_W), 200)
        self.canvas.coords(self.msgs_win, max((e.width - cw) // 2, 0), 0)
        self.canvas.itemconfigure(self.msgs_win, width=cw)
        self._col_w = cw
        self._on_msgs_config()
        if self._refit_job:
            self.root.after_cancel(self._refit_job)
        self._refit_job = self.root.after(80, self._refit_all)

    def _on_msgs_config(self, _e=None):
        try:
            h = max(self.msgs.winfo_reqheight(), self.canvas.winfo_height())
            self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))
        except tk.TclError:
            pass

    def _on_wheel(self, e):
        try:
            side = getattr(self, "_side_cv", None)
            if side is not None and side.winfo_exists():
                over = self.root.winfo_containing(e.x_root, e.y_root)
                if over is not None and str(over).startswith(str(self.sidebar)):
                    if side.yview() != (0.0, 1.0):
                        up = getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0
                        side.yview_scroll(-3 if up else 3, "units")
                    return
            if self.mode == "chat":
                area, cv = self.chat_wrap, self.canvas
            elif self.mode == "cards":
                area, cv = self.cards_scroll, self.cards_scroll.canvas
            elif self.mode == "notes":
                area, cv = self.notes_scroll, self.notes_scroll.canvas
            elif self.mode == "progress":
                area, cv = self.progress_scroll, self.progress_scroll.canvas
            else:
                return
            if not area.winfo_ismapped():
                return
            w = self.root.winfo_containing(e.x_root, e.y_root)
            if w is None or not str(w).startswith(str(area)):
                return
            if cv.yview() == (0.0, 1.0):
                return
            if getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0:
                cv.yview_scroll(-3, "units")
            else:
                cv.yview_scroll(3, "units")
        except Exception:
            pass

    def _at_bottom(self):
        return self.canvas.yview()[1] >= 0.97

    def _scroll_bottom(self):
        try:
            self.root.update_idletasks()
            self._on_msgs_config()
            self.canvas.yview_moveto(1.0)
        except tk.TclError:
            pass

    # ------------------------------------------------------------- input area
    def _build_input(self):
        t = self.t
        bg = t["bg"]
        area = tk.Frame(self.main, bg=bg)
        area.pack(side="bottom", fill="x")
        self.input_area = area
        self._input_shown = True
        holder = tk.Frame(area, bg=bg)
        holder.pack(fill="x", padx=24, pady=(6, 8))
        area.bind("<Configure>",
                  lambda e: holder.pack_configure(padx=max(14, (e.width - MAX_COLUMN_W) // 2)))

        self.box = RoundBox(holder, bg, t["entry"], t["border"], radius=28, padx=20, pady=8)
        self.box.pack(fill="x")
        inner = self.box.inner

        self.send_btn = tk.Canvas(inner, width=40, height=40, bg=t["entry"], highlightthickness=0,
                                  cursor="hand2")
        self.send_btn.pack(side="right", padx=(8, 0), anchor="s")
        self.send_btn.bind("<Button-1>", lambda e: self.stop_generation() if self.running
                           else self.send_message())

        self.input = tk.Text(inner, height=1, wrap="word", font=self.F(0), bg=t["entry"], fg=t["txt"],
                             bd=0, highlightthickness=0, insertbackground=t["txt"], padx=0, pady=0,
                             undo=True, selectbackground=t["select"], selectforeground=t["txt"])
        self.input.pack(side="left", fill="x", expand=True, pady=8)

        self.placeholder = tk.Label(self.input, text="Ask StudyPYBot a Python question…",
                                    font=self.F(0), fg=t["muted"], bg=t["entry"], cursor="xterm")
        self.placeholder.place(x=0, y=0)
        self.placeholder.bind("<Button-1>", lambda e: self.input.focus_set())

        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Shift-Return>", lambda e: None)
        self.input.bind("<Escape>", lambda e: (self.stop_generation(), "break")[1])
        self.input.bind("<KeyRelease>", self._on_input_change)
        self.input.bind("<Up>", lambda e: self._hist_nav(-1))
        self.input.bind("<Down>", lambda e: self._hist_nav(1))
        self.input.bind("<<Paste>>", lambda e: self.root.after(15, self._on_input_change))
        self.input.bind("<<Cut>>", lambda e: self.root.after(15, self._on_input_change))
        self.input.bind("<FocusIn>", lambda e: self.box.set_colors(outline=self.t["accent"]))
        self.input.bind("<FocusOut>", lambda e: self.box.set_colors(outline=self.t["border"]))
        self.input.bind("<Control-n>", lambda e: (self.new_chat(), "break")[1])
        self.input.bind("<Control-k>", lambda e: (self.focus_search(), "break")[1])
        self.input.bind("<Control-p>", lambda e: (self.open_palette(), "break")[1])

        tk.Label(holder, text="Enter to send  ·  Shift+Enter for a new line  ·  Up arrow recalls  ·  Ctrl+P for commands",
                 font=self.F(-3), fg=t["muted"], bg=bg).pack(pady=(7, 0))
        self._update_send_btn()

    def _get_draft(self):
        return self.input.get("1.0", "end-1c")

    def _set_draft(self, text):
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        self.input.mark_set("insert", "end")
        self._on_input_change()

    def _on_enter(self, _e):
        if not self.running:
            self.send_message()
        return "break"

    def _hist_nav(self, direction):
        """Up/Down in an empty box walks through earlier questions."""
        h = self.sent_history
        if self.running or not h:
            return None
        if self._hist_idx is None:
            if self._get_draft().strip() or direction > 0:
                return None
            self._hist_draft = ""
            self._hist_idx = len(h)
        idx = max(self._hist_idx + direction, 0)
        if idx >= len(h):
            self._hist_idx = None
            self._set_draft(self._hist_draft)
        else:
            self._hist_idx = idx
            self._set_draft(h[idx])
        return "break"

    def _on_input_change(self, _e=None):
        if self._get_draft():
            self.placeholder.place_forget()
        else:
            self.placeholder.place(x=0, y=0)
        try:
            self.input.update_idletasks()
            r = self.input.count("1.0", "end", "update", "displaylines")
            n = (r[0] if isinstance(r, (tuple, list)) else r) or 1
            self.input.config(height=min(max(n, 1), 6))
        except tk.TclError:
            pass
        self._update_send_btn()

    def _update_send_btn(self):
        t, c = self.t, self.send_btn
        c.delete("all")
        arrow = (20, 11, 29, 21, 23, 21, 23, 29, 17, 29, 17, 21, 11, 21)
        if self.running:
            c.create_oval(2, 2, 38, 38, fill=t["danger"], outline=t["danger"])
            c.create_rectangle(14, 14, 26, 26, fill="#ffffff", outline="")
        elif self._get_draft().strip():
            photo = self._circle(36, 0, t["entry"])
            if photo is not None:
                c.create_image(2, 2, anchor="nw", image=photo)
            else:
                c.create_oval(2, 2, 38, 38, fill=t["accent"], outline=t["accent"])
            c.create_polygon(*arrow, fill=t["accent_fg"], outline="")
        else:
            c.create_oval(2, 2, 38, 38, fill=t["hover"], outline=t["hover"])
            c.create_polygon(*arrow, fill=t["muted"], outline="")

    # ------------------------------------------------------- message rendering
    def _make_text(self, parent, kind):
        t = self.t
        bg = t["soft"] if kind == "user" else t["entry"]
        txt = tk.Text(parent, wrap="word", font=self.F(0), bg=bg, fg=t["txt"], bd=0, highlightthickness=0,
                      relief="flat", padx=0, pady=0, cursor="arrow", height=1, width=20,
                      spacing1=0, spacing2=0 if kind == "user" else 2, spacing3=0,
                      insertwidth=0, takefocus=0, selectbackground=t["select"], selectforeground=t["txt"])
        txt.kind, txt.raw, txt.m = kind, "", None
        fs, ui, mono = self.font_size, self.ui_font, self.mono_font
        txt.tag_configure("bold", font=(ui, fs, "bold"))
        txt.tag_configure("italic", font=(ui, fs, "italic"))
        txt.tag_configure("h1", font=(ui, fs + 4, "bold"), spacing1=4, spacing3=2)
        txt.tag_configure("h2", font=(ui, fs + 2, "bold"), spacing1=4, spacing3=1)
        txt.tag_configure("code", font=(mono, fs - 1), background=t["code_inline"], foreground=t["code_fg"])
        txt.tag_configure("bullet", lmargin1=6, lmargin2=22)
        txt.tag_configure("num", lmargin1=6, lmargin2=30)
        txt.tag_configure("thinking", foreground=t["muted"])
        for tag, kw in (("codeblock", dict(font=(mono, fs - 1), background=t["code_bg"],
                                           foreground=t["code_fg"], lmargin1=14, lmargin2=14, rmargin=14)),
                        ("codehead", dict(font=(ui, fs - 3, "bold"), background=t["code_head"],
                                          foreground=t["muted"], lmargin1=14, lmargin2=14, spacing1=6,
                                          spacing3=4))):
            txt.tag_configure(tag, **kw)
            try:
                txt.tag_configure(tag, lmargincolor=kw["background"], rmargincolor=kw["background"])
            except tk.TclError:
                pass
        for tag in ("kw", "str", "num", "bi", "fn"):
            txt.tag_configure("syn_" + tag, foreground=t["syn_" + tag])
        txt.tag_configure("syn_com", foreground=t["syn_com"], font=(mono, fs - 1, "italic"))
        txt.tag_raise("sel")
        txt.bind("<Button-1>", lambda e: txt.focus_set())
        return txt

    def _render(self, txt, raw, final):
        """Render lightweight markdown into a Text widget."""
        txt.config(state="normal")
        txt.delete("1.0", "end")
        txt.raw = raw
        inside, lang, after_code = False, "", False
        for i, tok in enumerate(FENCE_RE.split(raw)):
            if i % 2 == 1:
                inside = not inside
                if inside:
                    lang = tok
                continue
            if inside:
                self._insert_code(txt, tok.strip("\n"), lang, final)
                after_code = True
            else:
                self._insert_inline(txt, tok.lstrip("\n") if after_code else tok)
                after_code = False
        while (txt.index("end-1c") != "1.0" and txt.get("end-2c", "end-1c") == "\n"
               and "codeblock" not in txt.tag_names("end-2c")):
            txt.delete("end-2c", "end-1c")
        txt.config(state="disabled")

    def _insert_inline(self, txt, text):
        lines = text.split("\n")
        for li, line in enumerate(lines):
            base = ()
            hm, nm, bm = HEAD_RE.match(line), NUM_RE.match(line), BULLET_RE.match(line)
            if hm:
                base, line = ("h1" if len(hm.group(1)) == 1 else "h2",), hm.group(2)
            elif bm:
                txt.insert("end", "•  ", "bullet")
                base, line = ("bullet",), bm.group(1)
            elif nm:
                txt.insert("end", nm.group(1) + ".  ", "num")
                base, line = ("num",), nm.group(2)
            for part in INLINE_RE.split(line):
                if not part:
                    continue
                if part.startswith("**") and part.endswith("**") and len(part) > 4:
                    txt.insert("end", part[2:-2], base + ("bold",))
                elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                    txt.insert("end", "\u00a0" + part[1:-1] + "\u00a0", base + ("code",))
                elif part.startswith("*") and part.endswith("*") and len(part) > 2:
                    txt.insert("end", part[1:-1], base + ("italic",))
                else:
                    txt.insert("end", part, base)
            if li < len(lines) - 1:
                txt.insert("end", "\n", base)

    def _insert_code(self, txt, code, lang, final):
        t = self.t
        is_py = lang.lower() in PY_LANGS
        if txt.index("end-1c") != "1.0" and txt.get("end-2c", "end-1c") != "\n":
            txt.insert("end", "\n")
        txt.insert("end", ((lang or "python") if is_py else lang) + "      ", "codehead")
        if final:
            self._code_n += 1
            n = self._code_n
            self._clickable_tag(txt, f"copy{n}", "Copy code", t["muted"], t["txt"],
                                lambda w=txt, g=f"copy{n}", c=code: self._copy_code(w, g, c))
            if is_py and txt.m is not None and code.strip():
                txt.insert("end", "     ", "codehead")
                self._clickable_tag(txt, f"run{n}", "Run", t["accent"], t["accent_hover"],
                                    lambda w=txt, c=code: self._run_code(w, c))
                txt.insert("end", "     ", "codehead")
                self._clickable_tag(txt, f"edit{n}", "Edit", t["muted"], t["txt"],
                                    lambda c=code: self.open_code(c))
                txt.insert("end", "     ", "codehead")
                self._clickable_tag(txt, f"viz{n}", "Visualize", t["muted"], t["txt"],
                                    lambda c=code: self._visualize_code(c))
                txt.insert("end", "     ", "codehead")
                self._clickable_tag(txt, f"save{n}", "Save", t["muted"], t["txt"],
                                    lambda c=code: self._save_chat_code(c))
        txt.insert("end", "\n", "codehead")
        start = txt.index("end-1c")
        txt.insert("end", code + "\n", "codeblock")
        if is_py:
            self._highlight(txt, start, code)

    def _clickable_tag(self, txt, tag, label, color, hover, command):
        txt.tag_configure(tag, foreground=color)
        txt.insert("end", label, ("codehead", tag))
        txt.tag_bind(tag, "<Enter>", lambda e: (txt.config(cursor="hand2"), txt.tag_configure(tag, foreground=hover)))
        txt.tag_bind(tag, "<Leave>", lambda e: (txt.config(cursor="arrow"), txt.tag_configure(tag, foreground=color)))
        txt.tag_bind(tag, "<Button-1>", lambda e: command())

    def _highlight(self, txt, start, code):
        prev = None
        for m in TOKEN_RE.finditer(code):
            kind, tag = m.lastgroup, None
            if kind == "comment":
                tag, prev = "syn_com", None
            elif kind == "string":
                tag, prev = "syn_str", None
            elif kind == "number":
                tag, prev = "syn_num", None
            else:
                w = m.group()
                if w in PY_KEYWORDS:
                    tag = "syn_kw"
                elif prev in ("def", "class"):
                    tag = "syn_fn"
                elif w in PY_BUILTINS:
                    tag = "syn_bi"
                prev = w if w in ("def", "class") else None
            if tag:
                txt.tag_add(tag, f"{start}+{m.start()}c", f"{start}+{m.end()}c")

    def _copy_code(self, txt, tag, code):
        self.root.clipboard_clear()
        self.root.clipboard_append(code)

        def swap(label):
            r = txt.tag_ranges(tag)
            if not r:
                return
            txt.config(state="normal")
            start = str(r[0])
            txt.delete(r[0], r[1])
            txt.insert(start, label, ("codehead", tag))
            txt.config(state="disabled")

        swap("Copied")
        self.root.after(1300, lambda: txt.winfo_exists() and swap("Copy code"))

    # --- running code blocks -------------------------------------------------
    def _run_code(self, txt, code):
        m = txt.m
        if m is None:
            return
        if self._running_code:
            self.show_toast("Another snippet is still running")
            return
        if not self._run_confirmed:
            ok = messagebox.askokcancel(
                "Run code",
                "This runs the snippet on your computer in a separate Python process "
                f"(stops after {RUN_TIMEOUT} seconds).\n\nOnly run code you understand. "
                "Language-model output can be wrong or unsafe.",
                parent=self.root)
            if not ok:
                return
            self._run_confirmed = True
        self._running_code = True
        self._set_output(m, running=True)
        result = {}

        def work():
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    p = subprocess.run([sys.executable, "-X", "utf8", "-I", "-c", code],
                                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                                       timeout=RUN_TIMEOUT, cwd=tmp, stdin=subprocess.DEVNULL,
                                       creationflags=flags)
                    result.update(out=p.stdout, err=p.stderr, rc=p.returncode)
            except subprocess.TimeoutExpired as exc:
                def txt_of(v):
                    return v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")
                result.update(out=txt_of(exc.stdout), err=txt_of(exc.stderr), timeout=True)
            except Exception as exc:
                result.update(out="", err=str(exc), rc=-1)
            result["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self._poll_run(result, m)

    def _poll_run(self, result, m):
        if not result.get("done"):
            self.root.after(100, lambda: self._poll_run(result, m))
            return
        self._running_code = False
        try:
            if m.get("out") is None or not m["out"].winfo_exists():
                return
        except tk.TclError:
            return
        err = result.get("err", "")
        if result.get("timeout"):
            err = (err + "\n" if err else "") + f"Stopped after {RUN_TIMEOUT} seconds."
        elif result.get("rc") not in (0, None) and not err:
            err = f"Exited with code {result['rc']}."
        self._set_output(m, stdout=result.get("out", ""), stderr=err)

    def _output_panel(self, m):
        t = self.t
        fr = m.get("out")
        if fr is None or not fr.winfo_exists():
            fr = tk.Frame(m["col"], bg=t["code_bg"])
            fr.pack(anchor="w", fill="x", pady=(10, 0), before=m["foot"])
            m["out"] = fr
        for w in fr.winfo_children():
            w.destroy()
        head = tk.Frame(fr, bg=t["code_head"])
        head.pack(fill="x")
        tk.Label(head, text="Output", font=self.F(-3, "bold"), fg=t["muted"], bg=t["code_head"],
                 padx=14, pady=6).pack(side="left")
        x = self.icon_label(head, "close", 8, t["muted"], t["code_head"], padx=12, cursor="hand2")
        x.pack(side="right")
        x.bind("<Enter>", lambda e: x.config(fg=t["danger"]))
        x.bind("<Leave>", lambda e: x.config(fg=t["muted"]))
        x.bind("<Button-1>", lambda e: self._close_output(m))
        body = tk.Text(fr, wrap="word", font=(self.mono_font, self.font_size - 1), bg=t["code_bg"],
                       fg=t["code_fg"], bd=0, highlightthickness=0, padx=14, pady=10, height=1, width=20,
                       cursor="arrow", insertwidth=0, takefocus=0, selectbackground=t["select"],
                       selectforeground=t["txt"])
        body.kind, body.raw, body.m = "out", "", None
        body.tag_configure("err", foreground=t["danger"])
        body.tag_configure("dim", foreground=t["muted"])
        body.bind("<Button-1>", lambda e: body.focus_set())
        body.pack(fill="x")
        self.msg_texts.append(body)
        return body

    def _set_output(self, m, stdout="", stderr="", running=False):
        stick = self._at_bottom()
        body = self._output_panel(m)
        body.config(state="normal")
        if running:
            body.insert("end", "Running…", "dim")
        else:
            out = stdout if len(stdout) <= RUN_OUTPUT_LIMIT else stdout[:RUN_OUTPUT_LIMIT] + "\n… output truncated"
            err = stderr if len(stderr) <= RUN_OUTPUT_LIMIT else stderr[-RUN_OUTPUT_LIMIT:]
            if out.strip():
                body.insert("end", out.rstrip("\n"))
            if err.strip():
                if out.strip():
                    body.insert("end", "\n")
                body.insert("end", err.rstrip("\n"), "err")
            if not out.strip() and not err.strip():
                body.insert("end", "(no output)", "dim")
        body.config(state="disabled")
        self._fit(body)
        if stick:
            self._scroll_bottom()

    def _close_output(self, m):
        fr = m.get("out")
        if fr is not None:
            try:
                fr.destroy()
            except tk.TclError:
                pass
        m["out"] = None

    # --- sizing --------------------------------------------------------------
    def _linespace_of(self, txt):
        key = str(txt.cget("font"))
        ls = self._ls_cache.get(key)
        if ls is None:
            try:
                ls = max(tkfont.Font(root=self.root, font=txt.cget("font")).metrics("linespace"), 1)
            except tk.TclError:
                ls = 20
            self._ls_cache[key] = ls
        return ls

    def _fit(self, txt):
        """Resize a read-only Text to exactly fit its content."""
        try:
            txt.update_idletasks()
            r = txt.count("1.0", "end", "update", "ypixels")
            px = (r[0] if isinstance(r, (tuple, list)) else r) or 0
            lines = max(1, -(-px // self._linespace_of(txt)))
            txt.config(height=lines)
            for _ in range(4):
                txt.update_idletasks()
                info = txt.dlineinfo("end-1c")
                if info is not None and info[1] + info[3] <= txt.winfo_height():
                    break
                lines += 1
                txt.config(height=lines)
        except tk.TclError:
            pass

    def _size_text(self, txt):
        if txt.kind == "out":
            self._fit(txt)
            return
        cw = self._col_w
        if txt.kind == "bot":
            chars = max(24, (cw - 118) // self.char_w)
        else:
            max_chars = max(16, int(cw * 0.72 - 44) // self.char_w)
            longest = max((len(l) for l in txt.raw.split("\n")), default=1)
            chars = min(max_chars, max(longest + 1, 4))
        txt.config(width=chars)
        self._fit(txt)

    def _refit_all(self):
        self._refit_job = None
        alive = []
        for txt in self.msg_texts:
            if txt.winfo_exists():
                alive.append(txt)
                self._size_text(txt)
        self.msg_texts = alive
        self._on_msgs_config()

    def _render_message(self, m):
        t = self.t
        bg = t["bg"]
        m["out"] = None
        row = tk.Frame(self.msgs, bg=bg)
        row.pack(fill="x", pady=(0, 20))
        if m["role"] == "user":
            wrap = tk.Frame(row, bg=bg)
            wrap.pack(anchor="e")
            bubble = RoundBox(wrap, bg, t["soft"], _mix(t["soft"], t["accent"], 0.25), radius=24, padx=20, pady=12)
            bubble.pack(anchor="e")
            txt = self._make_text(bubble.inner, "user")
            txt.pack()
            if m.get("ts"):
                tk.Label(wrap, text=m["ts"], font=self.F(-3), fg=t["muted"], bg=bg).pack(
                    anchor="e", padx=8, pady=(4, 0))
            m["foot"] = m["col"] = None
        else:
            self._logo(row, 34, bg).pack(side="left", anchor="n", padx=(2, 12), pady=2)
            card = RoundBox(row, bg, t["entry"], t["border"], radius=24, padx=22, pady=14)
            card.pack(side="left", fill="x", expand=True)
            col = card.inner
            head = tk.Frame(col, bg=t["entry"])
            head.pack(fill="x")
            tk.Label(head, text="StudyPYBot", font=self.F(-1, "bold"), fg=t["txt"], bg=t["entry"]).pack(side="left")
            if m.get("ts"):
                tk.Label(head, text="  " + m["ts"], font=self.F(-3), fg=t["muted"], bg=t["entry"]).pack(side="left")
            txt = self._make_text(col, "bot")
            txt.pack(anchor="w", pady=(6, 0))
            m["foot"] = tk.Frame(col, bg=t["entry"])
            m["foot"].pack(anchor="w", pady=(8, 0))
            m["col"] = col
            txt.m = m
        m["txt"] = txt
        self.msg_texts.append(txt)
        self._render(txt, m["text"], True)
        self._size_text(txt)
        if m["role"] == "bot" and m.get("done", True):
            self._add_actions(m)

    def _add_actions(self, m):
        foot = m.get("foot")
        if foot is None or not foot.winfo_exists():
            return
        for w in foot.winfo_children():
            w.destroy()
        bg = self.t["entry"]
        c = self._action_btn(foot, "copy", "Copy", lambda: self._copy(m["text"], c), bg)
        c.pack(side="left")
        if m["text"].strip() and not m["text"].startswith("⚠"):
            saved = self.note_index(m) >= 0
            sv = self._action_btn(foot, "starfill" if saved else "star", "Saved" if saved else "Save",
                                  lambda: self.toggle_note(m, sv), bg)
            sv.pack(side="left", padx=(2, 0))
        if (m is self.messages[-1] and not self.running and len(self.messages) >= 2
                and self.messages[-2]["role"] == "user"):
            r = self._action_btn(foot, "refresh", "Retry", self.regenerate, bg)
            r.pack(side="left", padx=(2, 0))
        self._show_chips(m)

    def _clear_chips(self):
        if self._chips is not None and self._chips.winfo_exists():
            self._chips.destroy()
        self._chips = None

    def _show_chips(self, m):
        """Follow-up buttons under the newest answer only."""
        self._clear_chips()
        foot, t = m.get("foot"), self.t
        if (m is not self.messages[-1] or self.running or foot is None or not foot.winfo_exists()
                or not m["text"].strip() or m["text"].startswith("⚠")):
            return
        box = tk.Frame(foot.master, bg=t["entry"])
        box.pack(anchor="w", fill="x")
        self._chips = box
        self._show_sources(box, m)
        row = tk.Frame(box, bg=t["entry"])
        row.pack(anchor="w", pady=(6, 0))
        for label, prompt in FOLLOW_UPS:
            chip = RoundBox(row, t["entry"], t["soft"], None, radius=13, padx=4, pady=3)
            chip.pack(side="left", padx=(0, 6))
            lbl = tk.Label(chip.inner, text=label, font=self.F(-2, "bold"), fg=t["muted"], bg=t["soft"], padx=8)
            lbl.pack()
            self._bind_tree(chip, lambda l=lbl: l.config(fg=t["txt"]), lambda l=lbl: l.config(fg=t["muted"]),
                            lambda p=prompt: self.send_message(p))

    def regenerate(self):
        """Ask the same question again and replace the last answer."""
        if self.running or len(self.messages) < 2:
            return
        um, bm = self.messages[-2], self.messages[-1]
        if um["role"] != "user" or bm["role"] != "bot":
            return
        msg = um["text"]
        try:                                   # keep history free of duplicates
            storage = self.controller.storage
            hist = storage.load_history()
            for i in range(len(hist) - 1, -1, -1):
                if str(hist[i].get("user", "")).strip() == msg.strip():
                    del hist[i]
                    break
            storage.save_history(hist)
        except Exception:
            pass
        self.sess.drop_last_exchange(self.session_id, msg)
        self.messages = self.messages[:-2]
        self._rerender_messages()
        self.send_message(msg)

    def _rerender_messages(self):
        for w in self.msgs.winfo_children():
            w.destroy()
        self.msg_texts = []
        for m in self.messages:
            self._render_message(m)

    def _copy(self, text, btn):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        old_icon, old_text = btn.icon_lbl.cget("text"), btn.text_lbl.cget("text")
        btn.icon_lbl.config(text=self.icon("check")[0])
        btn.text_lbl.config(text="Copied")

        def restore():
            if btn.winfo_exists():
                btn.icon_lbl.config(text=old_icon)
                btn.text_lbl.config(text=old_text)

        self.root.after(1300, restore)

    # ------------------------------------------------------------ chat actions
    def send_message(self, text=None):
        if self.running:
            return
        if self.model_loading:
            self.show_toast("The AI model is still loading")
            return
        msg = (text if text is not None else self._get_draft()).strip()
        if not msg:
            return
        self._clear_chips()
        self.session["asked"] += 1
        self.mode = "chat"
        self.input.delete("1.0", "end")
        self._on_input_change()
        if not self.sent_history or self.sent_history[-1] != msg:
            self.sent_history.append(msg)
        self._hist_idx = None

        ts = time.strftime("%I:%M %p").lstrip("0")
        um = {"role": "user", "text": msg, "ts": ts}
        bm = {"role": "bot", "text": "", "ts": ts, "done": False}
        self.messages += [um, bm]
        self.active_topic = msg
        self._update_title()
        self._refresh_empty_state()
        self._render_message(um)
        self._render_message(bm)
        self.cur = bm

        self.running = True
        self.stop_event = threading.Event()
        self.run_q = queue.Queue()
        self._update_send_btn()
        self.set_status("thinking")
        self._scroll_bottom()
        mode_now, self._mode_once = self._mode_once or self.tutor_mode, None
        hits, reference = self._find_sources(msg)
        self._pending_sources = hits
        threading.Thread(target=self._worker,
                         args=(msg, self.run_q, self.stop_event, self._session_context(),
                               style_text(mode_now, self.tutor_level), mode_now == "explain", reference),
                         daemon=True).start()
        self._animate_typing(bm)
        if self._poll_job:
            self.root.after_cancel(self._poll_job)
        self._poll()
        self._log_activity()
        self._goal("chat")

    def _worker(self, msg, q, stop, ctx=None, style="", use_kb=True, reference=""):
        gen = None
        try:
            try:
                gen = self.controller.get_streaming_response(msg, context=ctx, style=style, use_kb=use_kb,
                                                             reference=reference)
            except TypeError:                  # an older controller without these options
                try:
                    gen = self.controller.get_streaming_response(msg, context=ctx)
                except TypeError:
                    gen = self.controller.get_streaming_response(msg)
            for chunk in gen:
                if stop.is_set():
                    break
                q.put(("chunk", chunk))
            q.put(("done", None))
        except Exception as exc:
            q.put(("error", str(exc) or exc.__class__.__name__))
        finally:
            if gen is not None:
                try:
                    gen.close()
                except Exception:
                    pass

    def _poll(self):
        self._poll_job = None
        q, cur = self.run_q, self.cur
        if not self.running or q is None or cur is None:
            return
        chunks, done, err = [], False, None
        try:
            while True:
                kind, payload = q.get_nowait()
                if kind == "chunk":
                    chunks.append(payload)
                else:
                    done, err = True, (payload if kind == "error" else None)
        except queue.Empty:
            pass
        if chunks:
            stick = self._at_bottom()
            cur["text"] += "".join(chunks)
            self._render(cur["txt"], cur["text"], False)
            self._size_text(cur["txt"])
            if stick:
                self._scroll_bottom()
        if done:
            self._finish(err)
        else:
            self._poll_job = self.root.after(35, self._poll)

    def _animate_typing(self, cur, step=0):
        if not self.running or self.cur is not cur or cur["text"]:
            return
        frames = ("●  ○  ○", "○  ●  ○", "○  ○  ●")
        txt = cur["txt"]
        txt.config(state="normal")
        txt.delete("1.0", "end")
        txt.insert("end", "Thinking   " + frames[step % 3], "thinking")
        txt.config(state="disabled")
        self._size_text(txt)
        self.root.after(380, lambda: self._animate_typing(cur, step + 1))

    def _finish(self, err=None, stopped=False):
        cur = self.cur
        self.running = False
        if cur is not None:
            if err:
                cur["text"] += ("\n\n" if cur["text"] else "") + f"⚠ Couldn't finish this answer: {err}"
            elif not cur["text"].strip():
                cur["text"] = "(stopped)" if stopped else "(no response)"
            cur["done"] = True
            cur["sources"], self._pending_sources = ([] if err or stopped else self._pending_sources), []
            if not err and not stopped and cur["text"].strip() and cur["text"] != "(no response)":
                self._session_record(cur)
            if cur["txt"].winfo_exists():
                self._render(cur["txt"], cur["text"], True)
                self._size_text(cur["txt"])
                self._add_actions(cur)
        self.cur = None
        self._update_send_btn()
        self.set_status("error" if err else "ready")
        if not self.sent_history:
            self._load_prompt_history()
        self._refresh_recent()
        self._scroll_bottom()

    def stop_generation(self):
        if self.running:
            self.stop_event.set()
            self._finish(stopped=True)

    def _clear_chat_view(self):
        if self.running:
            self.stop_generation()
        self.messages.clear()
        self.msg_texts.clear()
        for w in self.msgs.winfo_children():
            w.destroy()
        self.cur = None
        self.active_topic = None
        self.session_id = None
        self.mode = "chat"
        self._update_title()

    def new_chat(self):
        self._clear_chat_view()
        self._refresh_empty_state()
        self._refresh_recent()
        self.canvas.yview_moveto(0)
        self.input.focus_set()

    def _show_entries(self, entries):
        self._clear_chat_view()
        for e in entries:
            self.messages.append({"role": "user", "text": str(e.get("user", "")), "ts": None})
            self.messages.append({"role": "bot", "text": str(e.get("bot", "")), "ts": None, "done": True})
        self._update_title()
        self._refresh_empty_state()
        for m in self.messages:
            self._render_message(m)
        self._scroll_bottom()
        self.input.focus_set()

    def _open_topic_legacy(self, topic):
        """Clicking a recent chat shows the saved answer; it does not re-run the model."""
        try:
            history = self.controller.storage.load_history()
        except Exception:
            history = []
        entries = [e for e in history if str(e.get("user", "")).strip() == topic]
        if entries:
            self._show_entries(entries[-1:])
            self.active_topic = topic
            self._refresh_recent()

    def load_history_to_chat(self):
        try:
            history = self.controller.storage.load_history()
        except Exception:
            history = []
        if not history:
            self.show_toast("No saved history yet")
            return
        self._show_entries(history[-MAX_LOAD:])
        self._refresh_recent()
        if len(history) > MAX_LOAD:
            self.show_toast(f"Showing the latest {MAX_LOAD} of {len(history)} exchanges")

    def export_history(self):
        try:
            self.controller.export_history()
            self.show_toast("History exported")
        except Exception as exc:
            self.show_toast(f"Export failed: {exc}")

    def save_chat(self):
        """Save the conversation on screen as a Markdown file."""
        if self.mode != "chat" or not self.messages:
            self.show_toast("Nothing to save yet")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Save chat", defaultextension=".md", initialfile="studypybot-chat.md",
            filetypes=[("Markdown", "*.md"), ("Text", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        lines = [f"# {self._title_full}", ""]
        for m in self.messages:
            if m["text"].strip():
                lines += [f"**{'You' if m['role'] == 'user' else 'StudyPYBot'}**", "", m["text"].strip(), ""]
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            self.show_toast(f"Saved {os.path.basename(path)}")
        except OSError as exc:
            self.show_toast(f"Couldn't save: {exc}")

    def delete_topic(self, topic):
        storage = self.controller.storage
        try:
            old = storage.load_history()
            storage.save_history([e for e in old if str(e.get("user", "")).strip() != topic])
        except Exception as exc:
            self.show_toast(f"Couldn't delete: {exc}")
            return
        self._refresh_recent()
        flat = " ".join(topic.split())
        label = flat if len(flat) <= 30 else flat[:29] + "…"

        def undo():
            storage.save_history(old)
            self._refresh_recent()

        self.show_toast(f"Deleted “{label}”", action=("Undo", undo))

    # ------------------------------------------------------------- study cards
    def _load_deck(self):
        try:
            with open(self.controller.config_path, encoding="utf-8") as f:
                data = json.load(f)
            return list(data.get("knowledge_base", {}).get("python_concepts", {}).items())
        except Exception:
            return []

    @staticmethod
    def _card_question(key):
        q = key[:1].upper() + key[1:]
        first = key.split()[0].lower() if key.split() else ""
        if first in ("what", "how", "why", "when", "who", "which") and not q.endswith("?"):
            q += "?"
        return q

    def _enter_mode(self, mode):
        if mode != "chat" and self.running:
            self.stop_generation()
        self.mode = mode
        self._update_title()
        self._rebuild_sidebar_only()
        self._show_view()

    def _goto_mode(self, mode):
        {"chat": self._leave_cards, "cards": self.open_cards, "code": self.open_code,
         "notes": self.open_notes,
         "practice": self.open_practice}[mode]()

    def open_cards(self):
        self.deck = self._load_deck()
        if not self.deck:
            self.show_toast("No study cards found in config.json")
            return
        self.card_i = min(self.card_i, len(self.deck) - 1)
        self.revealed = False
        self._enter_mode("cards")

    def open_code(self, code=None):
        if code is not None:
            self._code_set(code)
        self._enter_mode("code")

    def _visualize_code(self, code):
        self.open_code(code)
        self.root.after(200, self._code_visualize)

    def open_notes(self):
        self.notes_seen = len(self.notes)
        self._enter_mode("notes")

    def _leave_cards(self):
        self._enter_mode("chat")
        self.input.focus_set()

    def _rebuild_sidebar_only(self):
        for w in self.sidebar.winfo_children():
            w.destroy()
        self._build_sidebar()
        self._refresh_recent()

    def _render_card(self):
        cv = self.cards_scroll.body
        for w in cv.winfo_children():
            w.destroy()
        if not self.deck:
            return
        t, n = self.t, len(self.deck)
        bg = t["bg"]
        key, answer = self.deck[self.card_i]
        learned = sum(1 for k, _ in self.deck if k in self.known)
        W = 640

        col = tk.Frame(cv, bg=bg)
        col.pack(expand=True, pady=10)
        tk.Frame(col, width=W, height=1, bg=bg).pack()
        self._study_toggle(col)
        top = tk.Frame(col, bg=bg)
        top.pack(fill="x")
        tk.Label(top, text=f"Card {self.card_i + 1} of {n}", font=self.F(-1), fg=t["muted"], bg=bg).pack(side="left")
        tk.Label(top, text=f"{learned} of {n} learned", font=self.F(-1),
                 fg=t["success"] if learned == n else t["muted"], bg=bg).pack(side="right")
        bar = tk.Canvas(col, width=W, height=8, bg=bg, highlightthickness=0)
        bar.pack(pady=(8, 18))
        bar.create_line(4, 4, W - 4, 4, width=6, capstyle="round", fill=t["hair"])
        if learned:
            bar.create_line(4, 4, max(8, int((W - 4) * learned / n)), 4, width=6, capstyle="round", fill=t["accent"])

        card = RoundBox(col, bg, t["entry"], t["border"], radius=30, padx=38, pady=32)
        card.pack(fill="x")
        inner = card.inner
        if key in self.known:
            tk.Label(inner, text="Learned", font=self.F(-2, "bold"), fg=t["success"], bg=t["entry"],
                     anchor="w").pack(fill="x", pady=(0, 6))
        tk.Label(inner, text=self._card_question(key), font=(self.ui_font, self.font_size + 7, "bold"),
                 fg=t["txt"], bg=t["entry"], wraplength=W - 130, justify="left", anchor="w").pack(fill="x")
        if self.revealed:
            tk.Frame(inner, height=1, bg=t["hair"]).pack(fill="x", pady=18)
            ans = self._make_text(inner, "bot")
            ans.pack(anchor="w")
            self._render(ans, answer, False)
            ans.config(width=58)
            self._fit(ans)
        else:
            tk.Label(inner, text="Think it through, then reveal the answer.", font=self.F(0),
                     fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x", pady=(14, 0))

        btns = tk.Frame(col, bg=bg)
        btns.pack(pady=(24, 0))
        if not self.revealed:
            GlassButton(btns, self, "Show answer", self._card_reveal, primary=True, height=44, pad=34).pack()
        else:
            GlassButton(btns, self, "Review again", self._card_review, primary=False, height=44, pad=30).pack(
                side="left", padx=6)
            GlassButton(btns, self, "Got it", self._card_known, primary=True, height=44, pad=36).pack(
                side="left", padx=6)

        links = tk.Frame(col, bg=bg)
        links.pack(pady=(24, 0))
        for text, cmd in (("Shuffle", self._card_shuffle), ("Reset progress", self._card_reset),
                          ("Back to chat", self._leave_cards)):
            self._hover_label(links, text, cmd, self.F(-1), t["muted"], bg, t["hover"],
                              padx=12, pady=5, hover_fg=t["txt"]).pack(side="left")
        tk.Label(col, text="Space reveals  ·  Enter marks it learned  ·  Left arrow reviews it again",
                 font=self.F(-3), fg=t["muted"], bg=bg).pack(pady=(12, 0))
        self._refresh_study()

    def _card_reveal(self):
        self.revealed = True
        self._render_card()

    def _card_next(self):
        n, i = len(self.deck), self.card_i
        for step in range(1, n + 1):
            j = (i + step) % n
            if self.deck[j][0] not in self.known:
                self.card_i = j
                break
        else:
            self.card_i = (i + 1) % n
        self.revealed = False
        self._render_card()

    def _card_known(self):
        self.known.add(self.deck[self.card_i][0])
        self.session["cards"] += 1
        self._goal("cards")
        self._log_activity()
        self._save_settings()
        if all(k in self.known for k, _ in self.deck):
            self.show_toast("You've learned every card. Nice work!")
        self._card_next()

    def _card_review(self):
        self.known.discard(self.deck[self.card_i][0])
        self._save_settings()
        self._card_next()

    def _card_shuffle(self):
        random.shuffle(self.deck)
        self.card_i, self.revealed = 0, False
        self._render_card()

    def _card_reset(self):
        if messagebox.askyesno("Reset progress", "Mark every card as not learned yet?", parent=self.root):
            self.known.clear()
            self._save_settings()
            self.card_i, self.revealed = 0, False
            self._render_card()

    def _cards_key(self, action):
        if self.mode != "cards" or not self.deck or self.study_sub != "cards":
            return None
        if isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
            return None
        action()
        return "break"

    # ------------------------------------------------------- theme / settings
    def toggle_theme(self):
        self._apply_look(not self.dark, self.font_size, self.accent)

    def _apply_look(self, dark, font_size, accent, surface=None):
        if self.running:
            self.show_toast("Wait for the current answer to finish first")
            return False
        self.dark, self.font_size, self.accent = dark, font_size, accent
        if surface in ("clean", "glass"):
            self.surface = surface
        self._save_settings()
        self._build()
        self.input.focus_set()
        return True

    def open_settings(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        t = self.t
        bg = t["bg"]
        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("Settings")
        win.configure(bg=bg)
        win.resizable(False, False)
        win.transient(self.root)
        height = min(720, max(520, self.root.winfo_screenheight() - 140))
        x = self.root.winfo_rootx() + (self.root.winfo_width() - 400) // 2
        y = max(self.root.winfo_rooty() + 30, 20)
        win.geometry(f"400x{height}+{x}+{y}")

        theme_var = tk.StringVar(value="dark" if self.dark else "light")
        size_var = tk.IntVar(value=self.font_size)
        accent_var = tk.StringVar(value=self.accent)
        surface_var = tk.StringVar(value=self.surface)

        def save():
            if self._apply_look(theme_var.get() == "dark", size_var.get(), accent_var.get(),
                                surface_var.get()):
                win.destroy()

        btns = tk.Frame(win, bg=bg)
        btns.pack(side="bottom", fill="x", padx=24, pady=20)
        GlassButton(btns, self, "Save", save, primary=True, height=40, pad=30).pack(side="right")
        GlassButton(btns, self, "Cancel", win.destroy, primary=False, height=40, pad=26).pack(side="right", padx=10)

        def section(text):
            tk.Label(win, text=text, font=self.F(0, "bold"), fg=t["txt"], bg=bg).pack(
                anchor="w", padx=26, pady=(18, 6))

        def radios(var, options):
            fr = tk.Frame(win, bg=bg)
            fr.pack(anchor="w", padx=22)
            for label, value in options:
                tk.Radiobutton(fr, text=label, variable=var, value=value, font=self.F(0), fg=t["txt"],
                               bg=bg, selectcolor=t["entry"], activebackground=bg,
                               activeforeground=t["txt"], highlightthickness=0, bd=0).pack(side="left", padx=4)

        section("Appearance")
        radios(theme_var, [("Dark", "dark"), ("Light", "light")])

        section("Surface style")
        radios(surface_var, [("Clean (flat)", "clean"), ("Glass (needs Pillow)", "glass")])

        section("Accent colour")
        names = list(ACCENTS)
        sw = tk.Canvas(win, width=len(names) * 44, height=38, bg=bg, highlightthickness=0, cursor="hand2")
        sw.pack(anchor="w", padx=26)

        def draw_swatches(*_):
            sw.delete("all")
            for i, name in enumerate(names):
                colr = ACCENTS[name][0 if theme_var.get() == "dark" else 1]
                x0 = 5 + i * 44
                sw.create_oval(x0, 6, x0 + 26, 32, fill=colr, outline=colr)
                if accent_var.get() == name:
                    sw.create_oval(x0 - 3, 3, x0 + 29, 35, outline=t["txt"], width=2)

        sw.bind("<Button-1>", lambda e: (accent_var.set(names[min(max((e.x - 2) // 44, 0), len(names) - 1)]),
                                         draw_swatches()))
        theme_var.trace_add("write", draw_swatches)
        draw_swatches()

        section("Text size")
        radios(size_var, [("Small", 10), ("Medium", 11), ("Large", 13)])

        section("Shortcuts")
        tk.Label(win, text="Ctrl+N  New chat\nCtrl+K  Search chats\nEsc  Stop generating\n"
                           "Up arrow  Recall your last question\nCtrl+P  Command palette\n"
                           "Space  Reveal a card  ·  1–4 answer a quiz question",
                 font=self.F(-1), fg=t["muted"], bg=bg, justify="left").pack(anchor="w", padx=26)

        def clear_history():
            if not messagebox.askyesno("Clear history", "Delete all saved chats? This can't be undone.",
                                       icon="warning", parent=win):
                return
            try:
                self.controller.storage.save_history([])
            except Exception as exc:
                self.show_toast(f"Couldn't clear history: {exc}")
                return
            self.sent_history = []
            self.sess.clear()
            self.session_id = None
            self._refresh_recent()
            self.show_toast("History cleared")

        tk.Frame(win, height=1, bg=t["hair"]).pack(fill="x", padx=26, pady=(18, 4))
        self._hover_label(win, "Clear all history…", clear_history, self.F(-1), t["danger"], bg,
                          t["hover"], padx=8, pady=6).pack(anchor="w", padx=18)
        tk.Label(win, text="Model: " + self.model_name, font=self.F(-2), fg=t["muted"],
                 bg=bg).pack(anchor="w", padx=26, pady=(6, 0))
        self._hover_label(win, "Switch AI model…",
                          lambda: (win.destroy(), self.root.after(80, lambda: self._model_menu(self._pill))),
                          self.F(-1), t["txt"], bg, t["hover"], padx=8, pady=6).pack(anchor="w", padx=18)
        for label, fn in (("Back up my data…", self._backup_data), ("Restore from backup…", self._restore_data),
                          ("Keyboard shortcuts", self._shortcuts_sheet)):
            self._hover_label(win, label, lambda f=fn: (win.destroy(), self.root.after(80, f)), self.F(-1),
                              t["txt"], bg, t["hover"], padx=8, pady=6).pack(anchor="w", padx=18)
        if not HAVE_PIL:
            tk.Label(win, text="Tip: install Pillow (pip install pillow) for the full glass effect.",
                     font=self.F(-2), fg=t["muted"], bg=bg).pack(anchor="w", padx=26, pady=(4, 0))
        win.bind("<Escape>", lambda e: win.destroy())


    # ======================================================================= notes
    def _notes_load(self):
        try:
            with open(NOTES_PATH, encoding="utf-8") as f:
                data = json.load(f)
            return [n for n in data if isinstance(n, dict) and n.get("a")]
        except Exception:
            return []

    def _notes_save(self):
        try:
            os.makedirs(os.path.dirname(NOTES_PATH), exist_ok=True)
            with open(NOTES_PATH, "w", encoding="utf-8") as f:
                json.dump(self.notes, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            self.show_toast(f"Couldn't save notes: {exc}")

    def _question_for(self, m):
        try:
            i = self.messages.index(m)
        except ValueError:
            return ""
        return self.messages[i - 1]["text"] if i > 0 and self.messages[i - 1]["role"] == "user" else ""

    def note_index(self, m):
        q, a = self._question_for(m), m["text"].strip()
        return next((i for i, n in enumerate(self.notes) if n["q"] == q and n["a"] == a), -1)

    def toggle_note(self, m, btn):
        i = self.note_index(m)
        if i >= 0:
            del self.notes[i]
            saved = False
            self.show_toast("Removed from Notes")
        else:
            self.notes.append({"id": str(time.time_ns()), "q": self._question_for(m), "a": m["text"].strip(),
                               "ts": time.strftime("%b %d, %Y  %I:%M %p").replace(" 0", " ")})
            saved = True
            self.show_toast("Saved to Notes", action=("View", self.open_notes))
        self._notes_save()
        glyph = self.icon("starfill" if saved else "star")[0]
        btn.icon_lbl.config(text=glyph)
        btn.text_lbl.config(text="Saved" if saved else "Save")

    def delete_note(self, n):
        if n not in self.notes:
            return
        idx = self.notes.index(n)
        self.notes.remove(n)
        self._notes_save()

        def undo():
            self.notes.insert(min(idx, len(self.notes)), n)
            self._notes_save()
            self._after_notes_change()

        self._after_notes_change()
        self.show_toast("Note deleted", action=("Undo", undo))

    def _after_notes_change(self):
        if self.mode == "notes":
            self._rebuild_sidebar_only()
            self._render_notes()

    def _clear_notes(self):
        if not self.notes:
            return
        if not messagebox.askyesno("Clear notes", "Delete all saved notes? This can't be undone.",
                                   icon="warning", parent=self.root):
            return
        self.notes = []
        self._notes_save()
        self._after_notes_change()

    def _build_notes_view(self):
        t = self.t
        bg = t["bg"]
        self.notes_view = tk.Frame(self.body, bg=bg)
        bar = tk.Frame(self.notes_view, bg=bg)
        bar.pack(fill="x", padx=24, pady=(12, 4))
        box = RoundBox(bar, bg, t["entry"], t["hair"], radius=18, padx=12, pady=7)
        box.pack(side="left", fill="x", expand=True)
        self.icon_label(box.inner, "search", 10, t["muted"], t["entry"]).pack(side="left", padx=(0, 8))
        self.note_entry = tk.Entry(box.inner, bg=t["entry"], fg=t["muted"], bd=0, highlightthickness=0,
                                   font=self.F(-1), insertbackground=t["txt"])
        self.note_entry.pack(side="left", fill="x", expand=True)
        self.note_entry.insert(0, NOTES_PLACEHOLDER)
        self._note_ph, self._note_filter = True, ""

        def fin(_e):
            if self._note_ph:
                self.note_entry.delete(0, "end")
                self.note_entry.config(fg=t["txt"])
                self._note_ph = False
            box.set_colors(outline=t["accent"])

        def fout(_e):
            if not self.note_entry.get():
                self.note_entry.insert(0, NOTES_PLACEHOLDER)
                self.note_entry.config(fg=t["muted"])
                self._note_ph = True
            box.set_colors(outline=t["hair"])

        def changed(_e):
            if not self._note_ph:
                self._note_filter = self.note_entry.get().strip().lower()
                self._render_notes()

        self.note_entry.bind("<FocusIn>", fin)
        self.note_entry.bind("<FocusOut>", fout)
        self.note_entry.bind("<KeyRelease>", changed)
        self._hover_label(bar, "Clear all", self._clear_notes, self.F(-1), t["muted"], bg, t["hover"],
                          padx=12, pady=6, hover_fg=t["danger"]).pack(side="right", padx=(8, 0))
        self.note_sort_lbl = self._hover_label(bar, "Newest first ▾", lambda: None, self.F(-1), t["muted"], bg,
                                               t["hover"], padx=12, pady=6)
        self.note_sort_lbl.pack(side="right", padx=(8, 0))
        self.note_sort_lbl.bind("<Button-1>", lambda e: self._sort_menu(self.note_sort_lbl))
        self.notes_scroll = ScrollFrame(self.notes_view, bg, on_width=self._render_notes)
        self.notes_scroll.pack(fill="both", expand=True)

    def _render_notes(self):
        sf = getattr(self, "notes_scroll", None)
        if sf is None or not sf.winfo_exists() or self.mode != "notes":
            return
        sf.clear()
        self._note_cards = {}
        t = self.t
        bg, q = t["bg"], self._note_filter
        notes = [n for n in self.notes if self._note_matches(n, q)]
        if not notes:
            box = tk.Frame(sf.body, bg=bg)
            box.pack(pady=(90, 0))
            self.icon_label(box, "starfill", 26, t["muted"], bg).pack()
            tk.Label(box, text="No matches" if q else "No saved answers yet", font=self.F(2, "bold"),
                     fg=t["txt"], bg=bg).pack(pady=(10, 4))
            tk.Label(box, text="" if q else "Tap the star under any answer to keep it here.",
                     font=self.F(0), fg=t["muted"], bg=bg).pack()
            return
        wrap = max(sf.col_w - 190, 200)
        chars = max(24, (sf.col_w - 112) // self.char_w)
        for n in self._sorted_notes(notes):
            card = RoundBox(sf.body, bg, t["entry"], t["border"], radius=22, padx=22, pady=16)
            card.pack(fill="x", pady=(0, 14))
            ci = card.inner
            head = tk.Frame(ci, bg=t["entry"])
            head.pack(fill="x")
            title = " ".join((n["q"] or "Saved answer").split())
            title = title if len(title) <= 110 else title[:109] + "…"
            tk.Label(head, text=title, font=self.F(1, "bold"), fg=t["txt"], bg=t["entry"], anchor="w",
                     justify="left", wraplength=wrap).pack(side="left", fill="x", expand=True)
            dl = self.icon_label(head, "close", 9, t["muted"], t["entry"], padx=8, cursor="hand2")
            dl.pack(side="right", anchor="n")
            dl.bind("<Enter>", lambda e, w=dl: w.config(fg=t["danger"]))
            dl.bind("<Leave>", lambda e, w=dl: w.config(fg=t["muted"]))
            dl.bind("<Button-1>", lambda e, note=n: self.delete_note(note))
            tk.Label(ci, text=self._note_meta(n), font=self.F(-3), fg=t["muted"], bg=t["entry"],
                     anchor="w").pack(fill="x", pady=(2, 8))
            txt = self._make_text(ci, "bot")
            txt.pack(anchor="w")
            self._render(txt, n["a"], True)
            txt.config(width=chars)
            self._fit(txt)
            foot = tk.Frame(ci, bg=t["entry"])
            foot.pack(anchor="w", pady=(8, 0))
            cb = self._action_btn(foot, "copy", "Copy", lambda note=n: self._copy(note["a"], cb), t["entry"])
            cb.pack(side="left")
            self._action_btn(foot, "add", "Make card", lambda note=n: self._note_to_card(note), t["entry"]).pack(
                side="left", padx=(2, 0))
            self._action_btn(foot, "pin", "Tag", lambda note=n: self._note_tag_menu(note), t["entry"]).pack(
                side="left", padx=(2, 0))
            self._note_cards[n["id"]] = card
        self._refresh_notes_list()

    def _note_to_card(self, note):
        question = " ".join((note.get("q") or "Saved answer").split())[:140]
        cards = self._cards_load()
        if any(c["q"] == question for c in cards):
            self.show_toast("That card already exists in My cards")
            return
        self._cards_save(cards + [{"q": question, "a": note["a"].strip()[:700], "level": 0,
                                   "due": date.today().isoformat()}])
        self.show_toast("Added to My cards")

    def _build_notes_body(self, parent):
        t = self.t
        bg = t["side"]
        card = RoundBox(parent, bg, t["entry"], t["hair"], radius=18, padx=14, pady=12)
        card.pack(fill="x", padx=4, pady=(0, 14))
        ci = card.inner
        n = len(self.notes)
        tk.Label(ci, text="Notebook", font=self.F(-2), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x")
        tk.Label(ci, text=f"{n} saved answer{'s' if n != 1 else ''}", font=self.F(1, "bold"), fg=t["txt"],
                 bg=t["entry"], anchor="w").pack(fill="x", pady=(2, 6))
        tk.Label(ci, text="Tap the star under any answer to save it.", font=self.F(-2), fg=t["muted"],
                 bg=t["entry"], anchor="w", justify="left", wraplength=200).pack(fill="x")
        tk.Label(parent, text="Saved", font=self.F(-1, "bold"), fg=t["muted"], bg=bg).pack(
            anchor="w", padx=14, pady=(0, 4))
        self.notes_list = tk.Frame(parent, bg=bg)
        self.notes_list.pack(fill="both", expand=True)
        self._refresh_notes_list()

    def _refresh_notes_list(self):
        nl = getattr(self, "notes_list", None)
        if nl is None or not nl.winfo_exists():
            return
        for w in nl.winfo_children():
            w.destroy()
        t = self.t
        bg = t["side"]
        if not self.notes:
            tk.Label(nl, text="Nothing saved yet", font=self.F(-1), fg=t["muted"], bg=bg).pack(
                anchor="w", padx=14, pady=8)
            return
        for n in list(reversed(self.notes))[:14]:
            rb = RoundBox(nl, bg, bg, None, radius=14, padx=4, pady=0)
            rb.pack(fill="x", padx=4, pady=1)
            title = " ".join((n["q"] or "Saved answer").split())
            short = title if len(title) <= 28 else title[:27].rstrip() + "…"
            lbl = tk.Label(rb.inner, text=short, anchor="w", font=self.F(-1), fg=t["muted"], bg=bg,
                           padx=10, pady=5)
            lbl.pack(fill="x")
            self._bind_tree(rb, lambda rb=rb, lbl=lbl: (rb.set_colors(fill=t["hover"]), lbl.config(fg=t["txt"])),
                            lambda rb=rb, lbl=lbl: (rb.set_colors(fill=bg), lbl.config(fg=t["muted"])),
                            lambda note=n: self._jump_to_note(note))

    def _jump_to_note(self, note):
        card = self._note_cards.get(note["id"])
        if card is not None and card.winfo_exists():
            self.notes_scroll.scroll_to(card)

    # ==================================================================== playground
    def _code_text(self):
        ed = getattr(self, "code_editor", None)
        try:
            if ed is not None and ed.winfo_exists():
                return ed.get("1.0", "end-1c")
        except tk.TclError:
            pass
        return self.code_buffer

    def _code_set(self, code):
        ed = self.code_editor
        ed.edit_separator()
        ed.delete("1.0", "end")
        ed.insert("1.0", code)
        ed.edit_separator()
        self.code_buffer = code
        self._code_changed()

    def _build_code_view(self):
        t = self.t
        bg = t["bg"]
        fs, mono = self.font_size, self.mono_font
        self.code_view = tk.Frame(self.body, bg=bg)
        bar = tk.Frame(self.code_view, bg=bg)
        bar.pack(fill="x", padx=24, pady=(12, 10))
        tk.Label(bar, text="Write Python, then press Run  (Ctrl+Enter)", font=self.F(-1), fg=t["muted"],
                 bg=bg).pack(side="left")
        btns = tk.Frame(bar, bg=bg)
        btns.pack(side="right")
        GlassButton(btns, self, "Save", self._code_save, primary=False, height=38, pad=18,
                    font=self.F(-1, "bold")).pack(side="left", padx=4)
        GlassButton(btns, self, "Ask the bot", self._code_ask, primary=False, height=38, pad=18,
                    font=self.F(-1, "bold")).pack(side="left", padx=4)
        GlassButton(btns, self, "Visualize", self._code_visualize, primary=False, height=38, pad=18,
                    font=self.F(-1, "bold")).pack(side="left", padx=4)
        self.code_run_btn = GlassButton(btns, self, "Run", self._code_run, primary=True, height=38,
                                        icon="play", pad=24)
        self.code_stop_btn = GlassButton(btns, self, "Stop", self._code_stop, primary=False, height=38,
                                         icon="stop", pad=24)
        self.code_run_btn.pack(side="left", padx=(4, 0))

        wrap = tk.Frame(self.code_view, bg=bg)
        wrap.pack(fill="both", expand=True, padx=24, pady=(0, 14))

        # output (bottom)
        obox = RoundBox(wrap, bg, t["code_bg"], t["border"], radius=18, padx=0, pady=0)
        obox.pack(side="bottom", fill="x", pady=(10, 0))
        oi = obox.inner
        ohead = tk.Frame(oi, bg=t["code_head"])
        ohead.pack(fill="x")
        tk.Label(ohead, text="Output", font=self.F(-2, "bold"), fg=t["muted"], bg=t["code_head"],
                 padx=14, pady=6).pack(side="left")
        self.code_status = tk.Label(ohead, text="", font=self.F(-2), fg=t["muted"], bg=t["code_head"], padx=14)
        self.code_status.pack(side="right")
        self.code_explain_btn = tk.Label(ohead, text="Explain error", font=self.F(-2, "bold"), fg=t["accent"],
                                         bg=t["code_head"], padx=10, cursor="hand2")
        self.code_explain_btn.bind("<Button-1>", lambda e: self._code_explain())
        self._code_error = None
        self._viz, self._viz_job = None, None
        self.viz_ctl = tk.Frame(ohead, bg=t["code_head"])

        def vlink(text, fn):
            lbl = tk.Label(self.viz_ctl, text=text, font=self.F(-2, "bold"), fg=t["accent"], bg=t["code_head"],
                           padx=8, cursor="hand2")
            lbl.bind("<Button-1>", lambda e: fn())
            lbl.pack(side="left")
            return lbl

        vlink("◀ Prev", lambda: self._viz_step(-1))
        self.viz_pos = tk.Label(self.viz_ctl, text="", font=self.F(-2), fg=t["muted"], bg=t["code_head"])
        self.viz_pos.pack(side="left")
        vlink("Next ▶", lambda: self._viz_step(1))
        self.viz_play_lbl = vlink("Play", self._viz_toggle_play)
        vlink("Exit", self._viz_exit)
        ofr = tk.Frame(oi, bg=t["code_bg"])
        ofr.pack(fill="x")
        self.code_out = tk.Text(ofr, wrap="word", font=(mono, fs - 1), height=7, bg=t["code_bg"],
                                fg=t["code_fg"], bd=0, highlightthickness=0, padx=14, pady=10,
                                cursor="arrow", insertwidth=0, takefocus=0, selectbackground=t["select"],
                                selectforeground=t["txt"], state="disabled")
        ovs = ttk.Scrollbar(ofr, orient="vertical", command=self.code_out.yview,
                            style="Chat.Vertical.TScrollbar")
        self.code_out.configure(yscrollcommand=ovs.set)
        ovs.pack(side="right", fill="y")
        self.code_out.pack(side="left", fill="x", expand=True)
        self.code_out.tag_configure("err", foreground=t["danger"])
        self.code_out.tag_configure("dim", foreground=t["muted"])
        self.code_out.tag_configure("viz_h", foreground=t["muted"], font=(mono, fs - 1, "bold"))
        self.code_out.tag_configure("viz_var", foreground=t["syn_fn"])
        self.code_out.bind("<Button-1>", lambda e: self.code_out.focus_set())

        # editor (fills the rest)
        ebox = RoundBox(wrap, bg, t["code_bg"], t["border"], radius=18, padx=0, pady=0)
        ebox.pack(fill="both", expand=True)
        ei = ebox.inner
        self.code_gutter = tk.Text(ei, width=4, font=(mono, fs), bg=t["code_head"], fg=t["muted"], bd=0,
                                   highlightthickness=0, padx=10, pady=10, cursor="arrow", takefocus=0,
                                   insertwidth=0, wrap="none", state="disabled", selectbackground=t["code_head"])
        self.code_gutter.tag_configure("r", justify="right")
        self.code_gutter.pack(side="left", fill="y")
        vsb = ttk.Scrollbar(ei, orient="vertical", style="Chat.Vertical.TScrollbar")
        vsb.pack(side="right", fill="y")
        ed = tk.Text(ei, wrap="none", font=(mono, fs), bg=t["code_bg"], fg=t["code_fg"], bd=0,
                     highlightthickness=0, padx=12, pady=10, insertbackground=t["txt"], insertwidth=2,
                     undo=True, maxundo=-1, selectbackground=t["select"], selectforeground=t["txt"])
        ed.pack(side="left", fill="both", expand=True)
        self.code_editor = ed
        vsb.configure(command=ed.yview)

        def yscroll(a, b):
            vsb.set(a, b)
            self.code_gutter.yview_moveto(a)

        ed.configure(yscrollcommand=yscroll)
        for tag in ("kw", "str", "num", "bi", "fn"):
            ed.tag_configure("syn_" + tag, foreground=t["syn_" + tag])
        ed.tag_configure("syn_com", foreground=t["syn_com"], font=(mono, fs, "italic"))
        ed.tag_configure("errline", background=_mix(t["code_bg"], t["danger"], 0.22))
        ed.tag_configure("curline", background=_mix(t["code_bg"], t["accent"], 0.2))
        ed.tag_raise("sel")
        ed.bind("<Alt-Right>", lambda e: (self._viz_step(1), "break")[1])
        ed.bind("<Alt-Left>", lambda e: (self._viz_step(-1), "break")[1])
        ed.bind("<Escape>", lambda e: self._viz_exit())
        ed.bind("<KeyRelease>", self._code_changed)
        ed.bind("<<Paste>>", lambda e: self.root.after(10, self._code_changed))
        ed.bind("<<Cut>>", lambda e: self.root.after(10, self._code_changed))
        ed.bind("<Tab>", self._code_tab)
        ed.bind("<Shift-Tab>", self._code_untab)
        ed.bind("<ISO_Left_Tab>", self._code_untab)
        ed.bind("<Return>", self._code_return)
        ed.bind("<Control-Return>", lambda e: (self._code_run(), "break")[1])
        ed.bind("<F5>", lambda e: (self._code_run(), "break")[1])
        ed.bind("<FocusIn>", lambda e: ebox.set_colors(outline=t["accent"]))
        ed.bind("<FocusOut>", lambda e: ebox.set_colors(outline=t["border"]))
        ed.bind("<Control-n>", lambda e: (self.new_chat(), "break")[1])
        ed.bind("<Control-k>", lambda e: (self.focus_search(), "break")[1])
        ed.bind("<Control-p>", lambda e: (self.open_palette(), "break")[1])
        ed.insert("1.0", self.code_buffer)
        self._gutter_n = 0
        self._code_changed()
        self._fill_output(self.code_out, dim_msg="Press Run to see the output here.")

    def _code_tab(self, _e):
        ed = self.code_editor
        if ed.tag_ranges("sel"):
            ed.delete("sel.first", "sel.last")
        ed.insert("insert", "    ")
        self._code_changed()
        return "break"

    def _code_untab(self, _e):
        ed = self.code_editor
        line = ed.get("insert linestart", "insert lineend")
        n = len(line) - len(line.lstrip(" "))
        k = min(4, n)
        if k:
            ed.delete("insert linestart", f"insert linestart+{k}c")
            self._code_changed()
        return "break"

    def _code_return(self, _e):
        ed = self.code_editor
        if ed.tag_ranges("sel"):
            ed.delete("sel.first", "sel.last")
        before = ed.get("insert linestart", "insert")
        indent = re.match(r"[ \t]*", before).group(0)
        if before.rstrip().endswith(":"):
            indent += "    "
        ed.insert("insert", "\n" + indent)
        ed.see("insert")
        self._code_changed()
        return "break"

    def _code_changed(self, _e=None):
        ed = self.code_editor
        if ed.edit_modified():                      # a real edit, so the old error mark is out of date
            self._viz_exit()
            ed.tag_remove("errline", "1.0", "end")
            ed.edit_modified(False)
        n = int(ed.index("end-1c").split(".")[0])
        if n != self._gutter_n:
            self._gutter_n = n
            g = self.code_gutter
            g.config(state="normal")
            g.delete("1.0", "end")
            g.insert("1.0", "\n".join(str(i) for i in range(1, n + 1)), "r")
            g.config(state="disabled")
        self.code_gutter.yview_moveto(ed.yview()[0])
        if self._code_hl_job:
            self.root.after_cancel(self._code_hl_job)
        self._code_hl_job = self.root.after(120, self._code_highlight)

    def _code_highlight(self):
        self._code_hl_job = None
        self._highlight_editor(self.code_editor)

    def _highlight_editor(self, ed):
        try:
            text = ed.get("1.0", "end-1c")
            for tag in ("syn_kw", "syn_str", "syn_num", "syn_bi", "syn_fn", "syn_com"):
                ed.tag_remove(tag, "1.0", "end")
        except tk.TclError:
            return
        starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                starts.append(i + 1)

        def idx(pos):
            line = bisect.bisect_right(starts, pos) - 1
            return f"{line + 1}.{pos - starts[line]}"

        prev = None
        for m in TOKEN_RE.finditer(text):
            kind, tag = m.lastgroup, None
            if kind == "comment":
                tag, prev = "syn_com", None
            elif kind == "string":
                tag, prev = "syn_str", None
            elif kind == "number":
                tag, prev = "syn_num", None
            else:
                w = m.group()
                if w in PY_KEYWORDS:
                    tag = "syn_kw"
                elif prev in ("def", "class"):
                    tag = "syn_fn"
                elif w in PY_BUILTINS:
                    tag = "syn_bi"
                prev = w if w in ("def", "class") else None
            if tag:
                ed.tag_add(tag, idx(m.start()), idx(m.end()))

    def _fill_output(self, txt, out="", err="", dim_msg=None):
        txt.config(state="normal")
        txt.delete("1.0", "end")
        if dim_msg:
            txt.insert("end", dim_msg, "dim")
        else:
            if len(out) > RUN_OUTPUT_LIMIT:
                out = out[:RUN_OUTPUT_LIMIT] + "\n… output truncated"
            if len(err) > RUN_OUTPUT_LIMIT:
                err = err[-RUN_OUTPUT_LIMIT:]
            if out.strip():
                txt.insert("end", out.rstrip("\n"))
            if err.strip():
                if out.strip():
                    txt.insert("end", "\n")
                txt.insert("end", err.rstrip("\n"), "err")
            if not out.strip() and not err.strip():
                txt.insert("end", "(no output)", "dim")
        txt.config(state="disabled")
        txt.see("1.0")

    def _exec_async(self, code, callback):
        """Run `code` in a separate Python process; call callback(result) on the Tk thread when done."""
        st = {"proc": None, "stop": False, "res": None}

        def work():
            t0 = time.time()
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = {}
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-I", "-c", code],
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                            stdin=subprocess.DEVNULL, cwd=tmp, text=True, encoding="utf-8",
                                            errors="replace", creationflags=flags)
                    st["proc"] = proc
                    try:
                        out, err = proc.communicate(timeout=RUN_TIMEOUT)
                        res = {"out": out, "err": err, "rc": proc.returncode}
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        out, err = proc.communicate()
                        res = {"out": out or "", "err": err or "", "timeout": True}
            except Exception as exc:
                res = {"out": "", "err": str(exc), "rc": -1}
            if st["stop"]:
                res["stopped"] = True
            res["secs"] = time.time() - t0
            st["res"] = res

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if st["res"] is None:
                self.root.after(60, poll)
            else:
                callback(st["res"])

        poll()
        return st

    def _code_run(self):
        if self._code_st is not None:
            return
        code = self.code_editor.get("1.0", "end-1c")
        if not code.strip():
            self.show_toast("Write some code first")
            return
        t = self.t
        self._log_activity()
        self._viz_exit()
        self._code_error = None
        self.code_explain_btn.pack_forget()
        self.code_editor.tag_remove("errline", "1.0", "end")
        self.code_editor.edit_modified(False)
        self._fill_output(self.code_out, dim_msg="Running…")
        self.code_status.config(text="Running…", fg=t["warn"])
        self.code_run_btn.pack_forget()
        self.code_stop_btn.pack(side="left", padx=(4, 0))
        self._code_st = self._exec_async(code, self._code_done)

    def _code_stop(self):
        st = self._code_st
        if st is not None:
            st["stop"] = True
            try:
                if st["proc"] is not None:
                    st["proc"].kill()
            except Exception:
                pass

    def _code_done(self, res):
        t = self.t
        self._code_st = None
        try:
            self.code_stop_btn.pack_forget()
            self.code_run_btn.pack(side="left", padx=(4, 0))
        except tk.TclError:
            return
        secs, rc = res.get("secs", 0.0), res.get("rc")
        if res.get("stopped"):
            self.code_status.config(text="Stopped", fg=t["muted"])
        elif res.get("timeout"):
            self.code_status.config(text=f"Timed out after {RUN_TIMEOUT} s", fg=t["danger"])
        elif rc not in (0, None):
            self.code_status.config(text=f"Exited with code {rc}  ·  {secs:.2f} s", fg=t["danger"])
        else:
            self.code_status.config(text=f"Finished in {secs:.2f} s", fg=t["success"])
        self._fill_output(self.code_out, res.get("out", ""), res.get("err", ""))
        failed = res.get("timeout") or rc not in (0, None)
        if failed and not res.get("stopped"):
            self._code_error = (res.get("err", ""), bool(res.get("timeout")))
            self.code_explain_btn.pack(side="right")
            self._log_mistake("Run", res.get("err", ""), bool(res.get("timeout")))

    def _code_explain(self):
        if self._code_error is None:
            return
        text, line = explain(*self._code_error)
        self.code_explain_btn.pack_forget()
        out = self.code_out
        out.config(state="normal")
        start = out.index("end-1c")
        out.insert("end", "\n\n" + text)
        out.config(state="disabled")
        out.see("end")
        out.yview(start)
        if line:
            self.code_editor.tag_add("errline", f"{line}.0", f"{line + 1}.0")
            self.code_editor.see(f"{line}.0")

    def _code_save_file(self):
        code = self.code_editor.get("1.0", "end-1c")
        if not code.strip():
            self.show_toast("Nothing to save yet")
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Save snippet", defaultextension=".py",
                                            initialfile="snippet.py",
                                            filetypes=[("Python", "*.py"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(code if code.endswith("\n") else code + "\n")
            self.show_toast(f"Saved {os.path.basename(path)}")
        except OSError as exc:
            self.show_toast(f"Couldn't save: {exc}")

    def _code_ask(self):
        code = self.code_editor.get("1.0", "end-1c").rstrip()
        if not code:
            self.show_toast("Write some code first")
            return
        if self.running:
            self.show_toast("Wait for the current answer to finish first")
            return
        self._leave_cards()
        self.send_message("Explain this Python code:\n```python\n" + code + "\n```")

    def _build_code_body(self, parent):
        t = self.t
        bg = t["side"]
        card = RoundBox(parent, bg, t["entry"], t["hair"], radius=18, padx=14, pady=12)
        card.pack(fill="x", padx=4, pady=(0, 14))
        ci = card.inner
        tk.Label(ci, text="Playground", font=self.F(-2), fg=t["muted"], bg=t["entry"], anchor="w").pack(fill="x")
        tk.Label(ci, text="Run Python here", font=self.F(1, "bold"), fg=t["txt"], bg=t["entry"],
                 anchor="w").pack(fill="x", pady=(2, 6))
        tk.Label(ci, text="Runs in a separate process and stops after 10 seconds.", font=self.F(-2),
                 fg=t["muted"], bg=t["entry"], anchor="w", justify="left", wraplength=200).pack(fill="x")
        self._build_snippets_section(parent)
        tk.Label(parent, text="Examples", font=self.F(-1, "bold"), fg=t["muted"], bg=bg).pack(
            anchor="w", padx=14, pady=(12, 4))
        for title, code in EXAMPLES:
            rb = RoundBox(parent, bg, bg, None, radius=14, padx=4, pady=0)
            rb.pack(fill="x", padx=4, pady=1)
            lbl = tk.Label(rb.inner, text=title, anchor="w", font=self.F(-1), fg=t["muted"], bg=bg,
                           padx=10, pady=5)
            lbl.pack(fill="x")
            self._bind_tree(rb, lambda rb=rb, lbl=lbl: (rb.set_colors(fill=t["hover"]), lbl.config(fg=t["txt"])),
                            lambda rb=rb, lbl=lbl: (rb.set_colors(fill=bg), lbl.config(fg=t["muted"])),
                            lambda c=code: (self._code_set(c), self.code_editor.focus_set()))


    # ========================================================================= quiz
    def _render_study(self):
        if self.study_sub == "quiz":
            self._render_quiz()
        else:
            self._render_card()

    def _study_toggle(self, parent):
        t = self.t
        seg = RoundBox(parent, t["bg"], t["entry"], t["hair"], radius=17, padx=4, pady=4)
        seg.pack(pady=(0, 20))
        seg.inner.columnconfigure((0, 1), weight=1, uniform="st")
        for i, (label, sub) in enumerate((("Flashcards", "cards"), ("Quiz", "quiz"))):
            self._seg_cell(seg.inner, i, None, label, self.study_sub == sub,
                           lambda s=sub: self._set_study_sub(s), pad=16)

    def _set_study_sub(self, sub):
        self.study_sub = sub
        self._update_title()
        self._render_study()

    def _open_quiz(self):
        self.study_sub = "quiz"
        self.open_cards()

    @staticmethod
    def _short_answer(text, limit=118):
        s = " ".join(text.split())
        if len(s) <= limit:
            return s
        return s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"

    def _quiz_start(self):
        deck = self.deck
        if len(deck) < 2:
            self.show_toast("Add at least two study cards to start a quiz")
            return
        picks = random.sample(deck, min(10, len(deck)))
        shorts = {k: self._short_answer(a) for k, a in deck}
        qs = []
        for k, a in picks:
            correct = shorts[k]
            others = list({v for kk, v in shorts.items() if kk != k and v != correct})
            random.shuffle(others)
            opts = [correct] + others[:3]
            random.shuffle(opts)
            qs.append({"key": k, "q": self._card_question(k), "opts": opts,
                       "correct": opts.index(correct), "full": a})
        self.quiz = {"qs": qs, "i": 0, "score": 0, "picked": None, "missed": [], "done": False}
        self._render_quiz()

    def _quiz_pick(self, idx):
        q = self.quiz
        if not q or q["done"] or q["picked"] is not None:
            return
        cur = q["qs"][q["i"]]
        q["picked"] = idx
        if idx == cur["correct"]:
            q["score"] += 1
        else:
            q["missed"].append(cur["key"])
        self._render_quiz()

    def _quiz_next(self):
        q = self.quiz
        if not q or q["picked"] is None:
            return
        q["i"] += 1
        q["picked"] = None
        if q["i"] >= len(q["qs"]):
            q["done"] = True
            total = len(q["qs"])
            best, best_total = self.quiz_best
            if not best_total or q["score"] / total > best / best_total:
                self.quiz_best = [q["score"], total]
            self._save_settings()
        self._render_quiz()

    def _quiz_review_missed(self):
        q = self.quiz
        keys = [k for k in (q["missed"] if q else [])]
        for k in keys:
            self.known.discard(k)
        self._save_settings()
        order = [k for k, _ in self.deck]
        if keys and keys[0] in order:
            self.card_i = order.index(keys[0])
        self.revealed = False
        self._set_study_sub("cards")
        self._refresh_study()

    def _quiz_key(self, ch):
        q = self.quiz
        if self.mode != "cards" or self.study_sub != "quiz" or not q or q["done"]:
            return None
        if isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
            return None
        i = "1234".find(ch) if ch in "1234" else "abcd".find(ch.lower())
        if i < 0 or i >= len(q["qs"][q["i"]]["opts"]):
            return None
        self._quiz_pick(i)
        return "break"

    def _quiz_enter(self):
        if self.mode != "cards" or self.study_sub != "quiz" or isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
            return None
        q = self.quiz
        if q is None:
            self._quiz_start()
        elif q["done"]:
            self._quiz_start()
        elif q["picked"] is not None:
            self._quiz_next()
        else:
            return None
        return "break"

    def _quiz_option(self, parent, idx, text, state, W):
        t = self.t
        bg = t["bg"]
        fill = {"idle": t["entry"], "right": _mix(t["entry"], t["success"], 0.18),
                "wrong": _mix(t["entry"], t["danger"], 0.18), "dim": t["entry"]}[state]
        outline = {"idle": t["border"], "right": t["success"], "wrong": t["danger"], "dim": t["hair"]}[state]
        rb = RoundBox(parent, bg, fill, outline, radius=18, padx=16, pady=11)
        rb.pack(fill="x", pady=5)
        row = tk.Frame(rb.inner, bg=fill)
        row.pack(fill="x")
        if state == "right":
            self.icon_label(row, "check", 11, t["success"], fill, width=2).pack(side="left")
        elif state == "wrong":
            self.icon_label(row, "close", 10, t["danger"], fill, width=2).pack(side="left")
        else:
            tk.Label(row, text="ABCD"[idx], font=self.F(0, "bold"), width=2, bg=fill,
                     fg=t["accent"] if state == "idle" else t["muted"]).pack(side="left")
        tk.Label(row, text=text, font=self.F(0), fg=t["txt"] if state != "dim" else t["muted"], bg=fill,
                 anchor="w", justify="left", wraplength=W - 140).pack(side="left", fill="x", expand=True,
                                                                     padx=(8, 0))
        if state == "idle":
            self._bind_tree(rb, lambda: rb.set_colors(fill=t["hover"], outline=t["accent"]),
                            lambda: rb.set_colors(fill=t["entry"], outline=t["border"]),
                            lambda: self._quiz_pick(idx))

    def _render_quiz(self):
        cv = self.cards_scroll.body
        for w in cv.winfo_children():
            w.destroy()
        t, bg, W = self.t, self.t["bg"], 640
        n = len(self.deck)
        col = tk.Frame(cv, bg=bg)
        col.pack(expand=True, pady=10)
        tk.Frame(col, width=W, height=1, bg=bg).pack()
        self._study_toggle(col)
        q = self.quiz
        best, best_total = self.quiz_best

        if q is None:                                            # start screen
            card = RoundBox(col, bg, t["entry"], t["border"], radius=30, padx=38, pady=34)
            card.pack(fill="x")
            ci = card.inner
            tk.Label(ci, text="Test yourself", font=(self.ui_font, self.font_size + 7, "bold"), fg=t["txt"],
                     bg=t["entry"], anchor="w").pack(fill="x")
            tk.Label(ci, text=f"{min(10, n)} multiple-choice questions from your study cards. "
                              "You'll see the right answer after each one.", font=self.F(0), fg=t["muted"],
                     bg=t["entry"], anchor="w", justify="left", wraplength=W - 130).pack(fill="x", pady=(10, 0))
            if best_total:
                tk.Label(ci, text=f"Best score: {best} / {best_total}", font=self.F(0, "bold"),
                         fg=t["success"], bg=t["entry"], anchor="w").pack(fill="x", pady=(14, 0))
            GlassButton(col, self, "Start quiz", self._quiz_start, primary=True, height=44, pad=40).pack(
                pady=(24, 0))
            tk.Label(col, text="Press 1–4 or A–D to answer  ·  Enter for the next question",
                     font=self.F(-3), fg=t["muted"], bg=bg).pack(pady=(14, 0))
        elif q["done"]:                                          # results
            total = len(q["qs"])
            ratio = q["score"] / total
            msg = ("Perfect score!" if ratio == 1 else "Great work!" if ratio >= 0.8 else
                   "Good effort, keep going." if ratio >= 0.5 else "Keep practising, you'll get there.")
            card = RoundBox(col, bg, t["entry"], t["border"], radius=30, padx=38, pady=34)
            card.pack(fill="x")
            ci = card.inner
            tk.Label(ci, text=f"{q['score']} / {total}", font=(self.ui_font, 38, "bold"), fg=t["txt"],
                     bg=t["entry"]).pack()
            tk.Label(ci, text=msg, font=self.F(1, "bold"), fg=t["success"] if ratio >= 0.8 else t["txt"],
                     bg=t["entry"]).pack(pady=(4, 0))
            tk.Label(ci, text=f"Best score: {self.quiz_best[0]} / {self.quiz_best[1]}", font=self.F(-1),
                     fg=t["muted"], bg=t["entry"]).pack(pady=(8, 0))
            btns = tk.Frame(col, bg=bg)
            btns.pack(pady=(24, 0))
            if q["missed"]:
                GlassButton(btns, self, f"Review missed ({len(q['missed'])})", self._quiz_review_missed,
                            primary=False, height=44, pad=26).pack(side="left", padx=6)
            GlassButton(btns, self, "Try again", self._quiz_start, primary=True, height=44, pad=34).pack(
                side="left", padx=6)
        else:                                                    # a question
            cur = q["qs"][q["i"]]
            total = len(q["qs"])
            top = tk.Frame(col, bg=bg)
            top.pack(fill="x")
            tk.Label(top, text=f"Question {q['i'] + 1} of {total}", font=self.F(-1), fg=t["muted"],
                     bg=bg).pack(side="left")
            tk.Label(top, text=f"Score {q['score']}", font=self.F(-1), fg=t["muted"], bg=bg).pack(side="right")
            bar = tk.Canvas(col, width=W, height=8, bg=bg, highlightthickness=0)
            bar.pack(pady=(8, 16))
            bar.create_line(4, 4, W - 4, 4, width=6, capstyle="round", fill=t["hair"])
            done = q["i"] + (1 if q["picked"] is not None else 0)
            if done:
                bar.create_line(4, 4, max(8, int((W - 4) * done / total)), 4, width=6, capstyle="round",
                                fill=t["accent"])
            tk.Label(col, text=cur["q"], font=(self.ui_font, self.font_size + 6, "bold"), fg=t["txt"], bg=bg,
                     anchor="w", justify="left", wraplength=W - 20).pack(fill="x", pady=(0, 12))
            for i, opt in enumerate(cur["opts"]):
                state = "idle"
                if q["picked"] is not None:
                    state = "right" if i == cur["correct"] else "wrong" if i == q["picked"] else "dim"
                self._quiz_option(col, i, opt, state, W)
            if q["picked"] is not None:
                if q["picked"] != cur["correct"]:
                    exp = RoundBox(col, bg, t["soft"], None, radius=16, padx=16, pady=10)
                    exp.pack(fill="x", pady=(8, 0))
                    tk.Label(exp.inner, text="Answer: " + self._short_answer(cur["full"], 220), font=self.F(-1),
                             fg=t["txt"], bg=t["soft"], anchor="w", justify="left",
                             wraplength=W - 90).pack(fill="x")
                last = q["i"] + 1 >= total
                GlassButton(col, self, "See results" if last else "Next question", self._quiz_next,
                            primary=True, height=44, pad=36).pack(pady=(18, 0))
        self._refresh_study()

    # ============================================================= command palette
    # ---- focus timer, progress, daily challenge ----
    # ---- shared pop-up window ----
    def _popup(self, title):
        t = self.t
        win = tk.Toplevel(self.root, bg=t["bg"], padx=26, pady=20)
        win.title(title)
        win.transient(self.root)
        win.bind("<Escape>", lambda e: win.destroy())
        win.focus_set()
        return win

    def _text(self, parent, text, size=0, color="txt", weight="normal"):
        lbl = tk.Label(parent, text=text, font=self.F(size, weight), fg=self.t[color], bg=self.t["bg"],
                       wraplength=420, justify="left")
        lbl.pack(anchor="w", pady=3)
        return lbl

    def _button(self, parent, text, command):
        GlassButton(parent, self, text, command, primary=False, height=38, pad=24).pack(anchor="w", pady=4)

    # ---- learning path ----
    def open_path(self):
        win = self._popup("Learning path")
        done = set(self.lessons_done)
        self._text(win, f"{len(done)} of {len(LESSONS)} lessons done", 3, weight="bold")
        for i, (name, about, code) in enumerate(LESSONS):
            row = tk.Frame(win, bg=self.t["bg"])
            row.pack(fill="x", pady=2)
            self._text(row, ("\u2713 " if name in done else f"{i + 1}. ") + f"{name}: {about}")

            def start(c=code, w=win):
                current = self._code_text().strip()
                ours = [DEFAULT_CODE.strip()] + [x[2].strip() for x in LESSONS]
                if current and current not in ours and not messagebox.askyesno(
                        "Learning path", "Replace the code in your Playground?", parent=w):
                    return
                w.destroy()
                self.open_code(c)

            def mark(n=name, w=win):
                self.lessons_done = sorted(set(self.lessons_done) ^ {n})
                self._save_settings()
                w.destroy()
                self.open_path()

            btns = tk.Frame(row, bg=self.t["bg"])
            btns.pack(anchor="w")
            for label, fn in (("Open lesson", start), ("Undo" if name in done else "Mark done", mark)):
                GlassButton(btns, self, label, fn, primary=False, height=34, pad=18).pack(side="left", padx=(0, 8))

    # ---- my flashcards with spaced repetition ----
    def _cards_load(self):
        try:
            with open(MY_CARDS_PATH, encoding="utf-8") as f:
                return [c for c in json.load(f) if {"q", "a", "level", "due"} <= set(c)]
        except Exception:
            return []

    def _cards_save(self, cards):
        os.makedirs(os.path.dirname(MY_CARDS_PATH), exist_ok=True)
        with open(MY_CARDS_PATH, "w", encoding="utf-8") as f:
            json.dump(cards, f, indent=2)

    def open_my_cards(self, win=None, show=False):
        if win is None:
            win = self._popup("My flashcards")
        for child in win.winfo_children():
            child.destroy()
        cards, today = self._cards_load(), date.today().isoformat()
        due = [c for c in cards if c["due"] <= today]
        self._text(win, f"{len(due)} due today, {len(cards)} in total", 3, weight="bold")
        if due:
            card = due[0]
            self._text(win, card["q"], 2)
            if not show:
                self._button(win, "Show answer", lambda: self.open_my_cards(win, True))
            else:
                self._text(win, card["a"], 0, "muted")

                def grade(ok):
                    card["level"] = min(card["level"] + 1, len(REVIEW_DAYS) - 1) if ok else 0
                    wait = REVIEW_DAYS[card["level"]] if ok else 1
                    card["due"] = (date.today() + timedelta(days=wait)).isoformat()
                    self._cards_save(cards)
                    self.open_my_cards(win)

                self._button(win, "I got it", lambda: grade(True))
                self._button(win, "Review tomorrow", lambda: grade(False))
        self._text(win, "Add a card", 1, weight="bold")
        fields = []
        for label in ("Question", "Answer"):
            self._text(win, label, -1, "muted")
            e = tk.Entry(win, width=48, font=self.F(0), bg=self.t["entry"], fg=self.t["txt"],
                         insertbackground=self.t["txt"], relief="flat")
            e.pack(anchor="w", ipady=6)
            fields.append(e)

        def add():
            q, a = (f.get().strip() for f in fields)
            if q and a:
                self._cards_save(cards + [{"q": q, "a": a, "level": 0, "due": today}])
                self.open_my_cards(win)

        self._button(win, "Add card", add)

    def _focus_paint(self):
        m, sec = divmod(self._focus_left, 60)
        if self._focus_job:
            self._focus_lbl.config(text=f"Focus {m:02d}:{sec:02d}")
            if not self._focus_lbl.winfo_ismapped():
                self._focus_lbl.pack(side="right", padx=(8, 0), before=self._pill)
        else:
            self._focus_lbl.pack_forget()
        self._fit_title()

    def toggle_focus(self):
        if self._focus_job:
            self.root.after_cancel(self._focus_job)
            self._focus_job = None
            self._focus_finish(25 * 60 - self._focus_left)
        else:
            self._focus_base = dict(self.session)
            self._focus_end = time.monotonic() + 25 * 60
            self._focus_tick()
        self._focus_paint()

    def _focus_tick(self):
        self._focus_left = max(0, round(self._focus_end - time.monotonic()))
        if self._focus_left:
            self._focus_job = self.root.after(500, self._focus_tick)
        else:
            self._focus_job = None
            self.root.bell()
            self._focus_finish(25 * 60)
        self._focus_paint()

    def _focus_finish(self, seconds):
        """Add the minutes and show what you got done in this session."""
        minutes = int(seconds // 60)
        if minutes < 1 or self._focus_base is None:
            return
        self.focus_min += minutes
        self._save_settings()
        done = {k: self.session[k] - self._focus_base[k] for k in self.session}
        win = self._popup("Focus recap")
        self._text(win, f"{minutes} minute{'s' if minutes != 1 else ''} focused", 3, weight="bold")
        for label, key in (("Questions asked", "asked"), ("Challenges solved", "solved"), ("Cards learned", "cards")):
            self._text(win, f"{label}: {done[key]}")
        self._text(win, "Take a 5-minute break." if minutes >= 25 else "Nice work. Start again when you're ready.",
                   0, "muted")
        self._button(win, "Close", win.destroy)

    def _streak(self):
        seen, d, n = set(self.days), date.today(), 0
        while d.isoformat() in seen:
            n, d = n + 1, d - timedelta(days=1)
        return n

    def open_challenge(self):
        self.open_practice(CHALLENGE_SET[date.today().toordinal() % len(CHALLENGE_SET)]["key"])

    def _palette_items(self):
        items = [("New chat", "Ctrl+N", self.new_chat),
                 ("Search chats", "Ctrl+K", self.focus_search),
                 ("Open study cards", "", self.open_cards),
                 ("Start a quiz", "", self._open_quiz),
                 ("Open the Playground", "", self.open_code),
                 ("Open Practice", "", self.open_practice),
                 ("Change tutor mode or level", "", lambda: self._mode_menu(self._mode_chip)),
                 ("Keyboard shortcuts", "", self._shortcuts_sheet),
                 ("Open Notes", "", self.open_notes),
                 ("Start or stop focus timer", "25 min", self.toggle_focus),
                 ("Open learning path", "", self.open_path),
                 ("Switch AI model", "", lambda: self._model_menu(self._pill)),
                 ("Review my flashcards", "", self.open_my_cards),
                 ("Show my progress", "", self.open_progress),
                 ("Today's coding challenge", "", self.open_challenge),
                 ("Switch theme", "", self.toggle_theme),
                 ("Settings", "", self.open_settings),
                 ("Export history", "", self.export_history),
                 ("Load history into the window", "", self.load_history_to_chat),
                 ("Save this chat as Markdown", "", self.save_chat)]
        if self.mode == "chat" and len(self.messages) >= 2:
            items.append(("Retry the last answer", "", self.regenerate))
        for title, code in EXAMPLES:
            items.append(("Example: " + title, "Playground", lambda c=code: self.open_code(c)))
        try:
            seen = []
            for e in reversed(self.controller.storage.load_history()):
                topic = str(e.get("user", "")).strip()
                if topic and topic not in seen:
                    seen.append(topic)
            for topic in seen[:25]:
                short = " ".join(topic.split())
                short = short if len(short) <= 60 else short[:59] + "…"
                items.append(("Chat: " + short, "",
                              lambda x=topic: (self._leave_cards(), self.open_topic(x))))
        except Exception:
            pass
        for n in reversed(self.notes[-15:]):
            title = " ".join((n["q"] or "Saved answer").split())
            items.append(("Note: " + (title if len(title) <= 60 else title[:59] + "…"), "",
                          lambda nn=n: (self.open_notes(), self.root.after(80, lambda: self._jump_to_note(nn)))))
        return items

    def open_palette(self):
        if self._pal is not None and self._pal.winfo_exists():
            self._close_palette()
            return
        t = self.t
        mw = self.main.winfo_width()
        width = 560 if mw <= 1 else max(min(560, mw - 40), 320)
        box = RoundBox(self.main, t["bg"], t["entry"], t["border"], radius=22, padx=12, pady=12)
        box.place(relx=0.5, y=64, anchor="n", width=width)
        tk.Misc.lift(box)
        self._pal, self._pal_sel = box, 0
        top = tk.Frame(box.inner, bg=t["entry"])
        top.pack(fill="x", pady=(2, 8))
        self.icon_label(top, "search", 12, t["muted"], t["entry"]).pack(side="left", padx=(6, 10))
        ent = tk.Entry(top, bg=t["entry"], fg=t["txt"], bd=0, highlightthickness=0, font=self.F(2),
                       insertbackground=t["txt"])
        ent.pack(side="left", fill="x", expand=True)
        tk.Label(top, text="Esc", font=self.F(-3), fg=t["muted"], bg=t["entry"]).pack(side="right", padx=6)
        tk.Frame(box.inner, height=1, bg=t["hair"]).pack(fill="x", pady=(0, 6))
        self._pal_list = tk.Frame(box.inner, bg=t["entry"])
        self._pal_list.pack(fill="x")
        self._pal_ent = ent
        ent.bind("<KeyRelease>", lambda e: None if e.keysym in ("Up", "Down", "Return", "Escape")
                 else (self._pal_reset(), self._pal_refresh()))
        ent.bind("<Up>", lambda e: self._pal_move(-1))
        ent.bind("<Down>", lambda e: self._pal_move(1))
        ent.bind("<Return>", lambda e: (self._pal_run(self._pal_sel), "break")[1])
        ent.bind("<Escape>", lambda e: (self._close_palette(), "break")[1])
        ent.bind("<Control-p>", lambda e: (self._close_palette(), "break")[1])
        ent.bind("<FocusOut>", lambda e: self.root.after(160, self._palette_blur))
        self._pal_items = self._palette_items()
        self._pal_refresh()
        ent.focus_set()

    def _pal_reset(self):
        self._pal_sel = 0

    def _pal_refresh(self):
        if self._pal is None or not self._pal.winfo_exists():
            return
        t = self.t
        words = self._pal_ent.get().lower().split()
        shown = [it for it in self._pal_items if all(w in it[0].lower() for w in words)][:8]
        self._pal_shown = shown
        self._pal_sel = min(self._pal_sel, max(len(shown) - 1, 0))
        for w in self._pal_list.winfo_children():
            w.destroy()
        if not shown:
            tk.Label(self._pal_list, text="No matching commands", font=self.F(0), fg=t["muted"],
                     bg=t["entry"], pady=14).pack()
            return
        for i, (label, hint, _fn) in enumerate(shown):
            base = t["soft"] if i == self._pal_sel else t["entry"]
            rb = RoundBox(self._pal_list, t["entry"], base, None, radius=12, padx=10, pady=0)
            rb.pack(fill="x", pady=1)
            row = tk.Frame(rb.inner, bg=base)
            row.pack(fill="x")
            lbl = tk.Label(row, text=label, font=self.F(0, "bold" if i == self._pal_sel else "normal"),
                           fg=t["txt"], bg=base, anchor="w", pady=7)
            lbl.pack(side="left")
            if hint:
                tk.Label(row, text=hint, font=self.F(-2), fg=t["muted"], bg=base).pack(side="right")
            self._bind_tree(rb, lambda rb=rb: rb.set_colors(fill=t["hover"]),
                            lambda rb=rb, b=base: rb.set_colors(fill=b), lambda i=i: self._pal_run(i))

    def _pal_move(self, d):
        if self._pal_shown:
            self._pal_sel = (self._pal_sel + d) % len(self._pal_shown)
            self._pal_refresh()
        return "break"

    def _pal_run(self, i):
        if not (0 <= i < len(self._pal_shown)):
            return
        fn = self._pal_shown[i][2]
        self._close_palette()
        self.root.after(40, fn)

    def _palette_blur(self):
        if self._pal is None or not self._pal.winfo_exists():
            return
        f = self.root.focus_get()
        if f is None or not str(f).startswith(str(self._pal)):
            self._close_palette()

    def _close_palette(self):
        if self._pal is not None:
            try:
                self._pal.destroy()
            except tk.TclError:
                pass
            self._pal = None
        try:
            if self.mode == "chat":
                self.input.focus_set()
            elif self.mode == "cards":
                self.root.focus_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------ toast / keys
    def show_toast(self, text, action=None, ms=5000):
        self._dismiss_toast()
        t = self.t
        box = RoundBox(self.main, t["bg"], t["toast_bg"], t["border"], radius=20, padx=8, pady=2)
        tk.Label(box.inner, text=text, bg=t["toast_bg"], fg=t["toast_fg"], font=self.F(-1), padx=12,
                 pady=8).pack(side="left")
        if action:
            label, fn = action
            b = tk.Label(box.inner, text=label, bg=t["toast_bg"], fg=t["toast_accent"],
                         font=self.F(-1, "bold"), padx=12, pady=8, cursor="hand2")
            b.pack(side="left")
            b.bind("<Button-1>", lambda e: (self._dismiss_toast(), fn()))
        box.place(relx=0.5, rely=0.82, anchor="center")
        box.lift()
        self._toast = box
        self._toast_job = self.root.after(ms, self._dismiss_toast)

    def _dismiss_toast(self):
        if self._toast_job:
            try:
                self.root.after_cancel(self._toast_job)
            except tk.TclError:
                pass
            self._toast_job = None
        if self._toast is not None:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
            self._toast = None

    def _bind_shortcuts(self):
        r = self.root
        r.bind("<Control-n>", lambda e: (self.new_chat(), "break")[1])
        r.bind("<Control-k>", lambda e: (self.focus_search(), "break")[1])
        r.bind("<Escape>", lambda e: (self.stop_generation(), "break")[1])
        r.bind("<space>", lambda e: self._cards_key(lambda: None if self.revealed else self._card_reveal()))
        r.bind("<Return>", lambda e: self._cards_key(lambda: self._card_known() if self.revealed else self._card_reveal())
               or self._quiz_enter())
        r.bind("<Control-p>", lambda e: (self.open_palette(), "break")[1])
        r.bind("<Key>", lambda e: self._quiz_key(e.char) if e.char and len(e.char) == 1 and e.char in "1234abcdABCD" else None)
        r.bind("<Left>", lambda e: self._cards_key(lambda: self._card_review() if self.revealed else None))