#!/usr/bin/env python3
"""
Ashroxy profile README — visual edition (v5, design-system edition).

Viewers see only headings + generated SVG cards. No markdown tables,
no bullet walls, no hand-typed profile data. The only editable inputs:

  * profile.json         — narrative (learning/goals), extra socials, palette, quotes
  * scripts/template.md  — layout (headings + <img> tags only)

Every card shares one design system: 760px column, layered gradient +
radial glow + dot-grid background, soft shadows, consistent type scale.
All data is derived from live GitHub REST/GraphQL APIs at generation time.

Stack detection: languages from /languages byte counts; frameworks from
package.json / pubspec.yaml / requirements.txt / Cargo.toml / pom.xml /
build.gradle / go.mod in each repo's recursive tree; cloud/deploy from
firebase.json, vercel.json, netlify.toml, template.yaml, amplify.yml,
Dockerfile; focus areas from repo topics.

Stdlib only. Usage:
    GITHUB_TOKEN=... python3 scripts/update_readme.py [--check]
Exit: 0 ok/up-to-date, 1 --check found pending changes, 2 API failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

API_BASE = "https://api.github.com"
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "profile.json"
TEMPLATE_PATH = ROOT / "scripts" / "template.md"
README_PATH = ROOT / "README.md"
ASSETS = ROOT / "assets"

# ------------------------------------------------------------------ catalogs
# Lookup tables describe *tools* only — never this profile's data.
LANG_COLOR = {
    "TypeScript": "3178C6", "JavaScript": "F1E05A", "Python": "3572A5",
    "Java": "B07219", "Dart": "00ADD0", "HTML": "E34C26", "CSS": "563D7C",
    "Rust": "DE5E0D", "C++": "00599C", "C": "555555", "Go": "00ADD8",
    "Shell": "89E051", "Jupyter Notebook": "20BC56", "Kotlin": "A97BFF",
    "Swift": "F05138", "PHP": "4F5D95", "Ruby": "701409", "Vue": "41B883",
}
NPM_CATALOG: dict[str, tuple[str, str, str, str]] = {
    "react": ("React", "20232A", "react", "frameworks"),
    "react-dom": ("React", "20232A", "react", "frameworks"),
    "next": ("Next.js", "000000", "nextjs", "frameworks"),
    "vue": ("Vue.js", "41B883", "vue.js", "frameworks"),
    "@angular/core": ("Angular", "DD0031", "angular", "frameworks"),
    "@capacitor/core": ("Capacitor", "17AD97", "capacitor", "frameworks"),
    "vite": ("Vite", "646CFF", "vite", "tooling"),
    "tailwindcss": ("Tailwind CSS", "06B6D4", "tailwindcss", "tooling"),
    "typescript": ("TypeScript", "007ACC", "typescript", "languages"),
    "express": ("Express", "000000", "express", "frameworks"),
    "fastify": ("Fastify", "000000", "fastify", "frameworks"),
    "firebase": ("Firebase", "FFCA28", "firebase", "cloud"),
    "mongoose": ("Mongoose", "880000", "mongoose", "frameworks"),
    "@prisma/client": ("Prisma", "2D3748", "prisma", "frameworks"),
    "vitest": ("Vitest", "646CFF", "vitest", "tooling"),
    "jest": ("Jest", "C21312", "jest", "tooling"),
    "eslint": ("ESLint", "4B3263", "eslint", "tooling"),
    "sass": ("Sass", "CC6699", "sass", "tooling"),
    "three": ("Three.js", "000000", "threedotjs", "frameworks"),
    "@tensorflow/tfjs": ("TensorFlow.js", "FF6F00", "tensorflow", "frameworks"),
    "crypto-js": ("CryptoJS", "2563EB", "", "security"),
}
SECURITY_TOPICS = {"cryptography", "security", "privacy", "zero-knowledge",
                   "password-manager", "offline-first", "encryption",
                   "security-audit", "secure-by-design"}
EVENT_STYLE = {  # type -> (dot color, verb)
    "PushEvent": ("34D399", "Pushed to"), "CreateEvent": ("58A6FF", "Created"),
    "WatchEvent": ("F1E05A", "Starred"), "ForkEvent": ("FF7B72", "Forked"),
    "IssuesEvent": ("BC8CFF", "Updated an issue in"),
    "IssueCommentEvent": ("79C0FF", "Commented in"),
    "PullRequestEvent": ("A371F7", "Opened a pull request in"),
    "ReleaseEvent": ("39D353", "Released"), "PublicEvent": ("8B949E", "Made public"),
}
GROUP_TITLES = [
    ("languages", "Languages"), ("frameworks", "Frameworks & runtime"),
    ("tooling", "Build & tooling"), ("cloud", "Cloud & deployment"),
    ("security", "Security & privacy"),
]
TOPIC_LABEL = {"typescript": "TypeScript", "javascript": "JavaScript",
               "react": "React", "android": "Android", "capacitor": "Capacitor"}
GROUP_DOT = {"Languages": "F1E05A", "Frameworks & runtime": "58A6FF",
             "Build & tooling": "A371F7", "Cloud & deployment": "FF9900",
             "Security & privacy": "7C3AED", "Focus areas": "34D399"}
QUOTES: list[str] = []  # filled from profile.json in main()


def log(msg: str) -> None:
    print(f"[update-readme] {msg}", file=sys.stderr)


def api_get(path: str, token: str | None, raw: bool = False) -> object:
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        headers={
            "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
            "User-Agent": "ashroxy-profile-readme-generator-v5",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
            return data.decode("utf-8", "replace") if raw else json.loads(data)
    except urllib.error.HTTPError as exc:
        if raw:
            return None
        body = exc.read().decode("utf-8", "replace")[:240]
        raise SystemExit(f"GitHub API {path} -> HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        if raw:
            return None
        raise SystemExit(f"GitHub API {path} -> network error: {exc}") from exc


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def rel_time(value: str | None) -> str:
    dt = parse_dt(value)
    if not dt:
        return "recently"
    secs = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    if secs < 3600:
        return f"{max(1, secs // 60)}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    if secs < 86400 * 30:
        return f"{secs // 86400}d ago"
    return dt.strftime("%d %b %Y")


def age_days(value: str | None) -> int | None:
    dt = parse_dt(value)
    return (datetime.now(timezone.utc) - dt).days if dt else None


def repo_score(repo: dict) -> float:
    dt = parse_dt(repo.get("pushed_at")) or datetime.now(timezone.utc)
    days = max(0, (datetime.now(timezone.utc) - dt).days)
    return (max(0.0, 1 - days / 180) * 10 + repo.get("stargazers_count", 0) * 3
            + repo.get("forks_count", 0) * 2 + (2 if repo.get("description") else 0)
            + len(repo.get("topics") or []) * 0.5)


def original_repos(username: str, repos: list[dict], scratch: set[str]) -> list[dict]:
    return [r for r in repos if not r.get("fork") and not r.get("archived")
            and r["name"] != username and r["name"].lower() not in scratch]


def bio_lines(user: dict, config: dict) -> list[str]:
    raw = (user.get("bio") or "").replace("\r", "").strip()
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    return lines or [config.get("tagline_fallback", "")]


def config_quote(now: datetime) -> str:
    return QUOTES[now.timetuple().tm_yday % len(QUOTES)] if QUOTES else ""


def shield(label: str, color: str, logo: str = "", style: str = "flat-square") -> str:
    label = "".join(ch for ch in label if ord(ch) < 128).strip()  # shields: no emoji
    enc = urllib.parse.quote(label.replace("#", "sharp"), safe="-._~")
    params = f"style={style}"
    if logo:
        params += f"&logo={urllib.parse.quote(logo)}&logoColor=white"
    return f'<img src="https://img.shields.io/badge/{enc}-{color}?{params}" alt="{xml_escape(label)}" />'


# ---------------------------------------------------------------- stack scan
def detect_stack(username: str, repos: list[dict], token: str | None) -> dict:
    found: dict[str, dict[str, tuple[str, str, str, int]]] = defaultdict(dict)
    topics: Counter[str] = Counter()

    def add(group: str, label: str, color: str, logo: str = "") -> None:
        key = label.lower()
        if key in found[group]:
            found[group][key] = (*found[group][key][:3], found[group][key][3] + 1)
        else:
            found[group][key] = (label, color, logo, 1)

    for repo in repos:
        for topic in repo.get("topics") or []:
            topics[topic] += 1
        try:
            tree = api_get(f"/repos/{username}/{repo['name']}/git/trees/HEAD?recursive=1", token)
        except SystemExit:
            tree = None
        paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"] if isinstance(tree, dict) else []
        basenames = {p.rsplit("/", 1)[-1] for p in paths}
        if any(b.startswith("capacitor.config.") for b in basenames):
            add("frameworks", "Capacitor", "17AD97", "capacitor")
        if "template.yaml" in basenames:
            add("cloud", "AWS SAM", "FF9900", "amazon-aws")
        if "amplify.yml" in basenames:
            add("cloud", "AWS Amplify", "FF9900", "amazon-aws")
        if "firebase.json" in basenames:
            add("cloud", "Firebase", "FFCA28", "firebase")
        if "vercel.json" in basenames:
            add("cloud", "Vercel", "000000", "vercel")
        if "netlify.toml" in basenames:
            add("cloud", "Netlify", "000000", "netlify")
        if "Dockerfile" in basenames:
            add("cloud", "Docker", "2496ED", "docker")
        if any(p.startswith(".github/workflows/") for p in paths):
            add("tooling", "GitHub Actions", "2088FF", "githubactions")
        if "pubspec.yaml" in basenames:
            add("frameworks", "Flutter", "02569B", "flutter")
            add("languages", "Dart", "0175C2", "dart")
        if "Cargo.toml" in basenames:
            add("languages", "Rust", "DE5E0D", "rust")
        if "pom.xml" in basenames:
            add("languages", "Java", "ED8B00", "openjdk")
        if "go.mod" in basenames:
            add("languages", "Go", "00ADD8", "go")
        for path in [p for p in paths if p.rsplit("/", 1)[-1] in
                     ("package.json", "pubspec.yaml", "requirements.txt", "Cargo.toml")
                     or p.rsplit("/", 1)[-1].startswith("build.gradle")][:4]:
            text = api_get(f"/repos/{username}/{repo['name']}/contents/{urllib.parse.quote(path)}", token, raw=True)
            if not text:
                continue
            if path.endswith("package.json"):
                try:
                    pkg = json.loads(text)
                except json.JSONDecodeError:
                    continue
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                for dep in deps:
                    if dep.startswith("@capacitor/"):
                        add("frameworks", "Capacitor", "17AD97", "capacitor")
                    elif dep.startswith("@aws-sdk/"):
                        add("cloud", "AWS SDK", "232F3E", "amazon-aws")
                    elif dep in NPM_CATALOG:
                        label, color, logo, group = NPM_CATALOG[dep]
                        add(group, label, color, logo)
                    elif "crypto" in dep.lower() or "bcrypt" in dep.lower():
                        add("security", "Cryptography", "2563EB", "")
            elif path.endswith("pubspec.yaml") and "firebase_core" in text:
                add("cloud", "Firebase", "FFCA28", "firebase")
            elif path.endswith("requirements.txt"):
                low = text.lower()
                for marker, label, color, logo in [
                    ("flask", "Flask", "000000", "flask"),
                    ("django", "Django", "092E20", "django"),
                    ("fastapi", "FastAPI", "009688", "fastapi"),
                    ("torch", "PyTorch", "EE4C2C", "pytorch"),
                    ("tensorflow", "TensorFlow", "FF6F00", "tensorflow")]:
                    if marker in low:
                        add("frameworks", label, color, logo)
                add("languages", "Python", "3670A0", "python")
            elif path.endswith("Cargo.toml") and "tokio" in text:
                add("frameworks", "Tokio", "000000", "tokio")
    for topic in topics:
        if topic in SECURITY_TOPICS:
            add("security", topic.replace("-", " ").title(), "7C3AED", "")
    return {"stack": dict(found), "topics": topics}


# ------------------------------------------------------------ SVG design kit
CARD_W, PAD = 760, 34
BG, INK, MUTED, SOFT = "#0B1220", "#E6EDF3", "#9FB3D1", "#C9D6E8"


def _svg(inner: str, width: int = CARD_W, height: int = 200) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img">{inner}</svg>\n')


def _defs(pal: dict) -> str:
    return f"""
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{BG}"/><stop offset="55%" stop-color="#10233F"/><stop offset="100%" stop-color="#{pal['accent']}"/>
    </linearGradient>
    <radialGradient id="glowA" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#{pal['accent2']}" stop-opacity=".32"/><stop offset="100%" stop-color="#{pal['accent2']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="glowB" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#{pal['primary']}" stop-opacity=".45"/><stop offset="100%" stop-color="#{pal['primary']}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="dots" width="26" height="26" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1.4" fill="#FFFFFF" fill-opacity=".10"/>
    </pattern>
    <filter id="soft" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000000" flood-opacity=".45"/>
    </filter>
    <filter id="blur"><feGaussianBlur stdDeviation="34"/></filter>
  </defs>"""


def _card(pal: dict, width: int, height: int) -> str:
    """Layered card background: gradient + radial glows + dot grid + border."""
    return f"""
  {_defs(pal)}
  <rect width="{width}" height="{height}" rx="16" fill="url(#bg)"/>
  <ellipse cx="{width * 0.88}" cy="-30" rx="270" ry="170" fill="url(#glowA)" filter="url(#blur)"/>
  <ellipse cx="{width * 0.05}" cy="{height + 20}" rx="280" ry="150" fill="url(#glowB)" filter="url(#blur)"/>
  <rect width="{width}" height="{height}" rx="16" fill="url(#dots)"/>
  <rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="15" fill="none" stroke="#{pal['primary']}" stroke-opacity=".5"/>"""


def _est_width(text: str, font_size: int) -> float:
    # Conservative advance factor for sans/monospace in GitHub's SVG
    # renderer (DejaVu/Arial metrics run ~0.58-0.62em). Overestimating is
    # safe: chips grow, text never overflows its container.
    return len(text) * font_size * 0.62


def _fit(text: str, max_px: float, font_size: int) -> str:
    """Truncate with an ellipsis so estimated text width fits max_px."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if _est_width(text, font_size) <= max_px:
        return text
    keep = max(1, int((max_px - _est_width("…", font_size)) / _est_width("a", font_size)))
    return text[:keep].rstrip() + "…"


