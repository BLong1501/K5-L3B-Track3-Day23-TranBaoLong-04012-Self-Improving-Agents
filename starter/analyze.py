from dataclasses import dataclass
import json
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("Mỗi dòng trace phải là một JSON object")
        if item.get("split") != "dev":
            raise SplitError(f"Chỉ chấp nhận trace split 'dev', nhận được: {item.get('split')!r}")
        rows.append(item)
    return rows


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")

    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Mỗi dòng trace phải là dict")
        if row.get("split") != "dev":
            raise SplitError(f"Chỉ chấp nhận trace split 'dev', nhận được: {row.get('split')!r}")

    grouped_tasks: dict[str, set[str]] = {}
    grouped_evidence: dict[str, dict[tuple[str, str], dict]] = {}

    for row in rows:
        if row.get("passed") is not False:
            continue
        family = row.get("family")
        task_id = row.get("task_id")
        failed_tags = row.get("failed_tags")
        if not isinstance(family, str) or not family or not isinstance(task_id, str) or not task_id:
            continue
        if not isinstance(failed_tags, (list, tuple)) or not failed_tags or not isinstance(failed_tags[0], str) or not failed_tags[0]:
            continue

        key = f"{family}:{failed_tags[0]}"
        grouped_tasks.setdefault(key, set()).add(task_id)
        ev_map = grouped_evidence.setdefault(key, {})

        events = row.get("events")
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict) and event.get("type") == "test_result":
                    sig = (task_id, json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                    if sig not in ev_map:
                        ev_map[sig] = {
                            "task_id": task_id,
                            "split": "dev",
                            "event": dict(event),
                        }

    clusters: list[Cluster] = []
    for key in sorted(grouped_tasks):
        task_ids = sorted(grouped_tasks[key])
        if len(task_ids) < min_size:
            continue
        evidence = sorted(
            grouped_evidence.get(key, {}).values(),
            key=lambda item: (
                item["task_id"],
                item["event"].get("attempt") if type(item["event"].get("attempt")) is int else 0,
                str(item["event"].get("suite", "")),
                json.dumps(item["event"], ensure_ascii=False, sort_keys=True),
            ),
        )
        if len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence, hypothesis="", split="dev"))

    clusters.sort(key=lambda item: (-len(item.task_ids), item.key))
    return clusters
