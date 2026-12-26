"""Build two local MV3 packages without installing anything or accessing the network."""
import argparse
import io
import json
import re
import struct
import zlib
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SHELL = ("manifest.json", "background.js", "common.js", "transaction.js", "content.js",
         "popup.html", "popup.js", "options.html", "options.js", "ui.css")
ASSETS = ("engine.js", "facts.js", "rules.json")
OPTIONAL = "facts_data.json"
SIZES = (16, 32, 48, 128)


def regular(path, root):
    if not path.is_file() or path.resolve() != path or not path.is_relative_to(root):
        raise ValueError(f"Expected a regular checkout file: {path.name}")
    return path.read_bytes()


def version(data):
    lines = data.decode("utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("SKILL.md: missing front matter")
    header = lines[1:lines.index("---", 1)]
    in_metadata = False
    found = []
    for line in header:
        if not line.strip():
            continue
        if not line.startswith(" "):
            in_metadata = line.rstrip() == "metadata:"
        elif in_metadata:
            match = re.fullmatch(r"""  version:\s*(["']?)([0-9.]+)\1(?:[ \t]+#[^\r\n]*)?[ \t]*""", line)
            if match:
                found.append(match.group(2))
    if len(found) != 1 or not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", found[0]):
        raise ValueError("SKILL.md: expected one numeric metadata.version (major.minor.patch)")
    if any(int(part) > 65535 for part in found[0].split(".")) or found[0] == "0.0.0":
        raise ValueError("Invalid MV3 version")
    return found[0]


def chunk(kind, payload):
    return (struct.pack(">I", len(payload)) + kind + payload +
            struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))


def icons(source):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Для значков нужен локально установленный Pillow; сборщик не скачивает пакеты.") from exc
    with Image.open(io.BytesIO(source)) as im:
        if im.format != "PNG" or im.width != im.height or im.width > 4096:
            raise ValueError("Expected square PNG project icon, at most 4096 pixels per side")
        rgba = im.convert("RGBA")
        for size in SIZES:
            # Deterministic centre sampling. No embedded timestamp, ICC, EXIF or platform metadata.
            axis = [min(rgba.width - 1, (2*i+1)*rgba.width//(2*size)) for i in range(size)]
            rows = b"".join(b"\0" + bytes(c for x in axis for c in rgba.getpixel((x, y))) for y in axis)
            stream = bytearray(b"\x78\x01")
            for off in range(0, len(rows), 65535):
                block = rows[off:off+65535]
                stream.extend(struct.pack("<BHH", int(off + len(block) == len(rows)),
                                          len(block), 0xffff ^ len(block)))
                stream.extend(block)
            stream.extend(struct.pack(">I", zlib.adler32(rows) & 0xffffffff))
            yield (f"icons/{size}.png", b"\x89PNG\r\n\x1a\n" +
                   chunk(b"IHDR", struct.pack(">IIBBBBB", size,size,8,6,0,0,0)) +
                   chunk(b"IDAT", bytes(stream)) + chunk(b"IEND", b""))


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def zip_bytes(files):
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as z:
        for name in sorted(files):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = ZIP_STORED
            info.external_attr = 0o100644 << 16
            z.writestr(info, files[name])
    return out.getvalue()


def build(root, out):
    root = Path(root).resolve(strict=True)
    out = Path(out).absolute()
    if out != out.resolve() or (out.is_relative_to(root) and not out.is_relative_to(root / "dist")):
        raise ValueError("Use a clean non-symlink output under dist/ or outside the checkout")
    shell = root / "extension"
    forbidden = set(ASSETS) | {OPTIONAL}
    if any(p.name in forbidden for p in shell.rglob("*")):
        raise ValueError("Remove duplicate site assets from extension/")
    common = {name: regular(shell/name,root) for name in SHELL}
    site = root / "site" / "check"
    for name in ASSETS:
        common[name] = regular(site/name,root)
    if (site/OPTIONAL).exists():
        common[OPTIONAL] = regular(site/OPTIONAL,root)
    elif re.search(rb"""(?:fetch|require|import)\s*\(\s*["'](?:\./)?facts_data\.json["']""", common["facts.js"]):
        raise ValueError("facts.js refers to missing facts_data.json")
    json.loads(common["rules.json"])
    if OPTIONAL in common:
        json.loads(common[OPTIONAL])
    common.update(icons(regular(root/".claude-plugin"/"icon.png",root)))
    v = version(regular(root/"skills"/"humanizer-ru"/"SKILL.md",root))
    manifest = json.loads(common.pop("manifest.json"))
    if manifest["version"] != "0.0.0" or manifest["manifest_version"] != 3:
        raise ValueError("Source manifest must contain MV3 and the build placeholder")
    manifest["version"] = v
    chrome = {**common, "manifest.json": json_bytes(manifest)}
    firefox_manifest = {**manifest, "background": {"scripts": ["background.js"]},
                        "browser_specific_settings": {"gecko": {
                            "id": "humanizer-ru@vladimir-human.github.io",
                            "data_collection_permissions": {"required": ["none"]}}}}
    firefox = {**common, "manifest.json": json_bytes(firefox_manifest)}
    target = {out/name: data for name, data in chrome.items()}
    for browser, files in [("chrome", chrome), ("firefox", firefox)]:
        target[out.parent/f"humanizer-ru-extension-{browser}.zip"] = zip_bytes(files)
    # Never recursively clear the user's --out. Stale unpacked files could widen permissions.
    if out.exists():
        if not out.is_dir() or any(p.resolve() != p or
                                   (p.is_dir() and p != out/"icons") or
                                   (not p.is_dir() and p not in target)
                                   for p in out.rglob("*")):
            raise ValueError("Output contains unrecognised files or links; choose a fresh directory")
    if len(target) != len(chrome) + 2 or any(p == out for p in target):
        raise ValueError("Output paths collide")
    for path in target:
        if path.resolve() != path or (path.exists() and not path.is_file()):
            raise ValueError(f"Unsafe output path: {path.name}")
    for path, data in target.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return tuple(sorted(target, key=str))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT/"dist"/"extension",
                        help="unpacked Chromium directory; ZIPs are placed beside it")
    args = parser.parse_args()
    try:
        paths = build(ROOT,args.out)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Extension build failed: {exc}\n")
    for path in paths:
        if path.suffix == ".zip":
            print(path)


if __name__ == "__main__":
    main()
