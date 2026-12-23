// HTML scanning for `okf export`: tags, attributes, elements and entities.
//
// The exporter reads pages it cannot trust. A pattern such as
// <nav>[\s\S]*?</nav> searches the rest of the page again from every <nav>, so
// a small page that never closes its tags can keep the CLI busy for hours.
// Everything here walks the page once, from left to right, and the time it
// takes grows in line with the size of the page. Keep it that way: no pattern
// that looks for the end of something from every place where it can start.

import { sanitizeTerminalText } from "./theme.js";

// The name of a comment, and of an element that dropElements took out.
export const GAP = "#gap";

// The tags the exporter acts on. Any other tag gets an empty name: it is not
// part of the text, and nothing else about it matters.
const TAG_NAMES = new Map(
  [
    "a", "article", "aside", "base", "blockquote", "body", "br", "button", "div", "footer", "form",
    "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "html", "iframe", "img", "li", "link", "main",
    "meta", "nav", "noscript", "ol", "p", "script", "section", "span", "style", "svg", "table",
    "template", "textarea", "title", "tr", "ul",
  ].map((name) => [name, name]),
);
const LONGEST_TAG_NAME = Math.max(...[...TAG_NAMES.keys()].map((name) => name.length));

// The attributes the exporter reads. parseAttrs skips all others, so a tag
// with a million attributes does not turn into a million objects.
const ATTRIBUTE_NAMES = new Set([
  "alt", "async", "charset", "class", "content", "crossorigin", "data-src", "defer", "dir", "href",
  "hreflang", "http-equiv", "integrity", "itemprop", "itemscope", "itemtype", "lang", "name", "nomodule",
  "property", "referrerpolicy", "rel", "role", "sizes", "src", "title", "type",
]);

// Elements that hold text only, so a "<" inside them does not start a tag.
const END_TAGS = {
  script: /<\/script(?=[\s/>])/gi,
  style: /<\/style(?=[\s/>])/gi,
  textarea: /<\/textarea(?=[\s/>])/gi,
  title: /<\/title(?=[\s/>])/gi,
};

const DOUBLE_QUOTE = 34;
const SINGLE_QUOTE = 39;
const SLASH = 47;
const EQUALS = 61;
const GREATER_THAN = 62;

function isSpace(code) {
  return code === 32 || (code >= 9 && code <= 13);
}

function isLetter(code) {
  return (code >= 97 && code <= 122) || (code >= 65 && code <= 90);
}

function endsTagName(code) {
  return isSpace(code) || code === SLASH || code === GREATER_THAN;
}

// Reads the attributes of a tag, from the end of its name, and returns the
// offset after its ">". A ">" inside a quoted value does not end the tag.
// Returns -1 when the text ends before the tag does. `visit` is optional and
// gets every name and value. The value is true for an attribute without one.
function readAttributes(text, from, visit) {
  let i = from;
  for (;;) {
    while (i < text.length && (isSpace(text.charCodeAt(i)) || text.charCodeAt(i) === SLASH)) i += 1;
    if (i >= text.length) return -1;
    if (text.charCodeAt(i) === GREATER_THAN) return i + 1;
    const nameStart = i;
    i += 1;
    while (i < text.length && text.charCodeAt(i) !== EQUALS && !endsTagName(text.charCodeAt(i))) i += 1;
    const nameEnd = i;
    while (i < text.length && isSpace(text.charCodeAt(i))) i += 1;
    if (text.charCodeAt(i) !== EQUALS) {
      if (visit) visit(text.slice(nameStart, nameEnd), true);
      continue;
    }
    i += 1;
    while (i < text.length && isSpace(text.charCodeAt(i))) i += 1;
    const quote = text.charCodeAt(i);
    let valueStart = i;
    let valueEnd;
    if (quote === DOUBLE_QUOTE || quote === SINGLE_QUOTE) {
      valueStart += 1;
      valueEnd = text.indexOf(quote === DOUBLE_QUOTE ? '"' : "'", valueStart);
      i = valueEnd + 1;
    } else {
      while (i < text.length && !isSpace(text.charCodeAt(i)) && text.charCodeAt(i) !== GREATER_THAN) i += 1;
      valueEnd = i;
    }
    if (visit) visit(text.slice(nameStart, nameEnd), text.slice(valueStart, valueEnd === -1 ? undefined : valueEnd));
    if (valueEnd === -1) return -1;
  }
}

