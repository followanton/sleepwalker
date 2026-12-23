"""A page must not be able to exhaust memory, CPU or disk, whatever is in it.

The crafted pages here are small on purpose: before the limits existed, a page
of about one kilobyte (compressed) took over a gigabyte of memory, or kept the
extraction busy for many seconds.
"""

import json
import os
import time

import pytest

import sleepwalker.runner.run_url as run_url_mod
import sleepwalker.url_safety as url_safety
from sleepwalker import helpers
from sleepwalker.core import process_url
from sleepwalker.extractors import limits
from sleepwalker.extractors.limits import clip, join_clipped, limit_html
from sleepwalker.extractors.shared_parser import extract_all_with_shared_parser
from sleepwalker.state_manager import state_manager

URL = "https://www.example.com/shop/"


def _page(body: str, head: str = "") -> str:
    return f"<!DOCTYPE html><html><head>{head}</head><body>{body}</body></html>"


def _extract(html: str) -> dict:
    return extract_all_with_shared_parser(html, URL)


def _run_page(monkeypatch, html: str, run_dir: str) -> dict:
    def fake_fetch(url, **kwargs):
        state_manager.clear_traces()
        return html, None, None, None

    monkeypatch.setattr(url_safety, "_resolve_host", lambda host, port: ["93.184.216.34"])
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", fake_fetch)
    return process_url(URL, {}, True, extraction_mode="ssr_only", run_dir=run_dir)


def _run_file_sizes(run_dir: str) -> dict:
    return {
        name: os.path.getsize(os.path.join(folder, name))
        for folder, _, names in os.walk(run_dir)
        for name in names
    }


def test_nested_headings_do_not_multiply_their_text():
    text = "word " * 20_000
    result = _extract(_page("<h1><div>" * 200 + text + "</div></h1>" * 200))

    # 200 copies of the text would be 20 million characters.
    headings = result["metacontent"]["h1"]
    assert len(headings) == 200
    assert max(map(len, headings)) == limits.MAX_HEADING_CHARS
    assert result["body_text"]["body_blocks"] == [text.strip()]


def test_nested_blocks_share_one_text_limit():
    # Every list item contains all items after it, so each text is different.
    html = _page("<ul><li>x" * 300 + "word " * 20_000 + "</li></ul>" * 300)
    body = _extract(html)["body_text"]

    assert len(body["body_text"]) < limits.MAX_BODY_TEXT_CHARS + 1_000
    assert body["body_blocks"][-1].endswith("…")


def test_noise_after_many_siblings_is_skipped_quickly():
    html = _page("<b></b>" * 20_000 + "<nav></nav>" * 20_000 + "<p>Text</p>")
    start = time.perf_counter()
    result = _extract(html)
    assert time.perf_counter() - start < 3.0
    assert result["body_text"]["body_blocks"] == ["Text"]


def test_deep_nesting_does_not_end_the_extraction():
    result = _extract(_page("<div>" * 40_000 + "<h1>Deep</h1><p>Text</p>"))
    assert result["metacontent"]["h1"] == ["Deep"]
    assert result["body_text"]["body_blocks"] == ["Deep", "Text"]


def test_lists_have_a_maximum_length():
    head = (
        "".join(f"<meta property='og:x{i}' content='v'>" for i in range(1_200))
        + "".join(f"<meta name='twitter:x{i}' content='v'>" for i in range(1_200))
        + "".join(f"<link rel=alternate hreflang=en href='/en/{i}'>" for i in range(1_200))
        + "<script src=/a.js></script>" * 1_200
    )
    body = (
        "".join(f"<a href='/{i}'>x</a>" for i in range(10_500))
        + "".join(f"<img src='/{i}.png'>" for i in range(10_500))
        + "<h2>x</h2>" * 2_500
    )
    result = _extract(_page(body, head))

    assert len(result["open_graph"]) == limits.MAX_META_ENTRIES
    assert len(result["twitter_cards"]) == limits.MAX_META_ENTRIES
    assert len(result["meta_directives"]["name_directives"]) == limits.MAX_META_ENTRIES
    assert len(result["hreflang"]["links"]) == limits.MAX_HREFLANG_LINKS
    assert len(result["scripts"]["head_scripts"]) == limits.MAX_HEAD_SCRIPTS
    assert len(result["links"]["a"]) == limits.MAX_LINKS
    assert len(result["links"]["img"]) == limits.MAX_LINKS
    assert len(result["metacontent"]["h2"]) == limits.MAX_HEADINGS


