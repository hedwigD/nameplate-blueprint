"""Save an editable SVG as a native Illustrator document on Windows."""

import argparse
import json
import ntpath
import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import chain, count
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize
from xml.etree import ElementTree as ET

from nameplate import XLINK, physical_size, svg_tree, tag, view_box, write_svg


PROG_ID = "Illustrator.Application"
GENERIC_TITLES = {"svg", "drawing", "nameplate", "nameplate drawing", "도면", "명판", "명판 도면"}


@dataclass(frozen=True)
class Artboard:
    width: float
    height: float
    objects: int


def available():
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROG_ID + r"\CLSID"):
            return True
    except OSError:
        return False


def connect():
    if not available():
        raise ValueError("이 PC에서 Illustrator 자동 저장 연결을 찾을 수 없습니다. Illustrator 설치를 확인하세요.")
    try:
        from win32com.client import Dispatch
    except ImportError as error:
        raise ValueError("Illustrator 연결에 필요한 pywin32를 설치하세요.") from error
    try:
        return Dispatch(PROG_ID)
    except Exception as error:
        raise ValueError(f"Illustrator에 연결하지 못했습니다. Illustrator를 연 뒤 다시 시도하세요. {error}") from error


# Operate on the document opened for this job. Preserve other open documents.
SAVE_SCRIPT = """
(function (job) {
    function inspect(doc) {
        if (doc.artboards.length !== 1) {
            throw Error("Expected one artboard.");
        }
        if (doc.rasterItems.length || doc.placedItems.length) {
            throw Error("Imported document contains raster or linked items.");
        }
        var frames = [];
        for (var i = 0; i < doc.textFrames.length; i++) {
            frames.push(doc.textFrames[i].contents);
        }
        var objects = doc.pathItems.length + doc.compoundPathItems.length + frames.length;
        if (!objects) {
            throw Error("No editable objects were imported.");
        }
        var bounds = doc.artboards[0].artboardRect;
        return [Math.abs(bounds[2] - bounds[0]), Math.abs(bounds[1] - bounds[3]), objects, frames.sort()];
    }
    function verify(data, width, height) {
        if (width !== null && (Math.abs(data[0] - width) > 0.3 ||
                              Math.abs(data[1] - height) > 0.3)) {
            throw Error("Imported artboard scale differs from the expected size. Actual pt: " +
                        data[0] + " x " + data[1] + ". Expected pt: " + width + " x " + height);
        }
    }
    var source = null;
    var reopened = null;
    try {
        source = app.open(new File(job.svg));
        var before = inspect(source);
        verify(before, job.width, job.height);
        if (job.hasLiveText && before[3].length === 0) {
            throw Error("Illustrator did not import the SVG text as editable text.");
        }
        var options = new IllustratorSaveOptions();
        options.pdfCompatible = true;
        source.saveAs(new File(job.ai), options);
        source.close(SaveOptions.DONOTSAVECHANGES);
        source = null;
        reopened = app.open(new File(job.ai));
        var after = inspect(reopened);
        verify(after, before[0], before[1]);
        if (after[2] !== before[2]) {
            throw Error("Editable object count changed after reopening the AI file.");
        }
        if (after[3].length !== before[3].length || after[3].join("\\u001F") !== before[3].join("\\u001F")) {
            throw Error("Editable text changed after reopening the AI file.");
        }
        return after.slice(0, 3).join("|");
    } finally {
        if (reopened !== null) reopened.close(SaveOptions.DONOTSAVECHANGES);
        if (source !== null) source.close(SaveOptions.DONOTSAVECHANGES);
    }
})(PAYLOAD);
"""


def read_artboard(message, expected):
    try:
        width, height, objects = str(message).split("|")
        data = Artboard(float(width), float(height), int(objects))
    except (TypeError, ValueError) as error:
        raise ValueError("Illustrator가 저장 검증 결과를 반환하지 않았습니다.") from error
    if not (0 < data.width < float("inf") and 0 < data.height < float("inf") and data.objects > 0):
        raise ValueError("Illustrator 도면의 크기와 편집 객체를 확인하지 못했습니다.")
    if expected[0] is not None and (
        abs(data.width - expected[0]) > .3 or abs(data.height - expected[1]) > .3
    ):
        raise ValueError("Illustrator에서 확인한 아트보드가 입력 치수와 다릅니다.")
    return data


def file_stem(value):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', " ", normalize("NFC", value))
    stem = " ".join(cleaned.split())[:80].strip(" .")
    if stem.lower().endswith(".ai"):
        stem = stem[:-3].rstrip(" .")
    return f"_{stem}" if stem and ntpath.isreserved(stem) else stem


