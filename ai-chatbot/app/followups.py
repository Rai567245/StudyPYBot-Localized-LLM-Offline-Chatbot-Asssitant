"""One-click follow-up questions shown under the latest answer."""
FOLLOW_UPS = [
    ("Explain simpler", "Explain your last answer again in simpler words, like I'm a beginner."),
    ("Show an example", "Show a short Python code example for your last answer."),
    ("Quiz me", "Give me a short quiz about your last answer."),
]
FOLLOW_UP_PROMPTS = {prompt for _label, prompt in FOLLOW_UPS}