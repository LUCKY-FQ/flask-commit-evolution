"""数据采集模块公共工具与数据契约定义（A 组长维护）。"""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import yaml

# 项目根目录：src/collect/common.py -> 上两级
PROJECT_ROOT = Path(__file__).resolve().parents[2]

COMMIT_FIELDS = [
    "repo",
    "commit_hash",
    "author_name",
    "author_email",
    "author_id",
    "author_date",
    "commit_type",
    "lines_added",
    "lines_deleted",
    "files_changed",
    "is_merge",
]

FILE_CHANGE_FIELDS = [
    "repo",
    "commit_hash",
    "file_path",
    "change_type",
    "lines_added",
    "lines_deleted",
    "is_test_file",
    "is_doc_file",
]

RELEASE_FIELDS = ["repo", "tag", "release_date", "commit_hash"]

AUTHOR_FIELDS = ["author_id", "canonical_name", "emails"]


def load_yaml(path: str | Path) -> dict:
    path = Path(path)
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data or {}


def resolve_path(path: str | Path, base: Path | None = None) -> Path:
    """相对路径默认相对项目根目录解析。"""
    p = Path(path)
    if p.is_absolute():
        return p
    return (base or PROJECT_ROOT) / p


def parse_date(value: object | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()


def to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso_datetime(value: datetime | None) -> str:
    if value is None:
        return ""
    return to_utc(value).replace(microsecond=0).isoformat()


def in_window(dt: datetime, start: date | None, cutoff: date | None) -> bool:
    day = to_utc(dt).date()
    if cutoff is not None and day > cutoff:
        return False
    if start is not None and day < start:
        return False
    return True


def write_csv(path: str | Path, fieldnames: Sequence[str], rows: Iterable[Mapping]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})
            count += 1
    return count


def read_csv(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def is_test_file(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    parts = p.split("/")
    name = parts[-1] if parts else p
    if "tests" in parts or "testing" in parts:
        return True
    if name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py":
        return True
    return False


def is_doc_file(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    parts = p.split("/")
    name = parts[-1] if parts else p
    if parts and parts[0] in {"docs", "doc"}:
        return True
    suffixes = (".md", ".rst", ".txt", ".adoc")
    if name.endswith(suffixes):
        return True
    if name.startswith("readme") or name.startswith("changelog") or name.startswith("changes"):
        return True
    return False