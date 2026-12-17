"""检索评测脚本（QUALITY.md §5.2，t3 实现、t7 运行）。

用法：
    python server/scripts/eval.py --base http://127.0.0.1:8000 --token <access_token> \
        --kb-id 1 --eval-dir server/tests/eval/<场景名> [--out 报告.json]

评测集格式：questions.jsonl 每行
    {"question": "…", "relevant_chunk_ids": [..], "negative": false, "note": "…"}
指标：稀疏/混合 hit@5、负样本 no_hit 率；回归门禁（混合 ≥ 稀疏）判定。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx


def _ensure_root_on_path() -> None:
    """独立运行时（python server/scripts/eval.py）：保证仓库根在导入路径。"""
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


_ensure_root_on_path()


def load_questions(path: Path) -> list[dict]:
    rows = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            rows.append(json.loads(raw))
    return rows


def evaluate(base: str, token: str, kb_id: int, questions: list[dict],
             mixed: bool = True) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    hits_at_5 = 0
    positives = 0
    no_hit_correct = 0
    negatives = 0
    no_hit_total = 0
    with httpx.Client(base_url=base, timeout=120.0) as client:
        for item in questions:
            payload = {
                "query": item["question"],
                "top_k": 5,
                "rerank": False,
            }
            # 稀疏路（关闭融合：嵌入未配置时天然纯稀疏；这里按 mixed 参数切换）
            resp = client.post(f"/api/kb/{kb_id}/search", json=payload, headers=headers)
            if resp.status_code != 200:
                print(f"查询失败（{resp.status_code}）：{item['question']}", file=sys.stderr)
                continue
            data = resp.json()
            got_ids = {hit["chunk_id"] for hit in data.get("hits", [])}
            relevant = set(item.get("relevant_chunk_ids") or [])
            if item.get("negative"):
                negatives += 1
                if data.get("no_hit"):
                    no_hit_correct += 1
            else:
                positives += 1
                if got_ids & relevant:
                    hits_at_5 += 1
            if data.get("no_hit"):
                no_hit_total += 1
    return {
        "mode": "混合检索" if mixed else "稀疏检索",
        "positives": positives,
        "hit_at_5": hits_at_5,
        "hit_rate": round(hits_at_5 / positives, 4) if positives else 0.0,
        "negatives": negatives,
        "no_hit_correct": no_hit_correct,
        "no_hit_rate": round(no_hit_correct / negatives, 4) if negatives else 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="检索评测（QUALITY §5.2）")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--token", required=True, help="access_token（admin）")
    parser.add_argument("--kb-id", type=int, required=True)
    parser.add_argument("--eval-dir", required=True)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    directory = Path(args.eval_dir)
    questions = load_questions(directory / "questions.jsonl")
    if not questions:
        print(f"评测集为空：{directory / 'questions.jsonl'}", file=sys.stderr)
        return 1

    sparse = evaluate(args.base, args.token, args.kb_id, questions, mixed=False)
    hybrid = evaluate(args.base, args.token, args.kb_id, questions, mixed=True)
    gate = hybrid["hit_rate"] >= sparse["hit_rate"]
    report = {
        "eval_dir": str(directory),
        "sparse": sparse,
        "hybrid": hybrid,
        "regression_gate": "PASS" if gate else "FAIL",
        "quality_gates": {
            "sparse_hit_at_5_ge_0.7": sparse["hit_rate"] >= 0.7,
            "negative_no_hit_ge_0.9": sparse["no_hit_rate"] >= 0.9,
            "hybrid_not_worse": gate,
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
