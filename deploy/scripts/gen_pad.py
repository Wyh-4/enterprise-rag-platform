#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""填充文本生成器：生成 N 段通用企业文案（每段约 400 字 → 每段约 1 个文本块），
作为 NFR-PER-03「≥5,000 块知识库」内存预算实测载体（REQ-DEMO-D8）。
用法：python deploy/scripts/gen_pad.py 5000   # 输出 deploy/samples.gen/pad.txt（不入 git）
"""
from __future__ import annotations

import sys
from pathlib import Path

_TOPICS = [
    "客户服务规范",
    "项目管理流程",
    "财务报销制度",
    "信息安全策略",
    "人力资源政策",
    "产品运维手册",
    "数据治理要求",
    "供应商管理办法",
    "办公设备管理",
    "质量体系文件",
]

_SENTENCES = [
    "为规范日常运营并统一执行口径，本制度自发布之日起正式生效，各部门应组织学习并在三个工作日内反馈确认。",
    "相关责任人须在事项发生后及时录入台账，台账字段包括编号、日期、经办人、金额与审批状态，缺项不予受理。",
    "审批采用逐级确认机制，一级由直接主管在系统中完成，二级由部门负责人复核，跨部门事项须增加分管领导会签。",
    "所有记录的保存期限不得少于五年，到期后由档案管理员统一评估，经批准后方可销毁，销毁过程须双人见证。",
    "例外事项须填写例外申请单并附依据说明，未经批准的例外一律视为违规，并按月度汇总上报管理层审阅。",
    "系统权限遵循最小够用原则，岗位调整后须在两个工作日内完成权限回收，离职人员权限当日冻结。",
    "各项指标按月统计并以看板形式公开，连续两个月未达标的部门须提交改进计划并接受专项复盘。",
    "对外发布的资料须经法务与品牌审核，涉及客户数据的必须脱敏处理，禁止通过个人邮箱或网盘传输。",
]


def main() -> int:
    try:
        count = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    except ValueError:
        print("用法：python deploy/scripts/gen_pad.py <段落数>", file=sys.stderr)
        return 2
    out_dir = Path(__file__).resolve().parents[1] / "samples.gen"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "pad.txt"

    paragraphs = []
    for i in range(count):
        topic = _TOPICS[i % len(_TOPICS)]
        lines = [f"第{i + 1:05d}条 {topic}。"]
        for j in range(6):
            lines.append(_SENTENCES[(i + j) % len(_SENTENCES)])
        paragraphs.append("".join(lines))
    text = "\n\n".join(paragraphs) + "\n"
    out_path.write_text(text, encoding="utf-8")
    print(f"生成 {count} 段（约 {count} 个文本块）→ {out_path}（{len(text.encode('utf-8')) / 1024:.0f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
