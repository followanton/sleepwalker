// Open Knowledge Format (OKF v0.1) export: local and dependency-free.
//
// This module holds the PURE transforms: HTML string -> OKF bundle files.
// It performs no network and no filesystem I/O (except writeBundle, which is
// kept separate so the transforms stay unit-testable). The CLI handler fetches
// the page and calls buildBundle(); nothing here touches the Sleepwalker API,
// so `okf export` costs zero credits and needs no engine.
//
// The extractor is a small HTML to markdown pass with no dependencies. It
// keeps headings, paragraphs, list items and links, and turns everything else
// into plain text. It finds tags with html.js, never with patterns of its own:
// see the note there about hostile pages.

import { createHash } from "node:crypto";
import { lstat, mkdir, readdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";

import {
  GAP,
  attrValue,
  balancedCloses,
  decodeEntities,
  dropElements,
  eachElement,
  firstCloses,
  innerText,
  parseAttrs,
  resolveLink,
  scanTags,
} from "./html.js";
import {
  TECHNICAL_TYPE,
  extractTechnical,
  renderTechnicalBody,
  technicalDescription,
  technicalTitle,
} from "./okf-technical.js";
import { sanitizeTerminalText } from "./theme.js";

// Bundles are "agent-ready markdown": hostile page bytes (control characters,
// ANSI escapes and bidi overrides, raw or entity-encoded) must never reach the
// emitted files, both so strict YAML consumers can parse the frontmatter and
// so cat-ing a bundle can't inject terminal escapes or Trojan-Source spoofing.
function sanitizeText(value) {
  return sanitizeTerminalText(value);
}

// For titles and descriptions, which index.md puts on one line: a line break in
// them would let a page add lines of its own there.
function oneLine(value) {
  return sanitizeText(value).replace(/\s+/g, " ").trim();
}

export const OKF_VERSION = "0.1";

// A page can hold hundreds of thousands of short links, and each one is written
// with its full address, so the text can grow far beyond the size of the page.
const MAX_CONTENT_CHARS = 5_000_000;
const MAX_ADDRESS_CHARS = 2000;

// The exporter identifies itself to the sites it fetches: the user agent
// carries the CLI version and a link to the repository.
export function okfUserAgent(cliVersion) {
  return `SleepwalkerCLI-OKF/${cliVersion || OKF_VERSION} (+https://github.com/followanton/sleepwalker)`;
}

// Blocks whose contents are never page content.
const NOISE_BLOCKS = new Set([
  "script",
  "style",
  "noscript",
  "template",
  "svg",
  "head",
  "nav",
  "footer",
  "header",
  "aside",
  "form",
  "iframe",
]);

// Blocks that cannot hold the title of the page. An inline icon can have a
// <title> of its own.
const TITLELESS_BLOCKS = new Set(["script", "style", "template", "svg"]);

const HEADINGS = new Set(["h1", "h2", "h3", "h4", "h5", "h6"]);

// Closing one of these ends a paragraph.
const PARAGRAPH_BLOCKS = new Set(["p", "div", "section", "ul", "ol", "tr", "table", "blockquote"]);

// Screen-reader-only class conventions: text hidden from sighted readers
// purely via CSS (clip/position tricks). The content concept renders the
// reader's view, so carousel dot labels like "Item 1" in a visuallyhidden
// span are noise here; the technical snapshot keeps as-served fidelity.
// Token-boundary match so "menu-sr-only-toggle" style names stay untouched.
const HIDDEN_CLASS_RE = /(?:^|\s)(?:visually-?hidden|sr-only|screen-reader(?:-\w+)*)(?:\s|$)/i;
const HIDDEN_CLASS_TAGS = new Set(["span", "div", "p", "li", "a", "button", ...HEADINGS]);

// Carousel dot navs and tab strips declare themselves: role="tablist" is
// interaction chrome by definition, never reading content.
const TABLIST_TAGS = new Set(["ul", "ol", "div", "nav"]);

function isHidden(html, tag) {
  const byClass = HIDDEN_CLASS_TAGS.has(tag.name);
  const byRole = TABLIST_TAGS.has(tag.name);
  if (!byClass && !byRole) return false;
  const attrs = parseAttrs(html.slice(tag.start, tag.end));
  return (
    (byClass && HIDDEN_CLASS_RE.test(attrValue(attrs, "class") || "")) ||
    (byRole && /^\s*tablist\b/i.test(attrValue(attrs, "role") || ""))
  );
}

function removeNoise(html, tags) {
  const kept = dropElements(tags, firstCloses(tags), (tag) => NOISE_BLOCKS.has(tag.name));
  return dropElements(kept, balancedCloses(html, kept), (tag) => isHidden(html, tag));
}

function collapseWhitespace(text) {
  return text
    .replace(/[ \t\f\v]+/g, " ")
    .replace(/ *\n */g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

// The text of the first element with this name, or "".
function firstText(html, tags, name) {
  let found = "";
  eachElement(tags, firstCloses(tags), new Set([name]), (open, close) => {
    found ||= decodeEntities(innerText(html, tags, open, close).trim());
  });
  return found;
}

// Read the content="" of the first <meta> tag whose name/property matches.
function metaContent(html, tags, key) {
  for (const tag of tags) {
    if (tag.name !== "meta") continue;
    const attrs = parseAttrs(html.slice(tag.start, tag.end));
    const matches = ["name", "property"].some((name) => attrValue(attrs, name)?.toLowerCase() === key);
    const content = attrValue(attrs, "content");
    if (matches && content !== undefined) return content.trim();
  }
  return "";
}

// The address the page gives for itself, or "".
function canonicalUrl(html, tags, url) {
  for (const tag of tags) {
    if (tag.name !== "link") continue;
    const attrs = parseAttrs(html.slice(tag.start, tag.end));
    if (!/(?:^|\s)canonical(?:\s|$)/i.test(attrValue(attrs, "rel") || "")) continue;
    const target = resolveLink(attrValue(attrs, "href"), url);
    const usable = /^https?:$/.test(target?.protocol) && target.href.length <= MAX_ADDRESS_CHARS;
    return usable ? target.href : "";
  }
  return "";
}

// True when nothing is left between two tags but gaps and white space.
function isEmptyRegion(html, tags, open, close) {
  for (let i = open; i < close; i += 1) {
    if (i > open && tags[i].name !== GAP) return false;
    if (/\S/.test(html.slice(tags[i].end, tags[i + 1].start))) return false;
  }
  return true;
}

// Pick the most content-ful region: prefer <main>/<article>, else <body>.
// Returns it as { tags, start, end }.
function mainRegion(html, tags) {
  // Removed noise does not count towards the size of a region.
  const removedBefore = new Int32Array(tags.length + 1);
  for (let i = 0; i < tags.length; i += 1) {
    removedBefore[i + 1] = removedBefore[i] + (tags[i].name === GAP ? tags[i].end - tags[i].start : 0);
  }
  const best = {};
  eachElement(tags, firstCloses(tags), new Set(["main", "article", "body"]), (open, close) => {
    const { name } = tags[open];
    const size = tags[close].start - tags[open].end - (removedBefore[close] - removedBefore[open + 1]);
    if (!best[name] || (name !== "body" && size > best[name].size)) best[name] = { open, close, size };
  });
  for (const name of ["main", "article", "body"]) {
    if (!best[name]) continue;
    const { open, close } = best[name];
    if (name !== "body" && isEmptyRegion(html, tags, open, close)) continue;
    return { tags: tags.slice(open + 1, close), start: tags[open].end, end: tags[close].start };
  }
  return { tags, start: 0, end: html.length };
}

// What a tag leaves behind in the markdown.
function tagMarker({ name, closing }) {
  if (name === GAP) return " ";
  if (HEADINGS.has(name)) return closing ? "\n\n" : `\n\n${"#".repeat(Number(name[1]))} `;
  if (closing) return PARAGRAPH_BLOCKS.has(name) ? "\n\n" : "";
  if (name === "li") return "\n- ";
  return name === "br" ? "\n" : "";
}

// Lightweight HTML -> markdown for the pieces that matter to a reader/agent:
// headings, paragraphs, list items, links. Everything else becomes plain text.
// Also returns the links it wrote to pages of the same host.
function regionToMarkdown(html, { tags, start, end }, url) {
  const page = resolveLink(url);
  // Links never need the query of the page they are on. A page address that is
  // still too long without it is not worth repeating for every relative link.
  const pageAddress = page ? `${page.origin}${page.pathname}` : "";
  const base = pageAddress && pageAddress.length <= MAX_ADDRESS_CHARS ? pageAddress : undefined;
  const closes = firstCloses(tags);
  const parts = [];
  const links = [];
  const seenPaths = new Set();
  let size = 0;
  let position = start;
  const write = (text) => {
    parts.push(text);
    size += text.length;
  };

  for (let i = 0; i < tags.length && size <= MAX_CONTENT_CHARS; i += 1) {
    const tag = tags[i];
    write(decodeEntities(html.slice(position, tag.start)));
    position = tag.end;
    const href =
      tag.name === "a" && closes[i] !== -1
        ? attrValue(parseAttrs(html.slice(tag.start, tag.end)), "href")
        : undefined;
    if (!href) {
      write(tagMarker(tag));
      continue;
    }
    const text = decodeEntities(innerText(html, tags, i, closes[i]));
    const label = collapseWhitespace(text).replace(/\n+/g, " ").trim();
    const target = label ? resolveLink(href, base) : null;
    const address = target && target.href.length <= MAX_ADDRESS_CHARS ? target.href : "";
    write(address ? `[${label}](${address})` : label);
    if (address && target.host === page?.host && !seenPaths.has(target.pathname)) {
      seenPaths.add(target.pathname);
      links.push({ url: address, path: target.pathname, text: sanitizeText(label) });
    }
    i = closes[i];
    position = tags[i].end;
  }
  if (size <= MAX_CONTENT_CHARS) write(decodeEntities(html.slice(position, end)));

  let body = parts.join("");
  // Drop empty heading markers left when a heading's text lived in nested blocks
  // that were stripped (avoids junk lines like a bare "#" or "##").
  body = body.replace(/^[ \t]*#{1,6}[ \t]*$/gm, "");
  // Strip control/bidi characters BEFORE collapsing: if they sit between
  // newlines they break up blank-line runs, and stripping them afterward would
  // leave long orphaned newline runs that nothing re-collapses.
  body = collapseWhitespace(sanitizeText(body));
  return { body: body.slice(0, MAX_CONTENT_CHARS), links, cut: size > MAX_CONTENT_CHARS };
}

// renderConcept re-adds the title as the top H1, so drop a leading body heading
// that merely repeats it (avoids "# Title" appearing twice). A *different* first
// heading is kept: it's real page structure.
function stripLeadingDuplicateH1(body, title) {
  const end = body.indexOf("\n");
  if (!body.startsWith("# ") || end === -1) return body;
  const norm = (s) => String(s).replace(/\s+/g, " ").trim().toLowerCase();
  return norm(body.slice(2, end)) === norm(title) ? body.slice(end).trimStart() : body;
}

// The first sentence of the first paragraph, for pages without a description.
function firstSentence(body) {
  let start = 0;
  while (start < body.length) {
    const newline = body.indexOf("\n", start);
    const end = newline === -1 ? body.length : newline;
    if (end > start && body[start] !== "#") {
      return body.slice(start, Math.min(end, start + 301)).split(/(?<=[.!?])\s/)[0];
    }
    start = end + 1;
  }
  return "";
}

function countWords(text) {
  let count = 0;
  let inWord = false;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    const isBlank = code <= 32 || code === 160 || (code > 0x167f && /\s/.test(text[i]));
    if (!isBlank && !inWord) count += 1;
    inWord = !isBlank;
  }
  return count;
}

// url path -> the part of a file name that tells pages apart. Root -> "home".
export function slugForUrl(url) {
  let pathname = "/";
  try {
    pathname = new URL(url).pathname || "/";
  } catch {
    pathname = "/";
  }
  const slug = pathname
    .replace(/\.(html?|php|aspx?)$/i, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-/, "")
    // File systems refuse names of more than 255 bytes.
    .slice(0, 100)
    .replace(/-$/, "")
    .toLowerCase();
  return slug || "home";
}

// The name of a page's file, without ".md". The prefix is fixed and the rest
// comes from the address, never from the page. Without it a page could create
// claude.md or agents.md, which on macOS and Windows are the same files as
// CLAUDE.md and AGENTS.md. Coding agents read those as instructions.
export function pageFileName(url) {
  return `page-${slugForUrl(url)}`;
}

function humanizeFromUrl(url) {
  try {
    const u = new URL(url);
    const seg = (u.pathname.split("/").filter(Boolean).pop() || u.hostname)
      .replace(/\.(html?|php|aspx?)$/i, "")
      .replace(/[-_]+/g, " ")
      .trim();
    return seg ? seg.replace(/\b\w/g, (c) => c.toUpperCase()) : u.hostname;
  } catch {
    return url;
  }
}

// Extract one page into an OKF concept (pure). No timestamp: the caller adds it.
export function extractConcept(html, url, tags = scanTags(String(html || ""))) {
  const source = String(html || "");
  const visible = dropElements(tags, firstCloses(tags), (tag) => TITLELESS_BLOCKS.has(tag.name));
  const title = oneLine(
    firstText(source, visible, "title") || firstText(source, visible, "h1") || humanizeFromUrl(url),
  );
  const { body: content, links, cut } = regionToMarkdown(source, mainRegion(source, removeNoise(source, tags)), url);
  const body = stripLeadingDuplicateH1(content, title);
  const description =
    metaContent(source, visible, "description") ||
    metaContent(source, visible, "og:description") ||
    firstSentence(body);
  return {
    type: "WebPage",
    title: title.slice(0, 300),
    description: oneLine(description).slice(0, 300),
    resource: canonicalUrl(source, visible, url) || url,
    body,
    links,
    cut,
  };
}

// Markdown link labels are page-derived titles; a hostile title such as
// "a](http://evil.example/x) [b" would otherwise inject a live link into
// index.md and every See also line. Labels lose brackets, links stay intact.
function mdLinkLabel(value) {
  return sanitizeText(String(value ?? "")).replace(/[[\]()]/g, "");
}

function yamlScalar(value) {
  const s = sanitizeText(String(value == null ? "" : value))
    .replace(/\\/g, "\\\\")
    .replace(/"/g, '\\"')
    .replace(/[\r\n]+/g, " ");
  return `"${s}"`;
}

export function renderConcept({ type, title, description, resource, tags, timestamp, body, seeAlso }) {
  const lines = ["---", `type: ${yamlScalar(type || "WebPage")}`];
  if (title) lines.push(`title: ${yamlScalar(title)}`);
  if (description) lines.push(`description: ${yamlScalar(description)}`);
  // Quoted: a hostile <link rel=canonical> could otherwise smuggle "#" or ": "
  // into the plain scalar and corrupt or truncate the frontmatter.
  if (resource) lines.push(`resource: ${yamlScalar(resource)}`);
  if (Array.isArray(tags) && tags.length) lines.push(`tags: [${tags.map(yamlScalar).join(", ")}]`);
  if (timestamp) lines.push(`timestamp: ${timestamp}`);
  lines.push("---", "");
  if (title) lines.push(`# ${title}`, "");
  lines.push(body || "");
  if (Array.isArray(seeAlso) && seeAlso.length) {
    lines.push("", "## See also");
    for (const item of seeAlso) lines.push(`- [${mdLinkLabel(item.title)}](/${item.slug}.md)`);
  }
  return `${lines.join("\n").trimEnd()}\n`;
}

export function renderIndex(concepts, { title } = {}) {
  const lines = ["---", `okf_version: "${OKF_VERSION}"`, "---", "", `# ${title || "Knowledge Bundle"}`, ""];
  for (const c of concepts) {
    const desc = c.description ? ` - ${c.description}` : "";
    lines.push(`* [${mdLinkLabel(c.title || c.slug)}](/${c.slug}.md)${desc}`);
  }
  return `${lines.join("\n").trimEnd()}\n`;
}

export function renderLog({ url, timestamp, cliVersion, conceptCount, notes }) {
  const lines = [
    "# Generation log",
    "",
    `- generator: @sleepwalkerai/cli okf export`,
    `- cli_version: ${cliVersion || "unknown"}`,
    `- extractor: local (dependency-free)`,
    `- source_url: ${url}`,
    `- generated_at: ${timestamp}`,
    `- concepts: ${conceptCount}`,
    `- okf_version: ${OKF_VERSION}`,
  ];
  for (const note of notes || []) lines.push(`- note: ${note}`);
  return `${lines.join("\n")}\n`;
}

// Assemble a full single-page bundle (pure). Returns { files, summary }.
// `technical` is optional: { headers, redirectChain } captured from the one
// page fetch; when present the bundle gains a page-<slug>-technical.md concept.
// `includeContent` (default true) controls whether the content concept is
// written; extraction always runs so the technical concept keeps the page
// title and word count. At least one concept is always emitted: a bundle
// with neither would be empty, so content wins when both are switched off.
export function buildBundle({ url, html, now, cliVersion, extraNotes, technical, includeContent = true }) {
  const timestamp = now || new Date().toISOString();
  const source = String(html || "");
  const tags = scanTags(source);
  const concept = extractConcept(source, url, tags);
  const slug = pageFileName(url);
  const notes = Array.isArray(extraNotes) ? extraNotes.filter(Boolean).map(sanitizeText) : [];
  const withContent = includeContent || !technical;
  if (withContent && !concept.body) notes.push("no readable content extracted from the page");
  if (withContent && concept.cut) notes.push(`content was cut at ${MAX_CONTENT_CHARS} characters`);

  const indexEntries = [];
  if (withContent) indexEntries.push({ slug, title: concept.title, description: concept.description });
  let conceptSeeAlso;
  let technicalFile;
  if (technical) {
    const techSlug = `${slug}-technical`;
    const techTitle = technicalTitle(concept.title, url);
    const techDescription = technicalDescription(url);
    const techData = extractTechnical(source, {
      url,
      tags,
      headers: technical.headers,
      redirectChain: technical.redirectChain,
      contentWordCount: countWords(concept.body),
    });
    technicalFile = {
      name: `${techSlug}.md`,
      content: renderConcept({
        type: TECHNICAL_TYPE,
        title: techTitle,
        description: techDescription,
        resource: concept.resource,
        tags: ["technical"],
        timestamp,
        body: renderTechnicalBody(techData),
        seeAlso: withContent ? [{ title: concept.title, slug }] : undefined,
      }),
    };
    indexEntries.push({ slug: techSlug, title: techTitle, description: techDescription });
    if (withContent) conceptSeeAlso = [{ title: techTitle, slug: techSlug }];
    for (const note of techData.notes) notes.push(`technical: ${note}`);
  }

  const files = {};
  if (withContent) files[`${slug}.md`] = renderConcept({ ...concept, timestamp, seeAlso: conceptSeeAlso });
  if (technicalFile) files[technicalFile.name] = technicalFile.content;
  files["index.md"] = renderIndex(indexEntries, { title: concept.title });
  files["log.md"] = renderLog({
    url,
    timestamp,
    cliVersion,
    conceptCount: indexEntries.length,
    notes,
  });

  return {
    files,
    summary: {
      url,
      resource: concept.resource,
      conceptCount: indexEntries.length,
      content: withContent,
      technical: Boolean(technical),
      files: Object.keys(files),
      credits: 0,
      title: concept.title,
      notes,
    },
  };
}

export function defaultOutDir(url) {
  let host = "okf";
  try {
    host = new URL(url).hostname.replace(/^www\./, "") || "okf";
  } catch {
    host = "okf";
  }
  return `./${host}-okf`;
}

// Every file ends with a line that names this command and holds the checksum of
// everything above it. That is how --force knows its own files. A name or a
// heading would not do: OKF gives every bundle an index.md and a log.md, and a
// file that was edited after the export is not ours to throw away.
const MARK = "<!-- written by @sleepwalkerai/cli okf export";

function markFile(content) {
  return `${content}\n${MARK}, sha256 ${createHash("sha256").update(content).digest("hex")} -->\n`;
}

function isMarkedFile(text) {
  // Git can check files out with Windows line endings. The export writes none.
  const content = text.replace(/\r\n/g, "\n");
  const end = content.lastIndexOf(`\n${MARK}`);
  return end !== -1 && content.trimEnd() === markFile(content.slice(0, end)).trimEnd();
}

// True when nothing would be lost by writing to this path.
async function isReplaceable(file) {
  try {
    const stats = await lstat(file);
    // Not for a symbolic link: the file it points to can be anywhere.
    return stats.isFile() && isMarkedFile(await readFile(file, "utf8"));
  } catch (error) {
    return error.code === "ENOENT";
  }
}

// The one I/O function; kept out of the pure path so tests don't need disk.
export async function writeBundle(outDir, files, { force = false } = {}) {
  const dir = path.resolve(outDir);
  let existing = [];
  try {
    existing = await readdir(dir);
  } catch (error) {
    if (error.code !== "ENOENT") {
      throw new Error(`Could not open the output folder ${outDir} (${error.code}).`);
    }
  }
  if (existing.length && !force) {
    throw new Error(
      `Output folder ${outDir} is not empty. Use --force to replace an earlier export in it, or choose another folder with --out.`,
    );
  }
  // Check every file before writing the first one, so a refusal changes nothing.
  const foreign = [];
  for (const name of Object.keys(files)) {
    if (!(await isReplaceable(path.join(dir, name)))) foreign.push(name);
  }
  if (foreign.length) {
    throw new Error(
      `Nothing was written. --force only replaces files that this command (0.6 or newer) wrote and that are unchanged since. `
        + `Not so in ${outDir}: ${foreign.join(", ")}. Move or delete them, or choose another folder with --out.`,
    );
  }

  await mkdir(dir, { recursive: true });
  const written = [];
  for (const [name, content] of Object.entries(files)) {
    // Write a new file and rename it over the old one, so a run that stops
    // halfway never leaves half a file under the real name.
    const temporary = path.join(dir, `.${name}.${process.pid}.${Date.now()}.tmp`);
    try {
      await writeFile(temporary, markFile(content), { encoding: "utf8", flag: "wx" });
      await rename(temporary, path.join(dir, name));
    } catch (error) {
      await rm(temporary, { force: true });
      throw error;
    }
    written.push(name);
  }
  return { dir, written };
}
