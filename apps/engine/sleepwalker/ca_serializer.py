"""
Content Analysis · Serializer  (ca_serializer.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Converts Sleepwalker extraction data into a compact Markdown "Content View"
optimized for downstream LLM analysis (trend discovery + scoring).

This is not a compression of the full technical JSON.  It is a purpose-built
semantic view that answers: "What does this page talk about?"

Pipeline position:  Extract → **Serialize** → Discover Trends → Score
Input:  raw extraction dict from run_url.py (ssr or csr mode)
Output: Markdown string (~500-2000 tokens)
"""

from typing import Any, Dict, Optional

from sleepwalker.extractors.limits import clip


# The longest content view, in characters. Every paid call that sends a view
# applies it, so a page cannot decide how much paid text a run sends.
MAX_CONTENT_VIEW_CHARS = 60_000
# Headings come first and get at most half, so they cannot push out the body.
_MAX_HEADINGS_CHARS = 30_000
_MAX_TITLE_CHARS = 500
_MAX_DESCRIPTION_CHARS = 2_000
_CUT_MARK = "\n- [...truncated, the page has more]"

# Maximum body text words to include (keeps token count predictable)
_MAX_BODY_WORDS = 2000

# Maximum anchor texts / alt texts to list
_MAX_ANCHOR_TEXTS = 40
_MAX_ALT_TEXTS = 20


def limit_content_view(content_view: str) -> str:
    """The view with at most MAX_CONTENT_VIEW_CHARS characters, marked when cut."""
    return _cut(content_view, MAX_CONTENT_VIEW_CHARS)


def _cut(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - len(_CUT_MARK)].rstrip() + _CUT_MARK


def content_view_has_substance(
    content_view: Optional[str],
    min_chars: int = 1,
) -> bool:
    """True when a serialized content view contains actual page content.

    serialize_for_content_analysis always emits a '## Page: ...' header and a
    'URL: ...' line even for an empty extraction, so raw emptiness or length
    checks never fire on a content-free page (a long URL alone can pass a
    50-char minimum). Judge only what remains after that boilerplate; the
    page title itself counts as content. min_chars sets how much remaining
    text callers require (serialize accepts any, scoring wants more).
    """
    if not content_view or not content_view.strip():
        return False
    meaningful: list[str] = []
    for line in content_view.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("## Page:"):
            title = s[len("## Page:"):].strip()
            if title and title != "(no title)":
                meaningful.append(title)
            continue
        if s.startswith("URL:"):
            continue
        meaningful.append(s)
    return len(" ".join(meaningful)) >= max(1, min_chars)


def serialize_for_content_analysis(
    extraction: Dict[str, Any],
    url: Optional[str] = None,
) -> str:
    """
    Serialize extraction data into compact Markdown for LLM content analysis.

    Args:
        extraction: The raw SSR or CSR dict from run_url.py
                    (keys: metacontent, links, open_graph, body_text, etc.)
        url: The page URL (optional, for context)

    Returns:
        Markdown string suitable for LLM consumption, at most
        MAX_CONTENT_VIEW_CHARS long
    """
    if not extraction:
        return "# Empty extraction: no data available."

    parts: list[str] = []

    # --- Title & Description ---
    mc = extraction.get("metacontent") or {}
    title = clip(mc.get("title") or "", _MAX_TITLE_CHARS)
    description = clip(mc.get("description") or "", _MAX_DESCRIPTION_CHARS)

    header = f"## Page: {title}" if title else "## Page: (no title)"
    parts.append(header)

    if url:
        parts.append(f"URL: {url}")
    if description:
        parts.append(f"Description: {description}")

    parts.append("")  # blank line

    # --- Headings ---
    headings_lines: list[str] = []
    for level in ("h1", "h2", "h3", "h4", "h5", "h6"):
        tags = mc.get(level) or []
        if tags:
            prefix = level.upper()
            for t in tags:
                if t and t.strip():
                    headings_lines.append(f"- {prefix}: {t.strip()}")

    if headings_lines:
        parts.append("### Headings")
        parts.append(_cut("\n".join(headings_lines), _MAX_HEADINGS_CHARS))
        parts.append("")

    # --- Body Content ---
    bt = extraction.get("body_text") or {}
    body_blocks = bt.get("body_blocks", [])
    word_count = bt.get("word_count", 0)

    if body_blocks:
        parts.append(f"### Body Content ({word_count} words)")
        total_words = 0
        for block in body_blocks:
            block_words = len(block.split())
            if total_words + block_words > _MAX_BODY_WORDS:
                parts.append(f"- [...truncated, {word_count} total words]")
                break
            parts.append(f"- {block}")
            total_words += block_words
        parts.append("")
    elif bt.get("body_text"):
        # Fallback for data without body_blocks
        body_text = bt["body_text"]
        words = body_text.split()
        truncated = " ".join(words[:_MAX_BODY_WORDS])
        suffix = f" [...truncated, {word_count} total words]" if len(words) > _MAX_BODY_WORDS else ""
        parts.append(f"### Body Content ({word_count} words)")
        parts.append(truncated + suffix)
        parts.append("")

    # --- Link Anchor Texts ---
    links_data = extraction.get("links") or {}
    a_links = links_data.get("a", [])
    if isinstance(links_data, list):
        # structure_model format: links is a flat list
        a_links = links_data

    anchor_texts = []
    seen = set()
    for link in a_links:
        at = (link.get("anchor_text") or "").strip()
        if at and at.lower() not in seen and len(at) > 1:
            seen.add(at.lower())
            anchor_texts.append(at)
        if len(anchor_texts) >= _MAX_ANCHOR_TEXTS:
            break

    if anchor_texts:
        parts.append(f"### Page Links ({len(a_links)} total, {len(anchor_texts)} unique anchors shown)")
        for at in anchor_texts:
            parts.append(f"- {at}")
        parts.append("")

    # --- Image Alt Texts ---
    img_links = links_data.get("img", [])
    alt_texts = []
    seen_alt = set()
    for img in img_links:
        alt = (img.get("alt_text") or "").strip()
        if alt and alt.lower() not in seen_alt and len(alt) > 1:
            seen_alt.add(alt.lower())
            alt_texts.append(alt)
        if len(alt_texts) >= _MAX_ALT_TEXTS:
            break

    if alt_texts:
        parts.append(f"### Images ({len(img_links)} total, {len(alt_texts)} unique alts shown)")
        for alt in alt_texts:
            parts.append(f"- {alt}")
        parts.append("")

    # --- Open Graph (only if different from meta) ---
    og = extraction.get("open_graph") or {}
    og_title = clip(og.get("og:title") or "", _MAX_TITLE_CHARS)
    og_desc = clip(og.get("og:description") or "", _MAX_DESCRIPTION_CHARS)

    og_lines: list[str] = []
    if og_title and og_title != title:
        og_lines.append(f"OG Title: {og_title}")
    if og_desc and og_desc != description:
        og_lines.append(f"OG Description: {og_desc}")

    if og_lines:
        parts.append("### Open Graph (differs from meta)")
        parts.extend(og_lines)
        parts.append("")

    return limit_content_view("\n".join(parts))

