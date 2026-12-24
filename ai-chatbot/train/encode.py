"""Turns a chat example into token ids where only the assistant's reply counts toward the loss."""

def encode_example(tokenizer, messages, max_len=512):
    """messages: [{'role','content'}...] ending with the assistant reply. Returns (input_ids, labels)."""
    full = tokenizer.apply_chat_template(messages, tokenize=False)
    prompt = tokenizer.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True)
    bos = tokenizer.bos_token
    add_special = bool(bos) and not full.startswith(bos)
    full_ids = tokenizer(full, add_special_tokens=add_special)["input_ids"]
    prompt_ids = tokenizer(prompt, add_special_tokens=add_special)["input_ids"]
    cut = len(prompt_ids) if full_ids[:len(prompt_ids)] == prompt_ids else 0
    labels = [-100] * cut + full_ids[cut:]
    return full_ids[:max_len], labels[:max_len]