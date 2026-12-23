"""Black-box acceptance and regression tests for `index.html` and `scripts/sync_docs.py`."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
SYNC_SCRIPT_PATH = ROOT_DIR / "scripts" / "sync_docs.py"
INDEX_HTML_PATH = ROOT_DIR / "index.html"

EXPECTED_REPO_DOCS: Set[str] = {
    "README.md",
    "agents.md",
    "arch_plan.md",
    "GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md",
    ".agents/README.md",
    ".agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md",
    ".agents/CODE_STYLE_AND_KEYBOARD_RULES.md",
}

EXCLUDED_DIR_EXACT: Set[str] = {
    ".git",
    "build",
    ".godot",
    ".cache",
    "__pycache__",
    "node_modules",
    "godot-cpp",
}

R1_FORBIDDEN_STRINGS: Tuple[str, ...] = (
    "Parallelize & EntityManager",
    "WorkerThreadPool",
    "EM Style A",
    "setChunkMode",
    "compare-pickers",
)

MANIFEST_BEGIN = "<!-- BEGIN EMBEDDED_DOCS_MANIFEST -->"
MANIFEST_END = "<!-- END EMBEDDED_DOCS_MANIFEST -->"

DRIVE_BACKSLASH_RE = re.compile(r"[A-Za-z]:\\")
FILE_URI_DRIVE_RE = re.compile(r"file:///[A-Za-z]:", re.IGNORECASE)


def _load_sync_docs_module() -> Any:
    if not SYNC_SCRIPT_PATH.is_file():
        raise AssertionError(f"Missing sync script: {SYNC_SCRIPT_PATH}")
    spec = importlib.util.spec_from_file_location("sync_docs_under_test", str(SYNC_SCRIPT_PATH))
    if spec is None or spec.loader is None:
        raise AssertionError(f"Could not load module spec for {SYNC_SCRIPT_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extract_manifest_block(html_text: str) -> str:
    begin_idx = html_text.find(MANIFEST_BEGIN)
    end_idx = html_text.find(MANIFEST_END)
    if begin_idx == -1 or end_idx == -1 or end_idx <= begin_idx:
        raise AssertionError("index.html missing EMBEDDED_DOCS_MANIFEST begin/end markers")
    return html_text[begin_idx + len(MANIFEST_BEGIN) : end_idx]


def _extract_manifest_docs(html_text: str) -> List[Dict[str, Any]]:
    block = _extract_manifest_block(html_text)
    match = re.search(
        r"<script\b[^>]*\bid=[\"']embedded-docs-manifest[\"'][^>]*>(.*?)</script>",
        block,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if match is None:
        raise AssertionError("index.html missing <script id=\"embedded-docs-manifest\"> tag")
    raw_json = match.group(1).strip()
    parsed = json.loads(raw_json)
    if isinstance(parsed, dict) and "docs" in parsed:
        docs = parsed["docs"]
    elif isinstance(parsed, list):
        docs = parsed
    else:
        raise AssertionError(f"Unexpected embedded manifest JSON shape: {type(parsed).__name__}")
    return list(docs)


def _strip_manifest_block(html_text: str) -> str:
    begin_idx = html_text.find(MANIFEST_BEGIN)
    end_idx = html_text.find(MANIFEST_END)
    if begin_idx == -1 or end_idx == -1 or end_idx <= begin_idx:
        return html_text
    return html_text[:begin_idx] + html_text[end_idx + len(MANIFEST_END) :]


def _walk_repo_markdown(root: Path) -> Set[str]:
    found: Set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames if d not in EXCLUDED_DIR_EXACT and not d.startswith("build-")
        ]
        for fname in filenames:
            if fname.lower().endswith(".md"):
                rel = (Path(dirpath) / fname).relative_to(root).as_posix()
                found.add(rel)
    return found


def _find_browser_executable() -> Optional[str]:
    candidates = [
        shutil.which("msedge"),
        shutil.which("msedge.exe"),
        shutil.which("chrome"),
        shutil.which("chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates.extend(
            [
                str(Path(local_app_data) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                str(Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            ]
        )
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(Path(cand))
    return None


class TestSyncDocsScript(unittest.TestCase):
    """Acceptance and regression tests for `scripts/sync_docs.py`."""

    def test_scan_markdown_files_exclusions_and_normalization(self) -> None:
        sync_docs = _load_sync_docs_module()
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_root = Path(tmp_str)

            # Root and nested valid docs (including UTF-8 BOM and CRLF)
            readme = tmp_root / "README.md"
            readme.write_bytes(b"\xef\xbb\xbf# Project Root\r\n\r\nHello **world**.\r\n")
            (tmp_root / "agents.md").write_text("# Agents\n\nRules.\n", encoding="utf-8")
            (tmp_root / "notes.md").write_text("# Extra Root\n\nDetails.\n", encoding="utf-8")
            (tmp_root / ".agents").mkdir()
            (tmp_root / ".agents" / "README.md").write_text(
                "# Agents Index\n\nIndex.\n", encoding="utf-8"
            )
            (tmp_root / "docs" / "sub").mkdir(parents=True)
            (tmp_root / "docs" / "sub" / "guide.md").write_text(
                "# Nested Guide\n\nBody.\n", encoding="utf-8"
            )

            # Excluded directories & submodule
            (tmp_root / ".gitmodules").write_text(
                '[submodule "third_party/ext"]\n\tpath = third_party/ext\n',
                encoding="utf-8",
            )
            excluded_files = [
                ".git/ignored.md",
                "build/README.md",
                "build-debug/README.md",
                ".godot/cache.md",
                ".cache/meta.md",
                "__pycache__/doc.md",
                "node_modules/pkg/README.md",
                "godot-cpp/README.md",
                "third_party/ext/README.md",
            ]
            for rel in excluded_files:
                p = tmp_root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# Should Be Excluded\n", encoding="utf-8")

            scanned = sync_docs.scan_markdown_files(tmp_root)
            entries = (
                scanned["docs"]
                if isinstance(scanned, dict) and "docs" in scanned
                else list(scanned)
            )
            by_path = {entry["path"]: entry for entry in entries}

            expected_paths = {
                "README.md",
                "agents.md",
                "notes.md",
                ".agents/README.md",
                "docs/sub/guide.md",
            }
            self.assertEqual(set(by_path.keys()), expected_paths)

            readme_entry = by_path["README.md"]
            expected_content = "# Project Root\n\nHello **world**.\n"
            self.assertFalse(readme_entry["content"].startswith("\ufeff"))
            self.assertNotIn("\r", readme_entry["content"])
            self.assertEqual(readme_entry["content"], expected_content)
            self.assertEqual(readme_entry["bytes"], len(expected_content.encode("utf-8")))
            self.assertEqual(
                readme_entry["sha256"].lower(),
                hashlib.sha256(expected_content.encode("utf-8")).hexdigest(),
            )
            self.assertEqual(readme_entry["title"], "Project Root")
            for entry in entries:
                self.assertNotIn("\\", entry["path"])
                for req_key in ("id", "path", "title", "group", "bytes", "sha256", "content"):
                    self.assertIn(req_key, entry)

    def test_sync_escapes_script_close_tag_and_check_detects_drift(self) -> None:
        self.assertTrue(SYNC_SCRIPT_PATH.is_file(), msg=f"Missing {SYNC_SCRIPT_PATH}")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_repo = Path(tmp_str)
            (tmp_repo / "scripts").mkdir()
            tmp_script = tmp_repo / "scripts" / "sync_docs.py"
            shutil.copy2(SYNC_SCRIPT_PATH, tmp_script)

            md_body = (
                "# Script Escape Test\n\n"
                "```html\n</script><script>alert(1)</script>\n```\n"
            )
            (tmp_repo / "README.md").write_text(md_body, encoding="utf-8")

            docs_html = tmp_repo / "index.html"
            docs_html.write_text(
                "<!DOCTYPE html>\n<html><body>\n"
                f"{MANIFEST_BEGIN}\n"
                '<script type="application/json" id="embedded-docs-manifest">[]</script>\n'
                f"{MANIFEST_END}\n"
                "</body></html>\n",
                encoding="utf-8",
            )

            sync_proc = subprocess.run(
                [sys.executable, "-B", str(tmp_script)],
                cwd=str(tmp_repo),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                sync_proc.returncode,
                0,
                msg=f"sync failed:\nstdout={sync_proc.stdout}\nstderr={sync_proc.stderr}",
            )

            updated_html = docs_html.read_text(encoding="utf-8")
            manifest_block = _extract_manifest_block(updated_html)
            match = re.search(
                r"<script\b[^>]*\bid=[\"']embedded-docs-manifest[\"'][^>]*>(.*?)</script>",
                manifest_block,
                flags=re.DOTALL | re.IGNORECASE,
            )
            self.assertIsNotNone(match)
            payload_raw = match.group(1)
            self.assertNotIn("</script>", payload_raw.lower())
            self.assertIn(r"<\/script>", payload_raw)

            docs = _extract_manifest_docs(updated_html)
            self.assertEqual([d["path"] for d in docs], ["README.md"])
            self.assertEqual(docs[0]["content"], md_body)

            check_ok = subprocess.run(
                [sys.executable, "-B", str(tmp_script), "--check"],
                cwd=str(tmp_repo),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(check_ok.returncode, 0, msg=check_ok.stderr)

            (tmp_repo / "README.md").write_text(md_body + "\nEdited.\n", encoding="utf-8")
            check_stale = subprocess.run(
                [sys.executable, "-B", str(tmp_script), "--check"],
                cwd=str(tmp_repo),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(check_stale.returncode, 1)

    def test_missing_docs_html_or_markers_fails_cleanly(self) -> None:
        self.assertTrue(SYNC_SCRIPT_PATH.is_file(), msg=f"Missing {SYNC_SCRIPT_PATH}")
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_repo = Path(tmp_str)
            (tmp_repo / "scripts").mkdir()
            tmp_script = tmp_repo / "scripts" / "sync_docs.py"
            shutil.copy2(SYNC_SCRIPT_PATH, tmp_script)
            (tmp_repo / "README.md").write_text("# Demo\n", encoding="utf-8")

            # Case 1: missing index.html
            docs_html = tmp_repo / "index.html"
            for args in ([], ["--check"]):
                proc = subprocess.run(
                    [sys.executable, "-B", str(tmp_script), *args],
                    cwd=str(tmp_repo),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 1, msg=f"args={args}")
                self.assertTrue(proc.stderr.strip(), msg="Expected stderr error message")
                self.assertFalse(docs_html.exists())

            # Case 2: index.html missing manifest markers
            original_html = "<!DOCTYPE html><html><body><p>No markers</p></body></html>\n"
            docs_html.write_text(original_html, encoding="utf-8")
            for args in ([], ["--check"]):
                proc = subprocess.run(
                    [sys.executable, "-B", str(tmp_script), *args],
                    cwd=str(tmp_repo),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 1, msg=f"args={args}")
                self.assertTrue(proc.stderr.strip(), msg="Expected stderr error message")
                self.assertEqual(docs_html.read_text(encoding="utf-8"), original_html)

            # Case 3: missing END marker only
            partial_html = f"<!DOCTYPE html><html><body>{MANIFEST_BEGIN}</body></html>\n"
            docs_html.write_text(partial_html, encoding="utf-8")
            for args in ([], ["--check"]):
                proc = subprocess.run(
                    [sys.executable, "-B", str(tmp_script), *args],
                    cwd=str(tmp_repo),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 1, msg=f"args={args}")
                self.assertTrue(proc.stderr.strip(), msg="Expected stderr error message")
                self.assertEqual(docs_html.read_text(encoding="utf-8"), partial_html)

    def test_live_repo_sync_check_and_exact_seven_docs(self) -> None:
        self.assertTrue(SYNC_SCRIPT_PATH.is_file(), msg=f"Missing {SYNC_SCRIPT_PATH}")
        self.assertTrue(INDEX_HTML_PATH.is_file(), msg=f"Missing {INDEX_HTML_PATH}")

        proc = subprocess.run(
            [sys.executable, "-B", str(SYNC_SCRIPT_PATH), "--check"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            msg=f"sync_docs.py --check failed:\nstdout={proc.stdout}\nstderr={proc.stderr}",
        )

        disk_docs = _walk_repo_markdown(ROOT_DIR)
        self.assertEqual(disk_docs, EXPECTED_REPO_DOCS)

        manifest_docs = _extract_manifest_docs(INDEX_HTML_PATH.read_text(encoding="utf-8"))
        manifest_paths = [d["path"] for d in manifest_docs]
        self.assertEqual(len(manifest_paths), len(set(manifest_paths)), msg="Duplicate manifest paths")
        self.assertEqual(set(manifest_paths), EXPECTED_REPO_DOCS)


class TestStaticIntegrityAndExclusions(unittest.TestCase):
    """Static integrity checks on `index.html`, `scripts/sync_docs.py`, and `.md` files."""

    def test_index_html_has_no_non_markdown_remnants_or_external_network_deps(self) -> None:
        self.assertTrue(INDEX_HTML_PATH.is_file(), msg=f"Missing {INDEX_HTML_PATH}")
        raw_html = INDEX_HTML_PATH.read_text(encoding="utf-8")

        for forbidden in R1_FORBIDDEN_STRINGS:
            self.assertNotIn(
                forbidden,
                raw_html,
                msg=f"Found forbidden non-Markdown remnant {forbidden!r} in index.html",
            )

        app_shell = _strip_manifest_block(raw_html)
        external_tag_re = re.compile(
            r"<(?:script|link)\b[^>]*(?:src|href)\s*=\s*[\"']\s*(?:https?:|//)",
            re.IGNORECASE,
        )
        self.assertIsNone(
            external_tag_re.search(app_shell),
            msg="index.html must not load external CDN <script> or <link> URLs",
        )
        self.assertNotRegex(
            app_shell,
            re.compile(r"\bfetch\s*\("),
            msg="index.html must not perform fetch() calls",
        )

    def test_all_expected_repo_docs_exist(self) -> None:
        for rel_path in sorted(EXPECTED_REPO_DOCS):
            target = ROOT_DIR / rel_path
            self.assertTrue(target.is_file(), msg=f"Missing expected doc file: {target}")

    def test_path_agnostic_no_hardcoded_drive_letters(self) -> None:
        targets = [
            "index.html",
            "scripts/sync_docs.py",
            "README.md",
            "agents.md",
            "arch_plan.md",
            "GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md",
            ".agents/README.md",
            ".agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md",
            ".agents/CODE_STYLE_AND_KEYBOARD_RULES.md",
        ]
        for rel_path in targets:
            file_path = ROOT_DIR / rel_path
            self.assertTrue(file_path.is_file(), msg=f"Missing target file: {file_path}")
            content = file_path.read_text(encoding="utf-8")
            if rel_path == "index.html":
                shell_text = _strip_manifest_block(content)
                self.assertIsNone(
                    DRIVE_BACKSLASH_RE.search(shell_text),
                    msg="Hardcoded Windows drive path found in index.html shell",
                )
                self.assertIsNone(
                    FILE_URI_DRIVE_RE.search(shell_text),
                    msg="Hardcoded file:/// drive URI found in index.html shell",
                )
                for doc_entry in _extract_manifest_docs(content):
                    for field in ("path", "title", "content"):
                        val = str(doc_entry.get(field, ""))
                        self.assertIsNone(
                            DRIVE_BACKSLASH_RE.search(val),
                            msg=f"Hardcoded Windows drive path in manifest {doc_entry.get('path')} ({field})",
                        )
                        self.assertIsNone(
                            FILE_URI_DRIVE_RE.search(val),
                            msg=f"Hardcoded file:/// drive URI in manifest {doc_entry.get('path')} ({field})",
                        )
            else:
                self.assertIsNone(
                    DRIVE_BACKSLASH_RE.search(content),
                    msg=f"Hardcoded Windows drive path found in {rel_path}",
                )
                self.assertIsNone(
                    FILE_URI_DRIVE_RE.search(content),
                    msg=f"Hardcoded file:/// drive URI found in {rel_path}",
                )


class TestDocsViewerBrowserCDP(unittest.TestCase):
    """Headless real-browser verification of `file:///.../index.html` via Edge/Chrome + Node CDP."""

    def test_docs_viewer_file_protocol_and_markdown_rendering_cdp(self) -> None:
        self.assertTrue(INDEX_HTML_PATH.is_file(), msg=f"Missing {INDEX_HTML_PATH}")

        node_exe = shutil.which("node")
        browser_exe = _find_browser_executable()
        if not node_exe or not browser_exe:
            self.skipTest("Requires installed node and msedge/chrome for headless CDP check")

        cdp_script = r"""
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';

