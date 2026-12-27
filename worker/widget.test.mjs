import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import profileWorker, { playback } from "./widget.mjs";

const base = "https://profile-lastfm.barad1tos.workers.dev";
const environment = { LASTFM_API_KEY: "test-only" };
const track = { artist: { "#text": "A & B" }, name: "<title> — Song" };
const start = Date.UTC(2026, 11, 27);

async function setup(context, result) {
  const { default: worker } = await import(`./widget.mjs?case=${encodeURIComponent(context.name)}`);
  const request = (path = "/dark.svg", method = "GET") => worker.fetch(new Request(base + path, { method }), environment);
  context.mock.timers.enable({ apis: ["Date"], now: start });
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
  const sources = readme.split("\n").filter(line => line.includes(base));
  // GitHub replaces color-scheme media queries, including their width and motion conditions.
  assert.equal(sources.length, 4);
  const { request } = await setup(context, () => recent({ ...track, "@attr": { nowplaying: "true" } }));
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
  const { request } = await setup(context, () => recent({ artist: { "#text": "A" }, name: "B" + invalid + "🎵&C" }));
  const svg = await (await request("/track.svg")).text();
  assert.match(svg, /A — B {4}🎵&amp;C/);
});

test("rejects unrelated requests without calling Last.fm", async (context) => {
  const { api, request } = await setup(context, () => recent(track));
  assert.equal((await request("/")).status, 404);
  assert.equal((await request("/dark.svg", "POST")).status, 405);
  assert.equal(api.mock.callCount(), 0);
});

test("unavailable service never presents stale listening activity", async (context) => {
  const { api, request } = await setup(context, () => { throw new Error("private upstream detail"); });
  for (const response of [
    null, new Response("failure", { status: 503 }), new Response("invalid JSON"),
    Response.json({ error: 6 }), recent({ name: 123 }), recent(null),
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
  for (const [seconds, age] of [[0, "just now"], [60, "1 min ago"], [3600, "1 h ago"], [86400, "1 d ago"]]) {
    const state = playback({ ...track, date: { uts: String(start / 1000 - seconds) } }, start);
    assert.equal(state.age, age);
    assert.equal(state.live, false);
  }
  assert.equal(playback({ ...track, "@attr": { nowplaying: "false" } }, start).live, false);
  assert.equal(playback({ ...track, artist: {} }, start).label, "Music");
});

test("only current music animates, across themes and a cache refresh", async (context) => {
  const { api, request } = await setup(context, () => recent({ ...track, "@attr": { nowplaying: "true" } }));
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
  assert.match(compact, /viewBox="0 0 340 32"/);
  assert.match(compact, /<tspan dx="46"/);
  assert.equal(compact.match(/dx="46"/g).length, 1);
  assert.doesNotMatch(compact, /@keyframes/);
  assert.equal(api.mock.callCount(), 1);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, date: { uts: String(start / 1000 - 900) } }));
  const previous = await (await request()).text();
  assert.equal(api.mock.callCount(), 2);
  assert.match(previous, /Last played/);
  assert.match(previous, /x="42" y="21"><tspan font-weight="bold">Last played/);
  assert.match(previous, /Last played<\/tspan><tspan x="182"[^>]*>A &amp; B — &lt;title&gt; — Song<\/tspan><tspan dx="46"[^>]*>15 min ago<\/tspan>/);
  assert.doesNotMatch(previous, /Last\.fm/);
  const compactPrevious = await (await request("/light.svg?compact=1")).text();
  assert.match(compactPrevious, /viewBox="0 0 340 32"/);
  assert.match(compactPrevious, /x="30" y="21"><tspan font-weight="bold" textLength="71\.53"[^>]*>Last played/);
  assert.match(compactPrevious, /Last played<\/tspan><tspan dx="46"[^>]*>[^<]+<\/tspan><tspan dx="46"[^>]*>15 min ago<\/tspan>/);
  assert.doesNotMatch(compactPrevious, /Last\.fm/);
  assert.doesNotMatch(previous, /@keyframes|Listening to/);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, name: "雪".repeat(250) + "\u0000" }));
  const long = await (await request()).text();
  assert.match(long, /雪…/);
  assert.match(long, /viewBox="0 0 560 32"/);
  const compactLong = await (await request("/dark.svg?compact=1")).text();
  assert.match(compactLong, /textLength="146"[^>]*>[^<]*雪…/);
  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ artist: { "#text": "A" }, name: "雪".repeat(24) }));
  const wide = await (await request()).text();
  assert.match(wide, /textLength="274"[^>]*>A — 雪+…/);
  assert.doesNotMatch(long, /\u0000|雪{60}/);
});

test("short tracks line up with the desktop stack and leave a 46 px gap before the time", async (context) => {
  const { request } = await setup(context, () => recent({
    artist: { "#text": "ТНМК" }, name: "Гріх", date: { uts: String(start / 1000 - 1620) },
  }));
  const svg = await (await request("/track.svg")).text();
  assert.match(svg, /<tspan x="182">ТНМК — Гріх<\/tspan><tspan dx="46"[^>]*>27 min ago<\/tspan>/);
});

test("wide titles leave room for the timestamp at both sizes", async (context) => {
  let item;
  const { request } = await setup(context, () => recent(item));
  for (const [artist, name, path, maxWidth] of [
    ["W".repeat(12), "W".repeat(13), "/track.svg", 256],
    ["W".repeat(12), "W".repeat(13), "/track.svg?compact=1", 84],
    ["N".repeat(13), "N".repeat(14), "/track.svg", 256],
    ["HHHH", "OOOO", "/track.svg?compact=1", 84],
  ]) {
    item = { artist: { "#text": artist }, name, date: { uts: String(Date.now() / 1000 - 3540) } };
    const svg = await (await request(path)).text();
    const width = svg.match(/<tspan (?:x="182"|dx="46") textLength="(\d+)"/);
    assert.ok(width && Number(width[1]) <= maxWidth, `${artist} on ${path}`);
    assert.match(svg, /<tspan dx="46"[^>]*textLength="[\d.]+"[^>]*>59 min ago<\/tspan>/);
    context.mock.timers.tick(31000);
  }
});
