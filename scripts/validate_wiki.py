#!/usr/bin/env python3
"""Validate the CLEC public wiki.

The validator uses only the Python standard library so it can run with a
stock ``python3`` and no PyYAML installation.  It checks:

1. Every ``wiki/topics/*.md`` page is linked from ``wiki/index.md`` and every
   relative link in ``wiki/index.md`` resolves.
2. Every relative Markdown link under ``wiki/**/*.md`` resolves; Obsidian
   ``[[wikilinks]]`` are rejected.
3. Topic frontmatter contains ``id``, ``last_verified_pack``, ``coverage`` and
   ``updated_at``.
4. The fixed bottom section ``## 证据与核验索引`` contains a fenced ``yaml``
   block with a non-empty ``evidence:`` list.  Each item has ``id``,
   ``work_id``, ``doc_id`` and ``quote``; body ``[E#]`` markers and evidence
   IDs must match exactly (no dangling citations, no orphan evidence).
5. ``validate_path_isolation()`` rejects equal or mutually containing public
   wiki and personal notes directories.
6. ``--verify-clec`` re-reads every evidence passage with
   ``clec read <doc_id> --json`` and checks the work id and verbatim quote.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import unquote

EVIDENCE_HEADING = "## 证据与核验索引"
FRONTMATTER_KEYS = ("id", "last_verified_pack", "coverage", "updated_at")
EVIDENCE_KEYS = ("id", "work_id", "doc_id", "quote")
EVIDENCE_ID_RE = re.compile(r"^E[1-9][0-9]*$")
CITATION_RE = re.compile(r"\[(E[1-9][0-9]*)\]")
WIKILINK_RE = re.compile(r"\[\[[^\]]+\]\]")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\n]+)\)")
FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([^\s`]*)\s*$")
FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
HEADING_RE = re.compile(r"^##[ \t]+证据与核验索引[ \t]*$", re.MULTILINE)
NEXT_H2_RE = re.compile(r"^##[ \t]+\S", re.MULTILINE)


class ValidationError(ValueError):
    """Raised when path isolation is invalid or a CLI check cannot run."""


# ---------------------------------------------------------------------------
# Minimal YAML subset
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _YamlLine:
    indent: int
    content: str
    number: int


def _strip_yaml_comment(text: str) -> str:
    """Remove a YAML comment while respecting single and double quotes."""
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote == '"':
            if char == "\\":
                index += 2
                continue
            if char == '"':
                quote = None
        elif quote == "'":
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                quote = None
        else:
            if char in "\"'":
                quote = char
            elif char == "#" and (index == 0 or text[index - 1].isspace()):
                return text[:index].rstrip()
        index += 1
    return text.rstrip()


def _split_key_value(text: str) -> tuple[str, str]:
    """Split ``key: value`` at the first colon outside quotes."""
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote == '"':
            if char == "\\":
                index += 2
                continue
            if char == '"':
                quote = None
        elif quote == "'":
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    index += 2
                    continue
                quote = None
        else:
            if char in "\"'":
                quote = char
            elif char == ":":
                key = text[:index].strip()
                value = text[index + 1 :].strip()
                if not key:
                    raise ValueError("empty YAML key")
                return key, value
        index += 1
    raise ValueError(f"expected 'key: value', got {text!r}")


def _split_inline_list(text: str) -> list[str]:
    """Split a comma-separated inline YAML list, respecting quotes/brackets."""
    parts: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if quote == '"':
            buffer.append(char)
            if char == "\\" and index + 1 < len(text):
                buffer.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                quote = None
        elif quote == "'":
            buffer.append(char)
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    buffer.append(text[index + 1])
                    index += 2
                    continue
                quote = None
        else:
            if char in "\"'":
                quote = char
                buffer.append(char)
            elif char == "[":
                depth += 1
                buffer.append(char)
            elif char == "]":
                depth -= 1
                buffer.append(char)
            elif char == "," and depth == 0:
                parts.append("".join(buffer).strip())
                buffer = []
            else:
                buffer.append(char)
        index += 1
    if buffer or text.strip():
        parts.append("".join(buffer).strip())
    return [part for part in parts if part != ""]


def _parse_scalar(raw: str) -> Any:
    raw = raw.strip()
    if raw == "":
        return ""
    if raw.startswith('"'):
        if not raw.endswith('"') or len(raw) < 2:
            raise ValueError(f"unterminated double-quoted YAML scalar: {raw!r}")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            inner = raw[1:-1]
            return (
                inner.replace('\\"', '"')
                .replace("\\\\", "\\")
                .replace("\\n", "\n")
                .replace("\\t", "\t")
            )
    if raw.startswith("'"):
        if not raw.endswith("'") or len(raw) < 2:
            raise ValueError(f"unterminated single-quoted YAML scalar: {raw!r}")
        return raw[1:-1].replace("''", "'")
    if raw.startswith("["):
        if not raw.endswith("]"):
            raise ValueError(f"unterminated inline YAML list: {raw!r}")
        return [_parse_scalar(part) for part in _split_inline_list(raw[1:-1])]
    if raw in {"null", "Null", "NULL", "~"}:
        return None
    if raw in {"true", "True", "TRUE"}:
        return True
    if raw in {"false", "False", "FALSE"}:
        return False
    if raw in {"|", ">", "|-", ">-", "|+", ">+"}:
        raise ValueError("YAML block scalars are not supported; quote the value")
    return raw


def _is_list_marker(content: str) -> bool:
    return content == "-" or content.startswith("- ")


def _parse_map(lines: Sequence[_YamlLine], index: int, indent: int) -> tuple[dict[str, Any], int]:
    mapping: dict[str, Any] = {}
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent > indent:
            raise ValueError(f"unexpected indentation at line {line.number}")
        if _is_list_marker(line.content):
            break
        key, raw = _split_key_value(line.content)
        index += 1
        if raw == "":
            if index < len(lines) and lines[index].indent > indent:
                value, index = _parse_block(lines, index, lines[index].indent)
            else:
                value = None
        else:
            value = _parse_scalar(raw)
        mapping[key] = value
    return mapping, index


def _parse_list(lines: Sequence[_YamlLine], index: int, indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent > indent:
            raise ValueError(f"unexpected indentation at line {line.number}")
        if not _is_list_marker(line.content):
            break
        rest = line.content[1:].strip()
        item: dict[str, Any] = {}
        index += 1
        if rest:
            key, raw = _split_key_value(rest)
            if raw == "":
                if index < len(lines) and lines[index].indent > indent:
                    value, index = _parse_block(lines, index, lines[index].indent)
                else:
                    value = None
            else:
                value = _parse_scalar(raw)
            item[key] = value
        while index < len(lines) and lines[index].indent > indent:
            continuation = lines[index]
            if _is_list_marker(continuation.content):
                raise ValueError(
                    f"nested YAML lists are not supported at line {continuation.number}"
                )
            key, raw = _split_key_value(continuation.content)
            index += 1
            if raw == "":
                if index < len(lines) and lines[index].indent > continuation.indent:
                    value, index = _parse_block(lines, index, lines[index].indent)
                else:
                    value = None
            else:
                value = _parse_scalar(raw)
            item[key] = value
        items.append(item)
    return items, index


def _parse_block(lines: Sequence[_YamlLine], index: int, indent: int) -> tuple[Any, int]:
    if index >= len(lines):
        return None, index
    if lines[index].indent != indent:
        raise ValueError(f"unexpected indentation at line {lines[index].number}")
    if _is_list_marker(lines[index].content):
        return _parse_list(lines, index, indent)
    return _parse_map(lines, index, indent)


def parse_simple_yaml(text: str) -> Any:
    """Parse the small YAML subset used by this wiki.

    Supported: top-level mappings, nested mappings, lists of mappings, quoted
    scalars, plain scalars, inline lists and comments.  Block scalars are not
    supported; page quotes should be single-line double-quoted strings.
    """
    lines: list[_YamlLine] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if "\t" in leading:
            raise ValueError(f"tabs are not allowed for YAML indentation (line {number})")
        indent = len(leading)
        content = _strip_yaml_comment(raw[indent:])
        if not content or content in {"---", "..."}:
            continue
        lines.append(_YamlLine(indent=indent, content=content, number=number))
    if not lines:
        return {}
    if lines[0].indent != 0:
        raise ValueError(f"YAML must start at column 0 (line {lines[0].number})")
    value, index = _parse_block(lines, 0, 0)
    if index != len(lines):
        raise ValueError(f"unexpected YAML content at line {lines[index].number}")
    return value


# ---------------------------------------------------------------------------
# Markdown / frontmatter helpers
# ---------------------------------------------------------------------------


def strip_fenced_code(text: str) -> str:
    """Remove fenced code blocks so links/headings inside examples are ignored."""
    output: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        if fence is None:
            match = FENCE_OPEN_RE.match(line)
            if match:
                fence = match.group(1)
                continue
        else:
            match = FENCE_CLOSE_RE.match(line)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                fence = None
            continue
        output.append(line)
    return "\n".join(output)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, list[str]]:
    """Return ``(frontmatter, body, errors)`` for a Markdown document."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, ["missing YAML frontmatter"]
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}, text, ["unterminated YAML frontmatter"]
    frontmatter_text = "\n".join(lines[1:end])
    body = "\n".join(lines[end + 1 :])
    try:
        parsed = parse_simple_yaml(frontmatter_text)
    except ValueError as exc:
        return {}, body, [f"invalid frontmatter YAML: {exc}"]
    if not isinstance(parsed, dict):
        return {}, body, ["frontmatter must be a YAML mapping"]
    return parsed, body, []


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def iter_markdown_files(wiki_dir: Path) -> Iterable[Path]:
    return sorted(path for path in wiki_dir.rglob("*.md") if path.is_file())