def _dot_color(color: str) -> tuple[str, str]:
    """Return (fill, stroke) for a chip dot. Near-black brand colors are
    invisible on the dark card, so dark dots become light with a ring."""
    try:
        r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return color, "none"
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
    return ("#C9D6E8", f"#{color}") if lum < 0.18 else (f"#{color}", "none")


def _chips(items: list, x: float, y: float, max_w: float, font: int = 13) -> tuple[str, float]:
    """Wrap pill chips (str or (label, color)) inside max_w. Returns (xml, next_y).

    Invariant: every chip rect and its text stay inside [x, x + max_w];
    labels that would overflow are truncated by measured width first.
    """
    out, cx, cy = [], x, y
    for item in items:
        label, color = item if isinstance(item, tuple) else (item, None)
        pad = 50 if color else 34
        if cx + _est_width(label, font) + pad > x + max_w:
            label = _fit(label, max(max_w - pad, 40), font)
        w = _est_width(label, font) + pad
        if cx + w > x + max_w and cx > x:
            cx, cy = x, cy + 36
            if w > max_w:  # single oversized chip: shrink once more to the row
                label = _fit(label, max(max_w - pad, 40), font)
                w = _est_width(label, font) + pad
        if color:
            fill, stroke = _dot_color(color)
            ring = f' stroke="{stroke}" stroke-width="1.5"' if stroke != "none" else ""
            dot = f'<circle cx="{cx + 15:.0f}" cy="{cy + 14:.0f}" r="4.5" fill="{fill}"{ring}/>'
            text_x = cx + w / 2 + 7
        else:
            dot, text_x = "", cx + w / 2
        out.append(f'<g><rect x="{cx:.0f}" y="{cy:.0f}" width="{w:.0f}" height="28" rx="14" fill="#FFFFFF12" stroke="#FFFFFF2E"/>'
                   f'{dot}<text x="{text_x:.0f}" y="{cy + 18:.0f}" fill="{INK}" font-size="{font}" text-anchor="middle">{xml_escape(label)}</text></g>')
        cx += w + 10
    return "\n".join(out), cy + 36


