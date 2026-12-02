from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from lxml import html

from models.chapter import Chapter
from workspaces.manager import _atomic_write_json, _read_json, _utc_iso


class WorkspaceTaskCancelled(Exception):
    """Signals that a long-running local workspace operation was cancelled."""


def _xml_escape(s: str) -> str:
    import html
    return html.escape(s or "", quote=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


_CHAPTER_TITLE_RE = re.compile(r"chapter\s*(\d+)\s*[:\-\u2013\u2014]?\s*(.*)", re.IGNORECASE)
_TRAILING_COMMENT_COUNT_RE = re.compile(r"(?:\s|\u00a0)?\d+$")


def normalize_chapter_title(raw_title: str, volume_chapter_index: int) -> tuple[str, dict[str, Any]]:
    """Return (normalized_title, info).

    Normal form: "Chapter N — Subtitle" (subtitle optional).
    """
    raw = (raw_title or "").strip()
    m = _CHAPTER_TITLE_RE.search(raw)
    info: dict[str, Any] = {"raw": raw, "parsed": False, "parsed_number": None, "parsed_subtitle": None}
    if m:
        info["parsed"] = True
        try:
            parsed_num = int(m.group(1))
        except Exception:
            parsed_num = volume_chapter_index
        subtitle = (m.group(2) or "").strip()
        info["parsed_number"] = parsed_num
        info["parsed_subtitle"] = subtitle
    else:
        subtitle = raw

    n = volume_chapter_index

    if subtitle:
        return f"Chapter {n} — {subtitle}", info
    return f"Chapter {n}", info


def _ensure_epub_skeleton(epub_root: Path) -> None:
    """Create minimal unpacked EPUB skeleton if missing."""
    (epub_root / "META-INF").mkdir(parents=True, exist_ok=True)
    (epub_root / "OEBPS" / "chapters").mkdir(parents=True, exist_ok=True)
    (epub_root / "OEBPS" / "styles").mkdir(parents=True, exist_ok=True)

    mimetype = epub_root / "mimetype"
    if not mimetype.exists():
        mimetype.write_text("application/epub+zip", encoding="utf-8", newline="\n")

    container_xml = epub_root / "META-INF" / "container.xml"
    if not container_xml.exists():
        container_xml.write_text(
            """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
""",
            encoding="utf-8",
            newline="\n",
        )

    css_path = epub_root / "OEBPS" / "styles" / "style.css"
    if not css_path.exists():
        css_path.write_text(
            "body{font-family:serif;}\n"
            ".volume-title{margin-top:0.5em;}\n"
            ".chapter-title{margin-top:0.5em;}\n",
            encoding="utf-8",
            newline="\n",
        )


def _chapter_filename(volume_index: int, volume_chapter_index: int) -> str:
    return f"v{volume_index:02d}c{volume_chapter_index:03d}.xhtml"




def _dedupe_issue_records(issues: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for issue in issues:
        key = json.dumps(issue, sort_keys=True, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        out.append(issue)
    return out


def _render_nav_xhtml(series_title: str, chapters: list[dict[str, Any]]) -> str:
    items = []
    for rec in chapters:
        href = _xml_escape(Path(rec.get("file") or "").name)
        title = _xml_escape(str(rec.get("chapter_title") or "Untitled Chapter"))
        if not href:
            continue
        items.append(f'      <li><a href="chapters/{href}">{title}</a></li>')
    nav_items = "\n".join(items)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en" lang="en">\n'
        '<head><title>Navigation</title><meta charset="utf-8" /></head>\n'
        '<body>\n'
        f'  <nav epub:type="toc" id="toc"><h1>{_xml_escape(series_title)}</h1><ol>\n{nav_items}\n  </ol></nav>\n'
        '</body>\n'
        '</html>\n'
    )


def _render_content_opf(series_title: str, language: str, chapters: list[dict[str, Any]], author: Optional[str], description: Optional[str]) -> str:
    manifest_items = [
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '    <item id="css" href="styles/style.css" media-type="text/css"/>',
    ]
    spine_items = ['    <itemref idref="nav" linear="no"/>']
    for idx, rec in enumerate(chapters, start=1):
        href = _xml_escape(str(rec.get("file") or "").removeprefix("OEBPS/"))
        manifest_items.append(f'    <item id="chap{idx}" href="{href}" media-type="application/xhtml+xml"/>')
        spine_items.append(f'    <itemref idref="chap{idx}"/>')

    metadata_lines = [
        f'    <dc:title>{_xml_escape(series_title)}</dc:title>',
        f'    <dc:language>{_xml_escape(language or "en")}</dc:language>',
    ]
    if author:
        metadata_lines.append(f'    <dc:creator>{_xml_escape(author)}</dc:creator>')
    if description:
        metadata_lines.append(f'    <dc:description>{_xml_escape(description)}</dc:description>')

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        + "\n".join(metadata_lines) + '\n'
        '  </metadata>\n'
        '  <manifest>\n'
        + "\n".join(manifest_items) + '\n'
        '  </manifest>\n'
        '  <spine>\n'
        + "\n".join(spine_items) + '\n'
        '  </spine>\n'
        '</package>\n'
    )
def _render_chapter_xhtml(lang: str, volume_title: str, chapter_title: str, text: str, meta: dict[str, Any]) -> str:
    paras = []
    for line in (text or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        paras.append(f"<p>{_xml_escape(line)}</p>")
    paras_html = "\n  ".join(paras)

    meta_tags = []
    for k, v in (meta or {}).items():
        if v is None:
            continue
        meta_tags.append(f'  <meta name="{_xml_escape(str(k))}" content="{_xml_escape(str(v))}"/>')
    meta_html = "\n".join(meta_tags)

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{_xml_escape(lang)}" lang="{_xml_escape(lang)}">\n'
        "<head>\n"
        f"  <title>{_xml_escape(chapter_title)}</title>\n"
        '  <meta charset="utf-8" />\n'
        f"{meta_html}\n"
        '  <link rel="stylesheet" type="text/css" href="../styles/style.css" />\n'
        "</head>\n"
        "<body>\n"
        f'  <h1 class="chapter-title">{_xml_escape(chapter_title)}</h1>\n'
        f"  {paras_html}\n"
        "</body>\n"
        "</html>\n"
    )


@dataclass(slots=True)
class ChapterRecord:
    volume_index: int
    volume_title: str
    volume_chapter_index: int
    global_index: Optional[int]
    chapter_title_raw: str
    chapter_title: str
    url: str
    file: str
    sha256: str
    downloaded: bool
    duplicate_of_global: Optional[int] = None
    issues: Optional[list[str]] = None


class EpubWorkspaceProject:
    """Unpacked EPUB workspace with a workspace.json chapter index."""

    PAYWALL_ARTIFACT_MARKERS = (
        "Log in to continue your adventure",
        "Unlock free chapters every day",
        "Other benefits you will get",
    )

    def __init__(self, workspace_root: Path):
        self.workspace_root = workspace_root.resolve()
        self.workspace_json = self.workspace_root / "workspace.json"
        self.tree_json = self.workspace_root / "tree.json"
        self.epub_root = self.workspace_root / "epub"
        self.oebps = self.epub_root / "OEBPS"
        self.chapters_dir = self.oebps / "chapters"

        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.epub_root.mkdir(parents=True, exist_ok=True)
        _ensure_epub_skeleton(self.epub_root)

    def _load_ws(self) -> dict:
        return _read_json(
            self.workspace_json,
            default={"schema": 2, "chapters": [], "chapters_by_url": {}, "chapters_by_global": {}, "issues": []},
        )

    def _save_ws(self, ws: dict) -> None:
        ws["last_updated"] = _utc_iso()
        _atomic_write_json(self.workspace_json, ws)

    def load_cached_chapter(
        self,
        *,
        series_title: str,
        volume_index: int,
        volume_title: str,
        chapter_index: int,
        chapter_title: str,
        url: str,
        min_chars: int = 500,
    ) -> Chapter | None:
        ws = self._load_ws()
        by_url = ws.get("chapters_by_url") or {}
        rec_idx = by_url.get(url)
        if rec_idx is None:
            return None

        chapters = ws.get("chapters") or []
        try:
            rec = chapters[int(rec_idx)]
        except Exception:
            return None
        if not rec.get("downloaded"):
            return None

        rel_file = str(rec.get("file") or "").strip()
        if not rel_file:
            return None
        abs_file = self.epub_root / rel_file
        if not abs_file.exists():
            return None

        text = self._extract_text_from_xhtml(abs_file)
        if len(text.strip()) < int(min_chars):
            return None
        if self._contains_paywall_artifact(text):
            return None

        return Chapter(
            novel_title=series_title,
            volume_index=volume_index,
            volume_title=volume_title,
            chapter_index=chapter_index,
            chapter_title=str(rec.get("chapter_title") or chapter_title or f"Chapter {chapter_index}").strip(),
            chapter_url=url,
            text=text,
        )

    def write_chapter(
        self,
        *,
        series_title: str,
        language: str,
        volume_index: int,
        volume_title: str,
        volume_chapter_index: int,
        global_index: Optional[int],
        chapter_title_raw: str,
        url: str,
        text: str,
    ) -> ChapterRecord:
        ws = self._load_ws()

        normalized_title, parse_info = normalize_chapter_title(chapter_title_raw, volume_chapter_index)
        sha = _sha256_text(text)

        # Duplicate detection by content hash across existing downloaded chapters.
        existing = ws.get("chapters") or []
        duplicate_of_global = None
        for rec in existing:
            if rec.get("sha256") == sha and rec.get("downloaded"):
                duplicate_of_global = rec.get("global_index")
                break

        fname = _chapter_filename(volume_index, volume_chapter_index)
        rel_file = f"OEBPS/chapters/{fname}"
        abs_file = self.chapters_dir / fname

        meta = {
            "series_title": series_title,
            "global_index": global_index,
            "volume": volume_index,
            "volume_chapter": volume_chapter_index,
            "source_url": url,
        }
        xhtml = _render_chapter_xhtml(language, volume_title, normalized_title, text, meta=meta)
        abs_file.write_text(xhtml, encoding="utf-8", newline="\n")

        rec: dict[str, Any] = {
            "volume_index": volume_index,
            "volume_title": volume_title,
            "volume_chapter_index": volume_chapter_index,
            "global_index": global_index,
            "chapter_title_raw": chapter_title_raw,
            "chapter_title": normalized_title,
            "url": url,
            "file": rel_file,
            "sha256": sha,
            "downloaded": True,
            "duplicate_of_global": duplicate_of_global,
            "title_parse": parse_info,
        }

        # upsert by url
        by_url: dict = ws.get("chapters_by_url") or {}
        prior_idx = by_url.get(url)
        if prior_idx is None:
            ws["chapters"] = list(existing) + [rec]
            by_url[url] = len(ws["chapters"]) - 1
        else:
            ws["chapters"][int(prior_idx)] = rec

        ws["chapters_by_url"] = by_url

        if global_index is not None:
            by_global = ws.get("chapters_by_global") or {}
            by_global[str(int(global_index))] = by_url[url]
            ws["chapters_by_global"] = by_global

        self._save_ws(ws)

        return ChapterRecord(
            volume_index=volume_index,
            volume_title=volume_title,
            volume_chapter_index=volume_chapter_index,
            global_index=global_index,
            chapter_title_raw=chapter_title_raw,
            chapter_title=normalized_title,
            url=url,
            file=rel_file,
            sha256=sha,
            downloaded=True,
            duplicate_of_global=duplicate_of_global,
            issues=[],
        )

    def _extract_text_from_xhtml(self, path: Path) -> str:
        try:
            # These chapters are stored as XHTML, so the default namespace must be
            # handled explicitly or plain "//body//p" XPath queries will miss them.
            from lxml import etree

            root = etree.fromstring(path.read_bytes())
        except Exception:
            return ""

        lines: list[str] = []
        ns = {"x": "http://www.w3.org/1999/xhtml"}

        try:
            nodes = root.xpath("//x:body//x:p", namespaces=ns)
        except Exception:
            nodes = []

        if not nodes:
            try:
                nodes = root.xpath('//*[local-name()="body"]//*[local-name()="p"]')
            except Exception:
                nodes = []

        for node in nodes:
            try:
                raw_text = "".join(node.itertext())
            except Exception:
                raw_text = ""
            text = " ".join((raw_text or "").split())
            if text:
                lines.append(text)

        if not lines:
            try:
                body = root.xpath("//x:body", namespaces=ns)
            except Exception:
                body = []
            if not body:
                try:
                    body = root.xpath('//*[local-name()="body"]')
                except Exception:
                    body = []
            if body:
                try:
                    raw_text = "".join(body[0].itertext())
                except Exception:
                    raw_text = ""
                text = "\n".join(line.strip() for line in raw_text.splitlines() if line.strip())
                return text
        return "\n".join(lines)

    def _contains_paywall_artifact(self, text: str) -> bool:
        body = text or ""
        return any(marker in body for marker in self.PAYWALL_ARTIFACT_MARKERS)

    def downloaded_chapter_urls(self) -> set[str]:
        ws = self._load_ws()
        urls: set[str] = set()
        for rec in ws.get("chapters") or []:
            if not rec.get("downloaded"):
                continue
            url = str(rec.get("url") or "").strip()
            rel_file = str(rec.get("file") or "").strip()
            if url and rel_file and (self.epub_root / rel_file).exists():
                urls.add(url)
        return urls

    def repair_comment_metadata(
        self,
        *,
        sample_stride: int = 50,
        probe_paragraphs: int = 5,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        """Find and repair the recent range containing flattened comment badges."""
        from lxml import etree

        ws = self._load_ws()
        chapters = [record for record in (ws.get("chapters") or []) if record.get("downloaded")]
        chapters.sort(
            key=lambda record: (
                int(record.get("global_index")) if record.get("global_index") is not None else -1,
                int(record.get("volume_index") or 0),
                int(record.get("volume_chapter_index") or 0),
            )
        )
        sample_stride = max(1, int(sample_stride))
        probe_paragraphs = max(1, int(probe_paragraphs))
        sampled = 0
        start_index = None

        def report(done: int, total: int, message: str) -> None:
            if should_cancel is not None and should_cancel():
                raise WorkspaceTaskCancelled()
            if on_progress is not None:
                on_progress(done, total, message)

        def chapter_path(record: dict[str, Any]) -> Path | None:
            rel_file = str(record.get("file") or "").strip()
            path = self.epub_root / rel_file if rel_file else None
            return path if path is not None and path.exists() else None

        def has_metadata(record: dict[str, Any]) -> bool:
            path = chapter_path(record)
            if path is None:
                return False
            try:
                root = etree.fromstring(path.read_bytes())
                paragraphs = root.xpath('//*[local-name()="body"]//*[local-name()="p"]')[:probe_paragraphs]
            except Exception:
                return False
            return any(_TRAILING_COMMENT_COUNT_RE.search("".join(paragraph.itertext())) for paragraph in paragraphs)

        for index in range(len(chapters) - 1, -1, -sample_stride):
            if should_cancel is not None and should_cancel():
                raise WorkspaceTaskCancelled()
            sampled += 1
            report(sampled, max(1, (len(chapters) + sample_stride - 1) // sample_stride), "Checking recent chapters for comment metadata...")
            if has_metadata(chapters[index]):
                start_index = max(0, index - sample_stride)
                break

        if start_index is None:
            report(1, 1, "No comment metadata found in sampled chapters.")
            return {"sampled": sampled, "scanned": 0, "chapters": 0, "paragraphs": 0}

        repaired_chapters = 0
        repaired_paragraphs = 0
        scanned = 0
        repair_candidates = chapters[start_index:]
        for repair_index, rec in enumerate(repair_candidates, start=1):
            if should_cancel is not None and should_cancel():
                raise WorkspaceTaskCancelled()
            path = chapter_path(rec)
            if path is None:
                continue
            try:
                root = etree.fromstring(path.read_bytes())
                paragraphs = root.xpath('//*[local-name()="body"]//*[local-name()="p"]')
            except Exception:
                continue
            scanned += 1

            changed = False
            for paragraph in paragraphs:
                raw = "".join(paragraph.itertext())
                cleaned = _TRAILING_COMMENT_COUNT_RE.sub("", raw).rstrip()
                if not cleaned or cleaned == raw:
                    continue
                for child in list(paragraph):
                    paragraph.remove(child)
                paragraph.text = cleaned
                changed = True
                repaired_paragraphs += 1

            if changed:
                path.write_bytes(etree.tostring(root, encoding="utf-8", xml_declaration=True, doctype="<!DOCTYPE html>"))
                rec["sha256"] = _sha256_text(self._extract_text_from_xhtml(path))
                repaired_chapters += 1
            report(repair_index, len(repair_candidates), f"Checking comment metadata: {repair_index}/{len(repair_candidates)} chapter(s)")

        if repaired_chapters:
            self._save_ws(ws)
        return {"sampled": sampled, "scanned": scanned, "chapters": repaired_chapters, "paragraphs": repaired_paragraphs}

    def scan_downloaded_chapters(
        self,
        *,
        min_chars: int = 500,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        ws = self._load_ws()
        chapters = list(ws.get("chapters") or [])
        issues: list[dict[str, Any]] = []
        scanned = 0

        downloaded_total = sum(1 for rec in chapters if rec.get("downloaded"))
        for rec in chapters:
            if should_cancel is not None and should_cancel():
                raise WorkspaceTaskCancelled()
            if not rec.get("downloaded"):
                continue
            scanned += 1
            if on_progress is not None:
                on_progress(scanned, max(1, downloaded_total), f"Checking downloads: {scanned}/{downloaded_total} chapter(s)")
            rel_file = str(rec.get("file") or "").strip()
            abs_file = self.epub_root / rel_file if rel_file else None
            title = str(rec.get("chapter_title") or rec.get("chapter_title_raw") or "Untitled Chapter").strip()
            url = str(rec.get("url") or "").strip()

            if abs_file is None or not abs_file.exists():
                issues.append({"type": "missing_file", "title": title, "url": url, "file": rel_file})
                continue

            text = self._extract_text_from_xhtml(abs_file)
            char_count = len(text.strip())
            if char_count < int(min_chars):
                issues.append(
                    {
                        "type": "too_short",
                        "title": title,
                        "url": url,
                        "file": rel_file,
                        "chars": char_count,
                    }
                )

            if self._contains_paywall_artifact(text):
                issues.append(
                    {
                        "type": "paywall_artifact",
                        "title": title,
                        "url": url,
                        "file": rel_file,
                    }
                )

        return {
            "scanned": scanned,
            "issues": issues,
            "issue_count": len(issues),
            "ok": len(issues) == 0,
        }

    def inspect_selected_chapters(
        self,
        selected_chapters: list[dict[str, Any]],
        *,
        min_chars: int = 500,
        on_progress: Callable[[int, int, str], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """Inspect the user's current selection and retain its current issue state.

        Unlike the workspace-wide download scan, a selection can include chapters
        that have never been downloaded.  Those are actionable issues too: the UI
        can send just that set back through the downloader.
        """
        ws = self._load_ws()
        requested: dict[str, dict[str, Any]] = {}
        for chapter in selected_chapters:
            if not isinstance(chapter, dict):
                continue
            url = str(chapter.get("url") or "").strip()
            if url:
                requested[url] = dict(chapter)

        by_url = ws.get("chapters_by_url") or {}
        records = list(ws.get("chapters") or [])
        issues: list[dict[str, Any]] = []
        scanned = 0
        total = len(requested)

        for position, (url, selection) in enumerate(requested.items(), start=1):
            if should_cancel is not None and should_cancel():
                raise WorkspaceTaskCancelled()
            if on_progress is not None:
                on_progress(position, max(1, total), f"Inspecting selection: {position}/{total} chapter(s)")

            title = str(selection.get("chapter_title") or selection.get("title") or "Untitled Chapter").strip()
            record_index = by_url.get(url)
            try:
                record = records[int(record_index)] if record_index is not None else None
            except (TypeError, ValueError, IndexError):
                record = None

            if not isinstance(record, dict) or not record.get("downloaded"):
                issues.append({"type": "not_downloaded", "title": title, "url": url})
                continue

            scanned += 1
            rel_file = str(record.get("file") or "").strip()
            abs_file = self.epub_root / rel_file if rel_file else None
            title = str(record.get("chapter_title") or record.get("chapter_title_raw") or title).strip()
            if abs_file is None or not abs_file.exists():
                issues.append({"type": "missing_file", "title": title, "url": url, "file": rel_file})
                continue

            text = self._extract_text_from_xhtml(abs_file)
            char_count = len(text.strip())
            if char_count < int(min_chars):
                issues.append({"type": "too_short", "title": title, "url": url, "file": rel_file, "chars": char_count})
            if self._contains_paywall_artifact(text):
                issues.append({"type": "paywall_artifact", "title": title, "url": url, "file": rel_file})

        previous = ws.get("chapter_inspection") or {}
        previous_urls = {str(url) for url in (previous.get("selected_urls") or []) if str(url)}
        previous_open = {
            (str(issue.get("type") or ""), str(issue.get("url") or ""))
            for issue in (previous.get("open_issues") or [])
            if isinstance(issue, dict)
        }
        current_open = {(str(issue.get("type") or ""), str(issue.get("url") or "")) for issue in issues}
        # A different selection is a separate inspection context, not evidence
        # that an issue from a prior selection has been remediated.
        resolved = len(previous_open - current_open) if previous_urls == set(requested) else 0
        report = {
            "selected": total,
            "selected_urls": sorted(requested),
            "scanned": scanned,
            "issues": issues,
            "issue_count": len(issues),
            "ok": len(issues) == 0,
            "resolved_since_last_inspection": resolved,
        }
        ws["chapter_inspection"] = {
            "last_run": _utc_iso(),
            "selected": total,
            "selected_urls": sorted(requested),
            "scanned": scanned,
            "issue_count": len(issues),
            "resolved_since_last_inspection": resolved,
            "open_issues": issues,
        }
        self._save_ws(ws)
        return report

    def finalize_and_repair(
        self,
        *,
        language: str,
        series_title: str,
        author: Optional[str] = None,
        description: Optional[str] = None,
    ) -> None:
        """Normalize chapter records and persist a repaired workspace state."""
        ws = self._load_ws()
        chapters = list(ws.get("chapters") or [])

        # Group by volume
        vols: dict[int, list[dict[str, Any]]] = {}
        for rec in chapters:
            vi = int(rec.get("volume_index") or 0)
            vols.setdefault(vi, []).append(rec)

        # Auto-renumber per volume (based on global_index ordering if present).
        renames: list[tuple[Path, Path]] = []
        for vi, recs in sorted(vols.items(), key=lambda x: x[0]):
            def _key(r: dict) -> tuple:
                gi = r.get("global_index")
                if gi is None:
                    return (1, int(r.get("volume_chapter_index") or 0), r.get("url") or "")
                return (0, int(gi), r.get("url") or "")

            recs_sorted = sorted(recs, key=_key)

            for new_idx, rec in enumerate(recs_sorted, start=1):
                old_idx = int(rec.get("volume_chapter_index") or 0)
                if old_idx != new_idx:
                    old_fname = _chapter_filename(vi, old_idx)
                    new_fname = _chapter_filename(vi, new_idx)
                    old_path = self.chapters_dir / old_fname
                    new_path = self.chapters_dir / new_fname

                    if old_path.exists() and not new_path.exists():
                        renames.append((old_path, new_path))
                    elif old_path.exists() and new_path.exists():
                        ws.setdefault("issues", []).append(
                            {
                                "type": "rename_collision",
                                "volume_index": vi,
                                "from": str(old_path),
                                "to": str(new_path),
                                "url": rec.get("url"),
                            }
                        )

                    rec["volume_chapter_index"] = new_idx
                    rec["file"] = f"OEBPS/chapters/{new_fname}"
                    fixed_title, _ = normalize_chapter_title(rec.get("chapter_title_raw") or rec.get("chapter_title") or "", new_idx)
                    rec["chapter_title"] = fixed_title

        for src, dst in renames:
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                src.replace(dst)
            except Exception:
                shutil.copyfile(src, dst)
                try:
                    src.unlink()
                except Exception:
                    pass

        chapters = sorted(
            chapters,
            key=lambda rec: (
                int(rec.get("volume_index") or 0),
                int(rec.get("global_index")) if rec.get("global_index") is not None else 10**9,
                int(rec.get("volume_chapter_index") or 0),
                str(rec.get("url") or ""),
            ),
        )

        # Rebuild lookup indices
        by_url: dict[str, int] = {}
        by_global: dict[str, int] = {}
        for i, rec in enumerate(chapters):
            url = (rec.get("url") or "").strip()
            if url:
                by_url[url] = i
            gi = rec.get("global_index")
            if gi is not None:
                by_global[str(int(gi))] = i

        ws["chapters"] = chapters
        ws["chapters_by_url"] = by_url
        ws["chapters_by_global"] = by_global

        # Missing detection using tree.json if present (expected URL list)
        try:
            tree = _read_json(self.tree_json, default=None)
        except Exception:
            tree = None
        if isinstance(tree, dict) and tree.get("volumes"):
            expected_urls = []
            for vol in tree.get("volumes") or []:
                for ch in vol.get("chapters") or []:
                    u = (ch.get("url") or "").strip()
                    if u:
                        expected_urls.append(u)
            missing_urls = [u for u in expected_urls if u not in by_url]
            if missing_urls:
                ws.setdefault("issues", []).append(
                    {"type": "missing_urls", "count": len(missing_urls), "sample": missing_urls[:20]}
                )

        # Duplicate detection summary (by sha256)
        sha_map: dict[str, list[dict[str, Any]]] = {}
        for rec in chapters:
            sha = rec.get("sha256") or ""
            if not sha:
                continue
            sha_map.setdefault(sha, []).append(rec)
        dup_groups = {sha: recs for sha, recs in sha_map.items() if len(recs) > 1}
        if dup_groups:
            ws.setdefault("issues", []).append(
                {"type": "duplicate_content", "groups": len(dup_groups), "count": sum(len(v) for v in dup_groups.values())}
            )

        ws["series_title"] = series_title
        ws.setdefault("language", language or "en")
        ws["language"] = language or ws.get("language") or "en"
        ws["issues"] = _dedupe_issue_records(list(ws.get("issues") or []))

        nav_path = self.oebps / "nav.xhtml"
        nav_path.write_text(_render_nav_xhtml(series_title, chapters), encoding="utf-8", newline="\n")

        opf_path = self.oebps / "content.opf"
        opf_path.write_text(
            _render_content_opf(series_title, ws["language"], chapters, author, description),
            encoding="utf-8",
            newline="\n",
        )

        self._save_ws(ws)