def _link_target(raw: str) -> tuple[str | None, str | None]:
    target = raw.strip()
    if not target:
        return None, None
    if target.startswith("<"):
        end = target.find(">")
        if end == -1:
            return target, None
        target = target[1:end]
    else:
        pieces = target.split()
        target = pieces[0] if pieces else ""
    target = target.strip("'\"")
    if not target or target.startswith("#"):
        return None, None
    scheme_match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):", target)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        if scheme == "file":
            return None, f"local file URI is not allowed in public wiki: {raw}"
        return None, None
    if target.startswith("//"):
        return None, None
    return target, None


def _check_link(
    source: Path, raw: str, repo_root: Path
) -> tuple[str | None, Path | None]:
    target, scheme_error = _link_target(raw)
    if scheme_error:
        return f"{source}: {scheme_error}", None
    if target is None:
        return None, None
    if target.startswith("/"):
        return f"{source}: absolute link target is not allowed: {raw}", None
    path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not path_part:
        return None, None
    resolved_root = repo_root.resolve()
    candidate = (source.parent / path_part).resolve()
    if not candidate.is_relative_to(resolved_root):
        return (
            f"{source}: relative link escapes public wiki checkout: {raw} -> {candidate}",
            None,
        )
    if not candidate.is_file():
        return f"{source}: broken relative link: {raw} -> {candidate}", None
    return None, candidate


