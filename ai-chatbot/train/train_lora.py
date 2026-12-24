"""Fine-tunes a small model with LoRA on your data, then saves it where the model picker finds it.

Run from the project folder:
    python train/build_dataset.py
    python train/train_lora.py                      (0.5B model, about 30-90 minutes on a CPU)
    python train/train_lora.py --base Qwen/Qwen2.5-Coder-1.5B-Instruct --epochs 2   (slower, needs about 10 GB RAM)
Needs:  pip install peft
"""
import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import torch
import transformers
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

from ai.model_catalog import LOCAL_DIR
from train.encode import encode_example


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen2.5-Coder-0.5B-Instruct")
    ap.add_argument("--data", default=os.path.join("data", "train.jsonl"))
    ap.add_argument("--out", default=LOCAL_DIR)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--accum", type=int, default=8, help="examples per optimizer step")
    ap.add_argument("--max-len", type=int, default=512)
    ap.add_argument("--limit", type=int, default=0, help="use only the first N examples (quick test)")
    args = ap.parse_args()

    with open(args.data, encoding="utf-8") as f:
        rows = [json.loads(line)["messages"] for line in f if line.strip()]
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        sys.exit("No training examples. Run: python train/build_dataset.py")
    torch.set_num_threads(os.cpu_count() or 4)
    random.seed(0)

    print(f"Loading {args.base} ...")
    tok = AutoTokenizer.from_pretrained(args.base)
    major, minor = (int(p) for p in transformers.__version__.split(".")[:2])
    dtype_key = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
    model = AutoModelForCausalLM.from_pretrained(args.base, low_cpu_mem_usage=True, **{dtype_key: torch.float32})
    config = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(model, config)
    model.print_trainable_parameters()
    model.train()
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr)

    data = [encode_example(tok, m, args.max_len) for m in rows]
    total = args.epochs * len(data)
    done, start, running = 0, time.time(), []
    for epoch in range(args.epochs):
        random.shuffle(data)
        for i, (ids, labels) in enumerate(data):
            out = model(input_ids=torch.tensor([ids]), labels=torch.tensor([labels]))
            (out.loss / args.accum).backward()
            running.append(out.loss.item())
            done += 1
            if done % args.accum == 0 or i == len(data) - 1:
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                optimizer.zero_grad()
            if done % 10 == 0 or done == total:
                left = (time.time() - start) / done * (total - done)
                print(f"epoch {epoch + 1}/{args.epochs}  example {done}/{total}  "
                      f"loss {sum(running[-10:]) / len(running[-10:]):.3f}  about {left / 60:.0f} min left", flush=True)

    print("Merging and saving ...")
    model = model.merge_and_unload()
    model.eval()
    os.makedirs(args.out, exist_ok=True)
    model.save_pretrained(args.out)
    tok.save_pretrained(args.out)
    print(f"Saved to {args.out}. Restart the app and pick 'My trained model' from the status pill.")


if __name__ == "__main__":
    main()