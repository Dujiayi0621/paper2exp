from __future__ import annotations

STAGE_SPECS: list[dict[str, str]] = [
    {
        "key": "S0",
        "name": "论文摄入",
        "kind": "stage",
        "description": "抓取或接收 PDF，校验页数并抽取标题、作者与代码链接。",
    },
    {
        "key": "S1",
        "name": "结构化解析",
        "kind": "stage",
        "description": "解析章节、公式、表格、图注与带页码坐标的检索块。",
    },
    {
        "key": "S2",
        "name": "创新点抽取",
        "kind": "stage",
        "description": "生成带页码、公式、超参的创新点卡片，并给出 A/B/C 可复现性分级。",
    },
    {
        "key": "G1",
        "name": "人工确认",
        "kind": "gate",
        "description": "确认创新点范围、复现等级与预算。",
    },
    {
        "key": "S3",
        "name": "仓库发现",
        "kind": "stage",
        "description": "定位官方仓库，克隆目标代码库，建立 AST 符号索引与一致性对齐。",
    },
    {
        "key": "S4",
        "name": "环境重建",
        "kind": "stage",
        "description": "解析依赖、生成 Dockerfile 与环境指纹，并执行导入/冒烟测试。",
    },
    {
        "key": "S5",
        "name": "基线复现",
        "kind": "stage",
        "description": "运行基线并对比论文报告值，输出偏差说明。",
    },
    {
        "key": "S6",
        "name": "创新点移植",
        "kind": "stage",
        "description": "由编码智能体产出补丁，通过范围、规模、三类断言与 CHANGESET 校验。",
    },
    {
        "key": "G2",
        "name": "代码审阅",
        "kind": "gate",
        "description": "逐 hunk 审阅补丁并批准、驳回或要求重做。",
    },
    {
        "key": "S7",
        "name": "消融矩阵",
        "kind": "stage",
        "description": "展开变体 × 数据集 × 种子矩阵，并按预算优先级裁剪。",
    },
    {
        "key": "S8",
        "name": "实验执行",
        "kind": "stage",
        "description": "统一调度实验，采集指标、日志与成本，支持隔离重试。",
    },
    {
        "key": "S9",
        "name": "聚合报告",
        "kind": "stage",
        "description": "聚合均值与显著性，生成 CSV、LaTeX、图表与可复现清单。",
    },
]

STAGE_KEYS = [spec["key"] for spec in STAGE_SPECS]
GATE_KEYS = {"G1", "G2"}
STAGE_INDEX = {key: idx for idx, key in enumerate(STAGE_KEYS)}
STAGE_NAME = {spec["key"]: spec["name"] for spec in STAGE_SPECS}

STAGE_TIMEOUT_SECONDS = {
    "S0": 300,
    "S1": 300,
    "S2": 300,
    "S3": 300,
    "S4": 900,
    "S5": 900,
    "S6": 1800,
    "S7": 120,
    "S8": 7200,
    "S9": 300,
}

MAX_ATTEMPTS = {
    "S0": 3,
    "S1": 2,
    "S2": 3,
    "S3": 2,
    "S4": 3,
    "S5": 2,
    "S6": 3,
    "S7": 1,
    "S8": 2,
    "S9": 2,
}

CATEGORY_RETRY = {
    "transient": {"attempts": 4, "backoff": [0.25, 0.5, 1.0, 2.0]},
    "tool": {"attempts": 2, "backoff": [0.25, 0.5]},
    "model": {"attempts": 2, "backoff": [0.25, 0.5]},
    "environment": {"attempts": 3, "backoff": [0.5, 1.0, 2.0]},
    "resource": {"attempts": 2, "backoff": [0.5, 1.0]},
    "code": {"attempts": 3, "backoff": [0.25, 0.5, 1.0]},
    "data": {"attempts": 0, "backoff": []},
    "security": {"attempts": 0, "backoff": []},
    "internal": {"attempts": 2, "backoff": [0.25, 0.5]},
}

DEFAULT_MAX_STAGE_ATTEMPTS = 3


def next_stage_idx(key: str) -> int:
    return STAGE_INDEX[key] + 1