// The offset after the comment that starts at `start`. Like in a browser,
// <!--> is a whole comment, and one that is never closed hides the rest.
function commentEnd(html, start) {
  if (html.startsWith("<!-->", start)) return start + 5;
  if (html.startsWith("<!--->", start)) return start + 6;
  const end = html.indexOf("-->", start + 4);
  return end === -1 ? html.length : end + 3;
}

// Lists the tags of a page in document order, as { name, closing, start, end }
// with offsets into `html`. Comments are gaps. What lies between two entries
// is text.
export function scanTags(html) {
  const tags = [];
  const withoutEndTag = new Set();
  // A quote that is never closed hides the end of its tag. After the first one
  // every tag simply ends at the next ">", which loses less of the page and
  // keeps a page full of such quotes from being read again for each of them.
  let ignoreQuotes = false;
  let i = html.indexOf("<");
  while (i !== -1) {
    const start = i;
    const next = html.charCodeAt(start + 1);
    const closing = next === SLASH;
    const nameStart = start + (closing ? 2 : 1);
    let name = "";
    let end;

    if (isLetter(html.charCodeAt(nameStart))) {
      let nameEnd = nameStart + 1;
      while (nameEnd < html.length && !endsTagName(html.charCodeAt(nameEnd))) nameEnd += 1;
      if (nameEnd - nameStart <= LONGEST_TAG_NAME) {
        name = TAG_NAMES.get(html.slice(nameStart, nameEnd).toLowerCase()) || "";
      }
      end = ignoreQuotes ? -1 : readAttributes(html, nameEnd);
      if (end === -1) {
        ignoreQuotes = true;
        end = html.indexOf(">", nameEnd) + 1;
      }
    } else if (html.startsWith("<!--", start)) {
      name = GAP;
      end = commentEnd(html, start);
    } else if (closing || next === 33 || next === 63) {
      // A doctype, <?xml ...?> or something like it.
      end = html.indexOf(">", start) + 1;
    } else {
      // A plain "<" in the text.
      i = html.indexOf("<", start + 1);
      continue;
    }

    if (!end) {
      // The page stops inside a tag, as a page that was cut short does.
      tags.push({ name: "", closing: false, start, end: html.length });
      return tags;
    }
    const tag = { name, closing, start, end };
    tags.push(tag);

    let from = end;
    const endTag = closing || withoutEndTag.has(name) ? undefined : END_TAGS[name];
    if (endTag) {
      endTag.lastIndex = end;
      const match = endTag.exec(html);
      if (match) {
        from = match.index;
      } else if (name === "script" || name === "style") {
        // Never closed: the rest of the page belongs to it.
        tag.end = html.length;
        return tags;
      } else {
        withoutEndTag.add(name);
      }
    }
    i = html.indexOf("<", from);
  }
  return tags;
}

// For every opening tag, the index of the next closing tag with the same name.
// -1 for all other entries and for tags that are never closed.
export function firstCloses(tags) {
  const closes = new Int32Array(tags.length).fill(-1);
  const next = new Map();
  for (let i = tags.length - 1; i >= 0; i -= 1) {
    const { name, closing } = tags[i];
    if (closing) next.set(name, i);
    else if (name && name !== GAP) closes[i] = next.get(name) ?? -1;
  }
  return closes;
}

// The same, but for the closing tag that really belongs to the opening one:
// elements with the same name inside it are counted.
export function balancedCloses(html, tags) {
  const closes = new Int32Array(tags.length).fill(-1);
  const open = new Map();
  for (let i = 0; i < tags.length; i += 1) {
    const { name, closing, end } = tags[i];
    if (!name || name === GAP) continue;
    if (!open.has(name)) open.set(name, []);
    if (!closing) {
      // <span/> has no content and no closing tag.
      if (html.charCodeAt(end - 2) !== SLASH) open.get(name).push(i);
    } else if (open.get(name).length) {
      closes[open.get(name).pop()] = i;
    }
  }
  return closes;
}

