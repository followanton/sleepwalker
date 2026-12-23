// Fetches the one page that `okf export` reads.
//
// Neither the page nor its server can be trusted, so there are limits on time,
// on size and on where a redirect may lead.

import { subscribe, unsubscribe } from "node:diagnostics_channel";
import { lookup as dnsLookup } from "node:dns/promises";
import net from "node:net";

const MAX_REDIRECTS = 10;
const REDIRECT_STATUSES = new Set([301, 302, 303, 307, 308]);

// Counted after unpacking: a small compressed answer can hold gigabytes.
export const MAX_PAGE_BYTES = 5_000_000;

// Addresses that do not lead to the public internet.
const PRIVATE_ADDRESSES = new net.BlockList();
for (const [address, bits] of [
  ["0.0.0.0", 8], // this machine
  ["10.0.0.0", 8], // private network
  ["100.64.0.0", 10], // carrier network, also used by VPNs such as Tailscale
  ["127.0.0.0", 8], // loopback
  ["168.63.129.16", 32], // the host of an Azure machine
  ["169.254.0.0", 16], // link-local, also the metadata service of cloud servers
  ["172.16.0.0", 12], // private network
  ["192.0.0.0", 24], // reserved
  ["192.168.0.0", 16], // private network
  ["198.18.0.0", 15], // test networks
  ["224.0.0.0", 4], // multicast
  ["240.0.0.0", 4], // reserved and broadcast
]) {
  // A rule for an IPv4 range also covers ::ffff:127.0.0.1 and the like.
  PRIVATE_ADDRESSES.addSubnet(address, bits, "ipv4");
  // The same range behind a gateway that translates IPv6 to IPv4 (NAT64).
  PRIVATE_ADDRESSES.addSubnet(`64:ff9b::${address}`, 96 + bits, "ipv6");
}
for (const [address, bits] of [
  ["::", 96], // this machine and loopback
  ["64:ff9b:1::", 48], // NAT64 inside one network
  ["2001::", 32], // Teredo, an old tunnel that can wrap any IPv4 address
  ["2002::", 16], // 6to4, the same
  ["fc00::", 7], // private network
  ["fe80::", 10], // link-local
  ["fec0::", 10], // private network, old form
  ["ff00::", 8], // multicast
]) {
  PRIVATE_ADDRESSES.addSubnet(address, bits, "ipv6");
}

export function isPrivateAddress(address) {
  const version = net.isIP(address || "");
  return version !== 0 && PRIVATE_ADDRESSES.check(address, version === 4 ? "ipv4" : "ipv6");
}

function hostOf(url) {
  return new URL(url).hostname.replace(/^\[|\]$/g, "");
}

function refusedRedirect(url, address) {
  return new Error(
    `it redirects to ${url}, which is on a private address (${address}). If you want that page, export its address directly.`,
  );
}

async function refusePrivateHost(url, lookup) {
  const host = hostOf(url);
  let addresses = [host];
  if (!net.isIP(host)) {
    try {
      addresses = (await lookup(host, { all: true })).map(({ address }) => address);
    } catch (error) {
      throw new Error(`it redirects to ${url}, and that host was not found (${error.code || error.message})`);
    }
  }
  const address = addresses.find(isPrivateAddress);
  if (address) throw refusedRedirect(url, address);
}

// The address a response redirects to, or "". Only http and https are followed;
// anything else is reported as the last stop.
function redirectTarget(response, url) {
  const location = response.headers.get("location");
  if (!REDIRECT_STATUSES.has(response.status) || !location) return "";
  try {
    const target = new URL(location, url);
    return ["http:", "https:"].includes(target.protocol) ? target.href : "";
  } catch {
    return "";
  }
}

// Follows redirects by hand, to report the exact chain and to check each stop.
//
// Whoever types a private address wants that page, and it may lead to another
// private one. A page on the internet may not: it could make the export read
// the router, a local database or the metadata service of a cloud server.
async function followRedirects(url, { fetchImpl, lookup, requestHeaders, signal }) {
  const chain = [];
  let current = url;
  let onlyPrivateSoFar = true;

  // A name server can give one answer to a lookup and another to the request
  // that follows. So this also looks at the addresses that fetch really uses.
  let used;
  const onSocket = ({ socket }) => {
    socket.on("lookup", (_error, address, _family, host) => {
      // With a proxy, the connection goes to another host than the page.
      if (!address || host !== hostOf(current)) return;
      used.push(address);
      if (!onlyPrivateSoFar && isPrivateAddress(address)) socket.destroy(refusedRedirect(current, address));
    });
  };
  // A connection that is used again has no lookup to look at.
  const headers = { ...requestHeaders, connection: "close" };

  subscribe("net.client.socket", onSocket);
  try {
    while (chain.length <= MAX_REDIRECTS) {
      if (!onlyPrivateSoFar) await refusePrivateHost(current, lookup);
      used = [];
      const response = await fetchImpl(current, { redirect: "manual", headers, signal });
      chain.push({ url: response.url || current, status: response.status });
      const next = redirectTarget(response, current);
      if (!next) return { response, chain };
      // Frees the connection. Otherwise it stays open until the body is read.
      await response.body?.cancel().catch(() => {});
      if (net.isIP(hostOf(current))) used = [hostOf(current)];
      onlyPrivateSoFar &&= used.length > 0 && used.every(isPrivateAddress);
      current = next;
    }
  } finally {
    unsubscribe("net.client.socket", onSocket);
  }
  throw new Error(`more than ${MAX_REDIRECTS} redirects.`);
}

async function readBody(response) {
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body ?? []) {
    chunks.push(chunk);
    size += chunk.length;
    // Leaving the loop also ends the download.
    if (size > MAX_PAGE_BYTES) break;
  }
  const truncated = size > MAX_PAGE_BYTES;
  const bytes = Buffer.concat(chunks, Math.min(size, MAX_PAGE_BYTES));
  // As a stream, a character that was cut in half at the limit is left out.
  return { html: new TextDecoder().decode(bytes, { stream: truncated }), truncated };
}

// Returns { url, headers, chain, html, truncated }. `url` is the last stop and
// `chain` lists every stop as { url, status }.
export async function fetchPage(url, { fetchImpl, lookup = dnsLookup, requestHeaders, timeoutMs = 30_000 }) {
  // One deadline for everything: lookups, redirects and the page itself.
  const signal = AbortSignal.timeout(timeoutMs);
  const timeout = new Promise((_, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  });
  const load = async () => {
    const { response, chain } = await followRedirects(url, { fetchImpl, lookup, requestHeaders, signal });
    if (!response.ok) {
      await response.body?.cancel().catch(() => {});
      throw new Error(`the server answered HTTP ${response.status}`);
    }
    const headers = Object.fromEntries(response.headers);
    return { url: chain.at(-1).url, headers, chain, ...(await readBody(response)) };
  };
  try {
    return await Promise.race([load(), timeout]);
  } catch (error) {
    // fetch itself only says "fetch failed" and puts the reason in the cause.
    const reason = error.name === "TimeoutError"
      ? `timed out after ${timeoutMs / 1000}s`
      : error.cause?.message || error.cause?.code || error.message;
    throw new Error(`Could not fetch ${url}: ${reason}`);
  }
}