def _wikilink_error(path: Path, text: str) -> list[str]:
    if WIKILINK_RE.search(strip_fenced_code(text)):
        return [f"{path}: Obsidian [[wikilinks]] are not allowed; use standard Markdown links"]
    return []


def check_index(wiki_dir: Path) -> list[str]:
    """Check index topic reachability, index link resolution and wikilinks."""
    repo_root = wiki_dir.resolve().parent
    index = wiki_dir / "index.md"
    if not index.is_file():
        return [f"{index}: missing wiki/index.md"]
    text = _read_text(index)
    errors = _wikilink_error(index, text)
    linked: set[Path] = set()
    for raw in LINK_RE.findall(strip_fenced_code(text)):
        error, resolved = _check_link(index, raw, repo_root)
        if error:
            errors.append(error)
        if resolved is not None:
            linked.add(resolved)
    for topic in sorted((wiki_dir / "topics").glob("*.md")):
        if topic.resolve() not in linked:
            try:
                relative = topic.relative_to(wiki_dir)
            except ValueError:
                relative = topic
            errors.append(f"{index}: topic is not linked from index.md: {relative}")
    return errors


def check_relative_links(wiki_dir: Path) -> list[str]:
    """Check relative links and wikilinks in all wiki pages."""
    repo_root = wiki_dir.resolve().parent
    errors: list[str] = []
    for path in iter_markdown_files(wiki_dir):
        text = _read_text(path)
        errors.extend(_wikilink_error(path, text))
        for raw in LINK_RE.findall(strip_fenced_code(text)):
            error, _ = _check_link(path, raw, repo_root)
            if error:
                errors.append(error)
    return errors