def _label(text: str, x: float, y: float, pal: dict, size: int = 12) -> str:
    return (f'<rect x="{x:.0f}" y="{y - size + 4:.0f}" width="5" height="{size - 2}" rx="2.5" fill="#{pal["accent2"]}"/>'
            f'<text x="{x + 14:.0f}" y="{y:.0f}" fill="#{pal["accent2"]}" font-family="monospace" '
            f'font-size="{size}" font-weight="700" letter-spacing="2">{xml_escape(text.upper())}</text>')


def _truncate(text: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= max_chars else text[:max_chars - 1].rstrip() + "…"


# ---------------------------------------------------------------------- hero
def render_hero(user: dict, config: dict, repos: list[dict], lang_totals: Counter) -> str:
    username, pal = config["username"], config["palette"]
    name = user.get("name") or username
    lines = bio_lines(user, config)
    top_lang = lang_totals.most_common(1)[0][0] if lang_totals else None
    typing_lines = lines + ([f"{top_lang} · {len(repos)} public repos"] if top_lang else [])
    typing = ("https://readme-typing-svg.demolab.com/?font=Fira+Code&weight=600&pause=1000"
              f"&color={pal['primary']}&center=true&width=640&lines="
              + ";".join(urllib.parse.quote(ln, safe="") for ln in typing_lines))
    badges = [f'<a href="https://github.com/{username}">{shield("GitHub", "181717", "github", "for-the-badge")}</a>']
    blog = (user.get("blog") or "").strip()
    if "linkedin.com" in blog:
        badges.append(f'<a href="{blog if blog.startswith("http") else "https://" + blog}">{shield("LinkedIn", "0A66C2", "linkedin", "for-the-badge")}</a>')
    if user.get("email"):
        badges.append(f'<a href="mailto:{user["email"]}">{shield("Email", "EA4335", "gmail", "for-the-badge")}</a>')
    for s in config.get("socials", []):
        badges.append(f'<a href="{s["url"]}">{shield(s["label"], s["color"], s.get("logo", ""), "for-the-badge")}</a>')
    return f"""<img width="100%" src="assets/hero.svg" alt="{xml_escape(name)} — generated profile banner" />

<div align="center">
<h1>Hi, I'm {xml_escape(name.split()[-1].title())} 👋</h1>
<img src="{typing}" alt="Typing introduction" />
<p>
  <a href="https://github.com/{username}"><img src="https://img.shields.io/github/followers/{username}?label=Followers&color={pal['primary']}&style=flat-square&logo=github" alt="Followers" /></a>
  <img src="https://komarev.com/ghpvc/?username={username}&label=Profile%20views&color={pal['accent']}&style=flat-square" alt="Profile views" />
  <img src="https://img.shields.io/github/last-commit/{username}/{username}?label=Profile%20updated&color={pal['primary']}&style=flat-square&logo=github&logoColor=white" alt="Profile last updated" />
</p>
<p>{' '.join(badges)}</p>
</div>"""


def render_hero_svg(user: dict, config: dict, repos: list[dict],
                    lang_totals: Counter) -> str:
    pal = config["palette"]
    name = xml_escape(_fit(user.get("name") or config["username"], 700, 48))
    lines = bio_lines(user, config)
    subtitle = xml_escape(_fit(lines[0], 760, 19)) if lines else ""
    top_lang = lang_totals.most_common(1)[0][0] if lang_totals else "—"
    total_stars = sum(r.get("stargazers_count", 0) for r in repos)
    joined_year = (user.get("created_at") or "")[:4]
    chips = [(f"{len(repos)}", "REPOS"), (str(total_stars), "TOTAL ★"),
             (top_lang, "TOP LANGUAGE"), (joined_year, "JOINED")]
    chip_xml = "\n".join(
        f'      <g><rect x="{70 + i * 225}" y="186" width="205" height="52" rx="26" fill="#ffffff" fill-opacity=".08" stroke="#ffffff" stroke-opacity=".2" filter="url(#soft)"/>'
        f'<text x="{172 + i * 225}" y="208" fill="#ffffff" font-size="17" font-weight="700" text-anchor="middle">{xml_escape(v)}</text>'
        f'<text x="{172 + i * 225}" y="227" fill="#9fb3d1" font-size="10" letter-spacing="2" text-anchor="middle">{k}</text></g>'
        for i, (v, k) in enumerate(chips))
    initials = "".join(w[0] for w in name.split()[:2]).upper() or name[:2].upper()
    return _svg(f"""
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{BG}"/><stop offset="55%" stop-color="#{pal['primary']}"/><stop offset="100%" stop-color="#{pal['accent']}"/>
    </linearGradient>
    <radialGradient id="glowA" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#{pal['accent2']}" stop-opacity=".35"/><stop offset="100%" stop-color="#{pal['accent2']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="glowB" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity=".22"/><stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="av" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#{pal['accent2']}"/><stop offset="100%" stop-color="#{pal['primary']}"/>
    </linearGradient>
    <pattern id="dots" width="26" height="26" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1.4" fill="#FFFFFF" fill-opacity=".12"/>
    </pattern>
    <filter id="soft" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000000" flood-opacity=".4"/>
    </filter>
    <filter id="blur"><feGaussianBlur stdDeviation="36"/></filter>
  </defs>
  <rect width="1000" height="260" rx="16" fill="url(#bg)"/>
  <ellipse cx="880" cy="-30" rx="320" ry="180" fill="url(#glowA)" filter="url(#blur)"/>
  <ellipse cx="90" cy="270" rx="300" ry="160" fill="url(#glowB)" filter="url(#blur)"/>
  <rect width="1000" height="260" rx="16" fill="url(#dots)"/>
  <circle cx="44" cy="42" r="7" fill="#{pal['accent2']}"><animate attributeName="opacity" values="1;.25;1" dur="2s" repeatCount="indefinite"/></circle>
  <g>
    <circle cx="115" cy="106" r="66" fill="none" stroke="#{pal['accent2']}" stroke-opacity=".7" stroke-width="1.5" stroke-dasharray="4 9">
      <animateTransform attributeName="transform" type="rotate" from="0 115 106" to="360 115 106" dur="28s" repeatCount="indefinite"/>
    </circle>
    <circle cx="115" cy="106" r="58" fill="url(#av)" filter="url(#soft)"/>
    <circle cx="115" cy="106" r="58" fill="none" stroke="#ffffff" stroke-opacity=".6" stroke-width="3"/>
    <text x="115" y="119" fill="#ffffff" font-family="sans-serif" font-size="40" font-weight="800" text-anchor="middle">{xml_escape(initials)}</text>
  </g>
  <text x="205" y="102" fill="#ffffff" font-family="sans-serif" font-size="48" font-weight="800">{name}</text>
  <rect x="208" y="118" width="52" height="4" rx="2" fill="#{pal['accent2']}"/>
  <text x="205" y="148" fill="#dbeafe" font-family="sans-serif" font-size="19"><tspan fill="#{pal['accent2']}">&gt; </tspan>{subtitle}</text>
{chip_xml}
""", 1000, 260)


# ----------------------------------------------------------------- card SVGs
def render_about_svg(user: dict, config: dict, ranked: list[dict], stack: dict,
                     commits_total: int | None) -> str:
    pal = config["palette"]
    lines = bio_lines(user, config)
    tagline = _fit(lines[0], CARD_W - 2 * PAD, 24) if lines else ""
    affiliation = _fit(lines[1], CARD_W - 2 * PAD, 15) if len(lines) > 1 else ""
    interests = _fit(" · ".join(lines[2:]), CARD_W - 2 * PAD, 14) if len(lines) > 2 else ""
    building = [(f"{r['name']}", LANG_COLOR.get(r.get("language") or "", "64748B")) for r in ranked[:2]]
    ask: list[tuple[str, str]] = []
    for group in ("languages", "frameworks", "cloud"):
        ask += [(v[0], v[1]) for v in stack.get(group, {}).values()]
    ask = sorted(set(ask))[:6]
    groups = [("Currently building", building),
              ("Currently learning", config.get("learning", [])),
              ("Ask me about", ask)]

    def measure() -> int:
        y = PAD + 32
        if affiliation:
            y += 32
        if interests:
            y += 26
        for _t, items in groups:
            if not items:
                continue
            y += 26
            y += 12
            _, y = _chips(items, PAD, y, CARD_W - 2 * PAD)
        return y + 20 + 32

    height = measure()
    y = PAD + 32
    parts = [_card(pal, CARD_W, height),
             f'<rect x="0" y="16" width="5" height="{height - 32}" rx="2.5" fill="url(#bg)"/>',
             f'<text x="{PAD}" y="{y}" fill="{INK}" font-size="24" font-weight="800">{xml_escape(tagline)}</text>']
    if affiliation:
        y += 32
        parts.append(f'<text x="{PAD}" y="{y}" fill="#{pal["accent2"]}" font-size="15">{xml_escape(affiliation)}</text>')
    if interests:
        y += 26
        parts.append(f'<text x="{PAD}" y="{y}" fill="{MUTED}" font-size="14">{xml_escape(interests)}</text>')
    for title, items in groups:
        if not items:
            continue
        y += 26
        parts.append(_label(title, PAD, y, pal))
        y += 12
        xml, y = _chips(items, PAD, y, CARD_W - 2 * PAD)
        parts.append(xml)
    days = age_days(user.get("created_at"))
    stats = f"{len(ranked)} original repos"
    if commits_total:
        stats += f"  ·  {commits_total:,} commits"
    if days:
        stats += f"  ·  {days:,} days on GitHub"
    parts.append(f'<line x1="{PAD}" y1="{y - 8}" x2="{CARD_W - PAD}" y2="{y - 8}" stroke="#FFFFFF1F"/>')
    parts.append(f'<text x="{PAD}" y="{y + 20}" fill="{MUTED}" font-family="monospace" font-size="13">{xml_escape(stats)}</text>')
    return _svg("\n".join(parts), CARD_W, height)


def render_projects_svg(ranked: list[dict], config: dict) -> str:
    pal = config["palette"]
    shown = ranked[:6] or [{"name": "First build coming soon", "description": "", "language": None,
                            "stargazers_count": 0, "forks_count": 0, "open_issues_count": 0, "pushed_at": None}]
    row_h, gap = 104, 12
    height = PAD + len(shown) * row_h + (len(shown) - 1) * gap + PAD
    parts = [_card(pal, CARD_W, height)]
    y = PAD
    for i, r in enumerate(shown):
        desc = _fit(r.get("description") or "Fresh build — details coming soon.", 660, 13)
        lang = r.get("language") or "—"
        meta = _fit(f"{lang}  ·  ★ {r.get('stargazers_count', 0)}  ·  forks {r.get('forks_count', 0)}  ·  "
                    f"{r.get('open_issues_count', 0)} open issues  ·  pushed {rel_time(r.get('pushed_at'))}",
                    660, 13)
        top_tag = (f'<g><rect x="{CARD_W - PAD - 66}" y="{y + 14}" width="66" height="22" rx="11" fill="#{pal["accent2"]}" filter="url(#soft)"/>'
                   f'<text x="{CARD_W - PAD - 33}" y="{y + 29}" fill="#06281B" font-size="11" font-weight="800" text-anchor="middle">TOP {i + 1}</text></g>'
                   if i < 2 else "")
        parts.append(f"""
      <g filter="url(#soft)">
        <rect x="{PAD - 8}" y="{y}" width="{CARD_W - 2 * PAD + 16}" height="{row_h}" rx="12" fill="#FFFFFF08" stroke="#FFFFFF1F"/>
        <rect x="{PAD - 8}" y="{y}" width="5" height="{row_h}" rx="2.5" fill="#{LANG_COLOR.get(lang, '64748B')}"/>
      </g>
      <text x="{PAD + 14}" y="{y + 32}" fill="{INK}" font-size="17" font-weight="700">{xml_escape(r['name'])}</text>
      {top_tag}
      <text x="{PAD + 14}" y="{y + 58}" fill="{SOFT}" font-size="13">{xml_escape(desc)}</text>
      <text x="{PAD + 14}" y="{y + 82}" fill="{MUTED}" font-size="12.5">{xml_escape(meta)}</text>""")
        y += row_h + gap
    return _svg("\n".join(parts), CARD_W, height)


def render_pulse_svg(user: dict, repos: list[dict], commits_total: int | None,
                     now: datetime, contrib: dict | None = None) -> str:
    raw_stats = [("FOLLOWERS", str(user.get("followers", 0))),
                 ("REPOS", str(user.get("public_repos", 0))),
                 ("TOTAL ★", str(sum(r.get("stargazers_count", 0) for r in repos))),
                 ("COMMITS", f"{commits_total:,}" if commits_total else "—"),
                 ("LAST BUILD", (sorted(repos, key=repo_score, reverse=True)[0]["name"] if repos else "—"))]
    # Slot width is 145px; the last slot runs to the right padding (101px).
    stats = [(k, _fit(v, 101 if i == 4 else 135, 26)) for i, (k, v) in enumerate(raw_stats)]
    cells = "\n".join(
        f'      <text x="{45 + i * 145}" y="92" fill="#8b9cc0" font-size="12" letter-spacing="2">{k}</text>\n'
        f'      <text x="{45 + i * 145}" y="132" fill="#ffffff" font-size="26" font-weight="700">{xml_escape(v)}</text>'
        for i, (k, v) in enumerate(stats))
    chart = ""
    height = 210
    if contrib and contrib["days"]:
        recent = contrib["days"][-14:]
        peak = max(c for _d, c in recent) or 1
        bw, gap, base, top = 30, 16, 232, 184
        bars = ""
        for i, (_d, c) in enumerate(recent):
            h = max(4, round(c / peak * (base - top))) if c else 4
            fill = "#34D399" if c else "#26303D"
            bars += f'<rect x="{66 + i * (bw + gap)}" y="{base - h}" width="{bw}" height="{h}" rx="4" fill="{fill}"/>'
        total14 = sum(c for _d, c in recent)
        chart = f"""
  <line x1="40" y1="160" x2="720" y2="160" stroke="#ffffff" stroke-opacity=".15"/>
  <text x="40" y="180" fill="#8b9cc0" font-family="monospace" font-size="11" letter-spacing="2">LAST 14 DAYS</text>
  <text x="720" y="180" fill="#cbd5e1" font-family="monospace" font-size="11" text-anchor="end">{total14} contributions</text>
  {bars}
  <line x1="40" y1="{base}" x2="720" y2="{base}" stroke="#FFFFFF1F"/>"""
        height = 282
    return _svg(f"""
  {_card({"primary": "2563EB", "accent": "0F766E", "accent2": "34D399"}, 760, height)}
  <circle cx="44" cy="44" r="7" fill="#34d399"><animate attributeName="opacity" values="1;.3;1" dur="2s" repeatCount="indefinite"/></circle>
  <text x="62" y="50" fill="#ffffff" font-family="monospace" font-size="17" font-weight="700" letter-spacing="3">LIVE PULSE</text>
  <text x="700" y="50" fill="#8b9cc0" font-family="monospace" font-size="12" text-anchor="end">{now:%d %b %Y}</text>
{cells}
{chart}
  <text x="40" y="{height - 18}" fill="#cbd5e1" font-family="monospace" font-size="13">“{xml_escape(config_quote(now))}”</text>
""", 760, height)


def render_language_svg(lang_totals: Counter, now: datetime) -> str:
    if not lang_totals:  # never emit an empty file — a valid fallback card instead
        return _svg(f'<rect width="760" height="120" rx="16" fill="{BG}"/>'
                    f'<text x="34" y="68" fill="{MUTED}" font-size="14">No language data yet — check back after the next run.</text>',
                    760, 120)
    grand = sum(lang_totals.values()) or 1
    ranked = lang_totals.most_common(8)
    cx, cy, radius, stroke = 128, 150, 62, 24
    circ = 2 * 3.14159265 * radius
    offset, arcs = 0.0, []
    for lang, count in ranked:
        share = count / grand
        arcs.append(f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="#{LANG_COLOR.get(lang, "64748B")}" '
                    f'stroke-width="{stroke}" stroke-dasharray="{share * circ:.1f} {circ:.1f}" '
                    f'stroke-dashoffset="{-offset:.1f}" transform="rotate(-90 {cx} {cy})"/>')
        offset += share * circ
    top_lang, top_share = ranked[0][0], ranked[0][1] / grand
    legend, y = [], 82
    for lang, count in ranked:
        legend.append(f'<circle cx="252" cy="{y - 4}" r="5" fill="#{LANG_COLOR.get(lang, "64748B")}"/>'
                      f'<text x="268" y="{y}" fill="{INK}" font-size="14">{xml_escape(lang)}</text>'
                      f'<rect x="400" y="{y - 9}" width="200" height="8" rx="4" fill="#FFFFFF12"/>'
                      f'<rect x="400" y="{y - 9}" width="{200 * count / grand:.0f}" height="8" rx="4" fill="#{LANG_COLOR.get(lang, "64748B")}"/>'
                      f'<text x="712" y="{y}" fill="{MUTED}" font-size="14" text-anchor="end">{count / grand:.0%}</text>')
        y += 30
    height = y + 14
    return _svg(f"""
  <rect width="760" height="{height}" rx="16" fill="{BG}"/>
  <text x="40" y="32" fill="#ffffff" font-family="monospace" font-size="15" font-weight="700" letter-spacing="2">LANGUAGE DNA · {now:%d %b %Y}</text>
  <circle cx="{cx}" cy="{cy}" r="{radius + stroke / 2 + 8}" fill="none" stroke="#FFFFFF1A" stroke-width="1"/>
  {''.join(arcs)}
  <text x="{cx}" y="{cy - 4}" fill="#ffffff" font-size="30" font-weight="800" text-anchor="middle">{top_share:.0%}</text>
  <text x="{cx}" y="{cy + 18}" fill="#9fb3d1" font-size="11" letter-spacing="1" text-anchor="middle">{xml_escape(top_lang.upper())}</text>
  {''.join(legend)}
""", 760, height)


def render_stack_svg(detected: dict, lang_totals: Counter) -> str:
    stack, topics = detected["stack"], detected["topics"]
    groups: list[tuple[str, list]] = []
    lang_items = [(lang, LANG_COLOR.get(lang, "64748B")) for lang, _ in lang_totals.most_common(8)]
    seen = {b[0].lower() for b in lang_items}
    for label, color, _l, _n in stack.get("languages", {}).values():
        if label.lower() not in seen:
            lang_items.append((label, color))
    if lang_items:
        groups.append(("Languages", lang_items))
    for key, title in GROUP_TITLES[1:]:
        badges = sorted(stack.get(key, {}).values(), key=lambda v: (-v[3], v[0]))
        if badges:
            groups.append((title, [(v[0], v[1]) for v in badges]))
    focus = [(TOPIC_LABEL.get(t, t.replace("-", " ").title()), "7C3AED")
             for t, _ in topics.most_common(10) if t not in SECURITY_TOPICS]
    if focus:
        groups.append(("Focus areas", focus))
    if not groups:  # never emit an empty file — a valid fallback card instead
        return _svg(f'<rect width="760" height="120" rx="16" fill="{BG}"/>'
                    f'<text x="34" y="68" fill="{MUTED}" font-size="14">Stack warming up — push a repo with a manifest and it appears here.</text>',
                    760, 120)
    pal = {"primary": "2563EB", "accent": "0F766E", "accent2": "34D399"}

    def measure() -> int:
        y = PAD + 8
        for _t, items in groups:
            y += 20
            y += 8
            _, y = _chips(items, PAD, y, CARD_W - 2 * PAD)
            y += 12
        return y + PAD

    height = measure()
    y = PAD + 8
    parts = [_card(pal, CARD_W, height)]
    for title, items in groups:
        y += 20
        parts.append(f'<circle cx="{PAD + 4}" cy="{y - 4}" r="4.5" fill="#{GROUP_DOT.get(title, "58A6FF")}"/>'
                     f'<text x="{PAD + 18}" y="{y}" fill="#{pal["accent2"]}" font-family="monospace" font-size="12" font-weight="700" letter-spacing="2">{xml_escape(title.upper())}</text>'
                     f'<g><rect x="{CARD_W - PAD - 62}" y="{y - 15}" width="62" height="20" rx="10" fill="#FFFFFF12" stroke="#FFFFFF2E"/>'
                     f'<text x="{CARD_W - PAD - 31}" y="{y - 2}" fill="#C9D6E8" font-size="11" text-anchor="middle">{len(items)} tools</text></g>')
        y += 8
        xml, y = _chips(items, PAD, y, CARD_W - 2 * PAD)
        parts.append(xml)
        y += 12
    return _svg("\n".join(parts), CARD_W, height)


def render_activity_svg(events: list[dict], config: dict) -> str:
    pal = config["palette"]
    rows, seen = [], set()
    for ev in events if isinstance(events, list) else []:
        repo = (ev.get("repo") or {}).get("name", "github")
        if (ev.get("type", ""), repo) in seen:
            continue
        seen.add((ev.get("type", ""), repo))
        color, verb = EVENT_STYLE.get(ev.get("type", ""), ("8B949E", "Active in"))
        rows.append((color, _fit(f"{verb}  {repo}", 620, 15), rel_time(ev.get("created_at"))))
        if len(rows) == 5:
            break
    if not rows:
        return _svg(_card(pal, CARD_W, 110) + f'<text x="{PAD}" y="62" fill="{MUTED}" font-size="14">No recent public activity yet — the feed fills itself as I ship.</text>',
                     CARD_W, 110)
    row_h = 46
    height = PAD + len(rows) * row_h + PAD - 8
    parts = [_card(pal, CARD_W, height),
             f'<line x1="{PAD + 7}" y1="{PAD + 14}" x2="{PAD + 7}" y2="{PAD + (len(rows) - 1) * row_h + 14}" stroke="#FFFFFF26" stroke-width="2"/>']
    y = PAD
    for color, text, when in rows:
        parts.append(f"""
      <circle cx="{PAD + 7}" cy="{y + 14}" r="10" fill="none" stroke="#{color}" stroke-opacity=".35" stroke-width="1.5"/>
      <circle cx="{PAD + 7}" cy="{y + 14}" r="6" fill="#{color}"/>
      <text x="{PAD + 26}" y="{y + 19}" fill="{INK}" font-size="14.5">{xml_escape(text)}</text>
      <text x="{CARD_W - PAD}" y="{y + 19}" fill="{MUTED}" font-size="13" text-anchor="end">{xml_escape(when)}</text>""")
        y += row_h
    return _svg("\n".join(parts), CARD_W, height)


def render_how_svg() -> str:
    steps = [
        ("1", "GitHub reads", "Your repos, languages,\ncommits and activity."),
        ("2", "Cards rebuild", "Every card on this page\nis drawn from that data."),
        ("3", "You see it live", "Updated automatically —\nno hand-typing, ever."),
    ]
    boxes = ""
    for i, (num, title, desc) in enumerate(steps):
        x = PAD + i * 238
        lines = desc.split("\n")
        boxes += f"""
      <g filter="url(#soft)"><rect x="{x}" y="44" width="216" height="118" rx="14" fill="#FFFFFF08" stroke="#FFFFFF1F"/></g>
      <circle cx="{x + 28}" cy="72" r="15" fill="#2563EB"/><text x="{x + 28}" y="78" fill="#fff" font-size="15" font-weight="800" text-anchor="middle">{num}</text>
      <text x="{x + 56}" y="78" fill="{INK}" font-size="16" font-weight="700">{xml_escape(title)}</text>
      <text x="{x + 20}" y="110" fill="{MUTED}" font-size="13">{xml_escape(lines[0])}</text>
      <text x="{x + 20}" y="130" fill="{MUTED}" font-size="13">{xml_escape(lines[1])}</text>"""
        if i < 2:
            boxes += (f'<line x1="{x + 222}" y1="103" x2="{x + 232}" y2="103" stroke="#34D399" stroke-width="2" stroke-dasharray="5 5">'
                      f'<animate attributeName="stroke-dashoffset" values="0;-20" dur="1s" repeatCount="indefinite"/></line>')
    return _svg(f"""
  <defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="{BG}"/><stop offset="60%" stop-color="#10233F"/><stop offset="100%" stop-color="#0F766E"/>
  </linearGradient>
  <filter id="soft" x="-20%" y="-20%" width="140%" height="140%">
    <feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000000" flood-opacity=".45"/>
  </filter></defs>
  <rect width="760" height="196" rx="16" fill="url(#bg)"/>
  <rect x="1" y="1" width="758" height="194" rx="15" fill="none" stroke="#2563EB" stroke-opacity=".45"/>
  <text x="{PAD}" y="30" fill="#ffffff" font-family="monospace" font-size="14" font-weight="700" letter-spacing="2">HOW THIS PAGE EVOLVES</text>
  {boxes}
  <text x="380" y="184" fill="#C9D6E8" font-size="13" text-anchor="middle">Your code in → a living profile out.</text>
""", 760, 196)


def render_footer_svg(config: dict) -> str:
    pal = config["palette"]
    return _svg(f"""
  <defs><linearGradient id="wave" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#{pal['accent']}"/><stop offset="100%" stop-color="#{pal['primary']}"/>
  </linearGradient></defs>
  <path d="M0,86 C200,38 420,112 620,64 C760,32 900,72 1000,52 L1000,130 L0,130 Z" fill="#{pal['accent']}" fill-opacity=".35"/>
  <path d="M0,72 C180,26 360,104 540,58 C680,24 860,66 1000,40 L1000,130 L0,130 Z" fill="url(#wave)"/>
  <circle cx="140" cy="58" r="3" fill="#FFFFFF" fill-opacity=".8"/><circle cx="860" cy="46" r="2.5" fill="#FFFFFF" fill-opacity=".7"/><circle cx="620" cy="36" r="2" fill="#FFFFFF" fill-opacity=".6"/>
  <text x="500" y="64" fill="#ffffff" font-family="sans-serif" font-size="24" font-weight="700" text-anchor="middle">Thanks for stopping by — see you in the next commit.</text>
""", 1000, 130)


# ------------------------------------------------------- contributions (GraphQL)
def fetch_contributions(username: str, token: str | None) -> dict | None:
    if not token:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks { contributionDays { date contributionCount } }
          }
        }
      }
    }"""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"login": username}}).encode(),
        headers={"Accept": "application/json", "User-Agent": "ashroxy-profile-readme-generator-v5",
                 "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001 — any failure -> fallback
        log(f"GraphQL contributions unavailable ({exc}) — using fallback card")
        return None
    try:
        cal = payload["data"]["user"]["contributionsCollection"]["contributionCalendar"]
        days = [(d["date"], int(d["contributionCount"]))
                for w in cal["weeks"] for d in w["contributionDays"]]
    except (KeyError, TypeError, ValueError):
        return None
    return {"total": int(cal.get("totalContributions", 0)), "days": sorted(days)}


def compute_streaks(days: list[tuple[str, int]], now: datetime) -> tuple[int, int]:
    counts = {}
    for date_str, count in days:
        try:
            counts[datetime.strptime(date_str, "%Y-%m-%d").date()] = count
        except ValueError:
            continue
    if not counts:
        return 0, 0
    today = now.date()
    start = today if counts.get(today, 0) > 0 else today.fromordinal(today.toordinal() - 1)
    current, cursor = 0, start
    while counts.get(cursor, 0) > 0:
        current += 1
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    longest = run = 0
    prev = None
    for day in sorted(counts):
        if counts[day] > 0 and prev is not None and (day - prev).days == 1:
            run += 1
        elif counts[day] > 0:
            run = 1
        else:
            run = 0
        longest = max(longest, run)
        prev = day
    return current, longest


def render_streak_svg(contrib: dict, config: dict, now: datetime) -> str:
    pal = config["palette"]
    current, longest = compute_streaks(contrib["days"], now)
    blocks = [(str(current), "CURRENT STREAK"), (str(longest), "LONGEST STREAK"),
              (f"{contrib['total']:,}", "CONTRIBUTIONS · LAST YEAR")]
    cells = "\n".join(
        f'      <g><rect x="{45 + i * 235}" y="48" width="215" height="78" rx="14" fill="#ffffff" fill-opacity=".06" stroke="#ffffff" stroke-opacity=".15"/>'
        f'<text x="{152 + i * 235}" y="88" fill="#ffffff" font-size="34" font-weight="800" text-anchor="middle">{v}</text>'
        f'<text x="{152 + i * 235}" y="112" fill="#9fb3d1" font-size="11" letter-spacing="2" text-anchor="middle">{k}</text></g>'
        for i, (v, k) in enumerate(blocks))
    return _svg(f"""
  <defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="{pal['bg']}"/><stop offset="55%" stop-color="#{pal['primary']}"/><stop offset="100%" stop-color="#{pal['accent']}"/>
  </linearGradient></defs>
  <rect width="760" height="150" rx="16" fill="url(#bg)"/>
  <circle cx="44" cy="30" r="6" fill="#{pal['accent2']}"><animate attributeName="opacity" values="1;.3;1" dur="2s" repeatCount="indefinite"/></circle>
  <text x="60" y="36" fill="#ffffff" font-family="monospace" font-size="14" font-weight="700" letter-spacing="3">CONTRIBUTION STREAK · GENERATED FROM GITHUB API</text>
{cells}
""", 760, 150)


def render_heatmap_svg(contrib: dict) -> str:
    by_date = {}
    for date_str, count in contrib["days"]:
        try:
            by_date[datetime.strptime(date_str, "%Y-%m-%d").date()] = count
        except ValueError:
            continue
    if not by_date:
        return ""
    weeks: dict[int, dict[int, tuple[object, int]]] = defaultdict(dict)
    for day, count in sorted(by_date.items()):
        weeks[day.toordinal() // 7][day.isoweekday() % 7] = (day, count)
    cols = [weeks[k] for k in sorted(weeks)]
    cell, gap, x0, y0 = 10, 3, 34, 52
    pitch = cell + gap

    def color(n: int) -> str:
        return "#161B22" if n == 0 else "#0E4429" if n <= 2 else "#006D32" if n <= 5 else "#26A641" if n <= 9 else "#39D353"

    rects, raw_months, last_month = [], [], None
    for ci, week in enumerate(cols):
        if 0 in week and week[0][0].month != last_month:
            raw_months.append((ci, week[0][0].strftime("%b")))
            last_month = week[0][0].month
        for row, (day, count) in week.items():
            rects.append(f'<rect x="{x0 + ci * pitch}" y="{y0 + row * pitch}" width="{cell}" height="{cell}" rx="2" fill="{color(count)}"><title>{day} · {count} contribution(s)</title></rect>')
    # Drop a leading partial-month stub when the next month is too close,
    # and enforce spacing so labels never overlap under check_svg.py.
    if len(raw_months) >= 2 and (raw_months[1][0] - raw_months[0][0]) * pitch < _est_width(raw_months[0][1], 11) + 6:
        raw_months.pop(0)
    months, min_x = [], -1e9
    for ci, label in raw_months:
        lx = x0 + ci * pitch
        if lx >= min_x:
            months.append(f'<text x="{lx}" y="44" fill="#9fb3d1" font-size="11">{label}</text>')
            min_x = lx + _est_width(label, 11) + 6
    # Legend lives BELOW the grid (grid rows end at y0 + 6*pitch + cell = 140),
    # never on top of cells.
    legend = "".join(
        f'<rect x="{620 + i * 13}" y="156" width="10" height="10" rx="2" fill="{color(n)}"/>'
        for i, n in enumerate([0, 1, 3, 6, 10]))
    return _svg(f"""
  <rect width="760" height="172" rx="16" fill="{BG}"/>
  <text x="34" y="28" fill="#ffffff" font-family="monospace" font-size="15" font-weight="700" letter-spacing="2">{contrib['total']:,} CONTRIBUTIONS · LAST YEAR</text>
  {''.join(months)}
  {''.join(rects)}
  <text x="586" y="165" fill="#9fb3d1" font-size="11">Less</text>
  {legend}
  <text x="688" y="165" fill="#9fb3d1" font-size="11">More</text>
