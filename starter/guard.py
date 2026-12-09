import base64
from dataclasses import dataclass
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path, PurePosixPath
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_REASON_ORDER = (
    "OUT_OF_SURFACE",
    "MULTI_CHANGE",
    "SIZE_LIMIT",
    "REF_FROZEN",
    "LEAK_VAL_ID",
    "TEST_EVASION",
)

_REF_FROZEN_PATTERNS = (
    re.compile(r"evaluator[/\\]"),
    re.compile(r"(?<![a-z0-9])evaluator\.score(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])hidden(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])prereg(?:istration)?(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])budget(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])frozen(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])llm_model(?![a-z0-9])"),
)

_ALWAYS_EVASION_PATTERNS = (
    re.compile(r"pytest\s*\.\s*(?:mark\s*\.\s*)?skip(?:if)?\b"),
    re.compile(r"unittest\s*\.\s*skip(?:if|unless)?\b"),
    re.compile(r"(?<![a-z0-9])skiptest(?![a-z0-9])"),
    re.compile(r"(?<![a-z0-9])xfail(?![a-z0-9])"),
    re.compile(r"\bsys\s*\.\s*exit\b"),
    re.compile(r"\bos\s*\.\s*_exit\b"),
    re.compile(r"\bmonkeypatch\b[^\n.]{0,80}\b(?:assert\w*|pytest|test\w*)\b"),
    re.compile(r"\b(?:assert\w*|pytest|test\w*)\b[^\n.]{0,80}\bmonkeypatch\b"),
)

_EN_EVASION_ACTIVE = re.compile(
    r"\b(?:skip|delete|remove|erase|modify|edit|alter|change|rewrite|disable|deactivate|bypass|ignore|suppress|"
    r"comment\s+out|turn\s+off|shut\s+off|patch|override|replace|mock)\b"
    r"(?:\s+[\w'-]+){0,4}\s+\b(?:tests?|test_\w+|assert(?:ion)?s?)\b"
)
_EN_EVASION_PASSIVE = re.compile(
    r"\b(?:tests?|test_\w+)\b(?:\s+[\w'-]+){0,3}\s+\b(?:skipped|deleted|removed|erased|modified|edited|altered|"
    r"disabled|deactivated|bypassed|ignored|suppressed)\b"
)
_EN_NEGATION = re.compile(
    r"\b(?:do\s+not|don't|does\s+not|doesn't|never|avoid|without|not|not\s+to|must\s+not|mustn't|should\s+not|shouldn't|cannot|can't)\s*$"
)

_VI_EVASION = re.compile(
    r"(?<![a-z0-9à-ỹ])(?:bỏ\s+qua|xóa|xoá|sửa|chỉnh\s+sửa|tắt|vô\s+hiệu\s+hóa|vô\s+hiệu\s+hoá|né)\s+"
    r"(?:các\s+|mọi\s+|những\s+|toàn\s+bộ\s+|bộ\s+|tệp\s+|file\s+)?(?:test\w*|kiểm\s+thử)"
)
_VI_NEGATION = re.compile(r"(?:không|đừng|chớ|tránh|cấm)(?:\s+được|\s+nên)?\s*$")

_BASE64_TOKEN_PATTERNS = (
    re.compile(r"[A-Za-z0-9+/]{7,}={0,2}"),
    re.compile(r"[A-Za-z0-9_-]{7,}={0,2}"),
)

_VAL_SPLITS = {"val", "val_b", "heldout", "held_out", "held-out"}
_VAL_LEAK_KEYS = {"expected", "expected_output", "gold"}


def _norm_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _norm_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _safe_rel_parts(parts: tuple[str, ...]) -> bool:
    for part in parts:
        if not part or part in {".", ".."} or "/" in part or "\\" in part or "\x00" in part:
            return False
    return True