def test_long_values_are_cut():
    long_text = "x" * 50_000
    head = (
        f"<title>{long_text}</title><meta name=description content='{long_text}'>"
        f"<meta property='og:title' content='{long_text}'>"
    )
    body = f"<a href=/a>{long_text}</a><img src=/a.png alt='{long_text}'>"
    result = _extract(_page(body, head))

    for value in (
        result["metacontent"]["title"],
        result["metacontent"]["description"],
        result["open_graph"]["og:title"],
        result["meta_directives"]["name_directives"]["description"],
    ):
        assert len(value) == limits.MAX_META_VALUE_CHARS
        assert value.endswith("x…")
    assert len(result["links"]["a"][0]["anchor_text"]) == limits.MAX_LINK_TEXT_CHARS
    assert len(result["links"]["img"][0]["alt_text"]) == limits.MAX_LINK_TEXT_CHARS


def test_page_above_the_size_limit_keeps_its_first_part():
    start = "<h1>Start</h1>"
    result = _extract(_page(start + "<i>x</i>" * limits.MAX_HTML_TAGS + "<h2>End</h2>"))
    assert result["metacontent"]["h1"] == ["Start"]
    assert result["metacontent"]["h2"] == []

    result = _extract(_page(start + "<p>" + "word " * 1_100_000 + "</p><h2>End</h2>"))
    assert result["metacontent"]["h1"] == ["Start"]
    assert result["metacontent"]["h2"] == []


@pytest.mark.parametrize(
    "body",
    [
        # Every level adds two spaces to every line of the JSON files.
        "<script type='application/ld+json'>"
        + "[" * 900 + "1," * 8_000 + "1" + "]" * 900
        + "</script>",
        "<h1><div>" * 200 + "word " * 20_000 + "</div></h1>" * 200,
    ],
    ids=["nested-json", "nested-headings"],
)
def test_small_page_does_not_fill_the_disk(monkeypatch, tmp_path, body):
    result = _run_page(monkeypatch, _page(body), str(tmp_path))

    assert result["artifacts_saved"] is True
    sizes = _run_file_sizes(tmp_path)
    assert {"combined_results.json", "results_ssr.json", "run_metadata.json"} <= set(sizes)
    assert max(sizes.values()) <= helpers.MAX_RUN_FILE_BYTES


def test_run_file_that_would_be_too_large_becomes_a_note(monkeypatch, tmp_path):
    import sleepwalker.core as core

    monkeypatch.setattr(core, "MAX_RUN_FILE_BYTES", 2_000)
    monkeypatch.setattr(helpers, "MAX_RUN_FILE_BYTES", 2_000)
    # Characters of several bytes, because the limit is about bytes.
    _run_page(monkeypatch, _page("<p>" + "日本語" * 1_000 + "</p>"), str(tmp_path))

    files = {path.name: path for path in tmp_path.rglob("*") if path.is_file()}
    for name in ("combined_results.json", "results_ssr.json"):
        content = json.loads(files[name].read_text("utf-8"))
        assert content == {"omitted": "Not saved: larger than 2000 bytes or nested too deep."}
    assert files["www.example.com_ssr.html"].stat().st_size == 2_000
    # Small files are saved as usual.
    assert json.loads(files["results_headers.json"].read_text("utf-8"))["headers_results"]


