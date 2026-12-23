import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

EXCLUDED_DIRS_EXACT = {
    ".git",
    "build",
    ".godot",
    ".cache",
    "__pycache__",
    "node_modules",
    "godot-cpp",
}

ROOT_PRIORITY = {
    "README.md": 0,
    "agents.md": 1,
    "arch_plan.md": 2,
    "GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md": 3,
}

BEGIN_MARKER = "<!-- BEGIN EMBEDDED_DOCS_MANIFEST -->"
END_MARKER = "<!-- END EMBEDDED_DOCS_MANIFEST -->"
MANIFEST_TAG_RE = re.compile(
    r'<script\s+type="application/json"\s+id="embedded-docs-manifest"\s*>(.*?)</script>',
    re.DOTALL,
)


def parse_gitmodules_paths(root_dir: Path) -> set[str]:
    gitmodules = root_dir / ".gitmodules"
    if not gitmodules.is_file():
        return set()
    paths: set[str] = set()
    raw = gitmodules.read_text(encoding="utf-8", errors="replace")
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("path"):
            parts = stripped.split("=", 1)
            if len(parts) == 2:
                rel = parts[1].strip().replace("\\", "/").strip("/")
                if rel:
                    paths.add(rel)
    return paths


def is_excluded_dirname(name: str) -> bool:
    return name in EXCLUDED_DIRS_EXACT or name.startswith("build-")


def normalize_markdown_text(raw_text: str) -> str:
    if raw_text.startswith("\uFEFF"):
        raw_text = raw_text[1:]
    return raw_text.replace("\r\n", "\n").replace("\r", "\n")