def check_frontmatter(topic_path: Path) -> list[str]:
    text = _read_text(topic_path)
    frontmatter, _, parse_errors = parse_frontmatter(text)
    if parse_errors:
        return [f"{topic_path}: {error}" for error in parse_errors]
    errors: list[str] = []
    for key in FRONTMATTER_KEYS:
        if key not in frontmatter:
            errors.append(f"{topic_path}: missing frontmatter field '{key}'")
            continue
        value = frontmatter[key]
        if value is None:
            errors.append(f"{topic_path}: frontmatter field '{key}' must not be empty")
        elif isinstance(value, str) and not value.strip():
            errors.append(f"{topic_path}: frontmatter field '{key}' must not be empty")
        elif isinstance(value, (list, tuple, dict)) and not value:
            errors.append(f"{topic_path}: frontmatter field '{key}' must not be empty")
    return errors


@dataclass
class _FenceBlock:
    info: str
    content: str
    closed: bool


def _extract_fence_blocks(text: str) -> list[_FenceBlock]:
    blocks: list[_FenceBlock] = []
    fence: str | None = None
    info = ""
    buffer: list[str] = []
    for line in text.splitlines():
        if fence is None:
            match = FENCE_OPEN_RE.match(line)
            if match:
                fence = match.group(1)
                info = match.group(2)
                buffer = []
        else:
            match = FENCE_CLOSE_RE.match(line)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence):
                blocks.append(_FenceBlock(info=info, content="\n".join(buffer), closed=True))
                fence = None
                info = ""
                buffer = []
            else:
                buffer.append(line)
    if fence is not None:
        blocks.append(_FenceBlock(info=info, content="\n".join(buffer), closed=False))
    return blocks


def parse_evidence_block(topic_path: Path) -> tuple[list[dict[str, str]], str, list[str]]:
    """Return ``(entries, body_before_evidence_section, errors)``."""
    text = _read_text(topic_path)
    _, body, frontmatter_errors = parse_frontmatter(text)
    if frontmatter_errors:
        return [], body, [f"{topic_path}: {error}" for error in frontmatter_errors]

    matches = list(HEADING_RE.finditer(body))
    if not matches:
        return [], body, [f"{topic_path}: missing fixed section '{EVIDENCE_HEADING}'"]
    if len(matches) > 1:
        return [], body, [f"{topic_path}: duplicate fixed section '{EVIDENCE_HEADING}'"]

    heading = matches[0]
    body_before = body[: heading.start()]
    section = body[heading.end() :]
    errors: list[str] = []
    if NEXT_H2_RE.search(strip_fenced_code(section)):
        errors.append(
            f"{topic_path}: '{EVIDENCE_HEADING}' must be the last level-2 section"
        )

    yaml_blocks = [
        block for block in _extract_fence_blocks(section) if block.info.lower() == "yaml"
    ]
    if not yaml_blocks:
        errors.append(f"{topic_path}: missing fenced yaml block in '{EVIDENCE_HEADING}'")
        return [], body_before, errors
    if len(yaml_blocks) > 1:
        errors.append(f"{topic_path}: multiple fenced yaml blocks in '{EVIDENCE_HEADING}'")
        return [], body_before, errors
    block = yaml_blocks[0]
    if not block.closed:
        errors.append(f"{topic_path}: unterminated yaml block in '{EVIDENCE_HEADING}'")
        return [], body_before, errors

    try:
        parsed = parse_simple_yaml(block.content)
    except ValueError as exc:
        errors.append(f"{topic_path}: invalid evidence YAML: {exc}")
        return [], body_before, errors
    if not isinstance(parsed, dict):
        errors.append(f"{topic_path}: evidence YAML must be a mapping with an 'evidence:' key")
        return [], body_before, errors
    evidence = parsed.get("evidence")
    if not isinstance(evidence, list):
        errors.append(f"{topic_path}: evidence YAML must contain an 'evidence:' list")
        return [], body_before, errors
    if not evidence:
        errors.append(f"{topic_path}: 'evidence:' list must not be empty")
        return [], body_before, errors

    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(evidence, start=1):
        if not isinstance(item, dict):
            errors.append(f"{topic_path}: evidence item {index} must be a mapping")
            continue
        missing = [key for key in EVIDENCE_KEYS if key not in item]
        if missing:
            errors.append(
                f"{topic_path}: evidence item {index} missing field(s): {', '.join(missing)}"
            )
            continue
        invalid = False
        for key in EVIDENCE_KEYS:
            value = item[key]
            if not isinstance(value, str) or not value.strip():
                errors.append(
                    f"{topic_path}: evidence item {index} field '{key}' must be a non-empty string"
                )
                invalid = True
        if invalid:
            continue
        evidence_id = item["id"].strip()
        if not EVIDENCE_ID_RE.match(evidence_id):
            errors.append(
                f"{topic_path}: evidence id {evidence_id!r} must match E1, E2, ..."
            )
            continue
        if evidence_id in seen:
            errors.append(f"{topic_path}: duplicate evidence id {evidence_id}")
            continue
        seen.add(evidence_id)
        normalized = {key: item[key].strip() for key in EVIDENCE_KEYS}
        entries.append(normalized)
    return entries, body_before, errors


