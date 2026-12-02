# -*- coding: utf-8 -*-
"""CI 检查：题库题干不能出现在提示词/示例里（防泄漏）。

为什么需要：题干一旦进了 system prompt 或 few-shot 示例，等于把考题提前喂给模型，
指标虚高且靠肉眼查不出来。这里用连续 8 个汉字的 n-gram 重合做粗筛——它抓不到
语义相近的改写，但能抓住"整句搬进提示词"这种最常见的失误。

用法（backend 目录）：
    python scripts/check_eval_leak.py --questions eval/candidates_v2_full.json
    python scripts/check_eval_leak.py --questions eval/eval_set_v1.json
退出码：0=无泄漏；1=发现泄漏
"""
import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PROMPT_ROOTS = ["app/services/agent", "app/services/tools", "app/prompts", "eval"]
NGRAM = 8
SUFFIXES = (".py", ".md", ".txt", ".json", ".yaml", ".yml")


def cjk(text: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fff]", text))


def grams(text: str, n: int = NGRAM) -> set:
    clean = cjk(text)
    return {clean[i:i + n] for i in range(max(0, len(clean) - n + 1))}


def load_questions(path: str) -> list:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data = data.get("items", [])
    out = []
    for item in data:
        if item.get("decision") == "drop":
            continue
        question = item.get("question") or ""
        if question:
            out.append((item.get("id") or item.get("review_index") or "?", question))
    return out


def corpus_files(skip_path: str) -> list:
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files = []
    for root in PROMPT_ROOTS:
        for path in glob.glob(os.path.join(base, root, "**", "*"), recursive=True):
            if not path.endswith(SUFFIXES) or os.path.isdir(path):
                continue
            if os.path.abspath(path) == os.path.abspath(skip_path):
                continue
            # 题库自身与候选文件不是"提示词"，扫进来会把同题互比成泄漏
            name = os.path.basename(path)
            if name.startswith(("candidates_", "eval_set", "baseline")):
                continue
            if os.sep + "reports" + os.sep in path:
                continue
            files.append(path)
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", required=True)
    ap.add_argument("--ngram", type=int, default=NGRAM)
    args = ap.parse_args()

    questions = load_questions(args.questions)
    files = corpus_files(args.questions)
    print(f"题数: {len(questions)}，扫描文件: {len(files)}")

    hits = 0
    for qid, question in questions:
        q_grams = grams(question, args.ngram)
        if not q_grams:
            continue
        for path in files:
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except (UnicodeDecodeError, OSError):
                continue
            shared = q_grams & grams(text, args.ngram)
            if shared:
                hits += 1
                rel = os.path.relpath(path, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                print(f"  [泄漏] {qid}: {sorted(shared)[:2]} ← {rel}")
                break

    if hits:
        print(f"发现 {hits} 条题干与提示词/示例重合，先改题或改提示词")
        return 1
    print("无泄漏")
    return 0


if __name__ == "__main__":
    sys.exit(main())
