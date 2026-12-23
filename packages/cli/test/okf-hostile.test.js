// Pages built to make the export hang, run out of memory or write far more than
// they contain. Each one goes through the real command in its own process: a
// pattern that runs for hours cannot be interrupted from inside.

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

import { MAX_PAGE_BYTES } from "../src/page-fetch.js";

const CLI = fileURLToPath(new URL("../bin/sleepwalker.js", import.meta.url));

// An export of a page at the size limit takes one or two seconds of processor
// time. The clock says less on a machine that runs other work, so it only ends
// an export that hangs.
const MAX_CPU_SECONDS = 10;
const GIVE_UP_MS = 60_000;
const MAX_BUNDLE_BYTES = 3 * MAX_PAGE_BYTES + 100_000;

function repeat(unit, bytes = MAX_PAGE_BYTES) {
  return unit.repeat(Math.floor(bytes / Buffer.byteLength(unit)));
}

const ARTICLE = `<section><h2>Plans &amp; prices</h2><p>It's <b>simple</b>: see <a href="/plans?from=a&amp;to=b"
  title="a > b">the <i>plans</i></a>.<br>Or <a href='https://other.example/x'>elsewhere</a>.</p>
  <ul class="list"><li>One</li><li>Two</li></ul><img src="/a.png" alt="A"><script>if (a < b) { c("</p>"); }</script>
  <table><tr><td>1</td><td>2</td></tr></table><!-- a note --></section>`;

const PAGES = {
  "a long ordinary page": `<html><head><title>T</title></head><body><main>${repeat(ARTICLE, MAX_PAGE_BYTES - 100)}</main></body></html>`,
  // Tags and comments that never end.
  "open angle brackets": repeat("<"),
  "links without an end": repeat("<a "),
  "links with one late end": `${repeat("<a ", MAX_PAGE_BYTES - 1)}>`,
  "open comments": repeat("<!--"),
  "open declarations": repeat("<!"),
  "open quotes": repeat('<a "'),
  "open attribute quotes": repeat('<a b="'),
  "mixed open quotes": repeat(`<a b='<a b="`),
  // Elements that never close.
  "open scripts": repeat("<script>"),
  "open navs": repeat("<nav>"),
  "open icons": repeat("<svg>"),
  "open titles": repeat("<title>"),
  "open headings": repeat("<h1>"),
  "open links": repeat('<a href="x">'),
  "open main regions": repeat("<main>"),
  "open hidden elements": repeat('<span class="sr-only">'),
  "open tab lists": repeat("<div role=tablist>"),
  "headings inside headings": `<h1><h2><h3><h4><h5><h6>${repeat("a<b>", MAX_PAGE_BYTES - 60)}</h6></h5></h4></h3></h2></h1>`,
  // Long runs inside one tag or one text.
  "spaces inside a tag": `<meta name=a ${" ".repeat(MAX_PAGE_BYTES - 20)}x>`,
  "wide spaces in a heading": `<h1>${repeat("\u2003", MAX_PAGE_BYTES - 20)}x</h1>`,
  "blank lines": repeat(" \n"),
  "bytes that are not text": Buffer.alloc(MAX_PAGE_BYTES, 0xff),
  // Many small things, all of them valid.
  "short links": repeat("<a href=/x>y</a>"),
  "links that lead nowhere": repeat('<a href="http://">x</a>'),
  "list items": repeat("<li>"),
  "deep structured data": `<script type="application/ld+json">${"[".repeat(2_400_000)}${"]".repeat(2_400_000)}</script>`,
  "broken structured data": repeat('<script type="application/ld+json">{</script>'),
};

let server;
let folder;

before(async () => {
  folder = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-okf-hostile-"));
  // Many copies of one small answer unpack to about 700 MB.
  const part = zlib.gzipSync(Buffer.alloc(10_000_000, "a"));
  const bomb = Buffer.concat(Array.from({ length: 70 }, () => part));
  server = http.createServer((request, response) => {
    const name = decodeURIComponent(request.url.slice(1).split("/")[0]);
    if (name === "bomb") return response.writeHead(200, { "content-encoding": "gzip" }).end(bomb);
    return response.writeHead(200, { "content-type": "text/html" }).end(PAGES[name]);
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
});

after(() => {
  server.closeAllConnections();
  server.close();
  fs.rmSync(folder, { recursive: true, force: true });
});

// Runs `okf export` for one page. Resolves to { payload, bytes, memory }, with
// the size of the bundle and the most memory the command used, in megabytes.
async function runExport(page, out) {
  const atExit = `process.on("exit", () => {
    const { maxRSS, userCPUTime, systemCPUTime } = process.resourceUsage();
    process.stderr.write(\`memory=\${maxRSS} cpu=\${userCPUTime + systemCPUTime}\`);
  })`;
  const url = `http://127.0.0.1:${server.address().port}/${page}`;
  const { error, stdout, stderr } = await new Promise((resolve) => {
    execFile(
      process.execPath,
      ["--import", `data:text/javascript,${encodeURIComponent(atExit)}`, CLI, "okf", "export", url, "--out", out, "--json"],
      {
        timeout: GIVE_UP_MS,
        killSignal: "SIGKILL",
        env: { PATH: process.env.PATH, HOME: folder, SLEEPWALKER_CONFIG_DIR: folder },
      },
      (error, stdout, stderr) => resolve({ error, stdout, stderr }),
    );
  });
  assert.equal(error?.killed, undefined, `still running after ${GIVE_UP_MS / 1000} s`);
  assert.ifError(error);
  const [, memory, cpu] = /memory=(\d+) cpu=(\d+)/.exec(stderr);
  assert.ok(cpu / 1e6 < MAX_CPU_SECONDS, `the command used ${cpu / 1e6} s of processor time`);
  const payload = JSON.parse(stdout);
  let bytes = 0;
  for (const file of payload.files) bytes += fs.statSync(path.join(out, file)).size;
  return { payload, bytes, memory: memory / 1024 };
}

test("a page of any shape is exported in time and stays in proportion", { concurrency: 4 }, async (t) => {
  await Promise.all(Object.keys(PAGES).map((name, index) =>
    t.test(name, async () => {
      assert.ok(Buffer.byteLength(PAGES[name]) > MAX_PAGE_BYTES * 0.95, "the page is not at the size limit");
      const { payload, bytes } = await runExport(encodeURIComponent(name), path.join(folder, String(index)));
      assert.equal(payload.concepts, 2);
      assert.ok(bytes < MAX_BUNDLE_BYTES, `the bundle has ${bytes} bytes`);
    })));
});

test("short links on a page with a long address do not multiply the export", async () => {
  const { payload, bytes } = await runExport(`short links/${"long".repeat(450)}`, path.join(folder, "long-address"));
  assert.ok(bytes < 6_000_000, `the bundle has ${bytes} bytes`);
  assert.ok(payload.notes.some((note) => /content was cut at 5000000 characters/.test(note)));
});

test("a compressed answer is not unpacked beyond the limit", async () => {
  const { payload, memory } = await runExport("bomb", path.join(folder, "bomb"));
  assert.ok(payload.notes.some((note) => /page exceeded 5000000 bytes/.test(note)));
  assert.ok(memory < 400, `the command used ${Math.round(memory)} MB of memory`);
});