def check_evidence(topic_path: Path) -> list[str]:
    entries, body_before, errors = parse_evidence_block(topic_path)
    if errors:
        return errors
    defined = {entry["id"] for entry in entries}
    cited = set(CITATION_RE.findall(strip_fenced_code(body_before)))
    for citation in sorted(cited - defined):
        errors.append(
            f"{topic_path}: citation [{citation}] has no matching evidence entry"
        )
    for evidence_id in sorted(defined - cited):
        errors.append(
            f"{topic_path}: evidence {evidence_id} is never cited in the page body"
        )
    return errors


def validate_wiki(root: str | Path) -> list[str]:
    """Run all offline checks against a wiki checkout root."""
    wiki_dir = Path(root).expanduser().resolve() / "wiki"
    if not wiki_dir.is_dir():
        return [f"{wiki_dir}: missing wiki directory"]
    errors: list[str] = []
    errors.extend(check_index(wiki_dir))
    errors.extend(check_relative_links(wiki_dir))
    topics = sorted((wiki_dir / "topics").glob("*.md"))
    if not topics:
        errors.append(f"{wiki_dir / 'topics'}: no topic pages found")
    for topic in topics:
        errors.extend(check_frontmatter(topic))
        errors.extend(check_evidence(topic))
    # index.md is checked by both check_index() and check_relative_links();
    # keep the CLI output stable when both report the same broken link.
    return list(dict.fromkeys(errors))


# ---------------------------------------------------------------------------
# Path isolation
# ---------------------------------------------------------------------------


def validate_path_isolation(
    wiki_dir: str | Path, notes_dir: str | Path
) -> tuple[Path, Path]:
    """Resolve and validate public-wiki / personal-notes isolation.

    Returns the resolved ``(wiki_dir, notes_dir)`` pair.  Raises
    :class:`ValidationError` when the two paths are equal or either path is
    inside the other (including through symlinks, because both are resolved).
    """
    wiki = Path(wiki_dir).expanduser().resolve()
    notes = Path(notes_dir).expanduser().resolve()
    if wiki == notes:
        raise ValidationError(
            f"public wiki and personal notes must be different directories: {wiki}"
        )
    if wiki.is_relative_to(notes):
        raise ValidationError(
            f"public wiki must not be inside personal notes: {wiki} is inside {notes}"
        )
    if notes.is_relative_to(wiki):
        raise ValidationError(
            f"personal notes must not be inside public wiki: {notes} is inside {wiki}"
        )
    return wiki, notes


# ---------------------------------------------------------------------------
# Optional live verification with clec
# ---------------------------------------------------------------------------


def normalize_ws(text: str) -> str:
    return " ".join(text.split())


def resolve_clec_bin(clec_bin: str | Path | None = None) -> str:
    if clec_bin:
        return str(clec_bin)
    env_bin = os.environ.get("CLEC_BIN", "").strip()
    if env_bin:
        return env_bin
    found = shutil.which("clec")
    if found:
        return found
    return "clec"


