"""在同一次提交内一对一配对变更前后的函数，保留不确定性。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .structure import Definition


@dataclass(frozen=True, slots=True)
class Located:
    path: str
    fn: Definition

    @property
    def position(self):
        return self.path, self.fn.qualname


@dataclass(frozen=True, slots=True)
class Event:
    kind: str
    old: Located | None
    new: Located | None
    similarity: float | None = None
    blob_disambiguated: bool = False

    @property
    def signature_changed(self):
        return bool(self.old and self.new and self.old.fn.signature != self.new.fn.signature)


def match_functions(before: list[Located], after: list[Located],
                    relocated: dict[str, str] | None = None) -> list[Event]:
    """先消除原位未改定义，再追踪位置、名称与实现变化，拒绝多义配对。"""
    left, right = dict(enumerate(before)), dict(enumerate(after))
    events = []

    def index(items, key):
        groups = defaultdict(list)
        for i, item in items.items():
            groups[key(item)].append(i)
        return groups

    def pairs(key, *, identical=False):
        a, b = index(left, key), index(right, key)
        for value, ids in a.items():
            partners = b.get(value, [])
            if identical or len(ids) == len(partners) == 1:
                yield from zip(ids, partners)

    # 完全相同的重复声明可按出现次数抵消。getter/setter 或重载优先按签名配对。
    for i, j in pairs(lambda x: (x.position, x.fn.exact), identical=True):
        del left[i], right[j]
    for key in (lambda x: (x.position, x.fn.signature), lambda x: x.position):
        for i, j in pairs(key):
            a, b = left.pop(i), right.pop(j)
            same_logic = (a.fn.signature, a.fn.body) == (b.fn.signature, b.fn.body)
            events.append(Event("docstring" if same_logic else "modified", a, b))

    # 跨文件或跨类的严格匹配保留名称、签名、装饰器、函数体和文档。
    for i, j in pairs(lambda x: x.fn.exact):
        events.append(Event("moved", left.pop(i), right.pop(j), 1.0))

    # 多个文件包含完全相同的函数时，以唯一的整文件迁移和原始行号消歧。
    if relocated:
        locations = {(x.path, x.fn.line): j for j, x in right.items()}
        for i, a in list(left.items()):
            j = locations.get((relocated.get(a.path), a.fn.line))
            if j in right and a.fn.exact == right[j].fn.exact:
                events.append(Event("moved", left.pop(i), right.pop(j), 1.0, True))

    # 先检测名称改变但签名和函数体不变的非平凡定义。
    for i, j in pairs(lambda x: (x.fn.signature, x.fn.body)):
        a, b = left[i], right[j]
        if a.fn.name != b.fn.name and len(a.fn.fragments) >= 4:
            events.append(Event("rename_candidate", left.pop(i), right.pop(j), 1.0))

    # 仅在同名且两侧唯一时用 Dice 估算编辑后的迁移。短实现证据不足。
    for i, j in pairs(lambda x: x.fn.name):
        a, b = left[i].fn.fragments, right[j].fn.fragments
        if min(len(a), len(b)) >= 4:
            score = 2 * len(a & b) / (len(a) + len(b))
            if score >= 0.8:
                events.append(Event("move_candidate", left.pop(i), right.pop(j), score))

    overlap = {x.fn.exact for x in left.values()} & {x.fn.exact for x in right.values()}
    events.extend(Event("ambiguous_old" if x.fn.exact in overlap else "deleted", x, None)
                  for x in left.values())
    events.extend(Event("ambiguous_new" if x.fn.exact in overlap else "added", None, x)
                  for x in right.values())
    return events