const [browserExe, docsUrl, userDataDir] = process.argv.slice(2);

const EXPECTED_PATHS = [
  'README.md',
  'agents.md',
  'arch_plan.md',
  'GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md',
  '.agents/README.md',
  '.agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md',
  '.agents/CODE_STYLE_AND_KEYBOARD_RULES.md',
];

const FORBIDDEN_UI_STRINGS = [
  'Parallelize & EntityManager',
  'WorkerThreadPool',
  'EM Style A',
  'setChunkMode',
  'compare-pickers',
];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function launchAndConnect() {
  const proc = spawn(
    browserExe,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-extensions',
      '--disable-background-networking',
      '--remote-debugging-port=0',
      `--user-data-dir=${userDataDir}`,
      'about:blank',
    ],
    { stdio: ['ignore', 'pipe', 'pipe'] }
  );

  const wsBrowserUrl = await new Promise((resolve, reject) => {
    let stderrBuf = '';
    const timer = setTimeout(() => {
      reject(new Error(`Timed out waiting for DevTools URL. stderr=${stderrBuf}`));
    }, 15000);
    proc.stderr.on('data', (chunk) => {
      stderrBuf += chunk.toString('utf8');
      const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) {
        clearTimeout(timer);
        resolve(m[1]);
      }
    });
    proc.once('exit', (code) => {
      clearTimeout(timer);
      reject(new Error(`Browser exited early (${code}): ${stderrBuf}`));
    });
  });

  const port = new URL(wsBrowserUrl).port;
  let pageWsUrl = null;
  for (let i = 0; i < 40; i += 1) {
    const res = await fetch(`http://127.0.0.1:${port}/json/list`);
    const targets = await res.json();
    const pageTarget = targets.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
    if (pageTarget) {
      pageWsUrl = pageTarget.webSocketDebuggerUrl;
      break;
    }
    await sleep(100);
  }
  assert.ok(pageWsUrl, 'Could not find page WebSocket debugger URL');

  const ws = new WebSocket(pageWsUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', reject, { once: true });
  });

  let nextId = 1;
  const pending = new Map();
  const listeners = new Map();

  ws.addEventListener('message', (event) => {
    const msg = JSON.parse(String(event.data));
    if (msg.id !== undefined) {
      const entry = pending.get(msg.id);
      if (entry) {
        pending.delete(msg.id);
        if (msg.error) {
          entry.reject(new Error(`${entry.method} failed: ${JSON.stringify(msg.error)}`));
        } else {
          entry.resolve(msg.result);
        }
      }
      return;
    }
    const cbs = listeners.get(msg.method);
    if (cbs) {
      for (const cb of cbs) cb(msg.params);
    }
  });

  function send(method, params = {}) {
    const id = nextId++;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject, method });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }

  function on(method, cb) {
    if (!listeners.has(method)) listeners.set(method, []);
    listeners.get(method).push(cb);
  }

  function evaluate(expression) {
    return send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    }).then((res) => {
      if (res.exceptionDetails) {
        throw new Error(`Runtime exception: ${JSON.stringify(res.exceptionDetails)}`);
      }
      return res.result ? res.result.value : undefined;
    });
  }

  function evaluateFn(fn, ...args) {
    const serializedArgs = args.map((a) => JSON.stringify(a)).join(', ');
    return evaluate(`(${fn.toString()})(${serializedArgs})`);
  }

  return { proc, ws, send, on, evaluate, evaluateFn };
}

