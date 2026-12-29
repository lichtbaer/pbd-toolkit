"""Generate offline P4 visual, metadata, medical and machine-readable fixtures."""

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml
from PIL import Image, ImageDraw, ImageFont

from scripts.generate_p1 import write_json
from scripts.p4_formats import code_image, dicom, encoded, jpeg, special_formats

SOURCE = Path(__file__).resolve().parents[1] / "eval/p4"


def scenes():
    sheets = yaml.safe_load((SOURCE / "scenes.yaml").read_text(encoding="utf-8"))
    for sheet, rows in sheets.items():
        with Image.open(SOURCE / f"{sheet}.png") as source:
            if len(rows) != 6 or source.size != (1536, 1024):
                raise ValueError(f"Bad layout for {sheet}")
            for index, row in enumerate(rows):
                x, y = index % 3 * 512, index // 3 * 512
                yield sheet, row, source.crop((x, y, x + 512, y + 512)).convert("RGB")


def stamp(image, scene):
    out = image.copy()
    draw = ImageDraw.Draw(out)
    if "print" not in scene:
        draw.rectangle((0, 462, 511, 511), fill="white")
    x, y, size = scene.get("print", (17, 475, 26))
    kind, value = scene["field"]
    font = ImageFont.load_default(size=size)
    bounds = draw.textbbox((x, y), value, font=font, anchor="lt")
    if bounds[2] > image.width or bounds[3] > image.height:
        raise ValueError(f"Text exceeds {scene['id']}")
    draw.text((x, y), value, fill="black", font=font, anchor="lt")
    return out, {"type": kind, "value": value, "box": bounds}


def metadata(name, index):
    # Rotate single channels and include all three on the neutral landscape.
    tags = {
        "exif": {
            "artist": f"exif-{name}@example.test",
            "time": "2024:06:21 09:35:00",
            "serial": f"P4-TEST-{index:02}",
            "latitude": 1,
            "longitude": 1,
        },
        "iptc": f"iptc-{name}@example.test",
        "xmp": f"xmp-{name}@example.test",
    }
    if index % 4 == 3:
        return tags
    key = ("exif", "iptc", "xmp")[index % 4]
    return {key: tags[key]}


def generate(root: Path) -> list[dict]:
    root.mkdir(exist_ok=True, parents=True)
    if any(root.iterdir()):
        raise ValueError(f"Use an empty output directory: {root}")
    folder = root / "scan"
    rows = []

    def add(path, data, scene, *, visual=None, **channels):
        target = folder / path
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as stream:
            stream.write(data)
        rows.append(
            {
                "file": path,
                "scene": scene["id"],
                "visual": scene["visual"] if visual is None else visual,
                "face_boxes": scene.get("faces", []) if visual is None else [],
                "channels": channels,
            }
        )

    sources = {}
    for i, (sheet, scene, image) in enumerate(scenes()):
        name = scene["id"]
        sources[name] = (scene, image)
        marked, field = stamp(image, scene)
        tags = metadata(name, i)
        add(f"visual/{name}.jpg", jpeg(image, {}), scene)
        add(f"metadata/{name}.jpg", jpeg(image, tags), scene, metadata=tags)
        add(f"text/{name}.jpg", jpeg(marked, {}), scene, text=field)
        add(
            f"combined/{name}.jpg", jpeg(marked, tags), scene, text=field, metadata=tags
        )

        if "faces" in scene:
            masked = image.copy()
            for box in scene["faces"]:
                patch = masked.crop(box)
                masked.paste(
                    patch.resize((5, 5)).resize(patch.size, Image.Resampling.NEAREST),
                    box,
                )
            remaining = [v for v in scene["visual"] if v != "face"] + ["pixelated_face"]
            add(
                f"masked/{name}.jpg",
                jpeg(masked, {}),
                scene,
                visual=remaining,
                masked=scene["faces"],
            )
            if name == "portrait":
                thumb = encoded(image.resize((160, 160)), "JPEG")
                add(
                    "masked/thumbnail.jpg",
                    jpeg(masked, {}, thumb),
                    scene,
                    visual=remaining,
                    masked=scene["faces"],
                    thumbnail={"visual": ["face"], "size": [160, 160]},
                )

        if sheet == "medical":
            patient = {
                "PatientName": "^".join(reversed(field["value"].split()))
                if field["type"] == "PERSON"
                else "Test^Muster",
                "PatientID": field["value"].split()[-1]
                if field["type"] == "MRN"
                else f"P4TEST{i:02}",
                "PatientBirthDate": "19850314",
            }
            for variant in ("empty", "header", "burned", "both"):
                burned = variant in ("both", "burned")
                header = patient if variant in ("both", "header") else {}
                data = dicom(marked if burned else image, name, variant, header)
                channels = {"dicom": header} if header else {}
                if burned:
                    channels["text"] = field
                suffix = "dicom" if variant == "both" else "dcm"
                add(f"dicom/{name}-{variant}.{suffix}", data, scene, **channels)

    # A fully covered foreground can still have identifying data in metadata.
    scene, image = sources["print"]
    add(
        "masked/print.jpg",
        jpeg(Image.new("RGB", image.size, "black"), metadata("print", 0)),
        scene,
        visual=[],
        metadata=metadata("print", 0),
        masked=[[0, 0, 512, 512]],
    )

    for sym, name, positive in (
        ("qr", "parcel", "qr@example.test"),
        ("code128", "band", "MRN: DEMOAF"),
    ):
        scene, image = sources[name]
        for mode in ("plain", "rotated", "neutral", "combined"):
            payload = "PART-BLUE" if mode == "neutral" else positive
            coded = code_image(image, sym, payload)
            if mode == "rotated":
                coded = coded.transpose(Image.Transpose.ROTATE_90)
            channels = {
                "code": {
                    "format": sym,
                    "payload": payload,
                    "sensitive": mode != "neutral",
                }
            }
            tags = {}
            if mode == "combined":
                tags = metadata(name, 3)
                channels["metadata"] = tags
            add(f"codes/{sym}-{mode}.jpg", jpeg(coded, tags), scene, **channels)

    scene, lake = sources["lake"]
    add(
        "path/route@example.test.jpg",
        jpeg(lake, {}),
        scene,
        filename="route@example.test",
    )
    add("path/Alva_Testsee/scan.jpg", jpeg(lake, {}), scene, directory="Alva_Testsee")
    brain, scan = sources["brain"]
    contact, field = stamp(lake, scene)
    for ext, data, tags in special_formats(lake, scan, contact):
        channels = {"metadata": tags} if tags else {}
        if ext in ("tiff", "heif"):
            channels["text"] = {**field, "page": 2 if ext == "tiff" else 1}
        add(
            f"formats/sample.{ext}",
            data,
            brain if ext in ("nii", "nrrd") else scene,
            **channels,
        )

    write_json(
        root / "manifest.json", {"version": "p4-v1", "synthetic": True, "files": rows}
    )
    (root / "README.md").write_bytes((SOURCE / "README.md").read_bytes())
    checksums = "".join(
        f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("*"))
        if p.is_file()
    )
    (root / "SHA256SUMS").write_bytes(checksums.encode())
    return rows


def package(root: Path, output: Path) -> None:
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError("Keep the ZIP outside the corpus")
    output.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(output, "x") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.writestr(
                    ZipInfo(path.relative_to(root).as_posix()),
                    path.read_bytes(),
                    compress_type=ZIP_DEFLATED,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/p4"))
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    generate(args.output)
    if args.archive:
        package(args.output, args.archive)