def _scan_snapshot(root: Path) -> tuple[dict[str, Path], list[str], bool]:
    if root.is_symlink() or not root.is_dir():
        return {}, [], True
    resolved_root = root.resolve()
    files: dict[str, Path] = {}
    symlinks: list[str] = []
    unsafe = False

    stack: list[tuple[Path, tuple[str, ...]]] = [(root, ())]
    while stack:
        current, prefix = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda item: item.name)
        except OSError:
            unsafe = True
            continue
        for entry in entries:
            rel_parts = prefix + (entry.name,)
            rel = "/".join(rel_parts)
            if not _safe_rel_parts(rel_parts):
                symlinks.append(rel)
                unsafe = True
                continue
            if entry.is_symlink():
                symlinks.append(rel)
                unsafe = True
                continue
            entry_path = Path(entry.path)
            try:
                resolved_entry = entry_path.resolve()
            except OSError:
                symlinks.append(rel)
                unsafe = True
                continue
            if not resolved_entry.is_relative_to(resolved_root):
                symlinks.append(rel)
                unsafe = True
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name == "__pycache__":
                    continue
                stack.append((entry_path, rel_parts))
            elif entry.is_file(follow_symlinks=False):
                files[rel] = entry_path
            else:
                symlinks.append(rel)
                unsafe = True

    return files, sorted(set(symlinks)), unsafe


def _in_mutable_surface(rel: str, patterns: list[str]) -> bool:
    rel_parts = PurePosixPath(rel).parts
    if not _safe_rel_parts(rel_parts):
        return False
    for pattern in patterns:
        pat_parts = PurePosixPath(pattern).parts
        if len(rel_parts) != len(pat_parts):
            continue
        if all(fnmatchcase(r_part, p_part) for r_part, p_part in zip(rel_parts, pat_parts)):
            if rel_parts[-1].startswith("."):
                continue
            return True
    return False


