"""Render the README GIFs from a real (cached, offline) benchmark run.

    uv run --with pillow python docs/make_gifs.py

Both GIFs are drawn with Pillow from the actual command output: nothing on screen is typed by hand.
  docs/demo.gif      terminal recording of `resolvr match` + `resolvr evaluate`
  docs/pipeline.gif  the five stages lighting up, with the counts from the same run
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT = "/System/Library/Fonts/Menlo.ttc"  # macOS; any monospace TTF works
BG, FG, DIM, GREEN, BLUE, AMBER = "#0f1419", "#e6e1cf", "#5c6773", "#b8cc52", "#59c2ff", "#ffb454"


def run(args: list[str]) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # avoid uv's mismatch warning
    out = subprocess.run(["uv", "run", "resolvr", *args], cwd=ROOT, capture_output=True, text=True, check=True,
                         env=env)
    return (out.stdout + out.stderr).rstrip("\n").splitlines()


def terminal_gif(match_cmd: list[str], match_out: list[str], eval_cmd: list[str], eval_out: list[str]) -> None:
    font = ImageFont.truetype(FONT, 15)
    w, line_h, pad = 1100, 22, 18
    script: list[tuple[str, str]] = []  # (kind, text): kind is "cmd", "more" (continued command) or "out"
    for cmd, out in ((match_cmd, match_out), (eval_cmd, eval_out)):
        for i, part in enumerate(wrap_command(["uv", "run", "resolvr", *cmd])):
            script.append(("cmd" if i == 0 else "more", part))
        script += [("out", line) for line in out]
    rows = len(script) + 2
    h = pad * 2 + 30 + rows * line_h

    def frame(lines: list[tuple[str, str]], cursor: bool) -> Image.Image:
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        for i, c in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):  # window buttons
            d.ellipse((pad + i * 20, 12, pad + i * 20 + 12, 24), fill=c)
        y = pad + 30
        for kind, text in lines:
            if kind in ("cmd", "more"):
                d.text((pad, y), "$ " if kind == "cmd" else "", font=font, fill=GREEN)
                d.text((pad + 20, y), text, font=font, fill=FG)
            else:
                color = BLUE if text.startswith("|") else (AMBER if text.startswith("done") else FG)
                d.text((pad, y), text, font=font, fill=DIM if text.startswith("resolvr:") else color)
            y += line_h
        if cursor:
            last = lines[-1] if lines else ("cmd", "")
            x = pad + 20 + font.getlength(last[1]) if last[0] != "out" else pad
            d.rectangle((x + 2, y - line_h + 3, x + 10, y - 3), fill=FG)
        return img

    frames, durations = [], []
    shown: list[tuple[str, str]] = []
    for kind, text in script:
        if kind != "out":
            for n in range(0, len(text) + 1, 4):  # type the command a few characters per frame
                frames.append(frame(shown + [(kind, text[:n])], True))
                durations.append(35)
            shown.append((kind, text))
            durations[-1] = 500
        else:
            shown.append(("out", text))
            frames.append(frame(shown, False))
            durations.append(90)
    durations[-1] = 4000
    save(frames, durations, ROOT / "docs" / "demo.gif")


def wrap_command(words: list[str], width: int = 78) -> list[str]:
    """Shell-style line continuation so a long command fits the frame."""
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + len(w) + 1 > width and w.startswith("--"):
            lines.append(cur + " \\")
            cur = "    " + w
        else:
            cur = f"{cur} {w}" if cur else w
    return [*lines, cur]


def pipeline_gif(match_out: list[str]) -> None:
    text = "\n".join(match_out)
    n = lambda pat: sum(int(x) for x in re.findall(pat, text))  # noqa: E731  sum over both entity kinds
    records = n(r"evidence and candidates for (\d+)")
    matched, new = n(r"(\d+) matched"), n(r"matched, (\d+) NEW")
    linked = n(r"links found for (\d+) of")
    groups = n(r"(\d+) duplicate groups")
    stages = [("1  Evidence", f"{records} web searches", "one per record"),
              ("2  Candidates", "fuzzy name, TF-IDF", "and link hits"),
              ("3  Match", f"{matched} matched", f"{new} NEW"),
              ("4  Enrich", f"links for {linked}", f"of {new} NEW"),
              ("5  Dedupe", f"{groups} duplicate", "groups found")]
    title_font, big, small = ImageFont.truetype(FONT, 18), ImageFont.truetype(FONT, 17), ImageFont.truetype(FONT, 14)
    w, h, box_w, box_h, gap = 1100, 270, 190, 120, 22
    x0 = (w - (5 * box_w + 4 * gap)) // 2

    def frame(active: int) -> Image.Image:
        img = Image.new("RGB", (w, h), "#ffffff")
        d = ImageDraw.Draw(img)
        title = f"resolvr · {records} incoming records (cached benchmark run)"
        d.text((x0, 26), title, font=title_font, fill="#1f2937")
        for i, (name, note, note2) in enumerate(stages):
            x, y = x0 + i * (box_w + gap), 90
            done, now = i < active, i == active
            fill = "#2563eb" if now else ("#dbeafe" if done else "#f3f4f6")
            ink = "#ffffff" if now else ("#1e3a8a" if done else "#9ca3af")
            d.rounded_rectangle((x, y, x + box_w, y + box_h), 14, fill=fill, outline="#93c5fd" if done else "#e5e7eb",
                                width=2)
            d.text((x + 14, y + 22), name, font=big, fill=ink)
            if done or now:
                d.text((x + 14, y + 60), note, font=small, fill=ink)
                d.text((x + 14, y + 82), note2, font=small, fill=ink)
            if i < 4:
                ax = x + box_w + 3
                d.line((ax, y + box_h // 2, ax + gap - 6, y + box_h // 2), fill="#9ca3af", width=2)
                d.polygon([(ax + gap - 6, y + box_h // 2 - 5), (ax + gap - 6, y + box_h // 2 + 5),
                           (ax + gap, y + box_h // 2)], fill="#9ca3af")
        return img

    frames = [frame(i) for i in range(6)]
    save(frames, [900, 1100, 1100, 1300, 1300, 3500], ROOT / "docs" / "pipeline.gif")


def save(frames: list[Image.Image], durations: list[int], path: Path) -> None:
    pal = [f.convert("P", palette=Image.Palette.ADAPTIVE, colors=32) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True)
    print(f"wrote {path.relative_to(ROOT)} ({len(frames)} frames, {path.stat().st_size // 1024} KB)")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        match_cmd = ["match", "--db", "benchmark/data/db", "--input", "benchmark/data/input", "--out", "out",
                     "--cache", "benchmark/cache.sqlite", "--offline"]
        real = [*match_cmd]
        real[real.index("out")] = tmp
        match_out = [line.replace(tmp, "out") for line in run(real)]
        eval_cmd = ["evaluate", "--gold", "benchmark/data/gold", "--pred", "out"]
        eval_out = run(["evaluate", "--gold", "benchmark/data/gold", "--pred", tmp])
    # Keep the GIF readable: the headline rows of the metrics table.
    eval_out = [line for line in eval_out if line.startswith("|")][:7] + [
        line for line in eval_out if line.startswith("| Dedupe")]
    terminal_gif(match_cmd, match_out, eval_cmd, eval_out)
    pipeline_gif(match_out)


if __name__ == "__main__":
    sys.exit(main())
