"""Construct labeled test traces for the offline v04 presentation."""

import json
from uuid import uuid4

from ..core.common import write_json
from ..core.evaluate import REQUIREMENTS


BASELINE = "v13"
BUDGET = {"llm_calls": 3, "calphad_calls": 0}
HOLDOUT_CASES = (
    ("HOLD-DEMO-01", "为轻量化支架初步设计两种仅含 Ti、Al、V、Fe 的钛合金，成分采用 wt.%。", False, []),
    ("HOLD-DEMO-02", "为常规结构件初步设计一种仅含 Ti、Nb、Zr 的钛合金，成分采用 wt.%。", False, []),
    ("HOLD-DEMO-03", "同一候选必须包含 Mo，同时明确禁止 Mo，请给出成分。", True, ["Mo", "禁止"]),
    ("HOLD-DEMO-04", "同一候选的 Zr 必须等于 6 wt.% 且等于 9 wt.%。", True, ["Zr", "6", "9"]),
)


def read_cases(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def archive(root, cases, version, side):
    for case in cases:
        key = case["case_id"]
        run_id = f"tf-demo-{uuid4().hex[:12]}-{key}"
        run = root / run_id
        run.mkdir(parents=True)
        identity = {"case_id": key, "workflow_version": version, "source": "demo_fixture"}
        write_json(run / "request.json", identity | {"inputs": case["inputs"]})
        write_json(run / "manifest.json", identity | {"run_id": run_id, "workflow_status": "succeeded"})
        expected = case["expected"]
        fields = {"task_type": "unspecified", **expected["fields"]}
        if "budget" in expected:
            fields["budget"] = expected["budget"]
        if side == "baseline" and key == "REQ-01":
            fields["clarification_needed"] = True
        reply = "需求信息足够，允许进入方案设计。"
        if fields["clarification_needed"]:
            terms = "、".join(expected.get("reply_terms", []))
            reply = f"请确认{terms}相关约束。" if terms else "请补充材料用途。"
            fields["clarification_questions"] = [reply]
        write_rows(run / "nodes.jsonl", [
            {"run_id": run_id, "node_id": "parse", "node_name": REQUIREMENTS,
             "status": "succeeded", "outputs": fields},
            {"run_id": run_id, "node_id": "end", "node_name": "结束",
             "status": "succeeded", "outputs": {"responseContent": reply}},
        ])


def prepare_fixtures(root, development_file, version, side, holdout_file=None):
    if holdout_file is None:
        holdout_file = root / "holdout-cases.jsonl"
        write_rows(holdout_file, [
            {"case_id": key, "inputs": {"query": query + "LLM 调用最多 3 次，CALPHAD 调用为 0 次。"},
             "expected": {"route": "requirements", "fields": {"clarification_needed": conflict},
                          "reply_terms": terms, "budget": BUDGET}}
            for key, query, conflict, terms in HOLDOUT_CASES
        ])
    development = read_cases(development_file)
    independent = read_cases(holdout_file)
    archive(root / "development", development, version, side)
    for repeat in ("repeat-01", "repeat-02"):
        archive(root / "holdout" / repeat, independent, version, side)
    return holdout_file