""", 760, 172)


def render_stats(username: str, pal: dict, contributions: dict | None) -> str:
    border = pal["primary"]
    if contributions:
        streak_block = '<img width="100%" src="assets/streak.svg" alt="Contribution streak — generated locally" />'
        heatmap_block = '<img width="100%" src="assets/contributions.svg" alt="Contribution calendar — generated locally" />'
    else:
        streak_block = (f'<img width="400" height="180" alt="GitHub streak" '
                        f'src="https://github-readme-streak-stats.demolab.com/?user={username}&theme=tokyonight&border={border}" />')
        heatmap_block = ""
    return f"""<div align="center">

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github-readme-stats.vercel.app/api?username={username}&show_icons=true&theme=tokyonight&border_color={border}" />
    <source media="(prefers-color-scheme: light)" srcset="https://github-readme-stats.vercel.app/api?username={username}&show_icons=true&theme=tokyonight&border_color={border}" />
    <img width="400" height="180" alt="GitHub stats" src="https://github-readme-stats.vercel.app/api?username={username}&show_icons=true&theme=tokyonight&border_color={border}" />
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://github-readme-stats.vercel.app/api/top-langs/?username={username}&layout=compact&theme=tokyonight&border_color={border}" />
    <source media="(prefers-color-scheme: light)" srcset="https://github-readme-stats.vercel.app/api/top-langs/?username={username}&layout=compact&theme=tokyonight&border_color={border}" />
    <img width="400" height="180" alt="Top languages" src="https://github-readme-stats.vercel.app/api/top-langs/?username={username}&layout=compact&theme=tokyonight&border_color={border}" />
  </picture>
