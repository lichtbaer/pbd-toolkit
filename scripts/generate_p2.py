"""Generate and package P2 load, PDF, image, model and failure probes."""

import argparse
import gzip
import tarfile
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image, ImageDraw, ImageFont
from PIL import __version__ as pillow_version

from scripts.generate_p1 import cases, write_json
from scripts.p2_load import SEED, add_load_arguments, generate_load
from scripts.pdf_fixture import build_pdf

SOURCE = Path(__file__).resolve().parents[1] / "eval/p2"
IMAGE_TYPES = ("jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp")
EMAIL = "alice@example.test"
TEXT = "office@example.test"


def form(email: str, *, screen: bool = False) -> Image.Image:
    image = Image.new("RGB", (800, 280), "#f4f6fb" if screen else "white")
    draw = ImageDraw.Draw(image)
    heading = ImageFont.load_default(size=30)
    if screen:
        draw.rectangle((0, 0, 800, 72), fill="#15304b")
        draw.text((40, 16), "Account / Contact", font=heading, fill="white")
    else:
        draw.text((40, 16), "Contact form", font=heading, fill="black")
    draw.text((40, 94), "Email", font=heading, fill="black")
    draw.rectangle((40, 150, 760, 245), fill="white", outline="#9ca9b4", width=2)
    draw.text((64, 170), email, fill="black", font=ImageFont.load_default(size=46))
    return image


def media(root: Path) -> None:
    images = root / "images"
    pdf = root / "pdf"
    images.mkdir()
    pdf.mkdir()
    expected = {}
    for ext in IMAGE_TYPES:
        for kind in ("form", "screen"):
            for name, value in (("empty", ""), ("filled", EMAIL)):
                filename = f"{kind}-{name}.{ext}"
                form(value, screen=kind == "screen").save(images / filename)
                expected[filename] = [value] if value else []
    write_json(root / "images.json", expected)

    page = form(EMAIL)
    documents = {
        "scan.pdf": ([page], [], [EMAIL]),
        "mixed.pdf": ([TEXT, page], [TEXT], [TEXT, EMAIL]),
        "blank-form.pdf": ([form("")], [], []),
        "rotated.pdf": ([page.transpose(Image.Transpose.ROTATE_90)], [], [EMAIL]),
        "low-res.pdf": ([page.resize((144, 50))], [], [EMAIL]),
        "ambiguous.pdf": ([form("O0O0@example.test")], [], ["O0O0@example.test"]),
    }
    manifest = {}
    for name, (pages, native, ocr) in documents.items():
        (pdf / name).write_bytes(build_pdf(pages))
        manifest[name] = {
            "native": native,
            "ocr": ocr,
            "diagnostic": name in ("rotated.pdf", "low-res.pdf", "ambiguous.pdf"),
        }
    write_json(root / "pdf.json", manifest)


def controls(root: Path) -> None:
    folder = root / "controls"
    folder.mkdir()
    for name in ("legacy.7z", "legacy.doc", "locked.pdf"):
        (folder / name).write_bytes((SOURCE / name).read_bytes())
    buf = BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        entry = tarfile.TarInfo("contact.txt")
        data = b"inside@example.test"
        entry.size = len(data)
        tar.addfile(entry, BytesIO(data))
    (folder / "legacy.tar.gz").write_bytes(gzip.compress(buf.getvalue(), mtime=0))
    (folder / "broken.docx").write_bytes(b"PK\x03\x04truncated")
    (folder / "zz-readable.txt").write_bytes(b"next@example.test")
    write_json(
        root / "controls.json",
        {
            "unsupported_type": ["legacy.doc", "legacy.7z", "legacy.tar.gz"],
            "failed": ["locked.pdf", "broken.docx"],
            "scanned_completely": {"zz-readable.txt": ["next@example.test"]},
        },
    )


def generate(root: Path, count: int, seed: int = SEED, duplicates: int = 10) -> None:
    root.mkdir(exist_ok=True, parents=True)
    if any(root.iterdir()):
        raise ValueError(f"Use an empty output directory: {root}")
    generate_load(root, count, seed, duplicates)
    controls(root)
    media(root)
    write_json(root / "context_de.json", cases("context_de"))
    write_json(
        root / "version.json",
        {"generator": "p2-v1", "pillow": pillow_version, "seed": seed},
    )
    (root / "README.md").write_bytes((SOURCE / "README.md").read_bytes())
    checksums = "".join(
        f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("*"))
        if p.is_file()
    )
    (root / "SHA256SUMS").write_bytes(checksums.encode())


def package(root: Path, output: Path) -> None:
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError("Write the archive outside the scan corpus")
    output.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(output, "x") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                # ZipInfo uses a fixed timestamp independent of the source file.
                info = ZipInfo(path.relative_to(root).as_posix())
                archive.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_load_arguments(parser)
    parser.add_argument("--output", type=Path, default=Path("dist/p2"))
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    generate(args.output, args.count, args.seed, args.duplicates)
    if args.archive:
        package(args.output, args.archive)