def _collect_evidence(root: str | Path) -> list[tuple[Path, dict[str, str]]]:
    wiki_dir = Path(root).expanduser().resolve() / "wiki"
    collected: list[tuple[Path, dict[str, str]]] = []
    for topic in sorted((wiki_dir / "topics").glob("*.md")):
        entries, _, _ = parse_evidence_block(topic)
        for entry in entries:
            collected.append((topic, entry))
    return collected


def _read_clec_doc(
    clec: str, doc_id: str
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        completed = subprocess.run(
            [clec, "read", doc_id, "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except FileNotFoundError:
        return None, f"clec binary not found: {clec}"
    except subprocess.TimeoutExpired:
        return None, f"clec read {doc_id} timed out"
    except OSError as exc:
        return None, f"clec read {doc_id} could not run: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        if len(detail) > 300:
            detail = detail[:300] + "..."
        return (
            None,
            f"clec read {doc_id} exited {completed.returncode}: {detail or 'no output'}",
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        return None, f"clec read {doc_id} returned invalid JSON: {exc}"
    passages = payload.get("passages") if isinstance(payload, dict) else None
    if not isinstance(passages, list):
        return None, f"clec read {doc_id} returned no passages list"
    for item in passages:
        if not isinstance(item, dict):
            continue
        passage = item.get("passage", item)
        if isinstance(passage, dict) and passage.get("doc_id") == doc_id:
            return passage, None
    return None, f"clec read {doc_id} did not return a passage with that doc_id"


def verify_evidence_with_clec(
    root: str | Path, clec_bin: str | Path | None = None
) -> tuple[list[str], int]:
    """Verify every evidence entry against live ``clec read`` output.

    Returns ``(errors, verified_count)``.  A quote matches when its whitespace-
    normalized text is a substring of the whitespace-normalized passage body.
    """
    clec = resolve_clec_bin(clec_bin)
    errors: list[str] = []
    verified = 0
    for topic, entry in _collect_evidence(root):
        passage, error = _read_clec_doc(clec, entry["doc_id"])
        if error or passage is None:
            errors.append(f"{topic}: {entry['id']}: {error}")
            continue
        actual_work = passage.get("work_id")
        if actual_work != entry["work_id"]:
            errors.append(
                f"{topic}: {entry['id']}: work_id mismatch for {entry['doc_id']}: "
                f"evidence={entry['work_id']!r}, clec={actual_work!r}"
            )
            continue
        body = passage.get("body")
        if not isinstance(body, str):
            errors.append(
                f"{topic}: {entry['id']}: passage {entry['doc_id']} has no string body"
            )
            continue
        if normalize_ws(entry["quote"]) not in normalize_ws(body):
            errors.append(
                f"{topic}: {entry['id']}: quote not found verbatim in {entry['doc_id']}"
            )
            continue
        verified += 1
    return errors, verified


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate the CLEC public wiki (standard library only)."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Wiki checkout root (default: repository containing this script)",
    )
    parser.add_argument(
        "--check-paths",
        nargs=2,
        metavar=("WIKI_DIR", "NOTES_DIR"),
        help="Only check that public wiki and personal notes paths are isolated",
    )
    parser.add_argument(
        "--verify-clec",
        action="store_true",
        help="Re-read every evidence doc with clec and verify work_id/quote",
    )
    parser.add_argument(
        "--clec-bin",
        default=None,
        help="Path to the clec executable (default: $CLEC_BIN or clec on PATH)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.check_paths:
        try:
            wiki, notes = validate_path_isolation(*args.check_paths)
        except ValidationError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
        print("OK: public wiki and personal notes paths are isolated")
        print(f"  wiki:  {wiki}")
        print(f"  notes: {notes}")
        return 0

    errors = validate_wiki(args.root)
    verified = 0
    if args.verify_clec:
        clec_errors, verified = verify_evidence_with_clec(args.root, args.clec_bin)
        errors.extend(clec_errors)

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(f"FAIL: {len(errors)} validation error(s)", file=sys.stderr)
        return 1

    print("OK: wiki validation passed")
    if args.verify_clec:
        print(f"OK: {verified} evidence entries verified with clec")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