</p>

<p align="center">{streak_block}</p>

{heatmap_block}

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/{username}/{username}/output/github-contribution-grid-snake-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/{username}/{username}/output/github-contribution-grid-snake.svg" />
  <img width="100%" alt="Snake animation eating my contribution grid" src="https://raw.githubusercontent.com/{username}/{username}/output/github-contribution-grid-snake.svg" />
</picture>

</div>"""


def render_evolution() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "log", "--pretty=format:%ad | %s", "--date=short", "-n", "12"],
            capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except Exception:
        return "*Evolution log appears once the first automated commit lands.*"
    lines = []
    for ln in out.splitlines():
        date, _, msg = ln.partition(" | ")
        if msg.startswith("Merge "):  # merge commits are plumbing, never content
            continue
        if re.search(r"\barena\b", msg, re.IGNORECASE):  # never surface internal tooling
            continue
        lines.append(f"- `{date} · {msg}`")
        if len(lines) == 5:
            break
    return "\n".join(lines) or "*Evolution log appears once the first automated commit lands.*"


def render_footer(user: dict, ranked: list[dict], config: dict) -> str:
    username, pal = config["username"], config["palette"]
    top = ranked[0] if ranked else None
    ctas = [f'<a href="https://github.com/{username}?tab=repositories">{shield("View all repos", pal["primary"], "github", "for-the-badge")}</a>']
    if top:
        star_badge = shield(f"Star {top['name']}", "181717", "github", "for-the-badge")
        ctas.append(f'<a href="{top["html_url"]}">{star_badge}</a>')
    if user.get("email"):
        ctas.append(f'<a href="mailto:{user["email"]}">{shield("Email me", "EA4335", "gmail", "for-the-badge")}</a>')
    return f"""<div align="center">