let session;
try {
  session = await launchAndConnect();
  const { send, on, evaluate, evaluateFn } = session;

  const consoleIssues = [];
  const pageExceptions = [];

  on('Runtime.consoleAPICalled', (params) => {
    if (params.type === 'error' || params.type === 'warning') {
      consoleIssues.push({
        type: params.type,
        args: (params.args || []).map((a) => a.value ?? a.description ?? ''),
      });
    }
  });
  on('Runtime.exceptionThrown', (params) => {
    pageExceptions.push(params.exceptionDetails);
  });
  on('Log.entryAdded', (params) => {
    const e = params.entry;
    if (e && (e.level === 'error' || e.level === 'warning')) {
      consoleIssues.push({ type: `log:${e.level}`, text: e.text, url: e.url });
    }
  });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1280,
    height: 800,
    deviceScaleFactor: 1,
    mobile: false,
  });

  const loadFired = new Promise((resolve) => {
    on('Page.loadEventFired', resolve);
  });
  await send('Page.navigate', { url: docsUrl });
  await loadFired;
  await sleep(300);

  // 1. Check zero R1 forbidden strings in rendered page text
  const bodyText = await evaluateFn(() => document.body.innerText);
  for (const forbidden of FORBIDDEN_UI_STRINGS) {
    assert.ok(!bodyText.includes(forbidden), `Forbidden UI text found: ${forbidden}`);
  }

  // 2. Inspect embedded manifest and verify sidebar lists all 7 docs
  const sidebarInfo = await evaluateFn(() => {
    const manifestEl = document.getElementById('embedded-docs-manifest');
    if (!manifestEl) return { error: 'missing manifest element' };
    const parsed = JSON.parse(manifestEl.textContent);
    const docs = Array.isArray(parsed) ? parsed : (parsed.docs || []);

    const scoped = Array.from(
      document.querySelectorAll(
        'aside [data-doc-path], aside [data-path], aside [data-doc-id], nav [data-doc-path], nav [data-path], nav [data-doc-id], .sidebar [data-doc-path], .sidebar [data-path], .sidebar [data-doc-id], #doc-list [data-doc-path], #doc-list [data-path], #doc-list [data-doc-id], #sidebar [data-doc-path], #sidebar [data-path], #sidebar [data-doc-id]'
      )
    );
    const uniqueCandidates = scoped.length > 0
      ? Array.from(new Set(scoped))
      : Array.from(
          document.querySelectorAll('#doc-list button, #doc-list a, .sidebar button, .sidebar a, aside button, aside a')
        ).filter((el) => {
          const href = el.getAttribute('href') || '';
          const txt = (el.textContent || '').trim();
          return href.startsWith('#') || txt.endsWith('.md') || Boolean(el.dataset.docId || el.dataset.docPath || el.dataset.path);
        });

    const mapped = [];
    for (const d of docs) {
      const el = uniqueCandidates.find((c) => {
        const dp = c.dataset.docPath || c.dataset.path || '';
        const did = c.dataset.docId || '';
        const href = c.getAttribute('href') || '';
        const txt = (c.textContent || '').trim();
        return dp === d.path || did === d.id || href === '#' + d.id || txt.includes(d.path);
      });
      mapped.push({ path: d.path, id: d.id, found: Boolean(el) });
    }
    return { docs, mapped };
  });

  assert.ok(!sidebarInfo.error, sidebarInfo.error);
  const loadedPaths = sidebarInfo.docs.map((d) => d.path);
  assert.deepEqual(new Set(loadedPaths), new Set(EXPECTED_PATHS));
  for (const item of sidebarInfo.mapped) {
    assert.ok(item.found, `Sidebar nav item missing for ${item.path}`);
  }

  // 3. Click each of the 7 docs and verify rendered prose, TOC, syntax, and layout at 1280x800 & 768x900
  for (const docMeta of sidebarInfo.docs) {
    await send('Emulation.setDeviceMetricsOverride', {
      width: 1280,
      height: 800,
      deviceScaleFactor: 1,
      mobile: false,
    });

    const clicked = await evaluateFn((targetPath, targetId) => {
      const candidates = Array.from(
        document.querySelectorAll(
          '[data-doc-id], [data-doc-path], [data-path], aside button, aside a, .sidebar button, .sidebar a, #doc-list button, #doc-list a'
        )
      );
      const target = candidates.find((c) => {
        const dp = c.dataset.docPath || c.dataset.path || '';
        const did = c.dataset.docId || '';
        const href = c.getAttribute('href') || '';
        const txt = (c.textContent || '').trim();
        return dp === targetPath || did === targetId || href === '#' + targetId || txt.includes(targetPath);
      });
      if (!target) return false;
      target.click();
      return true;
    }, docMeta.path, docMeta.id);
    assert.ok(clicked, `Failed to click sidebar item for ${docMeta.path}`);
    await sleep(100);

    const checkDesktop = await evaluateFn(() => {
      const prose = document.querySelector('.doc-prose');
      const toc = document.querySelector('.doc-toc');
      if (!prose) return { error: 'missing .doc-prose' };
      if (!toc) return { error: 'missing .doc-toc' };

      const proseText = prose.textContent || '';
      const headings = prose.querySelectorAll('h1, h2, h3, h4, h5, h6').length;
      const lists = prose.querySelectorAll('ul, ol').length;
      const tables = prose.querySelectorAll('table').length;
      const codeBlocks = prose.querySelectorAll('pre code').length;
      const tocLinks = toc.querySelectorAll('a, li, button').length;

      const leakedFences = [];
      const leakedTables = [];
      for (const node of prose.querySelectorAll('p, li, td, th, blockquote')) {
        const clone = node.cloneNode(true);
        for (const c of clone.querySelectorAll('code, pre')) c.remove();
        const txt = clone.textContent || '';
        if (/^\s*(?:```|~~~)/m.test(txt) || txt.includes('```')) {
          leakedFences.push(txt.slice(0, 120));
        }
        if (node.tagName === 'P' || node.tagName === 'BLOCKQUOTE') {
          if (/^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$/m.test(txt)) {
            leakedTables.push(txt.slice(0, 120));
          }
        }
      }

      const ids = Array.from(prose.querySelectorAll('[id]')).map((el) => el.id);
      const uniqueIds = new Set(ids);
      const dupIds = ids.filter((id, idx) => ids.indexOf(id) !== idx);
      const inlineCodeTexts = Array.from(prose.querySelectorAll('code')).map((c) => c.textContent || '');

      return {
        proseLen: proseText.trim().length,
        proseText,
        headings,
        lists,
        tables,
        codeBlocks,
        tocLinks,
        leakedFences,
        leakedTables,
        ids,
        dupCount: ids.length - uniqueIds.size,
        dupIds,
        inlineCodeTexts,
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
      };
    });

    assert.ok(!checkDesktop.error, `${docMeta.path}: ${checkDesktop.error}`);
    assert.ok(checkDesktop.proseLen > 100, `${docMeta.path}: empty/short .doc-prose`);
    assert.ok(checkDesktop.headings >= 1, `${docMeta.path}: missing headings`);
    assert.ok(checkDesktop.tocLinks >= 1, `${docMeta.path}: empty .doc-toc`);
    assert.ok(checkDesktop.lists >= 1, `${docMeta.path}: expected rendered <ul>/<ol>`);
    if (/^\s*\|.*\|\s*\r?\n\s*\|?\s*:?-{3,}:?\s*\|/m.test(docMeta.content)) {
      assert.ok(checkDesktop.tables >= 1, `${docMeta.path}: expected rendered <table>`);
    }
    if (/^\s*(?:```|~~~)/m.test(docMeta.content)) {
      assert.ok(checkDesktop.codeBlocks >= 1, `${docMeta.path}: expected rendered <pre><code>`);
    }
    assert.deepEqual(checkDesktop.leakedFences, [], `${docMeta.path}: raw code fence leaked`);
    assert.deepEqual(checkDesktop.leakedTables, [], `${docMeta.path}: raw table separator leaked`);
    assert.equal(
      checkDesktop.dupCount,
      0,
      `${docMeta.path}: duplicate IDs in .doc-prose: ${checkDesktop.dupIds.join(', ')}`
    );

    if (docMeta.content.includes('<T>')) {
      assert.ok(checkDesktop.proseText.includes('<T>'), `${docMeta.path}: <T> dropped`);
    }
    if (docMeta.content.includes('->')) {
      assert.ok(checkDesktop.proseText.includes('->'), `${docMeta.path}: -> dropped`);
    }
    if (docMeta.content.includes('`<b>`')) {
      assert.ok(
        checkDesktop.inlineCodeTexts.some((t) => t.includes('<b>')),
        `${docMeta.path}: inline \`<b>\` not rendered literally`
      );
    }

    if (docMeta.path === 'GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md') {
      const hasDedup2 = checkDesktop.ids.some((id) => id.endsWith('-2'));
      const hasDedup3 = checkDesktop.ids.some((id) => id.endsWith('-3'));
      assert.ok(hasDedup2 && hasDedup3, 'Expected -2 and -3 deduplicated heading IDs in GRIMOIRE');
    }

    assert.ok(
      checkDesktop.scrollWidth <= checkDesktop.clientWidth,
      `${docMeta.path} desktop horizontal overflow: ${checkDesktop.scrollWidth} > ${checkDesktop.clientWidth}`
    );

    // Narrow viewport (768x900) horizontal clipping check
    await send('Emulation.setDeviceMetricsOverride', {
      width: 768,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await sleep(60);
    const narrowDims = await evaluateFn(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    assert.ok(
      narrowDims.scrollWidth <= narrowDims.clientWidth,
      `${docMeta.path} 768x900 horizontal overflow: ${narrowDims.scrollWidth} > ${narrowDims.clientWidth}`
    );
  }

  await send('Emulation.setDeviceMetricsOverride', {
    width: 1280,
    height: 800,
    deviceScaleFactor: 1,
    mobile: false,
  });

  // 4. Relative .md link click switches active document inside index.html
  const linkNavResult = await evaluateFn(async () => {
    const candidates = Array.from(
      document.querySelectorAll('[data-doc-id], [data-doc-path], [data-path], aside button, aside a, .sidebar button, .sidebar a, #doc-list button, #doc-list a')
    );
    const archGuideNav = candidates.find((c) => {
      const dp = c.dataset.docPath || c.dataset.path || '';
      const txt = (c.textContent || '').trim();
      return dp === '.agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md' || txt.includes('ARCHITECTURE_AND_TRANSLATION_GUIDE.md');
    });
    if (!archGuideNav) return { error: 'could not find .agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md nav' };
    archGuideNav.click();
    await new Promise((r) => setTimeout(r, 80));

    const prose = document.querySelector('.doc-prose');
    const relLink = Array.from(prose.querySelectorAll('a')).find((a) => {
      const href = a.getAttribute('href') || '';
      const mdDoc = a.dataset.mdDoc || '';
      const txt = (a.textContent || '').trim();
      return mdDoc === 'agents.md' || href === '#agents-md' || href.includes('agents.md') || txt.includes('agents.md');
    });
    if (!relLink) return { error: 'could not find relative ../agents.md link' };
    relLink.click();
    await new Promise((r) => setTimeout(r, 80));
    return {
      hrefAfter: window.location.href,
      proseText: (document.querySelector('.doc-prose')?.textContent || '').slice(0, 400),
    };
  });
  await sleep(100);
  assert.ok(!linkNavResult.error, linkNavResult.error);
  assert.ok(
    linkNavResult.hrefAfter.includes('index.html'),
    `Relative .md click navigated away from index.html: ${linkNavResult.hrefAfter}`
  );
  assert.ok(
    linkNavResult.proseText.includes('Call_Of_Gody') &&
      (linkNavResult.proseText.includes('Conventions') || linkNavResult.proseText.includes('Zero-Arrow')),
    'Relative ../agents.md link click did not switch active doc to agents.md'
  );

  // 5. webkitdirectory folder-scan tests:
  //    (a) 0-match selection preserves existing 7 docs and shows non-fatal notice
  //    (b) Valid folder selection strips leading folder prefix, excludes .git/build, and renders <b>, <T>, -> safely
  const emptyScanResult = await evaluateFn(async () => {
    const input = document.querySelector('input[type="file"][webkitdirectory]');
    if (!input) return { error: 'missing webkitdirectory input' };
    const nonMdFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    Object.defineProperty(nonMdFile, 'webkitRelativePath', { value: 'Call_Of_Gody/notes.txt' });
    const mockList = Object.assign([nonMdFile], { item(i) { return this[i] || null; } });
    Object.defineProperty(input, 'files', { configurable: true, get: () => mockList });
    input.dispatchEvent(new Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 150));

    let navItems = Array.from(
      document.querySelectorAll(
        'aside [data-doc-path], aside [data-path], aside [data-doc-id], nav [data-doc-path], nav [data-path], nav [data-doc-id], .sidebar [data-doc-path], .sidebar [data-path], .sidebar [data-doc-id], #doc-list [data-doc-path], #doc-list [data-path], #doc-list [data-doc-id], #sidebar [data-doc-path], #sidebar [data-path], #sidebar [data-doc-id]'
      )
    );
    if (navItems.length === 0) {
      navItems = Array.from(
        document.querySelectorAll('#doc-list button, #doc-list a, .sidebar button, .sidebar a, aside button, aside a')
      ).filter((el) => (el.textContent || '').includes('.md') || (el.getAttribute('href') || '').startsWith('#'));
    }
    const bodyText = document.body.innerText;
    const proseLen = (document.querySelector('.doc-prose')?.textContent || '').trim().length;
    return { navCount: navItems.length, proseLen, bodyText };
  });

  assert.ok(!emptyScanResult.error, emptyScanResult.error);
  assert.ok(
    emptyScanResult.navCount >= 7 && emptyScanResult.proseLen > 100,
    `0-match folder scan cleared existing docs (navCount=${emptyScanResult.navCount}, proseLen=${emptyScanResult.proseLen})`
  );
  assert.match(
    emptyScanResult.bodyText,
    /(no\s+.*(?:markdown|\.md)|0\s+.*(?:markdown|\.md|file)|kept|keeping|preserv|unchanged|nothing\s+loaded)/i,
    'Expected non-fatal notice when 0-match folder scan runs'
  );

  const validScanResult = await evaluateFn(async () => {
    const input = document.querySelector('input[type="file"][webkitdirectory]');
    function makeFile(relPath, content) {
      const name = relPath.split('/').pop();
      const f = new File([content], name, { type: 'text/markdown' });
      Object.defineProperty(f, 'webkitRelativePath', { value: relPath });
      return f;
    }
    const files = [
      makeFile('Call_Of_Gody/README.md', '# Folder Scan Root\n\nRoot body.\n'),
      makeFile(
        'Call_Of_Gody/.agents/README.md',
        '\uFEFF# Folder Scan Agent\r\n\r\nLiteral `<b>`, <T>, ->.\r\n\r\n[Bad](javascript:alert(1))\r\n\r\n<b onclick="alert(1)">safe</b>\r\n'
      ),
      makeFile('Call_Of_Gody/.git/ignored.md', '# Ignored Git\n'),
      makeFile('Call_Of_Gody/build/ignored.md', '# Ignored Build\n'),
      makeFile('Call_Of_Gody/build-debug/ignored.md', '# Ignored Build Debug\n'),
      makeFile('Call_Of_Gody/godot-cpp/README.md', '# Ignored Third Party\n'),
    ];
    const mockList = Object.assign(files, { item(i) { return this[i] || null; } });
    Object.defineProperty(input, 'files', { configurable: true, get: () => mockList });
    input.dispatchEvent(new Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 200));

    let navItems = Array.from(
      document.querySelectorAll(
        'aside [data-doc-path], aside [data-path], aside [data-doc-id], nav [data-doc-path], nav [data-path], nav [data-doc-id], .sidebar [data-doc-path], .sidebar [data-path], .sidebar [data-doc-id], #doc-list [data-doc-path], #doc-list [data-path], #doc-list [data-doc-id], #sidebar [data-doc-path], #sidebar [data-path], #sidebar [data-doc-id]'
      )
    );
    if (navItems.length === 0) {
      navItems = Array.from(
        document.querySelectorAll('#doc-list button, #doc-list a, .sidebar button, .sidebar a, aside button, aside a')
      ).filter((el) => (el.textContent || '').includes('.md') || (el.getAttribute('href') || '').startsWith('#'));
    }

    const navPaths = navItems.map((el) => el.dataset.docPath || el.dataset.path || el.textContent.trim());
    const agentNav = navItems.find((el) => {
      const p = el.dataset.docPath || el.dataset.path || el.textContent;
      return p.includes('.agents/README.md');
    });
    if (agentNav) agentNav.click();
    await new Promise((r) => setTimeout(r, 80));

    const prose = document.querySelector('.doc-prose');
    const codeTexts = Array.from(prose.querySelectorAll('code')).map((c) => c.textContent || '');
    const jsLinks = prose.querySelectorAll('a[href^="javascript:"]').length;
    const onclickEls = prose.querySelectorAll('[onclick]').length;

    return {
      navCount: navItems.length,
      navPaths,
      proseText: prose.textContent || '',
      codeTexts,
      jsLinks,
      onclickEls,
    };
  });

  assert.equal(validScanResult.navCount, 2, `Expected 2 scanned docs, got ${JSON.stringify(validScanResult.navPaths)}`);
  assert.ok(
    validScanResult.navPaths.every((p) => !p.includes('Call_Of_Gody/')),
    `Leading folder prefix was not stripped: ${JSON.stringify(validScanResult.navPaths)}`
  );
  assert.ok(validScanResult.proseText.includes('Folder Scan Agent'));
  assert.ok(validScanResult.proseText.includes('<T>'));
  assert.ok(validScanResult.proseText.includes('->'));
  assert.ok(validScanResult.codeTexts.some((t) => t.includes('<b>')));
  assert.equal(validScanResult.jsLinks, 0, 'Unsafe javascript: href must be rejected');
  assert.equal(validScanResult.onclickEls, 0, 'Unsafe onclick attribute must be stripped');

  // 6. Final check: zero console errors/warnings and zero uncaught page exceptions
  assert.deepEqual(consoleIssues, [], `Unexpected browser console issues: ${JSON.stringify(consoleIssues)}`);
  assert.deepEqual(pageExceptions, [], `Unexpected uncaught page exceptions: ${JSON.stringify(pageExceptions)}`);
} finally {
  if (session?.ws) {
    try {
      session.ws.close();
    } catch {}
  }
  if (session?.proc && !session.proc.killed) {
    session.proc.kill('SIGKILL');
  }
}
"""

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            script_file = tmp_path / "cdp_verify.mjs"
            profile_dir = tmp_path / "browser_profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            script_file.write_text(cdp_script, encoding="utf-8")

            proc = subprocess.run(
                [
                    node_exe,
                    str(script_file),
                    browser_exe,
                    INDEX_HTML_PATH.resolve().as_uri(),
                    str(profile_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=(
                    f"Headless CDP verification failed (rc={proc.returncode}):\n"
                    f"stdout={proc.stdout}\nstderr={proc.stderr}"
                ),
            )


class TestRegressionDocsViewerBugs(unittest.TestCase):
    """Deterministic regression tests for Gate 2 discovered defects."""

    def test_titles_preserve_underscores_in_code_and_identifiers(self) -> None:
        sync_docs = _load_sync_docs_module()
        docs = sync_docs.scan_markdown_files(ROOT_DIR)
        by_path = {d["path"]: d for d in docs}
        self.assertIn("Call_Of_Gody", by_path["agents.md"]["title"])
        self.assertIn("Call_Of_Gody", by_path["arch_plan.md"]["title"])

    def test_readme_fenced_code_blocks_are_closed(self) -> None:
        lines = (ROOT_DIR / "README.md").read_text(encoding="utf-8").splitlines()
        in_fence = False
        fence_char = ""
        fence_len = 0
        for line in lines:
            stripped = line.lstrip()
            m = re.match(r"^(`{3,}|~{3,})", stripped)
            if not m:
                continue
            marker = m.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and stripped[len(marker):].strip() == "":
                in_fence = False
        self.assertFalse(in_fence, msg="README.md has an unclosed fenced code block at EOF")

    def test_intra_doc_anchor_links_resolve_to_heading_ids_cdp(self) -> None:
        self.assertTrue(INDEX_HTML_PATH.is_file(), msg=f"Missing {INDEX_HTML_PATH}")
        node_exe = shutil.which("node")
        browser_exe = _find_browser_executable()
        if not node_exe or not browser_exe:
            self.skipTest("Requires installed node and msedge/chrome for headless CDP check")

        cdp_anchor_script = r"""
import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';

const [browserExe, docsUrl, userDataDir] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const proc = spawn(
  browserExe,
  [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--disable-background-networking', '--remote-debugging-port=0',
    `--user-data-dir=${userDataDir}`, 'about:blank',
  ],
  { stdio: ['ignore', 'pipe', 'pipe'] }
);

let ws;
try {
  const wsBrowserUrl = await new Promise((resolve, reject) => {
    let stderrBuf = '';
    const t = setTimeout(() => reject(new Error('DevTools timeout')), 15000);
    proc.stderr.on('data', (c) => {
      stderrBuf += c.toString('utf8');
      const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) { clearTimeout(t); resolve(m[1]); }
    });
  });
  const port = new URL(wsBrowserUrl).port;
  let pageWsUrl = null;
  for (let i = 0; i < 40; i += 1) {
    const res = await fetch(`http://127.0.0.1:${port}/json/list`);
    const targets = await res.json();
    const p = targets.find((x) => x.type === 'page' && x.webSocketDebuggerUrl);
    if (p) { pageWsUrl = p.webSocketDebuggerUrl; break; }
    await sleep(100);
  }
  assert.ok(pageWsUrl, 'Missing page WebSocket URL');
  ws = new WebSocket(pageWsUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));

  let nextId = 1;
  const pending = new Map();
  const listeners = new Map();
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(String(ev.data));
    if (msg.id !== undefined) {
      const entry = pending.get(msg.id);
      if (entry) {
        pending.delete(msg.id);
        if (msg.error) entry.reject(new Error(JSON.stringify(msg.error)));
        else entry.resolve(msg.result);
      }
    } else if (listeners.has(msg.method)) {
      for (const cb of listeners.get(msg.method)) cb(msg.params);
    }
  });
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
  const on = (method, cb) => {
    if (!listeners.has(method)) listeners.set(method, []);
    listeners.get(method).push(cb);
  };

  await send('Page.enable');
  await send('Runtime.enable');
  const loaded = new Promise((r) => on('Page.loadEventFired', r));
  await send('Page.navigate', { url: docsUrl });
  await loaded;
  await sleep(200);

  const evalRes = await send('Runtime.evaluate', {
    expression: `(() => {
      const missing = [];
      const paths = Array.from(document.querySelectorAll('.doc-nav-item')).map((b) => b.dataset.docPath);
      for (const p of paths) {
        const nav = document.querySelector('.doc-nav-item[data-doc-path="' + p + '"]');
        nav.click();
        const docId = nav.dataset.docId;
        const anchors = Array.from(document.querySelectorAll('.doc-prose a[data-md-frag]'));
        for (const a of anchors) {
          if (a.getAttribute('data-md-doc') !== null) continue;
          const frag = a.getAttribute('data-md-frag');
          if (frag && !document.getElementById(docId + '--' + frag)) {
            missing.push({ doc: p, frag });
          }
        }
      }
      return missing;
    })()`,
    returnByValue: true,
  });
  assert.deepEqual(evalRes.result.value, [], `Broken intra-doc anchors: ${JSON.stringify(evalRes.result.value)}`);
} finally {
  if (ws) try { ws.close(); } catch {}
  if (!proc.killed) proc.kill('SIGKILL');
}
"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            script_file = tmp_path / "cdp_anchors.mjs"
            profile_dir = tmp_path / "profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            script_file.write_text(cdp_anchor_script, encoding="utf-8")
            proc = subprocess.run(
                [
                    node_exe,
                    str(script_file),
                    browser_exe,
                    INDEX_HTML_PATH.resolve().as_uri(),
                    str(profile_dir),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"Anchor check failed:\nstdout={proc.stdout}\nstderr={proc.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