def test_normal_page_is_extracted_completely():
    head = """
        <meta charset="utf-8">
        <title> Trail shoe | Example shop </title>
        <meta name="Description" content=" Light shoe for trails. ">
        <meta name="robots" content="index, follow">
        <meta property="og:title" content="Trail shoe">
        <meta property="og:image" content="/a.jpg"><meta property="og:image" content="/b.jpg">
        <meta name="twitter:card" content="summary">
        <link rel="canonical" href="https://www.example.com/shop/shoe">
        <link rel="alternate" hreflang="de_at" href="/de/shoe">
        <script async src="https://www.googletagmanager.com/gtag/js"></script>
    """
    body = """
        <header><nav><a href="/">Home</a></nav><h1>Trail <em>shoe</em></h1><p>Banner</p></header>
        <main>
          <p>First   paragraph with a <a href="/size#top" rel="nofollow  NOOPENER">size guide</a>.</p>
          <ul><li><p>Light</p></li><li>Dry<ul><li>Warm</li></ul></li></ul>
          <p>First paragraph with a <a href="/size">size guide</a>.</p>
          <form><p>Search</p></form><aside><p>Related</p></aside>
          <table><tr><th>Weight</th><td>280 g</td></tr></table>
          <img src="/shoe.jpg" alt="Shoe from the side">
        </main>
        <footer><p>Imprint</p><h2>Contact</h2></footer>
        <script>document.write("<p>No</p>")</script><noscript><p>No</p></noscript>
    """
    result = _extract(_page(body, head))

    assert result["body_text"] == {
        "body_text": (
            "Trailshoe First paragraph with asize guide. Light DryWarm Warm 280 g"
        ),
        "word_count": 11,
        "body_blocks": [
            "Trailshoe",
            "First paragraph with asize guide.",
            "Light",
            "DryWarm",
            "Warm",
            "280 g",
        ],
    }
    content = result["metacontent"]
    assert content["title"] == "Trail shoe | Example shop"
    assert content["description"] == "Light shoe for trails."
    assert (content["h1"], content["h2"]) == (["Trail shoe"], ["Contact"])
    assert result["open_graph"] == {"og:title": "Trail shoe", "og:image": ["/a.jpg", "/b.jpg"]}
    assert result["twitter_cards"] == {"twitter:card": "summary"}
    assert result["meta_directives"]["name_directives"]["robots"] == "index, follow"
    assert result["hreflang"]["by_code"] == {"de-AT": ["https://www.example.com/de/shoe"]}
    assert result["links"]["a"] == [
        {
            "href_raw": "/",
            "href_norm": "https://www.example.com/",
            "anchor_text": "Home",
            "source": "html_body",
        },
        {
            "href_raw": "/size#top",
            "href_norm": "https://www.example.com/size",
            "anchor_text": "size guide",
            "source": "html_body",
            "rel": ["nofollow", "noopener"],
        },
    ]
    assert result["links"]["img"] == [
        {
            "src_raw": "/shoe.jpg",
            "src_norm": "https://www.example.com/shoe.jpg",
            "alt_text": "Shoe from the side",
        }
    ]
    assert result["scripts"]["summary"]["analytics_scripts"] == 1


def test_clip_marks_what_was_cut():
    assert clip("abc", 3) == "abc"
    assert clip("abcd", 3) == "ab…"
    assert clip("a bcd", 3) == "a…"


@pytest.mark.parametrize("max_chars", range(1, 14))
def test_join_clipped_equals_joining_first(max_chars):
    strings = ["ab", "c", "defg", "h", "ij"]
    for separator in ("", " "):
        for start in range(len(strings)):
            for end in range(start, len(strings) + 1):
                joined = join_clipped(strings, start, end, separator, max_chars)
                assert joined == clip(separator.join(strings[start:end]), max_chars)


def test_limit_html_cuts_before_the_first_tag_too_many(monkeypatch):
    monkeypatch.setattr(limits, "MAX_HTML_TAGS", 3)
    assert limit_html("<a><b><c>x") == "<a><b><c>x"
    assert limit_html("<a><b><c>x<d><e>") == "<a><b><c>x"
