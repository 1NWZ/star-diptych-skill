#!/usr/bin/env python3
"""Place a photo behind star-shaped cutouts and build a two-panel PNG poster."""

import argparse
import io
import math
import os
from pathlib import Path
import random
import re
from struct import iter_unpack
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageChops, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps


RESAMPLE = Image.Resampling.LANCZOS
PAPER = (249, 247, 240)


def mix_color(first, second, amount):
    return tuple(round(a + (b - a) * amount) for a, b in zip(first, second))


def paper_tone(accent):
    red, green, blue = accent
    lightness = 0.299 * red + 0.587 * green + 0.114 * blue
    tint = min(0.34, 42 / max(1, 247 - lightness))
    return mix_color(PAPER, accent, tint)


def read_photo(path):
    with Image.open(path) as opened:
        if getattr(opened, "is_animated", False):
            raise ValueError("请先导出一张静态帧。")
        photo = ImageOps.exif_transpose(opened)
        rgba = photo.convert("RGBA")
        profile = photo.info.get("icc_profile")
        if profile:
            try:
                rgb = ImageCms.profileToProfile(
                    photo if photo.mode in ("RGB", "CMYK", "L", "LAB") else rgba.convert("RGB"),
                    io.BytesIO(profile),
                    ImageCms.createProfile("sRGB"),
                    outputMode="RGB",
                )
                rgb.putalpha(rgba.getchannel("A"))
                rgba = rgb
            except (ImageCms.PyCMSError, OSError):
                pass
        if not rgba.getchannel("A").getbbox():
            raise ValueError("源图完全透明，请换一张包含可见内容的照片。")
        return rgba


def photo_accent(photo):
    sample = fit_inside(photo, (96, 96))
    visible = [(r, g, b) for r, g, b, a in iter_unpack("4B", sample.tobytes()) if a >= 96]
    if not visible:
        return (130, 123, 114)
    midtones = [rgb for rgb in visible if max(rgb) > 45 and min(rgb) < 220]
    chromatic = [rgb for rgb in midtones if max(rgb) - min(rgb) >= 16]
    candidates = chromatic or midtones or visible
    swatches = Image.new("RGB", (len(candidates), 1))
    swatches.putdata(candidates)
    reduced = swatches.quantize(colors=5).convert("RGB")
    return max(reduced.getcolors(maxcolors=5))[1]


def fit_inside(photo, size):
    scale = min(size[0] / photo.width, size[1] / photo.height)
    dimensions = (max(1, round(photo.width * scale)), max(1, round(photo.height * scale)))
    return photo.resize(dimensions, RESAMPLE)


def cover(photo, size, focus):
    width, height = photo.size
    scale = min(width / size[0], height / size[1])
    crop_width = size[0] * scale
    crop_height = size[1] * scale
    left = max(0, min(width - crop_width, width * focus[0] - crop_width / 2))
    top = max(0, min(height - crop_height, height * focus[1] - crop_height / 2))
    crop = (left, top, min(width, left + crop_width), min(height, top + crop_height))
    return photo.resize(size, RESAMPLE, box=crop)


def soften_highlights(photo, accent, strength):
    if strength == 0:
        return photo
    brightness = ImageOps.grayscale(photo)
    highlight = brightness.point(lambda value: max(0, round((value - 145) * 255 / 110)))
    dark = Image.new("RGB", photo.size)
    light = Image.composite(photo, dark, highlight)
    halo = light.filter(ImageFilter.GaussianBlur(max(1, min(photo.size) * 0.025)))
    lit = Image.blend(photo, ImageChops.screen(photo, halo), strength)
    veil = Image.new("RGB", photo.size, mix_color((255, 252, 246), accent, 0.24))
    return Image.blend(lit, veil, strength * 0.075)


def make_paper(size, color, path):
    if path is None:
        source = random.Random(31).randbytes(size[0] * size[1])
        texture = Image.frombytes("L", size, source)
        grain = texture.point(lambda value: 128 + round((value - 128) * 0.045))
    else:
        with Image.open(path) as opened:
            texture = ImageOps.fit(ImageOps.grayscale(opened), size, method=RESAMPLE)
        texture = ImageOps.autocontrast(texture, cutoff=2)
        grain = texture.point(lambda value: 128 + round((value - 128) * 0.065))
    grain_rgb = Image.merge("RGB", (grain, grain, grain))
    return ImageChops.add(Image.new("RGB", size, color), grain_rgb, offset=-128)


def available_font(requested):
    if requested:
        ImageFont.truetype(str(requested), 16)
        return str(requested)
    candidates = (
        "/System/Library/Fonts/Supplemental/SnellRoundhand.ttc",
        "/System/Library/Fonts/Supplemental/Brush Script.ttf",
        str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoesc.ttf"),
        "Z003-MediumItalic.otf",
        "URWChanceryL-MediItal.ttf",
    )
    for candidate in candidates:
        try:
            ImageFont.truetype(candidate, 16)
            return candidate
        except OSError:
            continue
    raise ValueError("找不到连笔手写字体，请用 --font 指定可读的英文字体文件。")


