import gc
from threading import Event, Thread

import torch
import transformers
from transformers import (AutoModelForCausalLM, AutoTokenizer, StoppingCriteria, StoppingCriteriaList,
                          TextIteratorStreamer)

from ai.model_catalog import DEFAULT_ID, SYSTEM_INSTRUCTION, get_model

STOP_WORDS = ["<|user|>", "Script:", "User:"]


class _StopFlag(StoppingCriteria):
    """Lets us end generation early (Stop button, stop words) instead of letting it run on."""
    def __init__(self, flag):
        self.flag = flag

    def __call__(self, input_ids, scores, **kwargs):
        return torch.full((input_ids.shape[0],), self.flag.is_set(), dtype=torch.bool, device=input_ids.device)


def _dtype_kwarg():
    """transformers 4.56+ renamed torch_dtype to dtype."""
    try:
        major, minor = (int(p) for p in transformers.__version__.split(".")[:2])
        return "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
    except ValueError:
        return "torch_dtype"


class StudyPYModel:
    def __init__(self, model_id=DEFAULT_ID):
        self.device = "cpu"
        self.model = self.tokenizer = self.spec = None
        self.model_id = None
        self.load(model_id)

    def unload(self):
        self.model = self.tokenizer = None
        gc.collect()

    def load(self, model_id):
        """Load a model, freeing the previous one first so 8 GB of RAM is enough."""
        self.unload()
        spec = get_model(model_id)
        print(f"Loading StudyPYBot with {spec['id']}...")
        tokenizer = AutoTokenizer.from_pretrained(spec["id"])
        dtype = torch.bfloat16 if spec["dtype"] == "bfloat16" else torch.float32
        model = AutoModelForCausalLM.from_pretrained(spec["id"], low_cpu_mem_usage=True,
                                                     **{_dtype_kwarg(): dtype})
        model.to(self.device).eval()
        self.tokenizer, self.model, self.spec, self.model_id = tokenizer, model, spec, spec["id"]

    def _system(self, style="", reference=""):
        text = f"{SYSTEM_INSTRUCTION} {style}".strip()
        if reference:
            text += ("\n\nReference material from the learner's own checked notes. Use it when it answers the "
                     "question and do not contradict it:\n" + reference)
        return text

    def generate_streaming_response(self, user_input, history="", style="", reference=""):
        if self.model is None:
            yield "The AI model isn't loaded. Pick one from the status pill at the top."
            return
        tok = self.tokenizer
        messages = [{"role": "system", "content": self._system(style, reference)},
                    {"role": "user", "content": f"{history}\n{user_input}".strip()}]
        # Each model has its own chat format; the tokenizer knows it.
        prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        add_special = bool(tok.bos_token) and not prompt.startswith(tok.bos_token)
        inputs = tok(prompt, return_tensors="pt", add_special_tokens=add_special).to(self.device)
        streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True)
        stop = Event()
        generation_kwargs = dict(
            input_ids=inputs["input_ids"],
            attention_mask=inputs.get("attention_mask"),
            streamer=streamer,
            max_new_tokens=500,
            do_sample=False,                       # keeps answers consistent
            repetition_penalty=self.spec["rep"],
            use_cache=True,
            pad_token_id=tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id,
            eos_token_id=tok.eos_token_id,
            stopping_criteria=StoppingCriteriaList([_StopFlag(stop)]),
        )
        Thread(target=self.model.generate, kwargs=generation_kwargs, daemon=True).start()
        try:
            for new_text in streamer:
                if any(word in new_text for word in STOP_WORDS):
                    break
                yield new_text
        finally:
            stop.set()                             # also runs when the Stop button closes this generator