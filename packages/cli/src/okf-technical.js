// Technical snapshot for OKF bundles (okf export --technical): local and dependency-free.
//
// This module holds the PURE transforms: raw HTML + response metadata ->
// markdown body for a "TechnicalSnapshot" concept. It reconstructs the page's
// technical layer (meta tags, canonical, robots directives, headings,
// hreflang, social tags, scripts, JSON-LD, links, images) plus the HTTP
// headers and redirect chain of the one page fetch. Strictly page extraction:
// no side requests, no network and no filesystem I/O here; the CLI handler
// fetches and buildBundle() assembles.
//
// Positioning: this is the page as a non-JS crawler sees it, which is how
// most AI crawlers read pages. Fidelity rules that shape everything here:
// - Document order everywhere, duplicates preserved verbatim. Duplicate
//   titles, canonicals, and descriptions are findings, not noise.
// - Facts come from live tags only. A commented-out <meta name="robots"
//   content="noindex"> or one inside a script or a template is never reported.

import {
  GAP,
  attrValue,
  decodeEntities,
  dropElements,
  eachElement,
  firstCloses,
  hasAttr,
  innerText,
  parseAttrs,
  resolveLink,
  scanTags,
} from "./html.js";
import { sanitizeTerminalText } from "./theme.js";

export const TECHNICAL_TYPE = "TechnicalSnapshot";

// Caps keep hostile or gigantic pages from exploding the bundle. Every cap
// that fires is reported in the section heading and as a note.
export const TECHNICAL_CAPS = {
  titles: 10,
  bases: 10,
  metas: 200,
  canonicals: 10,
  icons: 10,
  feeds: 10,
  headings: 200,
  hreflang: 100,
  headScripts: 50,
  jsonLdItems: 50,
  jsonLdItemBytes: 4096,
  jsonLdInvalidExcerpt: 600,
  links: 200,
  images: 100,
  attrValueChars: 2000,
  textChars: 300,
};

function san(value) {
  return sanitizeTerminalText(value);
}

function tidyText(value) {
  return san(value).replace(/\s+/g, " ").trim();
}

function shortText(value) {
  return tidyText(value).slice(0, TECHNICAL_CAPS.textChars);
}

// ---------------------------------------------------------------------------
// Section extraction
// ---------------------------------------------------------------------------

// Keeps the first `cap` items and only counts the others. `make` builds an
// item, so the work for the ones that are not kept is never done.
function cappedList(cap) {
  const items = [];
  let total = 0;
  return {
    items,
    get total() {
      return total;
    },
    add(make) {
      total += 1;
      if (items.length < cap) items.push(make());
    },
    // The items, after noting how many were left out.
    finish(notes, label) {
      if (total > items.length) notes.push(`${label}: showing first ${items.length} of ${total}`);
      return items;
    },
  };
}

// The attributes of every live tag with this name.
function* attrsOfTags(html, tags, name) {
  for (const tag of tags) {
    if (tag.name === name && !tag.closing) yield parseAttrs(html.slice(tag.start, tag.end));
  }
}

function extractMetas(html, tags, notes) {
  const metas = cappedList(TECHNICAL_CAPS.metas);
  for (const attrs of attrsOfTags(html, tags, "meta")) {
    const kind = ["charset", "name", "property", "http-equiv", "itemprop"].find((name) => hasAttr(attrs, name));
    if (kind) metas.add(() => ({ kind, key: attrValue(attrs, kind), content: attrValue(attrs, "content") }));
  }
  return metas.finish(notes, "meta tags");
}

function isSocialMeta(meta) {
  const key = (meta.key || "").toLowerCase();
  return (
    key.startsWith("og:") ||
    key.startsWith("twitter:") ||
    key.startsWith("fb:") ||
    key.startsWith("article:")
  );
}

