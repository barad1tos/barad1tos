import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import profileWorker, { playback } from "./widget.mjs";

const base = "https://profile-lastfm.barad1tos.workers.dev";
const environment = { LASTFM_API_KEY: "test-only" };
const track = { artist: { "#text": "A & B" }, name: "<title> — Song" };
const start = Date.UTC(2026, 11, 27);
let nextStart = start;

function setup(context, result) {
  // Use one module for coverage and start each case after the previous cache entry expires.
  context.mock.timers.enable({ apis: ["Date"], now: nextStart });
  context.after(() => {
    nextStart = Date.now() + 31000;
  });
  const request = (path = "/dark.svg", method = "GET") =>
    profileWorker.fetch(new Request(base + path, { method }), environment);
  const api = context.mock.method(globalThis, "fetch", async (url, options) => {
    const endpoint = new URL(url);
    assert.equal(endpoint.origin, "https://ws.audioscrobbler.com");
    assert.equal(endpoint.searchParams.get("user"), "barad1toz");
    assert.equal(endpoint.searchParams.get("method"), "user.getrecenttracks");
    assert.match(options.headers["User-Agent"], /barad1tos/);
    assert.equal(options.redirect, "error");
    return result();
  });
  return { api, request };
}

function recent(item) {
  return Response.json({ recenttracks: { track: [item] } });
}

test("GitHub can select the layout and motion independently of the theme", async (context) => {
  const readme = readFileSync(new URL("../README.md", import.meta.url), "utf8");
  const sources = readme.split("\n").filter((line) => line.includes(base));
  // GitHub replaces color-scheme media queries, including their width and motion conditions.
  assert.equal(sources.length, 4);
  const { request } = setup(context, () => recent({ ...track, "@attr": { nowplaying: "true" } }));
  for (const source of sources) {
    assert.doesNotMatch(source, /prefers-color-scheme/);
    const path = source.split(base)[1].split('"')[0].replaceAll("&amp;", "&");
    const response = await request(path);
    assert.equal(response.status, 200);
    const svg = await response.text();
    assert.match(svg, /prefers-color-scheme: dark/);
    assert.equal(svg.includes("@keyframes"), !source.includes("prefers-reduced-motion"));
    assert.equal(svg.includes('width="340"'), source.includes("max-width: 640px"));
    assert.doesNotMatch(svg, /Last\.fm|ago|just now/);
  }
});

test("HEAD returns the SVG headers without a body or a Last.fm key", async () => {
  const response = await profileWorker.fetch(new Request(base + "/track.svg", { method: "HEAD" }), {});
  assert.equal(response.status, 200);
  assert.equal(response.body, null);
  assert.equal(response.headers.get("Content-Type"), "image/svg+xml; charset=utf-8");
  assert.equal(response.headers.get("X-Content-Type-Options"), "nosniff");
  assert.equal(response.headers.get("X-Playback-Status"), "unavailable");
});

test("titles replace XML-invalid characters while keeping valid supplementary text", async (context) => {
  const invalid = "\0\u{D800}\u{FFFE}\u{FFFF}";
  const { request } = setup(context, () => recent({ artist: { "#text": "A" }, name: "B" + invalid + "🎵&C" }));
  const svg = await (await request("/track.svg")).text();
  assert.match(svg, /A — B {4}🎵&amp;C/);
});

test("rejects unrelated requests without calling Last.fm", async (context) => {
  const { api, request } = setup(context, () => recent(track));
  assert.equal((await request("/")).status, 404);
  assert.equal((await request("/dark.svg", "POST")).status, 405);
  assert.equal(api.mock.callCount(), 0);
});

test("unavailable service never presents stale listening activity", async (context) => {
  const { api, request } = setup(context, () => {
    throw new Error("private upstream detail");
  });
  for (const response of [
    null,
    new Response("failure", { status: 503 }),
    new Response("invalid JSON"),
    Response.json({ error: 6 }),
    recent({ name: 123 }),
    recent(null),
  ]) {
    if (response) api.mock.mockImplementation(() => response);
    const result = await request();
    assert.match(result.headers.get("X-Playback-Status"), /^(network|http-503|invalid|empty)$/);
    const svg = await result.text();
    assert.match(svg, /View profile/);
    assert.doesNotMatch(svg, /Last\.fm|private upstream|test-only|Listening to|@keyframes/);
    context.mock.timers.tick(31000);
  }
  api.mock.mockImplementation(() => recent(track));
  assert.match(await (await request()).text(), /Last played/);
});

