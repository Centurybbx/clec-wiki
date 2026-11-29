from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_wiki.py"
sys.path.insert(0, str(ROOT))

from scripts import validate_wiki as vw  # noqa: E402

FENCE = "```"

DEFAULT_EVIDENCE = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d1
    quote: "quote"'''


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_topic(
    *,
    body: str = "Claim [E1].",
    evidence: str = DEFAULT_EVIDENCE,
    frontmatter: dict[str, str] | None = None,
    heading: str = "## 证据与核验索引",
) -> str:
    frontmatter = frontmatter or {
        "id": "topic",
        "last_verified_pack": '"2026-11-24"',
        "coverage": '"2018-2026"',
        "updated_at": "2026-11-29",
    }
    lines = ["---"]
    lines.extend(f"{key}: {value}" for key, value in frontmatter.items())
    lines.append("---")
    return (
        "\n".join(lines)
        + "\n\n# Topic\n\n"
        + body
        + "\n\n"
        + heading
        + "\n\n"
        + FENCE
        + "yaml\n"
        + evidence
        + "\n"
        + FENCE
        + "\n"
    )


def make_wiki(
    root: Path,
    *,
    topic_text: str | None = None,
    index_text: str | None = None,
    evidence: str = DEFAULT_EVIDENCE,
    body: str = "Claim [E1].",
) -> Path:
    write(
        root / "wiki" / "index.md",
        index_text
        if index_text is not None
        else "# Wiki\n\n- [Topic](topics/topic.md)\n",
    )
    write(root / "wiki" / "log.md", "# Log\n")
    write(
        root / "wiki" / "topics" / "topic.md",
        topic_text
        if topic_text is not None
        else make_topic(body=body, evidence=evidence),
    )
    return root


def make_fake_clec(tmp_path: Path) -> Path:
    script = tmp_path / "fake_clec.py"
    script.write_text(
        '''#!/usr/bin/env python3
import json
import sys

doc = sys.argv[2] if len(sys.argv) > 2 else ""
passages = {
    "d1": ("w1", "prefix   quote\\nwith spaces suffix"),
    "d2": ("w1", "another value"),
    "d3": ("w2", "wrong work"),
    "d4": ("w1", "something else"),
    "d5": ("w1", "中文  引用，含标点。"),
}
if doc not in passages:
    print("unknown passage", file=sys.stderr)
    sys.exit(4)
work, body = passages[doc]
payload = {"passages": [{"passage": {"doc_id": doc, "work_id": work, "body": body}}]}
sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
''',
        encoding="utf-8",
    )
    if os.name == "nt":
        # Windows cannot execute a shebang Python script directly; use a batch
        # launcher that runs it with the current interpreter.
        launcher = tmp_path / "fake_clec.cmd"
        launcher.write_text(
            f'@"{sys.executable}" "{script}" %*\r\n',
            encoding="utf-8",
        )
        return launcher
    script.chmod(0o755)
    return script


# ---------------------------------------------------------------------------
# Core page checks
# ---------------------------------------------------------------------------


def test_valid_wiki_passes(tmp_path: Path) -> None:
    root = make_wiki(tmp_path)
    assert vw.validate_wiki(root) == []


def test_index_broken_link(tmp_path: Path) -> None:
    root = make_wiki(
        tmp_path,
        index_text=(
            "# Wiki\n\n- [Topic](topics/topic.md)\n- [Missing](topics/missing.md)\n"
        ),
    )
    errors = vw.validate_wiki(root)
    assert any("broken relative link" in error and "missing.md" in error for error in errors)


def test_orphan_topic(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, index_text="# Wiki\n\n- [Log](log.md)\n")
    errors = vw.validate_wiki(root)
    assert any("topic is not linked from index.md" in error for error in errors)


def test_missing_frontmatter(tmp_path: Path) -> None:
    topic = (
        "# Topic\n\nClaim [E1].\n\n## 证据与核验索引\n\n"
        + FENCE
        + "yaml\n"
        + DEFAULT_EVIDENCE
        + "\n"
        + FENCE
        + "\n"
    )
    root = make_wiki(tmp_path, topic_text=topic)
    errors = vw.validate_wiki(root)
    assert any("missing YAML frontmatter" in error for error in errors)


def test_missing_frontmatter_field(tmp_path: Path) -> None:
    root = make_wiki(
        tmp_path,
        topic_text=make_topic(
            frontmatter={
                "id": "topic",
                "last_verified_pack": '"2026-11-24"',
                "updated_at": "2026-11-29",
            }
        ),
    )
    errors = vw.validate_wiki(root)
    assert any("coverage" in error and "missing frontmatter field" in error for error in errors)


def test_evidence_citation_mismatch(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, body="Claim [E2].")
    errors = vw.validate_wiki(root)
    assert any("citation [E2] has no matching evidence" in error for error in errors)
    assert any("evidence E1 is never cited" in error for error in errors)


def test_orphan_evidence(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, body="Claim without a citation.")
    errors = vw.validate_wiki(root)
    assert any("evidence E1 is never cited" in error for error in errors)


def test_missing_evidence_block(tmp_path: Path) -> None:
    topic = make_topic().replace("## 证据与核验索引", "## 其他章节")
    root = make_wiki(tmp_path, topic_text=topic)
    errors = vw.validate_wiki(root)
    assert any("missing fixed section" in error for error in errors)


def test_evidence_item_missing_quote(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d1'''
    root = make_wiki(tmp_path, evidence=evidence)
    errors = vw.validate_wiki(root)
    assert any("missing field(s): quote" in error for error in errors)