function extractLinkTags(html, tags, notes) {
  const canonicals = cappedList(TECHNICAL_CAPS.canonicals);
  const hreflang = cappedList(TECHNICAL_CAPS.hreflang);
  const icons = cappedList(TECHNICAL_CAPS.icons);
  const feeds = cappedList(TECHNICAL_CAPS.feeds);
  for (const attrs of attrsOfTags(html, tags, "link")) {
    const relRaw = attrValue(attrs, "rel") || "";
    const rel = relRaw.toLowerCase().split(/\s+/).filter(Boolean);
    const href = attrValue(attrs, "href");
    if (href === undefined) continue;
    if (rel.includes("canonical")) canonicals.add(() => ({ href }));
    const type = attrValue(attrs, "type");
    if (rel.includes("alternate")) {
      const lang = attrValue(attrs, "hreflang");
      if (lang !== undefined) hreflang.add(() => ({ hreflang: lang, href }));
      // Feed autodiscovery links (RSS, Atom, JSON feed).
      if (type !== undefined && /rss|atom|feed/i.test(type)) {
        feeds.add(() => ({ rel: relRaw, type, href, title: attrValue(attrs, "title") }));
      }
    }
    // Icons matter to AI answer engines too: citations render with favicons.
    if (rel.some((t) => t === "icon" || t.endsWith("-icon"))) {
      icons.add(() => ({ rel: relRaw, href, sizes: attrValue(attrs, "sizes"), type }));
    }
  }
  return {
    canonicals: canonicals.finish(notes, "canonical links"),
    hreflang: hreflang.finish(notes, "hreflang links"),
    icons: icons.finish(notes, "icon links"),
    feeds: feeds.finish(notes, "feed links"),
  };
}

// The <html> element's lang and dir attributes are the page's primary
// language signal; capture them from the first <html> tag.
function extractHtmlAttrs(html, tags) {
  const out = {};
  for (const attrs of attrsOfTags(html, tags, "html")) {
    for (const name of ["lang", "dir"]) if (hasAttr(attrs, name)) out[name] = attrValue(attrs, name);
    break;
  }
  return out;
}

function extractBase(html, tags, notes) {
  const bases = cappedList(TECHNICAL_CAPS.bases);
  for (const attrs of attrsOfTags(html, tags, "base")) {
    if (hasAttr(attrs, "href")) bases.add(() => attrValue(attrs, "href"));
  }
  if (bases.total > 1) notes.push(`multiple <base> tags (${bases.total}); first one applies`);
  return bases.items;
}

function extractTitles(html, tags, closes, notes) {
  const titles = cappedList(TECHNICAL_CAPS.titles);
  eachElement(tags, closes, new Set(["title"]), (open, close) => {
    titles.add(() => tidyText(decodeEntities(innerText(html, tags, open, close))));
  });
  return titles.finish(notes, "title tags");
}

// The text of a heading or a link. Only its beginning is shown.
function labelText(html, tags, open, close) {
  const text = innerText(html, tags, open, close, { separator: " ", enough: 10 * TECHNICAL_CAPS.attrValueChars });
  return tidyText(decodeEntities(text));
}

function extractHeadings(html, tags, closes, notes) {
  const headings = cappedList(TECHNICAL_CAPS.headings);
  eachElement(tags, closes, new Set(["h1", "h2", "h3", "h4", "h5", "h6"]), (open, close) => {
    headings.add(() => ({ level: Number(tags[open].name[1]), text: labelText(html, tags, open, close) }));
  });
  return headings.finish(notes, "headings");
}

const JSON_LD_TYPE_RE = /^\s*application\/ld\+json\s*(?:;.*)?$/i;

