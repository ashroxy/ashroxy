#!/usr/bin/env python3
"""CI gate: every generated SVG must be valid XML, viewBox-consistent,
and free of text overflow / text-vs-text overlap.

Text bounds are estimated with the same conservative 0.62em advance
factor the generator uses, so this check fails exactly when a card
would clip or collide in GitHub's renderer.

Usage: python3 scripts/check_svg.py [assets_dir]  (default: assets/)
Exit: 0 = all cards pass, 1 = any defect found.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ADVANCE = 0.62  # must match _est_width in update_readme.py
TOL = 1.0  # px tolerance on viewBox edges
OVERLAP_AREA = 4.0  # px^2; touching edges are allowed


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _num(el: ET.Element, name: str, default: float = 0.0) -> float:
    try:
        return float(el.get(name, default))
    except ValueError:
        return default


def _text_box(el: ET.Element) -> tuple[float, float, float, float]:
    x, y = _num(el, "x"), _num(el, "y")
    fs = _num(el, "font-size", 16.0)
    try:
        spacing = float(el.get("letter-spacing", 0) or 0)
    except ValueError:
        spacing = 0.0
    text = "".join(el.itertext()).strip()
    w = len(text) * fs * ADVANCE + spacing * max(0, len(text) - 1)
    anchor = el.get("text-anchor", "start")
    if anchor == "middle":
        x0, x1 = x - w / 2, x + w / 2
    elif anchor == "end":
        x0, x1 = x - w, x
    else:
        x0, x1 = x, x + w
    return x0, y - fs * 0.85, x1, y + fs * 0.25


def check_file(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return [f"{path.name}: invalid XML: {exc}"]
    if _local(root.tag) != "svg":
        return [f"{path.name}: root element is <{_local(root.tag)}>, not <svg>"]
    try:
        w, h = float(root.get("width")), float(root.get("height"))
    except (TypeError, ValueError):
        return [f"{path.name}: missing/invalid width/height attributes"]
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) != 4 or float(vb[0]) != 0 or float(vb[1]) != 0 or float(vb[2]) != w or float(vb[3]) != h:
        errors.append(f"{path.name}: viewBox {root.get('viewBox')!r} does not match {w}x{h}")
    boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind == "text":
            box = _text_box(el)
            boxes.append(("".join(el.itertext()).strip()[:40], box))
            if box[0] < -TOL or box[1] < -TOL or box[2] > w + TOL or box[3] > h + TOL:
                errors.append(f"{path.name}: text {boxes[-1][0]!r} escapes viewBox: {tuple(round(v, 1) for v in box)}")
        elif kind == "rect" and el.get("width") is not None:
            x, y, rw, rh = _num(el, "x"), _num(el, "y"), _num(el, "width"), _num(el, "height")
            if x < -TOL or y < -TOL or x + rw > w + TOL or y + rh > h + TOL:
                errors.append(f"{path.name}: rect at ({x},{y}) {rw}x{rh} escapes viewBox")
        elif kind == "circle" and el.get("r") is not None:
            cx, cy, r = _num(el, "cx"), _num(el, "cy"), _num(el, "r")
            if cx - r < -TOL or cy - r < -TOL or cx + r > w + TOL or cy + r > h + TOL:
                errors.append(f"{path.name}: circle at ({cx},{cy}) r={r} escapes viewBox")
    for i, (label_a, a) in enumerate(boxes):
        for label_b, b in boxes[i + 1:]:
            ox = min(a[2], b[2]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[1], b[1])
            if ox > 0 and oy > 0 and ox * oy > OVERLAP_AREA:
                errors.append(f"{path.name}: text overlap: {label_a!r} x {label_b!r} (overlap {ox:.0f}x{oy:.0f}px)")
    return errors


def main() -> int:
    assets = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "assets"
    files = sorted(assets.glob("*.svg"))
    if not files:
        print(f"no SVGs found in {assets}", file=sys.stderr)
        return 1
    failures: list[str] = []
    for path in files:
        errs = check_file(path)
        failures.extend(errs)
        print(f"{'OK ' if not errs else 'FAIL'} {path.name}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