def lettering_mask(size, word, font_path):
    width, height = size
    low, high = 6, round(height * 0.62)
    chosen = None
    while low <= high:
        middle = (low + high) // 2
        font = ImageFont.truetype(font_path, middle)
        x0, y0, x1, y1 = font.getbbox(word)
        if x1 - x0 <= width * 0.75 and y1 - y0 <= height * 0.41:
            chosen = font, (x0, y0, x1, y1)
            low = middle + 1
        else:
            high = middle - 1
    if chosen is None:
        raise ValueError("当前尺寸放不下这个单词，请增大画幅或换一款较窄的字体。")
    font, (x0, y0, x1, y1) = chosen
    origin = (round((width - x1 - x0) / 2), round(height * 0.50 - (y1 + y0) / 2))
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).text(origin, word, font=font, fill=255)
    if not mask.getbbox():
        raise ValueError("当前字体未能绘制这个单词，请换一款支持英文字母的字体。")
    return mask


def stroke_centerline(mask):
    """Thin the calligraphy guide to a one-pixel-wide set of strokes."""
    pixels = np.pad(np.asarray(mask) > 64, 1).astype(np.uint8)
    center = pixels[1:-1, 1:-1]
    while True:
        changed = False
        for second_pass in (False, True):
            north, northeast, east = pixels[:-2, 1:-1], pixels[:-2, 2:], pixels[1:-1, 2:]
            south_east, south, south_west = pixels[2:, 2:], pixels[2:, 1:-1], pixels[2:, :-2]
            west, north_west = pixels[1:-1, :-2], pixels[:-2, :-2]
            ring = (north, northeast, east, south_east, south, south_west, west, north_west)
            neighbors = sum(ring)
            transitions = sum(
                (before == 0) & (after == 1)
                for before, after in zip(ring, ring[1:] + ring[:1])
            )
            if second_pass:
                preserve_shape = (north * east * west == 0) & (north * south * west == 0)
            else:
                preserve_shape = (north * east * south == 0) & (east * south * west == 0)
            remove = (center == 1) & (neighbors >= 2) & (neighbors <= 6)
            remove &= (transitions == 1) & preserve_shape
            if remove.any():
                center[remove] = 0
                changed = True
        if not changed:
            return np.argwhere(center)


def spaced_centers(points, spacing):
    """Cover the strokes with evenly spread centers, including fine flourishes."""
    if not len(points):
        return []
    nearest = np.full(len(points), np.inf)
    centers = []
    while nearest.max() >= spacing ** 2:
        point = points[nearest.argmax()]
        centers.append((int(point[1]), int(point[0])))
        squared_distance = ((points - point) ** 2).sum(axis=1)
        np.minimum(nearest, squared_distance, out=nearest)
    return centers


def draw_star(draw, x, y, radius, angle):
    vertices = []
    for corner in range(10):
        rotation = angle + corner * math.pi / 5
        length = radius if corner % 2 == 0 else radius * 0.46
        vertices.append((3 * (x + math.cos(rotation) * length), 3 * (y + math.sin(rotation) * length)))
    draw.polygon(vertices, fill=255)


def star_cutouts(guide):
    width, height = guide.size
    left, top, right, bottom = guide.getbbox()
    points = stroke_centerline(guide.crop((left, top, right, bottom)))
    spacing = max(2, min(width, height * 1.5) * 0.013)
    centers = spaced_centers(points, spacing)
    large = Image.new("L", (width * 3, height * 3))
    draw = ImageDraw.Draw(large)
    rng = random.Random(91)
    for x, y in centers:
        draw_star(draw, x + left, y + top, rng.uniform(0.50, 0.66) * spacing, rng.uniform(-2, -1.1))
    accents = (
        (0.09, 0.26), (0.18, 0.15), (0.34, 0.23), (0.52, 0.13), (0.71, 0.23),
        (0.90, 0.12), (0.92, 0.40), (0.08, 0.67), (0.23, 0.80), (0.40, 0.73),
        (0.58, 0.85), (0.77, 0.73), (0.91, 0.85),
    )
    absolute_centers = [(x + left, y + top) for x, y in centers]
    for x_fraction, y_fraction in accents:
        x, y = width * x_fraction, height * y_fraction
        if all((x - cx) ** 2 + (y - cy) ** 2 > (spacing * 2.5) ** 2 for cx, cy in absolute_centers):
            draw_star(draw, x, y, rng.uniform(0.51, 0.79) * spacing, rng.uniform(-2, -1.1))
    return large.resize(guide.size, RESAMPLE)


