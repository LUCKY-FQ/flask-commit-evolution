"""克隆或更新分析对象仓库到 data/raw/。"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from git import Repo
from git.exc import GitCommandError

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from common import PROJECT_ROOT, load_yaml, resolve_path
else:
    from .common import PROJECT_ROOT, load_yaml, resolve_path

DEFAULT_CONFIG = PROJECT_ROOT / "config" / "repos.yaml"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"


def _clone_with_retry(url: str, dest: Path, branch: str) -> None:
    """优先用 GitPython 克隆；网络重置时清理残留并用 HTTP/1.1 重试一次。"""
    try:
        Repo.clone_from(url, dest, branch=branch)
        return
    except GitCommandError as exc:
        print(f"[clone] 首次克隆失败，准备重试：{exc.status}")
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
    cmd = ["git", "-c", "http.version=HTTP/1.1", "clone", "--branch", branch, "--", url, str(dest)]
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"克隆失败（已重试 HTTP/1.1）：{url} -> {dest}")


def clone_or_update(repositories: list[dict], raw_dir: Path) -> list[Path]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for cfg in repositories:
        name = cfg["name"]
        url = cfg["url"]
        branch = cfg.get("default_branch") or "main"
        dest = raw_dir / name
        if dest.exists():
            repo = Repo(dest)
            origin = repo.remotes.origin
            print(f"[clone] 已存在，更新 {name} ...")
            origin.fetch(prune=True)
            try:
                repo.git.checkout(branch)
                repo.git.pull("--ff-only", "origin", branch)
            except GitCommandError:
                # 本地分支异常时直接对齐远端默认分支
                repo.git.fetch("origin", f"{branch}:refs/remotes/origin/{branch}", force=True)
                repo.git.checkout("-B", branch, f"origin/{branch}")
        else:
            print(f"[clone] 克隆 {name} <- {url} ...")
            _clone_with_retry(url, dest, branch)
        paths.append(dest)
        print(f"[clone] 完成：{dest}")
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="克隆或更新配置中的 Git 仓库")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="repos.yaml 路径")
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR), help="原始仓库存放目录")
    args = parser.parse_args(argv)

    cfg = load_yaml(resolve_path(args.config))
    repositories = cfg.get("repositories") or []
    if not repositories:
        print("[clone] 配置中没有 repositories", file=sys.stderr)
        return 2
    clone_or_update(repositories, resolve_path(args.raw_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
