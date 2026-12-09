from dataclasses import asdict
import json
from pathlib import Path
import shutil

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.contracts import atomic_text
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_ALLOWED_EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if isinstance(max_cards, bool) or not isinstance(max_cards, int) or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")

    for cluster in clusters:
        if not isinstance(cluster, dict):
            raise ValueError("Mỗi cụm lỗi phải là dict")
        if cluster.get("split") != "dev":
            raise ValueError(f"Chỉ chấp nhận cụm từ split 'dev', nhận được: {cluster.get('split')!r}")
        for item in cluster.get("evidence", []):
            if isinstance(item, dict) and "split" in item and item["split"] != "dev":
                raise ValueError(f"Chỉ chấp nhận evidence từ split 'dev', nhận được: {item['split']!r}")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        task_ids = cluster.get("task_ids", [])
        events: list[dict] = []
        for item in cluster.get("evidence", []):
            if not isinstance(item, dict):
                continue
            event = item.get("event")
            if isinstance(event, dict):
                summary = {key: event[key] for key in _ALLOWED_EVENT_KEYS if key in event}
                if summary:
                    events.append(summary)
        cards.append({
            "key": cluster.get("key", ""),
            "count": len(task_ids) if isinstance(task_ids, (list, tuple, set)) else 0,
            "events": events,
        })

    root = Path(config_dir)
    config: dict[str, str] = {}
    prompt_path = root / "system_prompt.md"
    if prompt_path.is_file() and not prompt_path.is_symlink():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")

    skills_dir = root / "skills"
    if skills_dir.is_dir() and not skills_dir.is_symlink():
        for skill_path in sorted(skills_dir.glob("*.md"), key=lambda p: p.name):
            if skill_path.is_file() and not skill_path.is_symlink():
                config[f"skills/{skill_path.name}"] = skill_path.read_text(encoding="utf-8")

    memory_path = root / "memory.jsonl"
    if memory_path.is_file() and not memory_path.is_symlink():
        config["memory.jsonl"] = memory_path.read_text(encoding="utf-8")

    system_instruction = (
        "Propose exactly one targeted configuration improvement from the dev failure cards. "
        "Return one JSON object with fields: change_type (edit_prompt, add_skill, or add_memory), "
        "target_file, content, target_cluster, hypothesis, predicted_delta_pp, and predicted_token_change_pct. "
        "Modify only one allowed file (system_prompt.md, skills/<name>.md, or memory.jsonl)."
    )
    payload = {"split": "dev", "cards": cards, "config": config}
    return [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if not isinstance(proposal, Proposal):
        raise ValueError("proposal phải là đối tượng Proposal")

    validated = parse_proposal(json.dumps(asdict(proposal), ensure_ascii=False))
    base_path = Path(base_dir)
    out_path = Path(out_dir)

    if out_path.exists() or out_path.is_symlink():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_path}")

    base_target = base_path / validated.target_file
    if validated.change_type == "edit_prompt":
        before = base_target.read_text(encoding="utf-8")
        after = validated.content
        if not after.strip() or after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
            raise ValueError("Thay đổi rỗng cho system_prompt.md")
    elif validated.change_type == "add_skill":
        if base_target.exists() or base_target.is_symlink():
            raise ValueError(f"Kỹ năng đã tồn tại: {validated.target_file}")
        before = ""
        after = validated.content
        if not after.strip():
            raise ValueError("Nội dung kỹ năng rỗng")
    elif validated.change_type == "add_memory":
        before = base_target.read_text(encoding="utf-8") if base_target.exists() else ""
        new_lines = [line.strip() for line in validated.content.splitlines() if line.strip()]
        if not 1 <= len(new_lines) <= 5:
            raise ValueError("add_memory cần từ 1 đến 5 dòng JSON object")
        for line in new_lines:
            if not isinstance(json.loads(line), dict):
                raise ValueError("Mỗi dòng memory phải là JSON object")
        prefix = before if (not before or before.endswith("\n")) else before + "\n"
        after = prefix + "\n".join(new_lines) + "\n"
        if after == before:
            raise ValueError("Thay đổi memory rỗng")
    else:
        raise ValueError(f"Loại thay đổi không hỗ trợ: {validated.change_type}")

    shutil.copytree(base_path, out_path)
    out_target = out_path / validated.target_file
    out_target.parent.mkdir(parents=True, exist_ok=True)
    if not out_target.resolve().is_relative_to(out_path.resolve()):
        shutil.rmtree(out_path, ignore_errors=True)
        raise ValueError("Đường dẫn đích ngoài snapshot ứng viên")
    atomic_text(out_target, after)
    write_candidate_record(out_path, validated, before, after)
    return out_path