// Replaces each element that `drop` picks, with everything in it, by one gap.
// An element that is never closed stays: showing too much of a broken page is
// better than losing the rest of it.
export function dropElements(tags, closes, drop) {
  const kept = [];
  for (let i = 0; i < tags.length; i += 1) {
    const tag = tags[i];
    if (closes[i] === -1 || !drop(tag)) {
      kept.push(tag);
      continue;
    }
    i = closes[i];
    kept.push({ name: GAP, closing: false, start: tag.start, end: tags[i].end });
  }
  return kept;
}

// Calls `visit(open, close)` with the tag indexes of each element whose name is
// in `names`. An element inside another one of the same name is part of it.
export function eachElement(tags, closes, names, visit) {
  const covered = new Map();
  for (let i = 0; i < tags.length; i += 1) {
    const { name } = tags[i];
    if (closes[i] === -1 || !names.has(name) || i < (covered.get(name) ?? 0)) continue;
    covered.set(name, closes[i]);
    visit(i, closes[i]);
  }
}

// The text of an element, with `separator` in place of each tag inside it.
// Stops after the piece of text that goes past `enough` characters.
export function innerText(html, tags, open, close, { separator = "", enough = Infinity } = {}) {
  const parts = [];
  let size = 0;
  for (let i = open; i < close && size <= enough; i += 1) {
    if (i > open) parts.push(tags[i].name === GAP ? " " : separator);
    const text = html.slice(tags[i].end, tags[i + 1].start);
    parts.push(text);
    size += text.length + separator.length;
  }
  return parts.join("");
}

// The attributes of one tag that the exporter knows, as { name, value } with
// value true for an attribute without one. The first of two equal names wins.
export function parseAttrs(tag) {
  const text = tag.endsWith(">") ? tag.slice(0, -1) : tag;
  let nameEnd = 1;
  while (nameEnd < text.length && !endsTagName(text.charCodeAt(nameEnd))) nameEnd += 1;
  const attrs = [];
  readAttributes(text, nameEnd, (rawName, value) => {
    const name = rawName.toLowerCase();
    if (!ATTRIBUTE_NAMES.has(name) || hasAttr(attrs, name)) return;
    attrs.push({ name, value: value === true ? true : sanitizeTerminalText(decodeEntities(value)) });
  });
  return attrs;
}

export function attrValue(attrs, name) {
  const found = attrs.find((attr) => attr.name === name);
  if (!found) return undefined;
  return found.value === true ? "" : found.value;
}

export function hasAttr(attrs, name) {
  return attrs.some((attr) => attr.name === name);
}

const NAMED_ENTITIES = new Map(Object.entries({
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  mdash: "—",
  ndash: "–",
  hellip: "…",
  copy: "©",
  reg: "®",
  trade: "™",
  rsquo: "’",
  lsquo: "‘",
  ldquo: "“",
  rdquo: "”",
  rarr: "→",
  larr: "←",
  uarr: "↑",
  darr: "↓",
  harr: "↔",
  times: "×",
  divide: "÷",
  deg: "°",
  plusmn: "±",
  middot: "·",
  bull: "•",
  laquo: "«",
  raquo: "»",
  euro: "€",
  pound: "£",
  cent: "¢",
  yen: "¥",
  sect: "§",
}));

export function decodeEntities(input) {
  const text = String(input || "");
  if (!text.includes("&")) return text;
  return text.replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);/g, (match, body) => {
    if (body[0] === "#") {
      const code =
        body[1] === "x" || body[1] === "X"
          ? parseInt(body.slice(2), 16)
          : parseInt(body.slice(1), 10);
      if (Number.isFinite(code) && code > 0) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return match;
        }
      }
      return match;
    }
    return NAMED_ENTITIES.get(body) ?? NAMED_ENTITIES.get(body.toLowerCase()) ?? match;
  });
}

// Where a link leads, as a URL, or null when it does not lead to a page.
export function resolveLink(href, baseUrl) {
  const raw = (href || "").trim();
  if (!raw || raw.startsWith("#") || /^(javascript|mailto|tel):/i.test(raw)) return null;
  // Asking first is much faster than catching an error for every broken link.
  return URL.canParse(raw, baseUrl) ? new URL(raw, baseUrl) : null;
}
