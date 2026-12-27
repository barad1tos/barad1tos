// Share only resolved public metadata. Pending requests belong to their own Worker context.
let cachedResult;
let refreshAt = 0;

async function recentTrack(apiKey) {
  if (Date.now() < refreshAt) return cachedResult;
  const endpoint = new URL("https://ws.audioscrobbler.com/2.0/");
  endpoint.search = new URLSearchParams({
    method: "user.getrecenttracks",
    user: "barad1toz",
    limit: "1",
    format: "json",
    api_key: apiKey,
  }).toString();
  try {
    const response = await fetch(endpoint, {
      signal: AbortSignal.timeout(4000),
      redirect: "error",
      headers: { "User-Agent": "GitHubProfile/1.0 (+https://github.com/barad1tos)" },
    });
    const data = response.ok ? await response.json() : null;
    const track = data?.recenttracks?.track?.[0];
    const status = response.ok ? (track ? "ok" : "empty") : "http-" + response.status;
    cachedResult = { track, status };
  } catch (error) {
    // Fetch errors can include the API key in the request URL.
    cachedResult = { status: error instanceof SyntaxError ? "invalid" : "network" };
  }
  refreshAt = Date.now() + 30000;
  return cachedResult;
}

function elapsed(timestamp, now) {
  const seconds = Number(timestamp);
  if (!Number.isSafeInteger(seconds) || seconds <= 0) return "";
  const minutes = Math.floor((now / 1000 - seconds) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return minutes + " min ago";
  if (minutes < 1440) return Math.floor(minutes / 60) + " h ago";
  return Math.floor(minutes / 1440) + " d ago";
}

export function playback(track, now) {
  const artist = track?.artist?.["#text"];
  const song = track?.name;
  if (typeof artist !== "string" || !artist.trim() || typeof song !== "string" || !song.trim()) {
    return { available: false, live: false, label: "Music", title: "View profile", age: "" };
  }
  const live = track["@attr"]?.nowplaying === "true";
  return {
    available: true,
    live,
    label: live ? "Listening to" : "Last played",
    title: artist.trim() + " — " + song.trim(),
    age: live ? "" : elapsed(track.date?.uts, now),
  };
}

function textLength(pixels) {
  return ` textLength="${pixels}" lengthAdjust="spacingAndGlyphs"`;
}

function titleText(title, compact, hasTime) {
  const position = compact ? 'dx="46"' : 'x="182"';
  const limit = compact ? (hasTime ? 16 : 21) : 39;
  // Leave room for the 46 px gap and the widest elapsed time, including fallback fonts.
  const maxWidth = compact ? (hasTime ? 84 : 146) : (hasTime ? 256 : 274);
  let units = 0;
  let short = "";
  const sanitized = title.replace(/[\p{Cc}\p{Cs}\u{FFFE}\u{FFFF}]/gu, " ");
  for (const character of sanitized) {
    const wide = character.codePointAt(0) >= 0x2e80 || /[MWmw@%ЖШЩЮФЫжшщюфы]/u.test(character);
    units += wide ? 2 : 1;
    if (units > limit) {
      short += "…";
      break;
    }
    short += character;
  }
  // Budget a full em per unit before a timestamp. Only constrain titles that may overflow.
  const emWidth = units * (compact ? 13 : 15);
  const needsFit = hasTime ? emWidth > maxWidth : units > (compact ? 17 : 30);
  const width = hasTime ? Math.min(maxWidth, Math.round(emWidth * 0.55)) : maxWidth;
  const fit = needsFit ? textLength(width) : "";
  const escaped = short.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  return `<tspan ${position}${fit}>${escaped}</tspan>`;
}

function widget({ label, title, age }, { theme, animate, compact }) {
  const width = compact ? 340 : 560;
  const track = titleText(title, compact, Boolean(age));
  // Reserve the Arial widths of “Last played” and “59 min ago” even with wider fallback fonts.
  const labelFit = compact && age ? textLength(71.53) : "";
  const timeFit = age.length >= 10 ? textLength(compact ? 54.44 : 64.33) : "";
  const timestamp = age ? `<tspan dx="46" opacity=".8" font-size="${compact ? 11 : 13}"${timeFit}>${age}</tspan>` : "";
  const dark = theme === "/dark.svg";
  const ink = dark ? "#e6edf3" : "#273445";
  const accent = dark ? "#ffbd54" : "#a65b00";
  const autoTheme = theme === "/track.svg" ? `<style>
    @media (prefers-color-scheme: dark) {
      text { fill: #e6edf3 }
      rect { fill: #ffbd54 }
    }
  </style>` : "";
  const motion = animate ? `<style>
    @keyframes pulse { from { transform: scaleY(.24) } to { transform: scaleY(1) } }
    @media (prefers-reduced-motion: no-preference) {
      rect { transform-origin: 0 24px; animation: pulse .53s ease-in-out infinite alternate }
      rect:nth-child(2n) { animation-duration: .34s; animation-delay: -.4s }
      rect:nth-child(3n) { animation-duration: .61s; animation-delay: -.2s }
    }
  </style>` : "";
  const bars = [8, 14, 19, 12, 16].map((barHeight, index) =>
    `<rect x="${index * 4 + 3}" y="${24 - barHeight}" width="2.5" height="${barHeight}" rx="1"/>`
  ).join("");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="32" viewBox="0 0 ${width} 32">
    ${autoTheme}
    ${motion}
    <g fill="${accent}">${bars}</g>
    <g font-family="Arial, sans-serif" font-size="${compact ? 13 : 15}" fill="${ink}">
      <text x="${compact ? 30 : 42}" y="21"><tspan font-weight="bold"${labelFit}>${label}</tspan>${track}${timestamp}</text>
    </g>
  </svg>`;
}

export default {
  async fetch(request, env) {
    const { pathname, searchParams } = new URL(request.url);
    if (!["/track.svg", "/dark.svg", "/light.svg"].includes(pathname)) return new Response(null, { status: 404 });
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response(null, { status: 405, headers: { Allow: "GET, HEAD" } });
    }
    const { track, status } = env.LASTFM_API_KEY
      ? await recentTrack(env.LASTFM_API_KEY)
      : { status: "unavailable" };
    const state = playback(track, Date.now());
    const display = {
      theme: pathname,
      animate: state.live && searchParams.get("motion") !== "off",
      compact: searchParams.get("compact") === "1",
    };
    return new Response(request.method === "HEAD" ? null : widget(state, display), {
      headers: {
        "Content-Type": "image/svg+xml; charset=utf-8",
        "X-Playback-Status": status === "ok" && !state.available ? "invalid" : status,
        "Cache-Control": "no-cache",
        "X-Content-Type-Options": "nosniff",
      },
    });
  },
};