def test_evidence_section_must_be_last(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, topic_text=make_topic() + "\n## 后续章节\n\nText.\n")
    errors = vw.validate_wiki(root)
    assert any("must be the last level-2 section" in error for error in errors)


def test_missing_index(tmp_path: Path) -> None:
    root = make_wiki(tmp_path)
    (root / "wiki" / "index.md").unlink()
    errors = vw.validate_wiki(root)
    assert any("missing wiki/index.md" in error for error in errors)


def test_duplicate_evidence_id(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d1
    quote: "quote"
  - id: E1
    work_id: w1
    doc_id: d2
    quote: "another"'''
    root = make_wiki(tmp_path, evidence=evidence)
    errors = vw.validate_wiki(root)
    assert any("duplicate evidence id E1" in error for error in errors)


def test_wikilink_rejected(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, body="See [[Other Page]] and [E1].")
    errors = vw.validate_wiki(root)
    assert any("wikilinks" in error for error in errors)


def test_broken_relative_link_in_topic(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, body="See [missing](../missing.md) and [E1].")
    errors = vw.validate_wiki(root)
    assert any("broken relative link" in error and "missing.md" in error for error in errors)


def test_absolute_link_rejected(tmp_path: Path) -> None:
    root = make_wiki(tmp_path, body="See [root](/wiki/index.md) and [E1].")
    errors = vw.validate_wiki(root)
    assert any("absolute link target is not allowed" in error for error in errors)


def test_evidence_quote_can_contain_pipe_and_hash(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d1
    quote: "a | b # c"'''
    root = make_wiki(tmp_path, evidence=evidence)
    assert vw.validate_wiki(root) == []


# ---------------------------------------------------------------------------
# Path isolation
# ---------------------------------------------------------------------------


def test_path_isolation_equal(tmp_path: Path) -> None:
    with pytest.raises(vw.ValidationError, match="must be different"):
        vw.validate_path_isolation(tmp_path, tmp_path)


def test_path_isolation_wiki_inside_notes(tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    wiki = notes / "wiki"
    with pytest.raises(vw.ValidationError, match="must not be inside"):
        vw.validate_path_isolation(wiki, notes)


def test_path_isolation_notes_inside_wiki(tmp_path: Path) -> None:
    wiki = tmp_path / "wiki"
    notes = wiki / "notes"
    with pytest.raises(vw.ValidationError, match="must not be inside"):
        vw.validate_path_isolation(wiki, notes)


def test_path_isolation_siblings_ok(tmp_path: Path) -> None:
    wiki = tmp_path / "wiki"
    notes = tmp_path / "notes"
    wiki.mkdir()
    notes.mkdir()
    resolved_wiki, resolved_notes = vw.validate_path_isolation(wiki, notes)
    assert resolved_wiki == wiki.resolve()
    assert resolved_notes == notes.resolve()


def test_path_isolation_symlink_containment(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(vw.ValidationError, match="must not be inside"):
        vw.validate_path_isolation(real, link / "notes")


def test_check_paths_cli(tmp_path: Path) -> None:
    wiki = tmp_path / "wiki"
    notes = tmp_path / "notes"
    wiki.mkdir()
    notes.mkdir()

    ok = subprocess.run(
        [sys.executable, str(SCRIPT), "--check-paths", str(wiki), str(notes)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert ok.returncode == 0, ok.stderr
    assert "isolated" in ok.stdout

    bad = subprocess.run(
        [sys.executable, str(SCRIPT), "--check-paths", str(wiki), str(wiki)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert bad.returncode == 1
    assert "FAIL" in bad.stderr


# ---------------------------------------------------------------------------
# Optional clec verification (mocked)
# ---------------------------------------------------------------------------


def test_verify_clec_success_with_fake_binary(tmp_path: Path) -> None:
    root = make_wiki(tmp_path)
    fake = make_fake_clec(tmp_path)
    errors, verified = vw.verify_evidence_with_clec(root, fake)
    assert errors == []
    assert verified == 1


def test_verify_clec_quote_mismatch(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d4
    quote: "quote"'''
    root = make_wiki(tmp_path, evidence=evidence)
    fake = make_fake_clec(tmp_path)
    errors, verified = vw.verify_evidence_with_clec(root, fake)
    assert verified == 0
    assert any("quote not found" in error for error in errors)


def test_verify_clec_utf8_quote(tmp_path: Path) -> None:
    # Regression test: clec emits UTF-8 JSON, which must not be decoded with
    # the OS locale codec (e.g. cp1252 on Windows).
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d5
    quote: "中文 引用，含标点。"'''
    root = make_wiki(tmp_path, evidence=evidence)
    fake = make_fake_clec(tmp_path)
    errors, verified = vw.verify_evidence_with_clec(root, fake)
    assert errors == []
    assert verified == 1


def test_verify_clec_work_id_mismatch(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d3
    quote: "wrong work"'''
    root = make_wiki(tmp_path, evidence=evidence)
    fake = make_fake_clec(tmp_path)
    errors, verified = vw.verify_evidence_with_clec(root, fake)
    assert verified == 0
    assert any("work_id mismatch" in error for error in errors)


def test_verify_clec_nonzero_exit(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: missing
    quote: "quote"'''
    root = make_wiki(tmp_path, evidence=evidence)
    fake = make_fake_clec(tmp_path)
    errors, verified = vw.verify_evidence_with_clec(root, fake)
    assert verified == 0
    assert any("exited 4" in error for error in errors)


def test_verify_clec_monkeypatched_whitespace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_wiki(tmp_path)

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        payload = {
            "passages": [
                {
                    "passage": {
                        "doc_id": "d1",
                        "work_id": "w1",
                        "body": "prefix\n  quote\twith spaces suffix",
                    }
                }
            ]
        }
        return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")

    monkeypatch.setattr(vw.subprocess, "run", fake_run)
    errors, verified = vw.verify_evidence_with_clec(root, "clec")
    assert errors == []
    assert verified == 1


def test_verify_clec_cli_success(tmp_path: Path) -> None:
    root = make_wiki(tmp_path)
    fake = make_fake_clec(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--root",
            str(root),
            "--verify-clec",
            "--clec-bin",
            str(fake),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    assert "verified with clec" in result.stdout


def test_verify_clec_cli_failure(tmp_path: Path) -> None:
    evidence = '''evidence:
  - id: E1
    work_id: w1
    doc_id: d4
    quote: "quote"'''
    root = make_wiki(tmp_path, evidence=evidence)
    fake = make_fake_clec(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--root",
            str(root),
            "--verify-clec",
            "--clec-bin",
            str(fake),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 1
    assert "quote not found" in result.stderr


def test_rejects_relative_link_escaping_checkout_and_file_uri(tmp_path: Path) -> None:
    outside = tmp_path / "secret.md"
    outside.write_text("# private\n", encoding="utf-8")
    root = make_wiki(
        tmp_path / "repo",
        body="Body [E1] [escape](../../../secret.md) and [local](file:///tmp/x.md)",
    )
    errors = vw.validate_wiki(root)
    assert any("escapes public wiki checkout" in err for err in errors)
    assert any("local file URI is not allowed" in err for err in errors)
