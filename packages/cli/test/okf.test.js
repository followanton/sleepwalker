import { test } from "node:test";
import assert from "node:assert/strict";

import { decodeEntities } from "../src/html.js";
import {
  buildBundle,
  defaultOutDir,
  extractConcept,
  pageFileName,
  renderConcept,
  renderIndex,
} from "../src/okf.js";

const SAMPLE = `<!doctype html><html><head>
<title>Acme &mdash; Pricing</title>
<meta name="description" content="Simple &amp; fair pricing.">
<link rel="canonical" href="https://acme.example/pricing">
<style>.x{color:red}</style><script>var a=1;</script>
</head><body>
<nav><a href="/">Home</a></nav>
<main><h1>Pricing</h1><p>Plans start at $9. See <a href="/features">features</a>.</p>
<ul><li>Basic</li><li>Pro</li></ul></main>
<footer><a href="/legal">Legal</a></footer>
</body></html>`;

test("decodeEntities handles named, decimal, and hex entities", () => {
  assert.equal(decodeEntities("a &amp; b"), "a & b");
  assert.equal(decodeEntities("&#39;x&#39;"), "'x'");
  assert.equal(decodeEntities("&#x27;y&#x27;"), "'y'");
  assert.equal(decodeEntities("A &mdash; B"), "A — B");
  // Names that every object has are not entities.
  assert.equal(decodeEntities("&constructor; &toString;"), "&constructor; &toString;");
});

test("pageFileName maps addresses to a fixed, safe pattern", () => {
  const name = (path) => pageFileName(`https://x.com${path}`);
  assert.equal(name("/"), "page-home");
  assert.equal(name("/pricing"), "page-pricing");
  assert.equal(name("/docs/getting-started.html"), "page-docs-getting-started");
  assert.equal(name("/index"), "page-index");
  assert.equal(name("/../../etc/passwd"), "page-etc-passwd");
  assert.equal(name(`/${"long-".repeat(2000)}`).length, 104);
  for (const path of ["/CLAUDE", "/claude.md", "/AGENTS.html", "/log", "/.cursorrules", "/%2e%2e%2f.ssh%2fconfig", "/ä/ö"]) {
    assert.match(name(path), /^page-[a-z0-9-]+$/);
  }
});

test("the page itself never decides the name of a file", () => {
  // Coding agents read CLAUDE.md and AGENTS.md as instructions, and macOS and
  // Windows treat claude.md as the same file.
  for (const target of ["/claude", "/CLAUDE.md", "/agents", "https://other.example/AGENTS", "/index", "/log"]) {
    const { files } = buildBundle({
      url: "https://acme.example/plans",
      html: SAMPLE.replace("https://acme.example/pricing", target),
      technical: { headers: {}, redirectChain: [] },
    });
    assert.deepEqual(
      Object.keys(files).sort(),
      ["index.md", "log.md", "page-plans-technical.md", "page-plans.md"],
      target,
    );
    // The page's own address stays as information inside the file.
    const canonical = new URL(target, "https://acme.example/plans").href;
    assert.ok(files["page-plans.md"].includes(`\nresource: "${canonical}"\n`), target);
  }
});

test("a canonical address that is not a usable web address is ignored", () => {
  for (const target of ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "", `/${"x".repeat(5000)}`]) {
    const html = SAMPLE.replace("https://acme.example/pricing", target);
    assert.equal(extractConcept(html, "https://acme.example/plans").resource, "https://acme.example/plans", target);
  }
});