function extractScripts(html, tags, notes) {
  const closes = firstCloses(tags);
  const headClose = tags.findIndex((tag) => tag.name === "head" && tag.closing);
  const headEnd = headClose === -1 ? tags.length : headClose;
  const head = cappedList(TECHNICAL_CAPS.headScripts);
  let bodyCount = 0;
  const jsonLdBlocks = [];
  eachElement(tags, closes, new Set(["script"]), (open, close) => {
    const attrs = parseAttrs(html.slice(tags[open].start, tags[open].end));
    const isJsonLd = JSON_LD_TYPE_RE.test(attrValue(attrs, "type") || "");
    const start = tags[open].end;
    const end = tags[close].start;
    if (isJsonLd) jsonLdBlocks.push({ start, end });
    if (open < headEnd) head.add(() => ({ attrs, inlineBytes: end - start, isJsonLd }));
    else if (!isJsonLd) bodyCount += 1;
  });
  return { head: head.finish(notes, "head scripts"), headTotal: head.total, bodyCount, jsonLdBlocks };
}

// Strip the legacy wrappers CMSes still emit around JSON-LD payloads.
function unwrapJsonLd(body) {
  let text = body.trim();
  text = text.replace(/^<!--/, "").replace(/-->$/, "").trim();
  text = text.replace(/^\/\/\s*<!\[CDATA\[/, "").replace(/\/\/\s*\]\]>$/, "").trim();
  text = text.replace(/^<!\[CDATA\[/, "").replace(/\]\]>$/, "").trim();
  return text;
}

function summarizeJsonLd(parsed) {
  const types = new Set();
  const collect = (node) => {
    if (!node || typeof node !== "object") return;
    for (const type of [node["@type"]].flat()) if (typeof type === "string") types.add(shortText(type));
  };
  collect(parsed);
  const graph = parsed && typeof parsed === "object" ? parsed["@graph"] : undefined;
  if (Array.isArray(graph)) for (const node of graph.slice(0, 20)) collect(node);
  else if (Array.isArray(parsed)) for (const node of parsed.slice(0, 20)) collect(node);
  const isObject = parsed && typeof parsed === "object" && !Array.isArray(parsed);
  const name = isObject ? [parsed.name, parsed["@id"]].find((value) => value && typeof value === "string") : "";
  return {
    types: [...types].slice(0, 12),
    name: shortText(name || ""),
    topKeys: isObject ? Object.keys(parsed).slice(0, 12).map(shortText) : [],
  };
}

function readJsonLd(text) {
  const invalid = { valid: false, bytes: text.length };
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ...invalid, excerpt: san(text).slice(0, TECHNICAL_CAPS.jsonLdInvalidExcerpt) };
  }
  // Re-serialize from the parsed object only; raw script bodies never reach
  // the bundle. Pathologically deep values can blow the stringify stack, so
  // fall back to the flagged path instead of crashing the CLI.
  let compact;
  try {
    compact = JSON.stringify(parsed);
  } catch {
    return {
      ...invalid,
      excerpt: san(text).slice(0, TECHNICAL_CAPS.jsonLdInvalidExcerpt),
      note: "could not re-serialize (too deep)",
    };
  }
  if (compact.length > TECHNICAL_CAPS.jsonLdItemBytes) {
    return { valid: true, oversize: true, bytes: compact.length, summary: summarizeJsonLd(parsed) };
  }
  return { valid: true, compact: san(compact), bytes: compact.length };
}

function extractJsonLd(html, blocks, notes) {
  const list = cappedList(TECHNICAL_CAPS.jsonLdItems);
  for (const { start, end } of blocks) {
    const text = unwrapJsonLd(html.slice(start, end));
    if (text) list.add(() => readJsonLd(text));
  }
  const items = list.finish(notes, "JSON-LD items");
  const invalidCount = items.filter((item) => !item.valid).length;
  if (invalidCount) notes.push(`JSON-LD: ${invalidCount} of ${items.length} block(s) shown did not parse as JSON`);
  return { items, total: list.total, invalidCount };
}