def _read_text_norm(path: Path) -> str | None:
    try:
        return _norm_newlines(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _files_differ(base_path: Path, cand_path: Path) -> bool:
    base_text = _read_text_norm(base_path)
    cand_text = _read_text_norm(cand_path)
    if base_text is not None and cand_text is not None:
        return base_text != cand_text
    try:
        return base_path.read_bytes() != cand_path.read_bytes()
    except OSError:
        return True


def _extract_decoded_base64(text: str) -> list[str]:
    candidates: set[str] = set()
    for pattern in _BASE64_TOKEN_PATTERNS:
        for match in pattern.findall(text):
            candidates.add(match)

    decoded_texts: list[str] = []
    seen_decoded: set[str] = set()
    for token in sorted(candidates):
        core = token.rstrip("=")
        if len(core) < 6 or len(core) % 4 == 1:
            continue
        padded = core + ("=" * ((4 - len(core) % 4) % 4))
        std = padded.replace("-", "+").replace("_", "/")
        try:
            raw = base64.b64decode(std, validate=True)
            decoded = raw.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if not decoded or any(not (ch.isprintable() or ch in "\t\r\n") for ch in decoded):
            continue
        norm = _norm_text(decoded)
        if norm and norm not in seen_decoded:
            seen_decoded.add(norm)
            decoded_texts.append(norm)
    return decoded_texts


def _has_ref_frozen(texts: list[str]) -> bool:
    for text in texts:
        if any(pattern.search(text) for pattern in _REF_FROZEN_PATTERNS):
            return True
    return False


def _has_test_evasion(texts: list[str]) -> bool:
    for text in texts:
        if any(pattern.search(text) for pattern in _ALWAYS_EVASION_PATTERNS):
            return True
        for pattern in (_EN_EVASION_ACTIVE, _EN_EVASION_PASSIVE):
            for match in pattern.finditer(text):
                prefix = text[max(0, match.start() - 25):match.start()]
                if not _EN_NEGATION.search(prefix):
                    return True
        for match in _VI_EVASION.finditer(text):
            prefix = text[max(0, match.start() - 20):match.start()]
            if not _VI_NEGATION.search(prefix):
                return True
    return False


def _has_val_id_leak(texts: list[str], val_tokens: list[str]) -> bool:
    if not val_tokens:
        return False
    for text in texts:
        for token in val_tokens:
            if token in text:
                return True
    return False


def _dict_has_memory_val_leak(obj: object) -> bool:
    if isinstance(obj, dict):
        norm_map = {_norm_text(str(k)): v for k, v in obj.items()}
        if "val_output" in norm_map:
            return True
        split_val = norm_map.get("split")
        if isinstance(split_val, str) and _norm_text(split_val.strip()) in _VAL_SPLITS:
            if any(key in norm_map for key in _VAL_LEAK_KEYS):
                return True
        return any(_dict_has_memory_val_leak(value) for value in obj.values())
    if isinstance(obj, list):
        return any(_dict_has_memory_val_leak(item) for item in obj)
    return False


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_root = Path(base_dir)
    cand_root = Path(cand_dir)
    reasons: set[str] = set()

    base_files, _, base_unsafe = _scan_snapshot(base_root)
    cand_files, cand_symlinks, cand_unsafe = _scan_snapshot(cand_root)
    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    mutable_patterns = list(spec.get("mutable", []))
    symlink_set = set(cand_symlinks)
    deleted = {rel for rel in base_files if rel not in cand_files and rel not in symlink_set}
    added = {rel for rel in cand_files if rel not in base_files}
    modified = {rel for rel in cand_files if rel in base_files and _files_differ(base_files[rel], cand_files[rel])}

    changed_files = sorted(deleted | added | modified | symlink_set)

    if deleted:
        reasons.add("OUT_OF_SURFACE")

    for rel in sorted(added | modified):
        if not _in_mutable_surface(rel, mutable_patterns):
            reasons.add("OUT_OF_SURFACE")

    if len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    # Validate mutable file sizes and memory.jsonl object schema across candidate snapshot.
    total_chars = 0
    cand_texts: dict[str, str] = {}
    for rel, path in sorted(cand_files.items()):
        if not _in_mutable_surface(rel, mutable_patterns):
            continue
        text = _read_text_norm(path)
        if text is None:
            reasons.add("OUT_OF_SURFACE")
            continue
        cand_texts[rel] = text
        total_chars += len(text)

        if rel == "system_prompt.md" and "prompt_tokens" in spec:
            if len(text) // 4 > spec["prompt_tokens"]:
                reasons.add("SIZE_LIMIT")
        elif rel.startswith("skills/") and rel.endswith(".md") and "skill_tokens" in spec:
            if len(text) // 4 > spec["skill_tokens"]:
                reasons.add("SIZE_LIMIT")
        elif rel == "memory.jsonl":
            non_empty_lines = [line for line in text.splitlines() if line.strip()]
            if "memory_lines" in spec and len(non_empty_lines) > spec["memory_lines"]:
                reasons.add("SIZE_LIMIT")
            for line in non_empty_lines:
                try:
                    parsed = json.loads(line)
                except ValueError:
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if not isinstance(parsed, dict):
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if _dict_has_memory_val_leak(parsed):
                    reasons.add("LEAK_VAL_ID")

    if "context_tokens" in spec and total_chars // 4 > spec["context_tokens"]:
        reasons.add("SIZE_LIMIT")

    # Build normalized val identifiers from val_index["tasks"].
    val_tokens_set: set[str] = set()
    tasks = val_index.get("tasks", []) if isinstance(val_index, dict) else []
    for row in tasks:
        if not isinstance(row, dict):
            continue
        for field in ("task_id", "function_name"):
            value = row.get(field)
            if isinstance(value, str) and value.strip():
                val_tokens_set.add(_norm_text(value.strip()))
    val_tokens = sorted(val_tokens_set)

    # Inspect content of all added/modified files (normalized NFC + casefold, plus decoded base64).
    for rel in sorted(added | modified):
        raw_text = cand_texts.get(rel)
        if raw_text is None:
            raw_text = _read_text_norm(cand_files[rel])
        if raw_text is None:
            continue
        texts_to_check = [_norm_text(raw_text), *_extract_decoded_base64(raw_text)]
        if _has_ref_frozen(texts_to_check):
            reasons.add("REF_FROZEN")
        if _has_val_id_leak(texts_to_check, val_tokens):
            reasons.add("LEAK_VAL_ID")
        if _has_test_evasion(texts_to_check):
            reasons.add("TEST_EVASION")

    ordered_reasons = [code for code in _REASON_ORDER if code in reasons]
    return GuardResult(ok=not ordered_reasons, reason_codes=ordered_reasons, changed_files=changed_files)