test("playback labels depend on the API flag and scrobble timestamp", () => {
  /** @type {[number, string][]} */
  const ages = [
    [0, "just now"],
    [60, "1 min ago"],
    [3600, "1 h ago"],
    [86400, "1 d ago"],
  ];
  for (const [seconds, age] of ages) {
    const state = playback({ ...track, date: { uts: String(start / 1000 - seconds) } }, start);
    assert.equal(state.age, age);
    assert.equal(state.live, false);
  }
  assert.equal(playback({ ...track, "@attr": { nowplaying: "false" } }, start).live, false);
  assert.equal(playback({ ...track, artist: {} }, start).label, "Music");
});

test("only current music animates, across themes and a cache refresh", async (context) => {
  const { api, request } = setup(context, () => recent({ ...track, "@attr": { nowplaying: "true" } }));
  const response = await request();
  assert.match(response.headers.get("Content-Type"), /image\/svg\+xml/);
  assert.match(response.headers.get("Cache-Control"), /no-cache/);
  const svg = await response.text();
  assert.match(svg, /Listening to<\/tspan><tspan x="182"/);
  assert.match(svg, /<tspan x="182">A &amp; B — &lt;title&gt; — Song/);
  assert.match(svg, /@keyframes/);
  assert.match(svg, /prefers-reduced-motion/);
  assert.doesNotMatch(svg, /test-only|<title> — Song/);
  assert.notEqual(await (await request("/light.svg")).text(), svg);
  const reduced = await (await request("/dark.svg?motion=off")).text();
  assert.match(reduced, /Listening to<\/tspan><tspan x="182"/);
  assert.doesNotMatch(reduced, /@keyframes/);
  const compact = await (await request("/dark.svg?compact=1&motion=off")).text();
  assert.match(compact, /viewBox="0 0 340 50"/);
  assert.match(compact, /<tspan x="30" dy="18"[^>]*>A &amp; B — &lt;title&gt; — Song<\/tspan>/);
  assert.doesNotMatch(compact, /@keyframes/);
  assert.equal(api.mock.callCount(), 1);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, date: { uts: String(Date.now() / 1000 - 900) } }));
  const previous = await (await request()).text();
  assert.equal(api.mock.callCount(), 2);
  assert.match(previous, /Last played/);
  assert.match(previous, /x="42" y="21"><tspan font-weight="bold">Last played/);
  assert.match(
    previous,
    /Last played<\/tspan><tspan x="182"[^>]*>A &amp; B — &lt;title&gt; — Song<\/tspan><tspan dx="46"[^>]*>15 min ago<\/tspan>/,
  );
  assert.doesNotMatch(previous, /Last\.fm/);
  const compactPrevious = await (await request("/light.svg?compact=1")).text();
  assert.match(compactPrevious, /viewBox="0 0 340 50"/);
  assert.match(compactPrevious, /x="30" y="21"><tspan font-weight="bold" textLength="71\.53"[^>]*>Last played/);
  assert.match(
    compactPrevious,
    /Last played<\/tspan><tspan x="30" dy="18"[^>]*>A &amp; B — &lt;title&gt; — Song<\/tspan><tspan dx="46"[^>]*>15 min ago<\/tspan>/,
  );
  assert.doesNotMatch(compactPrevious, /Last\.fm/);
  assert.doesNotMatch(previous, /@keyframes|Listening to/);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, name: "雪".repeat(250) + "\u0000" }));
  const long = await (await request()).text();
  assert.ok(long.includes("雪".repeat(250)));
  assert.ok(!long.includes("\0"));
  assert.ok(!long.includes("…"));
  const compactLong = await (await request("/dark.svg?compact=1")).text();
  assert.equal(compactLong.match(/雪/g)?.length, 250);
  assert.ok(!compactLong.includes("\0"));
  assert.ok(!compactLong.includes("…"));
});

test("short tracks line up with the desktop stack and leave a 46 px gap before the time", async (context) => {
  const { request } = setup(context, () =>
    recent({
      artist: { "#text": "ТНМК" },
      name: "Гріх",
      date: { uts: String(Date.now() / 1000 - 1620) },
    }),
  );
  const svg = await (await request("/track.svg")).text();
  assert.match(svg, /<tspan x="182">ТНМК — Гріх<\/tspan><tspan dx="46"[^>]*>27 min ago<\/tspan>/);
});

