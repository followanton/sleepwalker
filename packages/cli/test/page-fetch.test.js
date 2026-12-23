import assert from "node:assert/strict";
import { once } from "node:events";
import http from "node:http";
import { test } from "node:test";
import zlib from "node:zlib";

import { MAX_PAGE_BYTES, fetchPage, isPrivateAddress } from "../src/page-fetch.js";

const PUBLIC = "203.0.113.10";

// A name server and a web, both made up. `hosts` maps a name to its addresses
// and `pages` maps an address to the place it redirects to, or to true.
function fakeWeb({ hosts = {}, pages = {} }) {
  const requested = [];
  return {
    requested,
    lookup: async (host) => {
      if (!hosts[host]) throw Object.assign(new Error(`getaddrinfo ENOTFOUND ${host}`), { code: "ENOTFOUND" });
      return hosts[host].map((address) => ({ address }));
    },
    fetchImpl: async (url) => {
      requested.push(url);
      const location = typeof pages[url] === "string" ? pages[url] : undefined;
      return new Response("<p>page</p>", { status: location ? 302 : 200, headers: location ? { location } : {} });
    },
  };
}

// Starts a server on this machine that stops with the test.
async function startServer(t, handler) {
  const server = http.createServer(handler).listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    server.closeAllConnections();
    server.close();
  });
  return server.address().port;
}

test("isPrivateAddress knows the addresses that are not on the internet", () => {
  for (const address of [
    "0.0.0.0", "10.1.2.3", "100.64.0.1", "127.0.0.1", "127.255.255.254", "168.63.129.16", "169.254.169.254",
    "172.16.0.1", "172.31.255.255", "192.168.1.1", "198.18.0.1", "224.0.0.1", "255.255.255.255",
    "::", "::1", "fc00::1", "fd12:3456::1", "fe80::1", "fec0::1", "ff02::1", "fd00:ec2::254",
    // IPv4 addresses inside IPv6 ones.
    "::ffff:127.0.0.1", "::ffff:7f00:1", "::ffff:169.254.169.254", "::127.0.0.1", "64:ff9b::10.0.0.1",
    "64:ff9b::a9fe:a9fe", "64:ff9b:1::1", "2002:7f00:1::1",
  ]) {
    assert.equal(isPrivateAddress(address), true, address);
  }
  for (const address of [
    PUBLIC, "1.1.1.1", "9.255.255.255", "11.0.0.0", "100.63.255.255", "100.128.0.0", "126.255.255.255",
    "168.63.129.17", "172.15.255.255", "172.32.0.0", "192.167.255.255", "192.169.0.0", "223.255.255.255",
    "2606:4700:4700::1111", "2a00:1450::1", "::ffff:1.1.1.1", "64:ff9b::1.1.1.1", "", undefined, "localhost",
  ]) {
    assert.equal(isPrivateAddress(address), false, String(address));
  }
});

test("a public page cannot redirect the export to a private address", async () => {
  for (const target of [
    "http://127.0.0.1:8000/admin", "http://localhost:8000/", "http://LOCALHOST./", "http://[::1]:8000/",
    "http://169.254.169.254/latest/meta-data/", "http://192.168.1.1/", "//10.0.0.5/x", "http://0/",
    // Other ways to write 127.0.0.1 and 10.0.0.1.
    "http://2130706433/", "http://0x7f.1/", "http://127.1/", "http://[::ffff:127.0.0.1]/", "http://[64:ff9b::10.0.0.1]/",
    // Names that lead to one, also next to a public address.
    "http://intranet.example/", "http://mixed.example/",
  ]) {
    const web = fakeWeb({
      hosts: {
        "public.example": [PUBLIC],
        "localhost": ["127.0.0.1", "::1"],
        "localhost.": ["127.0.0.1"],
        "intranet.example": ["10.0.0.7"],
        "mixed.example": [PUBLIC, "192.168.0.7"],
      },
      pages: { "https://public.example/": target },
    });
    await assert.rejects(
      fetchPage("https://public.example/", web),
      /^Error: Could not fetch https:\/\/public\.example\/: it redirects to http.+ on a private address \([0-9a-f.:]+\)\./,
      target,
    );
    assert.deepEqual(web.requested, ["https://public.example/"], target);
  }
});