function extractMicrodataSummary(html, tags) {
  let itemscope = 0;
  const itemtypes = new Map();
  const roles = new Map();
  const count = (counter, value) => {
    const text = shortText(value || "");
    if (text) counter.set(text, (counter.get(text) || 0) + 1);
  };
  for (const { name, closing, start, end } of tags) {
    if (closing || name === GAP) continue;
    const tag = html.slice(start, end);
    // Most tags have none of these, and parsing every tag of a page adds up.
    if (!/item(?:scope|type)|role/i.test(tag)) continue;
    const attrs = parseAttrs(tag);
    if (hasAttr(attrs, "itemscope")) itemscope += 1;
    count(itemtypes, attrValue(attrs, "itemtype"));
    count(roles, attrValue(attrs, "role"));
  }
  const top = (counter) => [...counter.entries()].sort((a, b) => b[1] - a[1]).slice(0, 20);
  return { itemscope, itemtypes: top(itemtypes), roles: top(roles) };
}

function extractLinks(html, tags, closes, baseUrl, pageHost, notes) {
  const links = cappedList(TECHNICAL_CAPS.links);
  let internalTotal = 0;
  eachElement(tags, closes, new Set(["a"]), (open, close) => {
    const attrs = parseAttrs(html.slice(tags[open].start, tags[open].end));
    const href = attrValue(attrs, "href");
    if (!href || href.startsWith("#")) return;
    const internal = resolveLink(href, baseUrl)?.host === pageHost;
    if (internal) internalTotal += 1;
    links.add(() => ({
      href,
      rel: attrValue(attrs, "rel"),
      text: labelText(html, tags, open, close).slice(0, 200),
      internal,
    }));
  });
  return {
    items: links.finish(notes, "links"),
    total: links.total,
    internalTotal,
    externalTotal: links.total - internalTotal,
  };
}

function extractImages(html, tags, notes) {
  const images = cappedList(TECHNICAL_CAPS.images);
  let missingAlt = 0;
  for (const attrs of attrsOfTags(html, tags, "img")) {
    const src = attrValue(attrs, "src") ?? attrValue(attrs, "data-src");
    if (src === undefined) continue;
    if (!hasAttr(attrs, "alt")) missingAlt += 1;
    images.add(() => ({ src, alt: attrValue(attrs, "alt") }));
  }
  return { items: images.finish(notes, "images"), total: images.total, missingAlt };
}

// ---------------------------------------------------------------------------
// extractTechnical: everything above, assembled
// ---------------------------------------------------------------------------

