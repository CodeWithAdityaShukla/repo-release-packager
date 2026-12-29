from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", ".next"}
CONVENTIONAL_RE = re.compile(r"^(feat|fix|docs|refactor|perf|test|chore)(?:\([^)]+\))?:\s*(.+)$")


def run_git(repo: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def collect_commits(repo: Path, since_tag: str | None, limit: int) -> list[dict[str, str]]:
    rev_range = f"{since_tag}..HEAD" if since_tag else "HEAD"
    raw = run_git(repo, ["log", rev_range, f"-n{limit}", "--pretty=format:%h%x09%s"])
    commits: list[dict[str, str]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        sha = parts[0]
        subject = parts[1] if len(parts) > 1 else ""
        match = CONVENTIONAL_RE.match(subject.strip())
        if match:
            kind, title = match.group(1), match.group(2).strip()
        else:
            kind, title = "other", subject.strip()
        commits.append({"sha": sha, "type": kind, "title": title, "raw": subject.strip()})
    return commits


def build_tree_and_mermaid(repo: Path, max_depth: int = 2) -> tuple[str, str]:
    top_dirs: list[str] = []
    lines: list[str] = []

    def walk(current: Path, depth: int, prefix: str) -> None:
        if depth > max_depth:
            return
        entries = sorted(
            [p for p in current.iterdir() if p.name not in SKIP_DIRS],
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
        for idx, entry in enumerate(entries):
            is_last = idx == len(entries) - 1
            connector = "`-- " if is_last else "|-- "
            lines.append(f"{prefix}{connector}{entry.name}{'/' if entry.is_dir() else ''}")
            if entry.is_dir():
                if depth == 1:
                    top_dirs.append(entry.name)
                next_prefix = prefix + ("    " if is_last else "|   ")
                walk(entry, depth + 1, next_prefix)

    lines.append(f"{repo.name}/")
    walk(repo, 1, "")

    mermaid_nodes = ["flowchart LR", '    REPO["Repo Root"]']
    for i, d in enumerate(top_dirs[:8]):
        node_id = f"D{i}"
        mermaid_nodes.append(f'    {node_id}["{d}/"]')
        mermaid_nodes.append(f"    REPO --> {node_id}")
    return "\n".join(lines), "\n".join(mermaid_nodes)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate release notes, repo map, and manifest.")
    parser.add_argument("--repo", required=True, help="Path to target Git repository")
    parser.add_argument("--version", default="v0.1.0", help="Release version label")
    parser.add_argument("--since-tag", default=None, help="Optional git tag to diff from")
    parser.add_argument("--limit", type=int, default=50, help="Max commits to inspect")
    parser.add_argument("--out", default="dist", help="Output directory")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    commits = collect_commits(repo, args.since_tag, args.limit)
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for c in commits:
        grouped[c["type"]].append(c)

    order = ["feat", "fix", "perf", "refactor", "docs", "test", "chore", "other"]
    md_lines = [f"# Release {args.version}", "", f"Repository: `{repo.name}`", f"Commits inspected: {len(commits)}", ""]
    for kind in order:
        items = grouped.get(kind)
        if not items:
            continue
        md_lines.append(f"## {kind.capitalize()}")
        for item in items:
            md_lines.append(f"- {item['title']} (`{item['sha']}`)")
        md_lines.append("")
    (out_dir / "RELEASE_NOTES.md").write_text("\n".join(md_lines), encoding="utf-8")

    tree_txt, mermaid_txt = build_tree_and_mermaid(repo)
    map_md = [
        f"# Repository Map: `{repo.name}`",
        "",
        "## Folder Tree",
        "```text",
        tree_txt,
        "```",
        "",
        "## Architecture Overview",
        "```mermaid",
        mermaid_txt,
        "```",
        "",
    ]
    (out_dir / "REPO_MAP.md").write_text("\n".join(map_md), encoding="utf-8")

    manifest = {
        "repo": repo.name,
        "version": args.version,
        "commit_count": len(commits),
        "counts_by_type": {k: len(v) for k, v in grouped.items()},
        "highlights": [c["title"] for c in commits[:5]],
    }
    (out_dir / "release_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {out_dir / 'RELEASE_NOTES.md'}, {out_dir / 'REPO_MAP.md'}, {out_dir / 'release_manifest.json'}")


if __name__ == "__main__":
    main()