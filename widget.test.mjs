import assert from "node:assert/strict";
import test from "node:test";
import { playback } from "./widget.mjs";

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
    assert.doesNotMatch(svg, /private upstream|test-only|Listening to|@keyframes/);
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
  assert.equal(playback({ ...track, artist: {} }, start).label, "Last.fm");
});

test("only current music animates, across themes and a cache refresh", async (context) => {
  const { api, request } = await setup(context, () => recent({ ...track, "@attr": { nowplaying: "true" } }));
  const response = await request();
  assert.match(response.headers.get("Content-Type"), /image\/svg\+xml/);
  assert.match(response.headers.get("Cache-Control"), /no-cache/);
  const svg = await response.text();
  assert.match(svg, /Listening to/);
  assert.match(svg, /A &amp; B — &lt;title&gt; — Song/);
  assert.match(svg, /@keyframes/);
  assert.match(svg, /prefers-reduced-motion/);
  assert.doesNotMatch(svg, /test-only|<title> — Song/);
  assert.notEqual(await (await request("/light.svg")).text(), svg);
  const reduced = await (await request("/dark.svg?motion=off")).text();
  assert.match(reduced, /Listening to/);
  assert.doesNotMatch(reduced, /@keyframes/);
  const compact = await (await request("/dark.svg?compact=1&motion=off")).text();
  assert.match(compact, /viewBox="0 0 390 32"/);
  assert.match(compact, /x="111" y="0"/);
  assert.doesNotMatch(compact, /@keyframes/);
  assert.equal(api.mock.callCount(), 1);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, date: { uts: String(start / 1000 - 900) } }));
  const previous = await (await request()).text();
  assert.equal(api.mock.callCount(), 2);
  assert.match(previous, /Last played/);
  assert.match(previous, /x="140" y="40"[^>]*>15 min ago<\/text>/);
  const compactPrevious = await (await request("/light.svg?compact=1")).text();
  assert.match(compactPrevious, /viewBox="0 0 390 48"/);
  assert.match(compactPrevious, /x="111" y="40"[^>]*>15 min ago<\/text>/);
  assert.match(compactPrevious, /y="21"[^>]*>Last.fm<\/text>/);
  assert.match(compactPrevious, /Last played/);
  assert.doesNotMatch(previous, /@keyframes|Listening to/);

  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ ...track, name: "雪".repeat(250) + "\u0000" }));
  const long = await (await request()).text();
  assert.match(long, /雪…/);
  assert.match(long, /viewBox="0 0 560 32"/);
  const compactLong = await (await request("/dark.svg?compact=1")).text();
  assert.match(compactLong, /textLength="220"[^>]*>[^<]*雪…/);
  context.mock.timers.tick(31000);
  api.mock.mockImplementation(() => recent({ artist: { "#text": "A" }, name: "雪".repeat(24) }));
  const wide = await (await request()).text();
  assert.match(wide, /textLength="274"[^>]*>A — 雪+…/);
  assert.doesNotMatch(long, /\u0000|雪{60}/);
});