// Pure. `headers` is a plain lowercase-keyed object captured from the final
// response; `redirectChain` is [{url, status}, ...] ending with the final
// response.
export function extractTechnical(html, options = {}) {
  const { url = "", headers = {}, redirectChain = [], extraNotes = [] } = options;
  const notes = [];
  const raw = String(html ?? "");
  const allTags = options.tags || scanTags(raw);
  // <noscript> stays visible on purpose: non-JS crawlers parse it.
  const tags = dropElements(allTags, firstCloses(allTags), (tag) => tag.name === "template");
  // An inline icon can have a <title> and links of its own.
  const pageTags = dropElements(tags, firstCloses(tags), (tag) => tag.name === "svg");
  const closes = firstCloses(pageTags);

  const baseHrefs = extractBase(raw, tags, notes);
  const pageHost = resolveLink(url)?.host || "";
  // Only the host of a link is looked at, so its base can be cut to the origin.
  // Resolving every link against a very long address would be slow.
  const effectiveBase = (resolveLink(baseHrefs[0], url) || resolveLink(url))?.origin;

  const metasAll = extractMetas(raw, tags, notes);
  const metas = metasAll.filter((m) => !isSocialMeta(m));
  const socials = metasAll.filter(isSocialMeta);
  const { canonicals, hreflang, icons, feeds } = extractLinkTags(raw, tags, notes);
  const htmlAttrs = extractHtmlAttrs(raw, tags);
  const titles = extractTitles(raw, pageTags, closes, notes);
  const headings = extractHeadings(raw, pageTags, closes, notes);
  const scripts = extractScripts(raw, tags, notes);
  const jsonLd = extractJsonLd(raw, scripts.jsonLdBlocks, notes);
  const micro = extractMicrodataSummary(raw, tags);
  const links = extractLinks(raw, pageTags, closes, effectiveBase, pageHost, notes);
  const images = extractImages(raw, pageTags, notes);

  // Header values get the same visible "..." truncation marker as attribute
  // values; a bare slice would make a long CSP look like corrupted output.
  let truncatedHeaderCount = 0;
  const headerEntries = Object.entries(headers || {}).map(([name, value]) => {
    const clean = san(String(value));
    const overCap = clean.length > TECHNICAL_CAPS.attrValueChars;
    if (overCap) truncatedHeaderCount += 1;
    return [
      san(String(name)).toLowerCase(),
      overCap ? `${clean.slice(0, TECHNICAL_CAPS.attrValueChars)}...` : clean,
    ];
  });
  if (truncatedHeaderCount) {
    notes.push(
      `${truncatedHeaderCount} header value(s) truncated to ${TECHNICAL_CAPS.attrValueChars} characters`,
    );
  }
  const headerMap = new Map(headerEntries);

  const contentType = headerMap.get("content-type") || "";
  const headerCharset = /charset=([^;\s]+)/i.exec(contentType)?.[1] || "";
  const metaCharsetEntry = metasAll.find((m) => m.kind === "charset");
  const httpEquivType = metasAll.find(
    (m) => m.kind === "http-equiv" && (m.key || "").toLowerCase() === "content-type",
  );
  const declaredCharset =
    metaCharsetEntry?.key || /charset=([^;\s]+)/i.exec(httpEquivType?.content || "")?.[1] || "";
  const charset = { header: headerCharset, declared: declaredCharset };
  const effective = shortText(declaredCharset || headerCharset).toLowerCase();
  if (effective && effective !== "utf-8" && effective !== "utf8") {
    notes.push(`declared charset is ${effective}; exporter decodes utf-8, text may be mis-decoded`);
  }

  for (const note of extraNotes) if (note) notes.push(san(String(note)));

  return {
    url: san(String(url)),
    htmlBytes: Buffer.byteLength(raw, "utf8"),
    redirectChain: (redirectChain || []).map((hop) => ({
      url: san(String(hop.url || "")),
      status: hop.status,
    })),
    headers: headerMap,
    charset,
    htmlAttrs,
    titles,
    baseHrefs,
    metas,
    socials,
    canonicals,
    icons,
    feeds,
    hreflang,
    headings,
    scripts,
    jsonLd,
    micro,
    links,
    images,
    contentWordCount: options.contentWordCount || 0,
    notes,
  };
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

// Lossless fence: one backtick longer than the longest run in the content, so
// page bytes can never terminate the block early. Never mutate content.
export function fence(content, lang = "") {
  const text = String(content ?? "");
  let longestRun = 2;
  for (const [run] of text.matchAll(/`+/g)) longestRun = Math.max(longestRun, run.length);
  const marks = "`".repeat(longestRun + 1);
  return `${marks}${lang}\n${text}\n${marks}`;
}

// Attribute values inside reconstructed tags are re-encoded minimally so the
// reconstruction stays well-formed HTML.
function encodeAttr(value) {
  const text = String(value ?? "");
  const capped =
    text.length > TECHNICAL_CAPS.attrValueChars
      ? `${text.slice(0, TECHNICAL_CAPS.attrValueChars)}...`
      : text;
  return capped.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function metaTag(meta) {
  if (meta.kind === "charset") return `<meta charset="${encodeAttr(meta.key)}">`;
  const content = meta.content === undefined ? "" : ` content="${encodeAttr(meta.content)}"`;
  return `<meta ${meta.kind}="${encodeAttr(meta.key)}"${content}>`;
}

function scriptTag(script) {
  const attrs = [];
  const get = (name) => attrValue(script.attrs, name);
  const type = get("type");
  if (type !== undefined) attrs.push(`type="${encodeAttr(type)}"`);
  for (const flag of ["async", "defer", "nomodule"]) {
    if (hasAttr(script.attrs, flag)) attrs.push(flag);
  }
  const src = get("src");
  if (src !== undefined) attrs.push(`src="${encodeAttr(src)}"`);
  for (const name of ["crossorigin", "integrity", "referrerpolicy"]) {
    const value = get(name);
    if (value !== undefined) attrs.push(`${name}="${encodeAttr(value)}"`);
  }
  const attrText = attrs.length ? ` ${attrs.join(" ")}` : "";
  if (script.isJsonLd) return `<script${attrText}>/* see Structured data */</script>`;
  if (!src && script.inlineBytes) return `<script${attrText}>/* inline, ${script.inlineBytes} bytes */</script>`;
  return `<script${attrText}></script>`;
}

const HEADER_GROUPS = [
  ["Content", ["content-type", "content-language"]],
  ["Robots", ["x-robots-tag"]],
  [
    "Security",
    [
      "content-security-policy",
      "strict-transport-security",
      "x-frame-options",
      "x-content-type-options",
      "referrer-policy",
      "permissions-policy",
    ],
  ],
  ["Cache", ["cache-control", "etag", "expires", "age", "vary", "last-modified"]],
  ["Server", ["server", "x-powered-by"]],
];

export function renderTechnicalBody(data) {
  const parts = [];
  const section = (title) => {
    parts.push(`## ${title}`, "");
  };
  const push = (...lines) => parts.push(...lines);

  // 1. Fetch
  section("Fetch");
  if (data.redirectChain.length > 1) {
    push("Redirect chain:");
    let downgraded = false;
    data.redirectChain.forEach((hop, i) => {
      const status = hop.status ? `HTTP ${hop.status}` : "";
      push(`${i + 1}. ${status} ${hop.url}`.trim());
      const prev = data.redirectChain[i - 1];
      if (prev && prev.url.startsWith("https:") && hop.url.startsWith("http:")) downgraded = true;
    });
    if (downgraded) push("", "Note: the chain downgrades from https to http.");
  } else {
    const final = data.redirectChain[0];
    push(
      final && final.status
        ? `Fetched ${data.url} (HTTP ${final.status}, no redirects).`
        : `Fetched ${data.url}.`,
    );
  }
  if (data.htmlBytes) {
    push("", `HTML size: ${Math.round(data.htmlBytes / 1024)} KB (${data.htmlBytes} bytes).`);
  }
  push("");

  // 2. HTTP headers
  const headerLines = [];
  for (const [group, names] of HEADER_GROUPS) {
    const present = names
      .filter((name) => data.headers.has(name))
      .sort()
      .map((name) => `${name}: ${data.headers.get(name)}`);
    if (present.length) headerLines.push(`# ${group}`, ...present);
  }
  if (headerLines.length) {
    section("HTTP headers");
    push(fence(headerLines.join("\n"), "http"), "");
  }

  // 3. Meta tags
  const metaLines = [];
  if (data.htmlAttrs && (data.htmlAttrs.lang !== undefined || data.htmlAttrs.dir !== undefined)) {
    const langAttr = data.htmlAttrs.lang !== undefined ? ` lang="${encodeAttr(data.htmlAttrs.lang)}"` : "";
    const dirAttr = data.htmlAttrs.dir !== undefined ? ` dir="${encodeAttr(data.htmlAttrs.dir)}"` : "";
    metaLines.push(`<html${langAttr}${dirAttr}>`);
  }
  for (const title of data.titles) metaLines.push(`<title>${encodeAttr(title)}</title>`);
  for (const base of data.baseHrefs) metaLines.push(`<base href="${encodeAttr(base)}">`);
  for (const meta of data.metas) metaLines.push(metaTag(meta));
  for (const canonical of data.canonicals)
    metaLines.push(`<link rel="canonical" href="${encodeAttr(canonical.href)}">`);
  for (const icon of data.icons) {
    const sizes = icon.sizes !== undefined ? ` sizes="${encodeAttr(icon.sizes)}"` : "";
    const type = icon.type !== undefined ? ` type="${encodeAttr(icon.type)}"` : "";
    metaLines.push(`<link rel="${encodeAttr(icon.rel)}"${type}${sizes} href="${encodeAttr(icon.href)}">`);
  }
  for (const feed of data.feeds) {
    const title = feed.title !== undefined ? ` title="${encodeAttr(feed.title)}"` : "";
    metaLines.push(
      `<link rel="${encodeAttr(feed.rel)}" type="${encodeAttr(feed.type)}"${title} href="${encodeAttr(feed.href)}">`,
    );
  }
  if (metaLines.length) {
    const dupNote = [];
    if (data.titles.length > 1) dupNote.push(`${data.titles.length} title tags`);
    if (data.canonicals.length > 1) dupNote.push(`${data.canonicals.length} canonical links`);
    section("Meta tags");
    if (dupNote.length) push(`Duplicates present: ${dupNote.join(", ")}.`, "");
    push(fence(metaLines.join("\n"), "html"), "");
  }

  // 4. Headings
  if (data.headings.length) {
    section(`Headings (${data.headings.length})`);
    push(
      fence(
        data.headings.map((h) => `<h${h.level}>${encodeAttr(h.text)}</h${h.level}>`).join("\n"),
        "html",
      ),
      "",
    );
  }

  // 5. Hreflang
  if (data.hreflang.length) {
    section(`Hreflang (${data.hreflang.length})`);
    push(
      fence(
        data.hreflang
          .map(
            (hl) =>
              `<link rel="alternate" hreflang="${encodeAttr(hl.hreflang)}" href="${encodeAttr(hl.href)}">`,
          )
          .join("\n"),
        "html",
      ),
      "",
    );
  }

  // 6. Social
  if (data.socials.length) {
    section(`Social (${data.socials.length})`);
    push(fence(data.socials.map(metaTag).join("\n"), "html"), "");
  }

  // 7. Scripts
  if (data.scripts.head.length || data.scripts.bodyCount) {
    const shown = data.scripts.head.length;
    const suffix =
      data.scripts.headTotal > shown ? `, showing first ${shown} of ${data.scripts.headTotal}` : "";
    section(`Scripts (${data.scripts.headTotal} in head${suffix})`);
    if (shown) push(fence(data.scripts.head.map(scriptTag).join("\n"), "html"), "");
    if (data.scripts.bodyCount)
      push(`Plus ${data.scripts.bodyCount} script tag(s) in the body (not shown).`, "");
  }

  // 8. Structured data
  section("Structured data");
  if (!data.jsonLd.items.length) {
    push("JSON-LD: none found. AI crawlers get no schema.org data from this page as served.", "");
  } else {
    const shown = data.jsonLd.items.length;
    const suffix = data.jsonLd.total > shown ? ` (showing first ${shown} of ${data.jsonLd.total})` : "";
    push(`JSON-LD: ${data.jsonLd.total} block(s)${suffix}.`, "");
    for (const item of data.jsonLd.items) {
      if (item.valid && !item.oversize) {
        push(fence(`<script type="application/ld+json">${item.compact}</script>`, "html"), "");
      } else if (item.valid && item.oversize) {
        const s = item.summary;
        const label = [
          s.types.length ? `types: ${s.types.join(", ")}` : "",
          s.name ? `name: ${s.name}` : "",
          s.topKeys.length ? `keys: ${s.topKeys.join(", ")}` : "",
        ]
          .filter(Boolean)
          .join("; ");
        push(`- JSON-LD block of ${item.bytes} bytes (too large to inline). ${label}`, "");
      } else {
        const why = item.note ? ` (${item.note})` : "";
        push(`Invalid JSON-LD block of ${item.bytes} bytes${why}, excerpt:`, "");
        push(fence(item.excerpt), "");
      }
    }
  }

  // 9. Microdata and RDFa
  if (data.micro.itemscope || data.micro.itemtypes.length || data.micro.roles.length) {
    section("Microdata and RDFa (summary)");
    if (data.micro.itemscope) push(`- itemscope attributes: ${data.micro.itemscope}`);
    if (data.micro.itemtypes.length)
      push(`- itemtype values: ${data.micro.itemtypes.map(([v, n]) => `${v} (${n})`).join(", ")}`);
    if (data.micro.roles.length)
      push(`- role values: ${data.micro.roles.map(([v, n]) => `${v} (${n})`).join(", ")}`);
    push("");
  }

  // 10. Links
  if (data.links.items.length) {
    const shown = data.links.items.length;
    const suffix = data.links.total > shown ? `, showing first ${shown}` : "";
    section(
      `Links (${data.links.total} total: ${data.links.internalTotal} internal, ${data.links.externalTotal} external${suffix})`,
    );
    const renderLink = (link) => {
      const rel = link.rel ? ` rel="${encodeAttr(link.rel)}"` : "";
      return `<a href="${encodeAttr(link.href)}"${rel}>${encodeAttr(link.text)}</a>`;
    };
    const internal = data.links.items.filter((l) => l.internal);
    const external = data.links.items.filter((l) => !l.internal);
    if (internal.length) push("Internal:", fence(internal.map(renderLink).join("\n"), "html"), "");
    if (external.length) push("External:", fence(external.map(renderLink).join("\n"), "html"), "");
  }

  // 11. Images
  if (data.images.items.length) {
    const shown = data.images.items.length;
    const suffix = data.images.total > shown ? `, showing first ${shown}` : "";
    section(
      `Images (${data.images.total} total, ${data.images.missingAlt} without an alt attribute${suffix})`,
    );
    push(
      fence(
        data.images.items
          .map((img) => {
            const alt = img.alt === undefined ? "" : ` alt="${encodeAttr(img.alt)}"`;
            return `<img src="${encodeAttr(img.src)}"${alt}>`;
          })
          .join("\n"),
        "html",
      ),
      "",
    );
  }

  // 12. Robots directives, from the page and its response only
  section("Robots directives");
  const metaRobots = data.metas.filter(
    (m) => m.kind === "name" && (m.key || "").toLowerCase() === "robots",
  );
  push(
    metaRobots.length
      ? `Meta robots: ${metaRobots.map((m) => m.content || "").join(" | ")}`
      : "Meta robots: none.",
  );
  push(
    data.headers.has("x-robots-tag")
      ? `X-Robots-Tag header: ${data.headers.get("x-robots-tag")}`
      : "X-Robots-Tag header: none.",
  );
  push("");

  // 13. Content stats
  if (data.contentWordCount) {
    section("Content stats");
    push(`- extracted content: ${data.contentWordCount} words`, "");
  }

  if (data.notes.length) {
    section("Extraction notes");
    for (const note of data.notes) push(`- ${note}`);
    push("");
  }

  // Defense in depth: one final sweep, matching the content path's pattern.
  return san(parts.join("\n").trimEnd());
}

export function technicalTitle(pageTitle, url) {
  let host = "";
  try {
    host = new URL(url).hostname;
  } catch {
    host = "";
  }
  const subject = (pageTitle || host || url || "page").slice(0, 260);
  return `Technical snapshot: ${subject}`;
}

export function technicalDescription(url) {
  let host = "";
  try {
    host = new URL(url).hostname;
  } catch {
    host = String(url || "");
  }
  return `Meta tags, structured data, headers and robots directives as served for ${host}.`;
}
