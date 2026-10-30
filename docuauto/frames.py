"""Draw the still pictures for each scene with Pillow (no outside images)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple, Union

from PIL import Image, ImageDraw, ImageFont, ImageOps

PALETTES = [
    ((16, 24, 56), (58, 96, 150)),
    ((40, 22, 60), (130, 70, 120)),
    ((14, 48, 52), (52, 128, 120)),
    ((56, 30, 22), (160, 98, 60)),
]

_COMMON_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]

PILLOW_DEFAULT_FONT = "pillow-built-in-default"


def load_font(size: int, font_path: str = "") -> Tuple[ImageFont.ImageFont, str]:
    """Return (font, label). Tries the given font, common fonts, then Pillow's own."""
    candidates = ([font_path] if font_path else []) + _COMMON_FONTS
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size), candidate
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size), PILLOW_DEFAULT_FONT
    except TypeError:  # very old Pillow without sized default font
        return ImageFont.load_default(), PILLOW_DEFAULT_FONT


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    """Greedy word wrap so every line fits within max_width pixels."""
    lines: List[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if current and draw.textlength(trial, font=font) > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def render_scene_image(
    path: Union[str, Path],
    *,
    title: str,
    scene_index: int,
    scene_count: int,
    size: Tuple[int, int],
    font_path: str = "",
) -> str:
    """Draw one scene picture to `path` (PNG). Returns the font label used."""
    width, height = size
    dark, light = PALETTES[(scene_index - 1) % len(PALETTES)]
    base = ImageOps.colorize(
        Image.linear_gradient("L").resize((width, height)), black=dark, white=light
    ).convert("RGBA")

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    cx = int(width * (0.15 + 0.7 * ((scene_index * 37) % 100) / 100))
    cy = int(height * 0.38)
    for i, radius in enumerate((int(height * 0.55), int(height * 0.38), int(height * 0.22))):
        odraw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            outline=(255, 255, 255, 40 + i * 25),
            width=max(2, height // 200),
        )
    image = Image.alpha_composite(base, overlay).convert("RGB")
    draw = ImageDraw.Draw(image)

    title_font, font_label = load_font(max(12, height // 10), font_path)
    small_font, _ = load_font(max(10, height // 34), font_path)

    lines = wrap_text(draw, title, title_font, int(width * 0.8))
    line_boxes = [draw.textbbox((0, 0), line, font=title_font) for line in lines]
    line_height = max((b[3] - b[1] for b in line_boxes), default=0)
    spacing = int(line_height * 0.3)
    block_height = len(lines) * line_height + max(0, len(lines) - 1) * spacing
    top = int((height * 0.68 - block_height) / 2)  # keep the bottom free for subtitles
    shadow = max(2, height // 240)
    for line, box in zip(lines, line_boxes):
        x = (width - (box[2] - box[0])) // 2 - box[0]
        y = top - box[1]
        draw.text((x + shadow, y + shadow), line, font=title_font, fill=(0, 0, 0))
        draw.text((x, y), line, font=title_font, fill=(255, 255, 255))
        top += line_height + spacing

    margin = int(width * 0.03)
    draw.text((margin, margin), "SAMPLE TEST CONTENT - NOT A REAL DOCUMENTARY",
              font=small_font, fill=(235, 235, 235))
    counter = f"Scene {scene_index} / {scene_count}"
    counter_width = draw.textlength(counter, font=small_font)
    draw.text((width - margin - counter_width, margin), counter, font=small_font, fill=(235, 235, 235))

    image.save(path, "PNG")
    return font_label