def desktop_ai_destination(svg, desktop, project_name):
    root = svg_tree(svg.read_text(encoding="utf-8-sig"))
    headings = (group.findtext(tag("title"), "") for group in root.iter(tag("g"))
                if "heading" in group.get("id", "").lower())
    texts = ("".join(node.itertext()) for node in root.iter(tag("text")))
    for label in chain((root.findtext(tag("title"), ""),), headings, texts):
        stem = file_stem(label)
        if stem.casefold() not in GENERIC_TITLES and any(character.isalnum() for character in stem):
            break
    else:
        stem = file_stem(project_name) or "명판 도면"
    return desktop / "ai_blueprint" / date.today().isoformat() / f"{stem}.ai"


def has_live_text(node):
    if node.get("display") == "none" or node.get("visibility") in ("hidden", "collapse"):
        return False
    if node.tag == tag("text"):
        return any(text.strip() for text in node.itertext())
    return node.tag in (tag("svg"), tag("g")) and any(has_live_text(child) for child in node)


def save_ai(svg, output, width_mm=None, *, replace=False, open_after=False, unique=False):
    svg = svg.resolve()
    output = output.absolute() if unique else output.resolve()
    if output.suffix.lower() != ".ai":
        raise ValueError("출력 파일은 .ai 확장자를 사용하세요.")
    if unique and replace:
        raise ValueError("자동 파일명과 덮어쓰기를 동시에 지정할 수 없습니다.")
    if output.exists() and not (replace or unique):
        raise ValueError("출력 파일이 이미 있습니다. 새 이름을 지정하세요.")
    root = svg_tree(svg.read_text(encoding="utf-8-sig"))
    width_attribute = root.get("width", "").strip()
    if width_mm is None and width_attribute.endswith("mm"):
        width_mm = Decimal(width_attribute[:-2])
    physical_size(root, width_mm)
    _, _, view_width, view_height = view_box(root)
    if width_mm is None:
        expected = (None, None)
    else:
        points = width_mm * 72 / Decimal("25.4")
        expected = float(points), float(points * view_height / view_width)
        if any(not 0 < size < float("inf") for size in expected):
            raise ValueError("실측 크기를 포인트로 환산할 수 없습니다.")

    with TemporaryDirectory(prefix="nameplate-ai-", dir=output.parent) as directory:
        staging = Path(directory)
        source, native = staging / "drawing.svg", staging / "drawing.ai"
        # Illustrator's SVG importer requires XLink for reused shapes.
        for shape in root.iter(tag("use")):
            href = shape.attrib.pop("href", None)
            if href is not None:
                shape.set(f"{{{XLINK}}}href", href)
        write_svg(root, source)
        illustrator = connect()
        payload = {"svg": source.as_posix(), "ai": native.as_posix(),
                   "width": expected[0], "height": expected[1], "hasLiveText": has_live_text(root)}
        script = SAVE_SCRIPT.replace("PAYLOAD", json.dumps(payload, ensure_ascii=True))
        try:
            result = illustrator.DoJavaScript(script)
        except Exception as error:
            raise ValueError(f"Illustrator에서 열기·저장·재열기 검증을 마치지 못했습니다. {error}") from error
        board = read_artboard(result, expected)
        if not native.is_file() or native.stat().st_size == 0:
            raise ValueError("Illustrator가 AI 파일을 만들지 못했습니다.")
        # Windows rename without replace also protects against a file created during conversion.
        if replace:
            os.replace(native, output)
        elif unique:
            for index in count(1):
                candidate = output if index == 1 else output.with_name(f"{output.stem} ({index}){output.suffix}")
                if candidate.exists() or candidate.is_symlink():
                    continue
                try:
                    native.rename(candidate)
                except FileExistsError:
                    continue
                output = candidate
                break
        else:
            native.rename(output)

    warning = ""
    if open_after:
        try:
            illustrator.DoJavaScript(f'app.open(new File({json.dumps(output.as_posix())}));')
        except Exception:
            warning = "AI 파일은 저장됐습니다. Illustrator에서 저장한 파일을 직접 열어 주세요."
    return {"width_pt": board.width, "height_pt": board.height,
            "editable_objects": board.objects, "warning": warning, "output": str(output)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="설치된 Illustrator로 SVG를 열고 검증된 AI로 저장")
    parser.add_argument("svg", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width-mm", type=Decimal)
    naming = parser.add_mutually_exclusive_group()
    naming.add_argument("--replace", action="store_true")
    naming.add_argument("--unique", action="store_true")
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = save_ai(args.svg, args.output, args.width_mm, replace=args.replace, open_after=args.open, unique=args.unique)
    except (ValueError, OSError, ET.ParseError, ArithmeticError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