test("extractConcept pulls title/description/canonical, cleans body, drops chrome", () => {
  const c = extractConcept(SAMPLE, "https://acme.example/pricing?utm=x");
  assert.equal(c.type, "WebPage");
  assert.equal(c.title, "Acme — Pricing");
  assert.equal(c.description, "Simple & fair pricing.");
  assert.equal(c.resource, "https://acme.example/pricing"); // canonical wins
  assert.match(c.body, /# Pricing/);
  assert.match(c.body, /Plans start at \$9/);
  assert.match(c.body, /\[features\]\(https:\/\/acme\.example\/features\)/);
  assert.match(c.body, /- Basic/);
  assert.match(c.body, /- Pro/);
  // nav/footer content is stripped as noise
  assert.doesNotMatch(c.body, /Legal/);
  // only same-host links from the main region are collected
  assert.deepEqual(c.links.map((l) => l.path).sort(), ["/features"]);
});

test("extractConcept drops a leading H1 that duplicates the title, keeps distinct ones", () => {
  const dup = extractConcept(
    "<html><head><title>Docs</title></head><body><main><h1>Docs</h1><p>Body.</p></main></body></html>",
    "https://x.com/docs",
  );
  // "# Docs" (title heading) is added by renderConcept, so the body must not repeat it.
  assert.doesNotMatch(dup.body, /#\s*Docs/);
  assert.match(dup.body, /Body\./);

  // The SAMPLE page's <h1>Pricing</h1> differs from its <title> ("Acme — Pricing"),
  // so it is preserved as real structure.
  const distinct = extractConcept(SAMPLE, "https://acme.example/pricing");
  assert.match(distinct.body, /# Pricing/);
});

test("htmlToMarkdown drops empty heading markers and decodes common named entities", () => {
  const c = extractConcept(
    "<html><body><main><h2><span></span></h2><p>Go &rarr; now &mdash; fast &euro;5</p></main></body></html>",
    "https://x.com/e",
  );
  assert.doesNotMatch(c.body, /^\s*#{1,6}\s*$/m); // no bare heading lines
  assert.match(c.body, /Go → now — fast €5/);
});

test("tags are read the way a browser reads them", () => {
  const read = (inner) => extractConcept(`<html><body><main>${inner}</main></body></html>`, "https://x.com/a").body;
  for (const [inner, expected] of [
    // Quotes hide a ">" and the other kind of quote.
    [`<p title="a > b">one</p>`, "one"],
    [`<a title='say "hi" > now' href="/x">one</a>`, "[one](https://x.com/x)"],
    ["<a href=/x>no quotes</a>", "[no quotes](https://x.com/x)"],
    ["<A HREF='/x?a=1&amp;b=2'>upper case</A >", "[upper case](https://x.com/x?a=1&b=2)"],
    // Text that only looks like a tag, and entities that look like one.
    ["<p>1 < 2 and 3 > 2</p>", "1 < 2 and 3 > 2"],
    ["<p>use &lt;main&gt; and &amp;lt;</p>", "use <main> and &lt;"],
    ["<a href='/x'>&lt;ctype.h&gt;</a>", "[<ctype.h>](https://x.com/x)"],
    // Names that only begin like one of the removed blocks.
    ["<nav-title>kept</nav-title><header-x>too</header-x>", "kepttoo"],
    ["one<nav>two</nav >three", "one three"],
    // Comments, also the short forms, and tags inside them.
    ["one<!-- <p>two</p> > -->three<!-->four<!--->five", "one three four five"],
    ["<script>if (a < b) { '</p>' }</script>after", "after"],
    // Every kind of line break.
    ["a<br>b<br/>c<br class='x' />d", "a\nb\nc\nd"],
    // What is never closed is shown rather than lost.
    ["<p>one</p><nav><p>two</p>", "one\n\ntwo"],
    [`<p>one</p><a href="/x>two</a> <p>three</p>`, "one\n\n[two](https://x.com/x) three"],
    ["<p>one</p><b", "one"],
  ]) {
    assert.equal(read(inner).replace(/\n+$/, ""), expected, inner);
  }
});

test("quotes in a description do not cut it short", () => {
  for (const [tag, expected] of [
    [`<meta name="description" content="It's 5 > 4, isn't it?">`, "It's 5 > 4, isn't it?"],
    [`<meta content='The "best" one' name=description>`, 'The "best" one'],
    [`<META PROPERTY="og:description" CONTENT="From &quot;og&quot;">`, 'From "og"'],
    [`<!-- <meta name="description" content="old"> --><meta name="description" content="new">`, "new"],
  ]) {
    assert.equal(extractConcept(`<html><head>${tag}</head><body>x</body></html>`, "https://x.com/a").description, expected);
  }
});

test("renderConcept emits conformant frontmatter with a non-empty type", () => {
  const md = renderConcept({
    type: "WebPage",
    title: 'Weird: "quoted" title',
    description: "d",
    resource: "https://x.com/a",
    timestamp: "2026-07-04T00:00:00Z",
    body: "hello",
  });
  assert.match(md, /^---\n/);
  assert.match(md, /\ntype: "WebPage"\n/);
  assert.match(md, /title: "Weird: \\"quoted\\" title"/); // colon + quotes escaped, not broken
  assert.match(md, /\nresource: "https:\/\/x\.com\/a"\n/); // quoted so hostile canonicals cannot corrupt YAML
  assert.match(md, /\n# Weird: "quoted" title\n/);
  assert.ok(md.endsWith("\n"));
});

test("renderIndex declares okf_version and lists concepts, no other frontmatter", () => {
  const idx = renderIndex([{ slug: "home", title: "Home", description: "the home page" }], { title: "Site" });
  assert.match(idx, /^---\nokf_version: "0.1"\n---\n/);
  assert.match(idx, /\* \[Home\]\(\/home\.md\) - the home page/);
  // index.md carries no type/title/etc. frontmatter beyond okf_version
  assert.doesNotMatch(idx, /\ntype:/);
});

test("buildBundle produces a conformant single-page bundle at 0 credits", () => {
  const { files, summary } = buildBundle({
    url: "https://acme.example/pricing",
    html: SAMPLE,
    now: "2026-07-04T00:00:00Z",
    cliVersion: "0.1.0",
  });
  assert.equal(summary.credits, 0);
  assert.equal(summary.conceptCount, 1);
  assert.deepEqual(Object.keys(files).sort(), ["index.md", "log.md", "page-pricing.md"]);

  // Conformance: every non-reserved .md has frontmatter with a non-empty type.
  for (const [name, content] of Object.entries(files)) {
    if (name === "index.md" || name === "log.md") continue;
    assert.ok(content.startsWith("---\n"), `${name} starts with frontmatter`);
    assert.match(content, /\ntype: "[^"]+"\n/, `${name} needs a non-empty type`);
  }
  assert.match(files["index.md"], /okf_version: "0.1"/);
  assert.match(files["log.md"], /extractor: local/);
});

test("buildBundle degrades gracefully on empty/garbage HTML", () => {
  const { files, summary } = buildBundle({
    url: "https://empty.example/",
    html: "<html><body></body></html>",
    now: "2026-07-04T00:00:00Z",
    cliVersion: "0.1.0",
  });
  assert.equal(summary.conceptCount, 1);
  assert.ok(summary.notes.some((n) => /no readable content/.test(n)));
  assert.match(files["page-home.md"], /\ntype: "WebPage"\n/); // still conformant
  assert.match(files["index.md"], /okf_version: "0.1"/);
});

test("defaultOutDir derives a clean directory name", () => {
  assert.equal(defaultOutDir("https://www.example.com/pricing"), "./example.com-okf");
});

// Control chars (except tab/newline/CR), DEL/C1, and bidi + isolate format
// chars that must never survive into an agent-ready bundle.
const FORBIDDEN_RE = /[\x00-\x08\x0B-\x1F\x7F-\x9F\u061C\u200E\u200F\u202A-\u202E\u2066-\u2069]/;

test("hostile control, ANSI, and bidi characters never reach the bundle", () => {
  const RLO = "\u202E", BEL = "\x07", ESC = "\x1B";
  const html = [
    "<html><head>",
    "<title>Sale&#x202E;gpj.exe &#7;now &#27;[31mred&#27;[0m</title>",
    '<meta name="description" content="desc&#27;[2Jwiped &#x202A;embed&#x202C;">',
    '<link rel="canonical" href="https://x.com/a: b #frag">',
    `</head><body><main><h1>Sale${RLO}gpj.exe</h1><p>Body ${BEL}bell and ${ESC}]0;titleosc.</p></main></body></html>`,
  ].join("");
  const { files } = buildBundle({ url: "https://x.com/a", html, now: "2026-07-05T00:00:00Z", cliVersion: "t" });
  for (const [name, content] of Object.entries(files)) {
    assert.ok(!FORBIDDEN_RE.test(content), `${name} still contains a forbidden character`);
  }
  const concept = Object.entries(files).find(([n]) => n !== "index.md" && n !== "log.md")[1];
  const fm = concept.split("---")[1];
  assert.match(fm, /\ntitle: "[^\n]*"\n/);
  assert.match(fm, /\nresource: "[^\n]*"\n/);
  assert.match(concept, /Salegpj\.exe/);
});

test("control chars between blocks do not leave orphaned blank-line runs", () => {
  // Regression: control chars (here \x1E) interleaved with newlines used to
  // break up whitespace runs so collapse missed them; stripping the control
  // chars afterward then left long runs of blank lines. Sanitize-before-collapse
  // must leave at most one blank line (\n\n) anywhere in the body.
  const sep = "\x1E".repeat(6);
  const html =
    `<html><head><title>T</title></head><body><main>` +
    `<h1>Heading</h1>` +
    `<p>First paragraph.</p>${sep}${sep}` +
    `<p>Second paragraph.</p>` +
    `</main></body></html>`;
  const { files } = buildBundle({ url: "https://x.com/", html, now: "2026-07-05T00:00:00Z", cliVersion: "t" });
  const concept = Object.entries(files).find(([n]) => n !== "index.md" && n !== "log.md")[1];
  let longest = 0, cur = 0;
  for (const ch of concept) { if (ch === "\n") { cur++; if (cur > longest) longest = cur; } else cur = 0; }
  assert.ok(longest <= 2, `expected no blank-line run > 1, saw ${longest} consecutive newlines`);
  assert.match(concept, /First paragraph\.\n\nSecond paragraph\./);
});

test("screen-reader-only text and tablist chrome are dropped from content", () => {
  // Modeled on apple.com's media gallery dot nav: visually hidden slide
  // labels inside a role="tablist" list.
  const html = `<html><head><title>Store</title></head><body><main>
    <a class="sr-only" href="#main">Skip to content</a>
    <h2>Endless entertainment.</h2>
    <ul role="tablist">
      <li role="presentation"><a href="#g1" role="tab"><span class="visuallyhidden">Item 1</span></a></li>
      <li role="presentation"><a href="#g2" role="tab"><span class="visuallyhidden">Item 2</span></a></li>
    </ul>
    <p>Real paragraph text.</p>
    <span class="visually-hidden">hidden hyphen variant</span>
    <span class="menu-sr-only-toggle">kept, class token differs</span>
    <p><span class="screen-reader-text">hidden wp variant</span>Visible tail.</p>
  </main></body></html>`;
  const c = extractConcept(html, "https://acme.example/store");
  assert.match(c.body, /# Endless entertainment\./);
  assert.match(c.body, /Real paragraph text\./);
  assert.match(c.body, /Visible tail\./);
  assert.match(c.body, /kept, class token differs/);
  assert.doesNotMatch(c.body, /Item 1/);
  assert.doesNotMatch(c.body, /Item 2/);
  assert.doesNotMatch(c.body, /Skip to content/);
  assert.doesNotMatch(c.body, /hidden hyphen variant/);
  assert.doesNotMatch(c.body, /hidden wp variant/);
});

test("hidden-element removal survives nesting; unclosed tags fail open", () => {
  // A hidden span containing another span is removed to its true close.
  const nested = extractConcept(
    `<html><body><main>
    <p>Before.</p>
    <span class="visuallyhidden">outer <span>inner</span> label</span>
    <p>After.</p>
  </main></body></html>`,
    "https://acme.example/nest",
  );
  assert.doesNotMatch(nested.body, /outer|inner|label/);
  assert.match(nested.body, /Before\./);
  assert.match(nested.body, /After\./);

  // A hidden span inside a non-hidden <p> is still found and removed.
  const inParagraph = extractConcept(
    `<html><body><main><p><span class="sr-only">hidden</span>Visible.</p></main></body></html>`,
    "https://acme.example/inp",
  );
  assert.doesNotMatch(inParagraph.body, /hidden/);
  assert.match(inParagraph.body, /Visible\./);

  // An unclosed hidden tag fails open: keeping text beats eating the page.
  const unclosed = extractConcept(
    `<html><body><main><span class="visuallyhidden">never closed <p>Tail.</p></main></body></html>`,
    "https://acme.example/unclosed",
  );
  assert.match(unclosed.body, /Tail\./);
});

test("buildBundle with technical input emits a conformant, cross-linked second concept", () => {
  const { files, summary } = buildBundle({
    url: "https://acme.example/pricing",
    html: SAMPLE,
    now: "2026-07-18T00:00:00Z",
    cliVersion: "0.4.0",
    technical: {
      headers: { "content-type": "text/html; charset=utf-8", server: "acme-edge" },
      redirectChain: [{ url: "https://acme.example/pricing", status: 200 }],
    },
  });
  assert.equal(summary.conceptCount, 2);
  assert.equal(summary.technical, true);
  assert.equal(summary.credits, 0);
  assert.deepEqual(
    Object.keys(files).sort(),
    ["index.md", "log.md", "page-pricing-technical.md", "page-pricing.md"],
  );

  // Conformance: every non-reserved .md still has a non-empty type.
  for (const [name, content] of Object.entries(files)) {
    if (name === "index.md" || name === "log.md") continue;
    assert.match(content, /\ntype: "[^"]+"\n/, `${name} needs a non-empty type`);
  }
  assert.match(files["page-pricing-technical.md"], /\ntype: "TechnicalSnapshot"\n/);
  assert.match(files["page-pricing-technical.md"], /\ntags: \["technical"\]\n/);
  assert.match(files["page-pricing-technical.md"], /\ntimestamp: 2026-07-18T00:00:00Z\n/);

  // Cross-links run in both directions; index lists the content concept first.
  assert.match(files["page-pricing.md"], /## See also\n- \[Technical snapshot: Acme — Pricing\]\(\/page-pricing-technical\.md\)/);
  assert.match(files["page-pricing-technical.md"], /## See also\n- \[Acme — Pricing\]\(\/page-pricing\.md\)/);
  const contentPos = files["index.md"].indexOf("(/page-pricing.md)");
  const technicalPos = files["index.md"].indexOf("(/page-pricing-technical.md)");
  assert.ok(contentPos !== -1 && technicalPos !== -1 && contentPos < technicalPos);

  // The technical body made it through: headers and robots surfaces present.
  assert.match(files["page-pricing-technical.md"], /server: acme-edge/);
  assert.match(files["page-pricing-technical.md"], /Meta robots: none\./);
  assert.match(files["log.md"], /- concepts: 2/);
});

test("buildBundle without technical input is unchanged", () => {
  const plain = buildBundle({
    url: "https://acme.example/pricing",
    html: SAMPLE,
    now: "2026-07-04T00:00:00Z",
    cliVersion: "0.1.0",
  });
  assert.equal(plain.summary.content, true);
  assert.equal(plain.summary.technical, false);
  assert.deepEqual(Object.keys(plain.files).sort(), ["index.md", "log.md", "page-pricing.md"]);
  assert.doesNotMatch(plain.files["page-pricing.md"], /## See also/);
});

test("buildBundle can emit a technical-only bundle", () => {
  const { files, summary } = buildBundle({
    url: "https://acme.example/pricing",
    html: SAMPLE,
    now: "2026-07-18T00:00:00Z",
    cliVersion: "0.4.0",
    includeContent: false,
    technical: {
      headers: { "content-type": "text/html" },
      redirectChain: [{ url: "https://acme.example/pricing", status: 200 }],
    },
  });
  assert.equal(summary.content, false);
  assert.equal(summary.technical, true);
  assert.equal(summary.conceptCount, 1);
  assert.deepEqual(Object.keys(files).sort(), ["index.md", "log.md", "page-pricing-technical.md"]);
  assert.match(files["page-pricing-technical.md"], /\ntype: "TechnicalSnapshot"\n/);
  // No content sibling, so no See also and a single index entry.
  assert.doesNotMatch(files["page-pricing-technical.md"], /## See also/);
  assert.doesNotMatch(files["index.md"], /\(\/page-pricing\.md\)/);
  assert.match(files["index.md"], /\(\/page-pricing-technical\.md\)/);
  assert.match(files["log.md"], /- concepts: 1/);
});

test("buildBundle never emits an empty bundle: content wins when both are off", () => {
  const { files, summary } = buildBundle({
    url: "https://acme.example/pricing",
    html: SAMPLE,
    now: "2026-07-18T00:00:00Z",
    cliVersion: "0.4.0",
    includeContent: false,
  });
  assert.equal(summary.content, true);
  assert.deepEqual(Object.keys(files).sort(), ["index.md", "log.md", "page-pricing.md"]);
});

test("hostile titles cannot inject links into index.md or See also labels", () => {
  const html =
    '<html><head><title>a](http://evil.example/x) [b</title></head>' +
    "<body><main><p>Body.</p></main></body></html>";
  const { files } = buildBundle({
    url: "https://x.com/a",
    html,
    now: "2026-07-18T00:00:00Z",
    cliVersion: "t",
    technical: { headers: {}, redirectChain: [{ url: "https://x.com/a", status: 200 }] },
  });
  // Nav and See also link lines must only ever target bundle concepts; the
  // hostile title's brackets are stripped from every link label. (The H1
  // heading may carry the raw title, like any page-derived body text.)
  const linkLines = [files["index.md"], files["page-a.md"], files["page-a-technical.md"]]
    .flatMap((content) => content.split("\n"))
    .filter((line) => /^[*-] \[/.test(line));
  assert.ok(linkLines.length >= 4, "expected nav and See also link lines");
  for (const line of linkLines) {
    assert.doesNotMatch(line, /\]\(http/, `link line escapes the bundle: ${line}`);
    assert.match(line, /\]\(\/[a-z0-9-]+\.md\)/, `link line has no bundle target: ${line}`);
  }
  assert.match(files["index.md"], /\(\/page-a\.md\)/);
  assert.match(files["index.md"], /\(\/page-a-technical\.md\)/);
});

test("buildBundle surfaces extraNotes in log.md and sanitizes them", () => {
  const noisyNote = `page truncated \x1B[31mmid-way\x1B[0m`;
  const { files, summary } = buildBundle({
    url: "https://x.com/",
    html: "<html><body><main><p>hi</p></main></body></html>",
    now: "2026-07-05T00:00:00Z",
    cliVersion: "t",
    extraNotes: [noisyNote, ""],
  });
  assert.match(files["log.md"], /- note: page truncated \[31mmid-way\[0m/);
  assert.ok(!FORBIDDEN_RE.test(files["log.md"]));
  assert.equal(summary.notes.length, 1);
});