def recessed_stars(paper, reveal, stars, accent):
    depth = max(1, round(min(stars.size) / 400))
    shifted = Image.new("L", stars.size)
    shifted.paste(stars, (depth, depth))
    cast = ImageChops.subtract(stars, shifted).filter(ImageFilter.GaussianBlur(depth * 0.42))
    cast = cast.point(lambda value: round(value * 0.66))
    shadow = Image.new("RGB", stars.size, mix_color((52, 39, 30), accent, 0.24))
    recessed = Image.composite(shadow, reveal, cast)
    return Image.composite(recessed, paper, stars)


def echo_stars(photo, stars, accent):
    mask = Image.new("L", photo.size)
    mask.paste(stars, (0, 0))
    pale = Image.new("RGB", photo.size, mix_color((250, 245, 229), accent, 0.06))
    edge = ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(3)), mask)
    edge = edge.filter(ImageFilter.GaussianBlur(0.65)).point(lambda value: round(value * 0.25))
    shade = Image.new("RGB", photo.size, mix_color((103, 88, 76), accent, 0.38))
    traced = Image.composite(shade, photo, edge)
    opacity = mask.point(lambda value: round(value * 0.87))
    return Image.composite(pale, traced, opacity)


def compose(args):
    source = read_photo(args.source)
    accent = args.accent or photo_accent(source)
    paper_color = args.paper_color or paper_tone(accent)
    gutter = mix_color(paper_color, accent, 0.30)
    flattened = Image.new("RGB", source.size, gutter)
    flattened.paste(source.convert("RGB"), mask=source.getchannel("A"))

    width, height = args.size
    upper_size = (width, height // 2)
    lower_size = (width, height - upper_size[1])
    paper = make_paper(upper_size, paper_color, args.texture)
    font_path = available_font(args.font)
    stars = star_cutouts(lettering_mask(upper_size, args.word, font_path))
    reveal = cover(flattened, upper_size, args.letter_focus or args.focus)
    ink_color = mix_color((62, 52, 48), accent, 0.53)
    ink = Image.new("RGB", upper_size, ink_color)
    tint = ImageOps.grayscale(reveal).point(lambda value: 72 + round(max(0, value - 155) * 0.72))
    reveal = Image.composite(ink, reveal, tint)
    upper = recessed_stars(paper, reveal, stars, accent)

    if args.photo_fit == "cover":
        lower = cover(flattened, lower_size, args.focus)
        lower = soften_highlights(lower, accent, args.glow)
    else:
        contained = fit_inside(flattened, lower_size)
        contained = soften_highlights(contained, accent, args.glow)
        lower = Image.new("RGB", lower_size, gutter)
        offset = tuple((outer - inner) // 2 for outer, inner in zip(lower_size, contained.size))
        lower.paste(contained, offset)
    lower = echo_stars(lower, stars, accent)

    poster = Image.new("RGB", args.size)
    poster.paste(upper, (0, 0))
    poster.paste(lower, (0, upper_size[1]))
    return poster


def parse_size(value):
    match = re.fullmatch(r"(\d+)[xX×](\d+)", value)
    if not match or min(map(int, match.groups())) < 64:
        raise argparse.ArgumentTypeError("尺寸格式为 1200x1600，两个边长均至少为 64 像素。")
    return tuple(map(int, match.groups()))


def parse_color(value):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise argparse.ArgumentTypeError("色值格式为 #687b83。")
    return tuple(int(value[start : start + 2], 16) for start in (1, 3, 5))


def unit_interval(value):
    number = float(value)
    if not 0 <= number <= 1:
        raise argparse.ArgumentTypeError("输入值须在 0 到 1 之间。")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="用户原图")
    parser.add_argument("word", help="一个英文单词")
    parser.add_argument("output", type=Path, help="海报 PNG 输出路径")
    parser.add_argument("--photo-fit", choices=("contain", "cover"), default="contain")
    parser.add_argument("--focus", type=unit_interval, nargs=2, default=(0.5, 0.5))
    parser.add_argument("--letter-focus", type=unit_interval, nargs=2)
    parser.add_argument("--glow", type=unit_interval, default=0.24)
    parser.add_argument("--accent", type=parse_color)
    parser.add_argument("--paper-color", type=parse_color, help="从源图取样并调浅的上屏纸面色")
    parser.add_argument("--font", type=Path)
    parser.add_argument("--texture", type=Path)
    parser.add_argument("--size", type=parse_size, default=(1200, 1600))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z]+", args.word):
        parser.error("单词须为一行连续英文字母。")
    if args.output.suffix.lower() != ".png":
        parser.error("输出文件扩展名须为 .png。")
    inputs = (args.source, args.texture, args.font)
    if any(p is not None and p.resolve() == args.output.resolve() for p in inputs):
        parser.error("输出路径须与输入文件不同。")
    try:
        poster = compose(args)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as temporary:
            draft = Path(temporary) / "poster.png"
            poster.save(draft, format="PNG")
            draft.replace(args.output)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        parser.exit(1, f"合成失败：{error}\n")
    print(args.output)


if __name__ == "__main__":
    main()