def strip_inline_markdown(text: str) -> str:
    # 1. Extract inline code spans (supporting multi-backtick fences) verbatim
    code_tokens: list[str] = []
    working: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "`":
            tick_len = 1
            while i + tick_len < n and text[i + tick_len] == "`":
                tick_len += 1
            close_idx = i + tick_len
            found = -1
            while close_idx < n:
                if text[close_idx] == "`":
                    run_len = 1
                    while close_idx + run_len < n and text[close_idx + run_len] == "`":
                        run_len += 1
                    if run_len == tick_len:
                        found = close_idx
                        break
                    close_idx += run_len
                else:
                    close_idx += 1
            if found != -1:
                inner = text[i + tick_len : found]
                if len(inner) >= 2 and inner[0] == " " and inner[-1] == " " and inner.strip():
                    inner = inner[1:-1]
                token = f"\x00CODE{len(code_tokens)}\x00"
                code_tokens.append(inner)
                working.append(token)
                i = found + tick_len
                continue
            working.append("`" * tick_len)
            i += tick_len
            continue
        working.append(text[i])
        i += 1

    cleaned = "".join(working)
    # 2. Remove inline links [label](url) -> label
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cleaned)
    # 3. Strip emphasis/strikethrough delimiters without touching snake_case underscores
    cleaned = re.sub(r"~~([^\n]+?)~~", r"\1", cleaned)
    cleaned = re.sub(r"\*\*\*([^\n*]+?)\*\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\*\*([^\n]+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"(^|[^\w])__([^\n]+?)__(?=[^\w]|$)", r"\1\2", cleaned)
    cleaned = re.sub(r"\*([^\n*]+?)\*", r"\1", cleaned)
    cleaned = re.sub(r"(^|[^\w])_([^\n_]+?)_(?=[^\w]|$)", r"\1\2", cleaned)
    # 4. Restore protected inline code span contents
    for idx, inner in enumerate(code_tokens):
        cleaned = cleaned.replace(f"\x00CODE{idx}\x00", inner)
    # 5. Collapse whitespace
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_title(content: str, fallback_name: str) -> str:
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in content.split("\n"):
        stripped = line.lstrip()
        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            elif marker[0] == fence_char and len(marker) >= fence_len and stripped[len(marker):].strip() == "":
                in_fence = False
                continue
        if in_fence:
            continue
        heading_match = re.match(r"^#\s+(.+?)\s*#*\s*$", line.strip())
        if heading_match:
            cleaned = strip_inline_markdown(heading_match.group(1))
            if cleaned:
                return cleaned
    return fallback_name


def slugify_doc_id(rel_path: str) -> str:
    slug = rel_path.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug or "doc"


def group_for_path(rel_path: str) -> str:
    if "/" not in rel_path:
        return "Root Documentation"
    top_dir = rel_path.split("/", 1)[0]
    if top_dir == ".agents":
        return ".agents Guides"
    return f"{top_dir}/ Documentation"


def sort_key_for_path(rel_path: str) -> tuple[int, int, str]:
    if "/" not in rel_path:
        if rel_path in ROOT_PRIORITY:
            return (0, ROOT_PRIORITY[rel_path], rel_path.lower())
        return (1, 0, rel_path.lower())
    if rel_path.startswith(".agents/"):
        if rel_path == ".agents/README.md":
            return (2, 0, rel_path.lower())
        return (3, 0, rel_path.lower())
    return (4, 0, rel_path.lower())


def scan_markdown_files(root_dir: Path) -> list[dict[str, object]]:
    root = Path(root_dir).resolve()
    submodule_paths = parse_gitmodules_paths(root)
    rel_paths: list[str] = []

    for current_root, dirnames, filenames in os.walk(root):
        cur_path = Path(current_root)
        rel_dir = cur_path.relative_to(root)
        rel_dir_posix = "" if rel_dir == Path(".") else rel_dir.as_posix()

        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if is_excluded_dirname(d):
                continue
            candidate_rel = f"{rel_dir_posix}/{d}" if rel_dir_posix else d
            if candidate_rel in submodule_paths:
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if not fname.lower().endswith(".md"):
                continue
            candidate_rel = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
            rel_paths.append(candidate_rel)

    rel_paths.sort(key=sort_key_for_path)

    docs: list[dict[str, object]] = []
    used_ids: set[str] = set()
    for rel_path in rel_paths:
        full_path = root / rel_path
        raw_bytes = full_path.read_bytes()
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        content = normalize_markdown_text(raw_text)
        encoded = content.encode("utf-8")
        sha256 = hashlib.sha256(encoded).hexdigest()

        base_id = slugify_doc_id(rel_path)
        doc_id = base_id
        suffix = 2
        while doc_id in used_ids:
            doc_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(doc_id)

        fallback_name = rel_path.rsplit("/", 1)[-1]
        docs.append(
            {
                "id": doc_id,
                "path": rel_path,
                "title": extract_title(content, fallback_name),
                "group": group_for_path(rel_path),
                "bytes": len(encoded),
                "sha256": sha256,
                "content": content,
            }
        )

    return docs


def build_manifest_script(docs: list[dict[str, object]]) -> str:
    payload = {"docs": docs}
    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    safe_json = json_str.replace("</", "<\\/")
    return f'<script type="application/json" id="embedded-docs-manifest">\n{safe_json}\n  </script>'


def load_html_and_markers(docs_html_path: Path) -> tuple[str, int, int]:
    if not docs_html_path.is_file():
        raise FileNotFoundError(f"Missing target file: {docs_html_path.name}")
    html_text = docs_html_path.read_text(encoding="utf-8")
    begin_idx = html_text.find(BEGIN_MARKER)
    if begin_idx == -1:
        raise ValueError(f"Missing marker {BEGIN_MARKER} in {docs_html_path.name}")
    end_idx = html_text.find(END_MARKER, begin_idx + len(BEGIN_MARKER))
    if end_idx == -1:
        raise ValueError(f"Missing marker {END_MARKER} in {docs_html_path.name}")
    return html_text, begin_idx, end_idx


def extract_embedded_docs(html_text: str, begin_idx: int, end_idx: int) -> list[dict[str, object]]:
    section = html_text[begin_idx + len(BEGIN_MARKER) : end_idx]
    match = MANIFEST_TAG_RE.search(section)
    if not match:
        raise ValueError("Missing <script type=\"application/json\" id=\"embedded-docs-manifest\"> inside markers")
    raw_json = match.group(1).strip()
    if not raw_json:
        return []
    parsed = json.loads(raw_json)
    if isinstance(parsed, dict) and isinstance(parsed.get("docs"), list):
        return parsed["docs"]
    if isinstance(parsed, list):
        return parsed
    raise ValueError("Invalid embedded manifest structure")


def atomic_write_text(target_path: Path, text: str) -> None:
    parent = target_path.parent
    fd, tmp_name = tempfile.mkstemp(prefix=".sync_docs_", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def compare_manifests(
    live_docs: list[dict[str, object]],
    embedded_docs: list[dict[str, object]],
) -> list[str]:
    issues: list[str] = []
    live_by_path = {str(doc.get("path", "")): doc for doc in live_docs}
    emb_by_path = {str(doc.get("path", "")): doc for doc in embedded_docs}

    for path in sorted(live_by_path):
        if path not in emb_by_path:
            issues.append(f"[MISSING_IN_HTML] {path}")
    for path in sorted(emb_by_path):
        if path not in live_by_path:
            issues.append(f"[STALE_IN_HTML] {path}")
    for path in sorted(live_by_path):
        if path in emb_by_path:
            live_doc = live_by_path[path]
            emb_doc = emb_by_path[path]
            if (
                live_doc.get("sha256") != emb_doc.get("sha256")
                or live_doc.get("content") != emb_doc.get("content")
                or live_doc.get("title") != emb_doc.get("title")
                or live_doc.get("group") != emb_doc.get("group")
                or live_doc.get("id") != emb_doc.get("id")
                or live_doc.get("bytes") != emb_doc.get("bytes")
            ):
                issues.append(f"[MODIFIED] {path}")

    live_order = [str(doc.get("path", "")) for doc in live_docs]
    emb_order = [str(doc.get("path", "")) for doc in embedded_docs]
    if not issues and live_order != emb_order:
        issues.append("[ORDER_MISMATCH] Embedded doc ordering differs from live scan")

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan repository Markdown files and synchronize embedded manifest in index.html."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify that index.html matches the live repository Markdown files without writing.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    docs_html_path = repo_root / "index.html"

    try:
        html_text, begin_idx, end_idx = load_html_and_markers(docs_html_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    live_docs = scan_markdown_files(repo_root)

    if args.check:
        try:
            embedded_docs = extract_embedded_docs(html_text, begin_idx, end_idx)
        except (ValueError, json.JSONDecodeError) as exc:
            print(f"Error parsing embedded manifest in index.html: {exc}", file=sys.stderr)
            return 1

        issues = compare_manifests(live_docs, embedded_docs)
        if issues:
            print(f"index.html is out of sync ({len(issues)} issue(s)):", file=sys.stderr)
            for item in issues:
                print(f"  {item}", file=sys.stderr)
            return 1

        print(f"OK: index.html is in sync with {len(live_docs)} Markdown file(s):")
        for doc in live_docs:
            print(f"  - {doc['path']} ({doc['bytes']} bytes)")
        return 0

    manifest_block = build_manifest_script(live_docs)
    before = html_text[: begin_idx + len(BEGIN_MARKER)]
    after = html_text[end_idx:]
    updated_html = f"{before}\n  {manifest_block}\n  {after}"
    atomic_write_text(docs_html_path, updated_html)

    print(f"Synced {len(live_docs)} Markdown file(s) into index.html:")
    for doc in live_docs:
        print(f"  - {doc['path']} ({doc['bytes']} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