test("short mobile tracks stay inline with 46 px gaps", async (context) => {
  const item = { artist: { "#text": "ТНМК" }, name: "Гріх", "@attr": { nowplaying: "true" } };
  const { request } = setup(context, () => recent(item));
  for (const live of [true, false]) {
    item["@attr"].nowplaying = String(live);
    item.date = { uts: String(Date.now() / 1000 - 900) };
    const svg = await (await request("/track.svg?compact=1")).text();
    assert.match(svg, /viewBox="0 0 340 32"/);
    assert.match(svg, /<tspan dx="46"[^>]*>ТНМК — Гріх<\/tspan>/);
    assert.equal(svg.match(/dx="46"/g).length, live ? 1 : 2);
    context.mock.timers.tick(31000);
  }
});

test("wide titles leave room for the timestamp at both sizes", async (context) => {
  let item;
  const { request } = setup(context, () => recent(item));
  /** @type {[string, string, string, number][]} */
  const titles = [
    ["W".repeat(12), "W".repeat(13), "/track.svg", 536],
    ["W".repeat(12), "W".repeat(13), "/track.svg?compact=1", 198],
    ["N".repeat(13), "N".repeat(14), "/track.svg", 536],
    ["HHHH", "OOOO", "/track.svg?compact=1", 84],
  ];
  for (const [artist, name, path, maxWidth] of titles) {
    item = { artist: { "#text": artist }, name, date: { uts: String(Date.now() / 1000 - 3540) } };
    const svg = await (await request(path)).text();
    const widths = [...svg.matchAll(/<tspan (?:x="182"|dx="46"|x="30" dy="18") textLength="(\d+)"/g)];
    assert.ok(widths.length && widths.every((match) => Number(match[1]) <= maxWidth), `${artist} on ${path}`);
    assert.match(svg, /<tspan dx="46"[^>]*textLength="[\d.]+"[^>]*>59 min ago<\/tspan>/);
    context.mock.timers.tick(31000);
  }
});

test("desktop keeps the full title on one line and mobile wraps at word boundaries", async (context) => {
  const artist = "діти інженерів";
  const name = "ТЕЦ (feat. Andrii Bar and Friends) — Live Session";
  const title = artist + " — " + name;
  const item = { artist: { "#text": artist }, name };
  const { request } = setup(context, () => recent(item));
  for (const live of [true, false]) {
    item["@attr"] = { nowplaying: String(live) };
    item.date = { uts: String(Date.now() / 1000 - 3540) };
    const desktop = await (await request("/track.svg")).text();
    assert.match(desktop, /height="32"/);
    assert.ok(desktop.includes(">" + title + "</tspan>"));
    assert.match(desktop, /<tspan x="182"/);
    assert.doesNotMatch(desktop, /…| dy=/);
    const mobile = await (await request("/track.svg?compact=1")).text();
    const rows = [...mobile.matchAll(/<tspan x="30" dy="18"[^>]*>([^<]*)<\/tspan>/g)];
    assert.ok(rows.length > 1);
    assert.equal(rows.map((row) => row[1]).join(""), title);
    assert.ok(rows.slice(0, -1).every((row) => row[1].endsWith(" ")));
    assert.ok(mobile.includes('viewBox="0 0 340 ' + (32 + 18 * rows.length) + '"'));
    for (const svg of [desktop, mobile]) {
      assert.equal(svg.includes("@keyframes"), live);
      assert.equal(/<tspan dx="46"[^>]*>59 min ago<\/tspan>/.test(svg), !live);
    }
    context.mock.timers.tick(31000);
  }
});

test("compact rows keep graphemes intact and escape user text", async (context) => {
  const unit = "👩🏽‍💻e\u0301";
  const name = unit.repeat(40) + " <&>";
  const { request } = setup(context, () => recent({ artist: { "#text": "A" }, name }));
  const svg = await (await request("/track.svg?compact=1&motion=off")).text();
  assert.equal(svg.match(/👩🏽‍💻/gu)?.length, 40);
  assert.equal(svg.match(/e\u0301/gu)?.length, 40);
  assert.match(svg, /&lt;&amp;&gt;/);
  assert.doesNotMatch(svg, /…|@keyframes/);
});

test("a word filling the compact row leaves no blank line before the next word", async (context) => {
  const name = "a".repeat(41) + " " + "b".repeat(45);
  const item = { artist: { "#text": "A" }, name, "@attr": { nowplaying: "true" } };
  const { request } = setup(context, () => recent(item));
  const svg = await (await request("/track.svg?compact=1")).text();
  const rows = [...svg.matchAll(/<tspan x="30" dy="18"[^>]*>([^<]*)<\/tspan>/g)];
  assert.equal(rows.map((row) => row[1]).join(""), "A — " + name);
  assert.ok(rows.every((row) => row[1].trim()));
});
