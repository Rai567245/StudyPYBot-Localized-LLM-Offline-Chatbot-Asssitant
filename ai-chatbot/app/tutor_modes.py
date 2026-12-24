"""Tutor modes and levels. Their text is added to the model's instructions."""

_SKIP = "For this conversation ignore rule 4 above (the Concept, Definition, Quiz structure). "

MODES = [
    ("explain", "Explain", "Concept, definition and a short quiz", ""),
    ("quiz", "Quiz me", "Asks one question at a time and checks your answers",
     _SKIP + "Act as a quiz coach: ask ONE short question at a time about the topic, wait for my answer, "
             "then say if it is right, correct it briefly, and ask the next question."),
    ("debug", "Debug helper", "Finds the cause of an error and shows the fix",
     _SKIP + "Act as a debugging helper: find the cause of the problem, explain it in plain words, then show "
             "the corrected code in a ```python block. If you need the error message, ask for it."),
    ("review", "Code review", "Reviews code you paste",
     _SKIP + "Act as a code reviewer: say what is good, what could break, and give one concrete improvement "
             "with a short code example."),
]

LEVELS = [
    ("beginner", "Beginner", "Very simple words and small examples",
     "Explain for a complete beginner: very simple words, short sentences, one small example, and explain "
     "any technical word you use."),
    ("intermediate", "Intermediate", "Balanced (default)", ""),
    ("advanced", "Advanced", "Short answers with edge cases",
     "The learner knows the basics: be concise, skip beginner explanations, and mention edge cases and "
     "best practices."),
]

MODE_KEYS = [m[0] for m in MODES]
LEVEL_KEYS = [lv[0] for lv in LEVELS]


def _find(table, key):
    return next((row for row in table if row[0] == key), table[0])


def style_text(mode, level):
    parts = [_find(MODES, mode)[3], _find(LEVELS, level)[3]]
    return " ".join(p for p in parts if p)


def chip_label(mode, level):
    return f"{_find(MODES, mode)[1]} · {_find(LEVELS, level)[1]}"