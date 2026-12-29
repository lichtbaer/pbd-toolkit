"""Render paired synthetic scanner fixtures from frozen ImageGen backgrounds."""

import argparse
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from PIL import __version__ as pillow_version

from scripts.generate_p1 import MARKER, parse_case, write_json

SOURCE = Path(__file__).resolve().parents[1] / "eval/p3"
SIZE = (768, 512)
REGEX_TYPES = {
    "EMAIL",
    "PHONE",
    "IBAN",
    "BIC",
    "IP_ADDRESS",
    "CREDIT_CARD",
    "MRN",
    "SIGNAL_WORD",
}


@lru_cache(maxsize=4)
def background(sheet: str, tile: int) -> Image.Image:
    width, height = SIZE
    left, top = tile % 2 * width, tile // 2 * height
    with Image.open(SOURCE / f"{sheet}.png") as image:
        if image.size != (width * 2, height * 2) or tile not in range(4):
            raise ValueError(f"Invalid background {sheet}/{tile}")
        return image.crop((left, top, left + width, top + height)).convert("RGB")


def render(scene: dict, filled: bool) -> tuple[Image.Image, dict, list]:
    """The same marked line supplies the pixels, reference span and ink bounds."""
    ink = Image.new("RGB", SIZE, "white")
    lines, boxes = [], []
    hand = scene.get("handwriting", False)
    angle = scene.get("angle", 0)
    for x, y, size, marked, *alternative in scene["lines"]:
        match = MARKER.fullmatch(marked)
        needs_substitute = match is not None and match[1] != "SIGNAL_WORD"
        if len(alternative) != int(needs_substitute):
            raise ValueError(f"Expected a neutral substitute for each field: {marked}")
        line = alternative[0] if alternative and not filled else marked
        lines.append(line)
        value = MARKER.fullmatch(line)
        text = value[2] if value else line
        if hand:
            font = ImageFont.truetype(SOURCE / "Caveat.ttf", size)
            color = "#143f83"
        else:
            font = ImageFont.truetype(SOURCE / "Lato-Regular.ttf", size)
            color = "#124d62" if size < 22 or size > 35 else "#202934"
        mask = Image.new("L", SIZE)
        draw = ImageDraw.Draw(mask)
        stroke = int(size >= 35 and not hand)
        bounds = draw.textbbox(
            (x, y), text, font=font, anchor="lt", stroke_width=stroke
        )
        if min(bounds[:2]) < 0 or bounds[2] > SIZE[0] or bounds[3] > SIZE[1]:
            raise ValueError(f"Line outside template: {text}")
        draw.text((x, y), text, font=font, fill=255, anchor="lt", stroke_width=stroke)
        if angle:
            mask = mask.rotate(angle, resample=Image.Resampling.BICUBIC)
        if value:
            boxes.append(mask.getbbox())
        ink.paste(color, (0, 0, *SIZE), mask)
    identifier = scene["id"] + ("-filled" if filled else "-neutral")
    doc = parse_case(identifier, "\n".join(lines))
    if len(doc["annotations"]) != len(boxes):
        raise ValueError("Each annotated field must occupy its own line")
    return ImageChops.multiply(background(*scene["tile"]), ink), doc, boxes


def generate(root: Path) -> list[dict]:
    root.mkdir(exist_ok=True, parents=True)
    if any(root.iterdir()):
        raise ValueError(f"Use an empty output directory: {root}")
    for folder in ("original", "compact"):
        (root / folder).mkdir()
    scenes = yaml.safe_load((SOURCE / "scenes.yaml").read_text(encoding="utf-8"))
    if len({s["id"] for s in scenes}) != len(scenes):
        raise ValueError("Duplicate P3 scene ID")
    files, references, regex = [], [], []
    for scene in scenes:
        for filled in (True, False):
            image, doc, boxes = render(scene, filled)
            references.append(doc)
            annotations = doc["annotations"]
            regex.append(
                {
                    **doc,
                    "annotations": [a for a in annotations if a["type"] in REGEX_TYPES],
                }
            )
            small = image.resize((384, 256), Image.Resampling.LANCZOS).filter(
                ImageFilter.GaussianBlur(0.75)
            )
            for variant, ext, pixels in (
                ("original", "png", image),
                ("compact", "jpg", small),
            ):
                name = f"{variant}/{doc['id']}.{ext}"
                pixels.save(root / name, quality=55)
                fields = []
                for a, box in zip(annotations, boxes, strict=True):
                    x, y, right, bottom = box
                    if variant == "compact":
                        box = (x // 2, y // 2, (right + 1) // 2, (bottom + 1) // 2)
                    fields.append({**a, "box": box})
                files.append(
                    {
                        "file": name,
                        "id": doc["id"],
                        "scene": scene["id"],
                        "variant": variant,
                        "filled": filled,
                        "size": pixels.size,
                        "fields": fields,
                    }
                )
    write_json(root / "reference.json", references)
    write_json(root / "regex.json", regex)
    write_json(
        root / "manifest.json",
        {"generator": "p3-v1", "pillow": pillow_version, "files": files},
    )
    (root / "README.md").write_bytes((SOURCE / "README.md").read_bytes())
    checksums = "".join(
        f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("*"))
        if p.is_file()
    )
    (root / "SHA256SUMS").write_bytes(checksums.encode())
    return files


def package(root: Path, output: Path) -> None:
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError("Place the archive outside the generated corpus")
    output.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(output, "x") as archive:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                archive.writestr(
                    ZipInfo(p.relative_to(root).as_posix()),
                    p.read_bytes(),
                    compress_type=ZIP_DEFLATED,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/p3"))
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    generate(args.output)
    if args.archive:
        package(args.output, args.archive)