test("every stop of a redirect chain is checked", async () => {
  const web = fakeWeb({
    hosts: { "a.example": [PUBLIC], "b.example": [PUBLIC] },
    pages: { "http://a.example/": "https://a.example/", "https://a.example/": "https://b.example/", "https://b.example/": "http://127.0.0.1/" },
  });
  await assert.rejects(fetchPage("http://a.example/", web), /private address \(127\.0\.0\.1\)/);
  assert.equal(web.requested.length, 3);

  // Starting on this machine does not open it for a public page further on.
  const roundTrip = fakeWeb({
    hosts: { "a.example": [PUBLIC] },
    pages: { "http://127.0.0.1:4321/": "https://a.example/", "https://a.example/": "http://127.0.0.1:5432/" },
  });
  await assert.rejects(fetchPage("http://127.0.0.1:4321/", roundTrip), /private address \(127\.0\.0\.1\)/);
  assert.equal(roundTrip.requested.length, 2);
});

test("ordinary redirects still work, and one to an unknown host says why", async () => {
  const web = fakeWeb({
    hosts: { "a.example": [PUBLIC], "www.a.example": [PUBLIC, "2606:4700::1"] },
    pages: { "http://a.example/": "https://a.example/", "https://a.example/": "https://www.a.example/start" },
  });
  const page = await fetchPage("http://a.example/", web);
  assert.equal(page.url, "https://www.a.example/start");
  assert.equal(page.html, "<p>page</p>");
  assert.deepEqual(page.chain.map((stop) => stop.status), [302, 302, 200]);

  const gone = fakeWeb({ hosts: { "a.example": [PUBLIC] }, pages: { "https://a.example/": "https://gone.example/" } });
  await assert.rejects(
    fetchPage("https://a.example/", gone),
    /it redirects to https:\/\/gone\.example\/, and that host was not found \(ENOTFOUND\)/,
  );
});

test("a name server cannot pass a public page off as a private one", async () => {
  // The answer for the address that was typed is not trusted. Only a connection
  // that really went to a private address counts, and this one did not.
  const web = fakeWeb({
    hosts: { "public.example": ["127.0.0.1"] },
    pages: { "https://public.example/": "http://127.0.0.1:8000/" },
  });
  await assert.rejects(fetchPage("https://public.example/", web), /private address/);
});

test("a private address that was typed keeps working, with its redirects", async (t) => {
  const port = await startServer(t, (request, response) => {
    const next = { "/": `http://localhost:${port}/en`, "/en": "/en/", "/en/": `http://127.0.0.1:${port}/en/home` }[request.url];
    response.writeHead(next ? 302 : 200, next ? { location: next } : { "content-type": "text/html" });
    response.end("<p>dev server</p>");
  });
  for (const host of ["localhost", "127.0.0.1"]) {
    const page = await fetchPage(`http://${host}:${port}/`, { fetchImpl: fetch });
    assert.equal(page.url, `http://127.0.0.1:${port}/en/home`);
    assert.equal(page.html, "<p>dev server</p>");
    assert.equal(page.headers["content-type"], "text/html");
  }
});

test("the connection itself is checked too, not only the lookup before it", async (t) => {
  let hits = 0;
  const port = await startServer(t, (_request, response) => {
    hits += 1;
    response.end("private");
  });
  // This name server says "public" to the check. The request that follows gets
  // the real answer, 127.0.0.1.
  const target = `http://localhost:${port}/`;
  const web = fakeWeb({ hosts: { localhost: [PUBLIC] }, pages: { "https://public.example/": target } });
  const fetchImpl = (url, options) => (url === target ? fetch(url, options) : web.fetchImpl(url));
  await assert.rejects(
    fetchPage("https://public.example/", { fetchImpl, lookup: web.lookup }),
    /it redirects to http:\/\/localhost:\d+\/, which is on a private address/,
  );
  assert.equal(hits, 0);
  // Without a public page in front, the same address is fine.
  assert.equal((await fetchPage(target, { fetchImpl: fetch })).html, "private");
});

