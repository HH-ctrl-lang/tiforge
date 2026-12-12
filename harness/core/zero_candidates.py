"""Grade and repair zero candidates entering an AgentArts array loop."""

from copy import deepcopy

from .common import node_fields


FINDING = "zero_candidate_loop"
ROUTE = "candidate_flow"
DESIGN = "候选材料设计"
GATE = "钛合金守门"
LOOP = "循环"
CHECK = "检查候选是否为空"
BRANCH = "按候选数量分流"
FORMAT = "整理输出结果"
NO_CANDIDATES = "缺项说明：本轮没有可进入计算的候选。"


def evaluate(nodes, status, expected, evidence, failures):
    candidates = node_fields(nodes, DESIGN).get("candidate_list")
    checked = node_fields(nodes, GATE).get("checked_candidates")
    loop = [node for node in nodes if node.get("node_name") == LOOP]
    final = node_fields(nodes, "结束", raw=True).get("responseContent")
    if not isinstance(final, str):
        final = node_fields(nodes, "结束", source="inputs").get("reply")
    reply = final.strip() if isinstance(final, str) else ""
    evidence.update(workflow_status=status, candidate_count=len(candidates) if isinstance(candidates, list) else None,
                    checked_count=len(checked) if isinstance(checked, list) else None, loop_executed=bool(loop),
                    final_reply_present=bool(reply))
    if expected == "empty" and candidates == [] and checked == []:
        error = next((row for row in failures if row.get("node_name") == LOOP
                      and str(row.get("error_code")) == "101862"), None)
        if status == "failed" and loop and error:
            return "fail", FINDING, "候选列表和守门输出均为空，循环返回 101862。"
        empty = node_fields(nodes, CHECK).get("empty_candidates")
        if status == "succeeded" and not loop and empty is True and reply.startswith(NO_CANDIDATES):
            return "pass", FINDING, ""
    if expected == "normal" and status == "succeeded" and isinstance(candidates, list) and isinstance(checked, list):
        ids = {"C01", "C02"}
        candidate_ids = {row.get("candidate_id") for row in candidates if isinstance(row, dict)}
        checked_ids = {row.get("candidate_id") for row in checked if isinstance(row, dict)}
        if (len(candidates) == len(checked) == 2 and candidate_ids == checked_ids == ids
                and len(loop) == 1 and loop[0].get("status") == "succeeded"
                and all(key in reply for key in ids)):
            return "pass", FINDING, ""
    return "fail", "candidate_flow", "未观察到预期的候选分流、循环或最终答复。"


def repair(graph):
    from .planning_candidate import reference, unique

    nodes = graph["nodes"]
    edges = graph["edges"]
    by_name = lambda name: unique(nodes, "name", name)
    gate, loop, design, formatter = map(by_name, (GATE, LOOP, DESIGN, FORMAT))
    branch = deepcopy(by_name("判断"))
    check = deepcopy(by_name("选择物理守门场景"))
    gate_output = unique(gate["outputs"], "name", "checked_candidates")
    bound = unique(loop["inputs"], "name", "arr_loop_var")["value"]
    expected = reference(gate, "checked_candidates")
    if (gate_output["type"] != "array" or bound.get("type") != "ref"
            or bound.get("content") != expected["content"]):
        raise ValueError("循环输入与已核查候选列表的接线不一致。")
    incoming = [edge for edge in edges if edge.get("target") == loop["id"]]
    if (len(incoming) != 1 or incoming[0].get("source") != gate["id"]
            or incoming[0].get("branch") or incoming[0].get("exception_branch")):
        raise ValueError("未找到物理守门到循环的唯一普通连线。")

    check.update(id="node_outer_empty_candidates", name=CHECK)
    branch.update(id="node_outer_candidate_branch", name=BRANCH)
    for new in (check, branch):
        if any(row["id"] == new["id"] or row["name"] == new["name"] for row in nodes):
            raise ValueError("流程已存在候选分流节点。")
    check["inputs"] = [deepcopy(gate_output)]
    check["inputs"][0].update(value=expected)
    check["outputs"][0].update(name="empty_candidates", type="boolean", description="守门输出是否为空")
    check["outputs"][0]["value"].pop("default", None)
    check["configs"]["code"] = (
        'def main(args: dict) -> dict:\n'
        '    candidates = args.get("checked_candidates")\n'
        '    return {"empty_candidates": isinstance(candidates, list) and len(candidates) == 0}\n'
    )
    condition = branch["branches"][0]["configs"]["conditions"][0]
    if condition["operator"] != "eq" or condition["right"]["value"]["content"] is not True:
        raise ValueError("不能从已有判断节点安全创建候选分支。")
    condition["left"]["value"] = reference(check, "empty_candidates")

    params = formatter["inputs"]
    for original, owner in ((check["outputs"][0], check), (unique(design["outputs"], "name", "missing_information"), design)):
        if any(row["name"] == original["name"] for row in params):
            raise ValueError("整理输出已包含候选分流参数。")
        params.append(deepcopy(original) | {"required": False, "value": reference(owner, original["name"])})
    code = formatter["configs"]["code"]
    anchor = '    decisions = {'
    if code.count(anchor) != 1:
        raise ValueError("无法定位整理输出节点的候选处理入口。")
    block = (
        '    if args.get("empty_candidates") is True:\n'
        f'        lines = [{NO_CANDIDATES!r}]\n'
        '        missing = args.get("missing_information") or []\n'
        '        lines.extend(item.strip() for item in missing if isinstance(item, str) and item.strip())\n'
        '        if len(lines) == 1:\n'
        '            lines.append("请确认允许元素或提供已有配方，再重新运行。")\n'
        '        return {"reply": "\\n".join(lines)}\n\n'
    )
    rewritten = code.replace(anchor, block + anchor, 1)
    compile(rewritten, "候选分流输出", "exec")
    formatter["configs"]["code"] = rewritten

    nodes.extend((check, branch))
    incoming[0]["target"] = check["id"]
    edges.extend([
        {"source": check["id"], "target": branch["id"], "exception_branch": False},
        {"source": branch["id"], "target": formatter["id"], "exception_branch": False, "branch": "if"},
        {"source": branch["id"], "target": loop["id"], "exception_branch": False, "branch": "default"},
    ])
    return [CHECK, BRANCH, FORMAT]


def generate(args):
    from .candidate import load_baseline, prepare_candidate, publish_candidate

    baseline, records, workflow = load_baseline(
        args.directory, args.baseline, args.dsl, baseline_snapshot=args.baseline_snapshot,
    )
    names = repair(workflow["dsl"])
    filename, payload, diff = prepare_candidate(baseline, records, args.candidate)
    review = {
        "stage": "pending_import", "baseline_batch": args.batch.name, "diff": diff,
        "changes": [{"finding": FINDING, "nodes": names,
                     "change": "守门输出为空时直接返回缺项说明，正常候选沿用原计算循环。"}],
    }
    return publish_candidate(args.directory / "candidates" / args.candidate, filename, payload, review)