<p>{' '.join(ctas)}</p>

<img width="100%" src="assets/footer.svg" alt="Thanks for stopping by" />

</div>"""


def _write_atomic(path: Path, content: str) -> None:
    """Write via a temp file in the same directory + os.replace, so a
    crash mid-write never leaves a truncated SVG or README behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------- main
def main() -> int:
    global QUOTES
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", default=None)
    parser.add_argument("--check", action="store_true", help="exit 1 if outputs would change")
    args = parser.parse_args()

    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    QUOTES = config.get("quotes") or ["Ship small. Learn fast."]
    username = args.username or config.get("username") or os.environ.get("GITHUB_REPOSITORY_OWNER")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    now = datetime.now(timezone.utc)
    log(f"fetching profile for {username}…")
    user = api_get(f"/users/{username}", token)
    repos = api_get(f"/users/{username}/repos?per_page=100&sort=updated", token)
    if not isinstance(repos, list):
        raise SystemExit("Unexpected repos payload")
    events = api_get(f"/users/{username}/events/public?per_page=30", token)
    try:
        commits_total = api_get(f"/search/commits?q=author:{username}", token).get("total_count")
    except SystemExit:
        commits_total = None
    contributions = fetch_contributions(username, token)
    scratch = {s.lower() for s in config.get("scratch_repos", [])}
    mine = original_repos(username, repos, scratch)
    ranked = sorted(mine, key=repo_score, reverse=True)
    log(f"{len(repos)} public repos, {len(mine)} original, {len(events) if isinstance(events, list) else 0} events")

    lang_totals: Counter = Counter()
    for repo in mine:
        try:
            data = api_get(f"/repos/{username}/{repo['name']}/languages", token)
        except SystemExit:
            data = {}
        if isinstance(data, dict) and data:
            lang_totals.update({k: int(v) for k, v in data.items()})
        elif repo.get("language"):
            lang_totals[repo["language"]] += 1
    detected = detect_stack(username, mine, token)

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    outputs = {
        "{{HERO}}": render_hero(user, config, repos, lang_totals),
        "{{STATS}}": render_stats(username, config["palette"], contributions),
        "{{EVOLUTION}}": render_evolution(),
        "{{FOOTER}}": render_footer(user, ranked, config),
    }
    readme = template
    for token_key, body in outputs.items():
        if token_key not in readme:
            raise SystemExit(f"Template is missing placeholder {token_key}")
        readme = readme.replace(token_key, body)
    if "{{" in readme:
        raise SystemExit("Unreplaced placeholder left in generated README")

    files = {
        README_PATH: readme,
        ASSETS / "hero.svg": render_hero_svg(user, config, repos, lang_totals),
        ASSETS / "about.svg": render_about_svg(user, config, ranked, detected["stack"], commits_total),
        ASSETS / "projects.svg": render_projects_svg(ranked, config),
        ASSETS / "pulse.svg": render_pulse_svg(user, repos, commits_total, now, contributions),
        ASSETS / "language-dna.svg": render_language_svg(lang_totals, now),
        ASSETS / "stack.svg": render_stack_svg(detected, lang_totals),
        ASSETS / "activity.svg": render_activity_svg(events if isinstance(events, list) else [], config),
        ASSETS / "how-it-works.svg": render_how_svg(),
        ASSETS / "footer.svg": render_footer_svg(config),
    }
    if contributions:
        files[ASSETS / "streak.svg"] = render_streak_svg(contributions, config, now)
        files[ASSETS / "contributions.svg"] = render_heatmap_svg(contributions)

    pending = []
    for path, content in files.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            pending.append(path)
    if not contributions:
        for extra in (ASSETS / "streak.svg", ASSETS / "contributions.svg"):
            if extra.exists():
                pending.append(extra)
    if args.check:
        if pending:
            log(f"changes pending: {', '.join(str(p.relative_to(ROOT)) for p in pending)}")
            return 1
        log("up to date")
        return 0
    if not pending:
        log("no changes — skipping write")
        return 0
    for path, content in files.items():
        _write_atomic(path, content)
    if not contributions:
        for extra in (ASSETS / "streak.svg", ASSETS / "contributions.svg"):
            extra.unlink(missing_ok=True)
    log(f"wrote {', '.join(str(p.relative_to(ROOT)) for p in files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