test("reading stops at the size limit, counted after unpacking", async (t) => {
  const zipped = zlib.gzipSync(Buffer.alloc(20_000_000, "a"));
  let endlessClosed;
  const closed = new Promise((resolve) => (endlessClosed = resolve));
  const port = await startServer(t, (request, response) => {
    if (request.url === "/exact") return response.end("a".repeat(MAX_PAGE_BYTES));
    if (request.url === "/umlauts") return response.end("ä".repeat(MAX_PAGE_BYTES));
    if (request.url === "/zipped") return response.writeHead(200, { "content-encoding": "gzip" }).end(zipped);
    const chunk = Buffer.alloc(65_536, "<p>x</p>");
    const write = () => {
      while (!response.destroyed && response.write(chunk));
    };
    response.on("drain", write).on("close", endlessClosed);
    return write();
  });
  const load = (name) => fetchPage(`http://127.0.0.1:${port}/${name}`, { fetchImpl: fetch });

  const exact = await load("exact");
  assert.equal(exact.html.length, MAX_PAGE_BYTES);
  assert.equal(exact.truncated, false);

  // Each umlaut has two bytes.
  const umlauts = await load("umlauts");
  assert.equal(umlauts.html, "ä".repeat(MAX_PAGE_BYTES / 2));
  assert.equal(umlauts.truncated, true);

  assert.ok(zipped.length < 25_000);
  const unpacked = await load("zipped");
  assert.equal(unpacked.html.length, MAX_PAGE_BYTES);
  assert.equal(unpacked.truncated, true);

  const endless = await load("endless");
  assert.equal(endless.html.length, MAX_PAGE_BYTES);
  assert.equal(endless.truncated, true);
  await closed;
});

test("one deadline covers lookups, waiting and a page that drips in", async (t) => {
  const port = await startServer(t, (request, response) => {
    if (request.url === "/silent") return;
    const timer = setInterval(() => response.write("<p>x</p>"), 10);
    response.on("close", () => clearInterval(timer));
  });
  for (const path of ["silent", "drip"]) {
    await assert.rejects(
      fetchPage(`http://127.0.0.1:${port}/${path}`, { fetchImpl: fetch, timeoutMs: 200 }),
      /Could not fetch http:\/\/127\.0\.0\.1:\d+\/\w+: timed out after 0\.2s/,
    );
  }
  const web = fakeWeb({ pages: { "https://a.example/": "https://b.example/" } });
  web.lookup = () => new Promise((resolve) => setTimeout(resolve, 1000));
  await assert.rejects(fetchPage("https://a.example/", { ...web, timeoutMs: 100 }), /timed out after 0\.1s/);
});

test("failures name the address and the reason", async (t) => {
  let closed = false;
  const port = await startServer(t, (_request, response) => {
    response.on("close", () => (closed = true));
    response.writeHead(404);
    response.write("never finished");
  });
  await assert.rejects(
    fetchPage(`http://127.0.0.1:${port}/x`, { fetchImpl: fetch }),
    /Could not fetch http:\/\/127\.0\.0\.1:\d+\/x: the server answered HTTP 404/,
  );
  while (!closed) await new Promise((resolve) => setTimeout(resolve, 5));

  await assert.rejects(fetchPage("example.com", { fetchImpl: fetch }), /Could not fetch example\.com: Invalid URL/);
  await assert.rejects(fetchPage("http://127.0.0.1:1/", { fetchImpl: fetch }), /Could not fetch http:\/\/127\.0\.0\.1:1\/: \S/);
});
