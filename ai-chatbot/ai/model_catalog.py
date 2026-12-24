"""Models the app can use, and which one is selected."""
import json
import os

CHOICE_PATH = os.path.join("data", "model_choice.json")

# dtype: float32 is the safest on any CPU. bfloat16 halves the RAM, which a 1.5B model needs on 8 GB.
MODELS = [
    {"id": "TinyLlama/TinyLlama-1.1B-Chat-v1.0", "name": "TinyLlama 1.1B Chat",
     "note": "Fast and light, but the weakest answers.", "dtype": "float32",
     "download": "2.2 GB", "ram": "4.5 GB", "rep": 1.2},
    {"id": "Qwen/Qwen2.5-Coder-0.5B-Instruct", "name": "Qwen2.5-Coder 0.5B",
     "note": "Very small and fast, trained on code.", "dtype": "float32",
     "download": "1 GB", "ram": "2 GB", "rep": 1.05},
    {"id": "Qwen/Qwen2.5-Coder-1.5B-Instruct", "name": "Qwen2.5-Coder 1.5B",
     "note": "Best for Python code. Recommended.", "dtype": "bfloat16",
     "download": "3.1 GB", "ram": "3.5 GB", "rep": 1.05},
    {"id": "Qwen/Qwen2.5-1.5B-Instruct", "name": "Qwen2.5 1.5B Instruct",
     "note": "Better at plain-language explanations.", "dtype": "bfloat16",
     "download": "3.1 GB", "ram": "3.5 GB", "rep": 1.05},
]
DEFAULT_ID = MODELS[0]["id"]

SYSTEM_INSTRUCTION = (
    "You are StudyPYBot, a specialized Python Tutor. "
    "Your ONLY goal is to provide Python Study Guides. "
    "If the user says 'Hello' or 'Hi', respond with: 'Hello! I am StudyPYBot. How can I help you with Python today?' "
    "STRICT RULES: 1. Only discuss Python. 2. Keep responses direct. "
    "3. Put code in ```python blocks and make sure it is correct and runs. "
    "4. Structure: Concept -> Definition -> 2-question Quiz."
)

# Created by train/train_lora.py. It shows up in the model picker once the folder exists.
LOCAL_DIR = "models/studypy-tuned"


def all_models():
    models = list(MODELS)
    if os.path.isfile(os.path.join(LOCAL_DIR, "config.json")):
        models.append({"id": LOCAL_DIR, "name": "My trained model", "note": "Fine-tuned on your own data.",
                       "dtype": "float32", "download": "0 GB", "ram": "2-6 GB", "rep": 1.05})
    return models


def get_model(model_id):
    return next((m for m in all_models() if m["id"] == model_id), MODELS[0])


def load_choice():
    try:
        with open(CHOICE_PATH, encoding="utf-8") as f:
            wanted = json.load(f).get("model_id", DEFAULT_ID)
        return wanted if any(m["id"] == wanted for m in all_models()) else DEFAULT_ID
    except Exception:
        return DEFAULT_ID


def save_choice(model_id):
    try:
        os.makedirs(os.path.dirname(CHOICE_PATH), exist_ok=True)
        with open(CHOICE_PATH, "w", encoding="utf-8") as f:
            json.dump({"model_id": model_id}, f)
    except OSError:
        pass


def is_downloaded(model_id):
    """True if the weights are already in the Hugging Face cache (no download needed)."""
    if os.path.isdir(model_id):
        return True
    try:
        from huggingface_hub import try_to_load_from_cache
        return isinstance(try_to_load_from_cache(model_id, "model.safetensors"), str)
    except Exception:
        return False