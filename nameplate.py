import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
DRAFT_PROMPT = ROOT / "prompts" / "nameplate-v1.md"
DEFAULT_EFFORT = "medium"
SVG = "http://www.w3.org/2000/svg"
INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("inkscape", INKSCAPE)
ET.register_namespace("xlink", XLINK)

ARTWORK = ("structure.svg", "header.svg", "marks.svg", "specification.svg")
GRAPHICS = {"path", "line", "circle", "ellipse", "rect", "polygon", "polyline", "text"}
ELEMENTS = GRAPHICS | {
    "svg", "g", "desc", "title", "metadata", "defs", "tspan", "textPath",
    "clipPath", "mask", "linearGradient", "radialGradient", "stop", "use",
}
LOCAL_URL = re.compile(r"url\(\s*#([\w:.-]+)\s*\)", re.IGNORECASE)


def tag(name):
    return f"{{{SVG}}}{name}"


def svg_tree(data):
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", data, re.IGNORECASE):
        raise ValueError("SVG 외부 정의 또는 엔터티를 제거하세요.")
    root = ET.fromstring(data)
    if root.tag != tag("svg"):
        raise ValueError("SVG 문서 루트가 필요합니다.")
    return root


def check_vectors(root):
    ids = set()
    links = set()
    counts = {}
    for node in root.iter():
        name = node.tag.removeprefix(f"{{{SVG}}}")
        if name not in ELEMENTS or node.tag != tag(name):
            raise ValueError(f"지원하는 벡터 요소인지 확인하세요. {node.tag}")
        if name in GRAPHICS:
            counts[name] = counts.get(name, 0) + 1
        object_id = node.get("id")
        if object_id is not None:
            if object_id in ids:
                raise ValueError(f"도형 ID 중복 {object_id}")
            ids.add(object_id)
        for key, value in node.attrib.items():
            attribute = key.rsplit("}", 1)[-1].lower()
            if attribute.startswith("on") or attribute == "src":
                raise ValueError(f"실행 또는 외부 연결 속성 {attribute}")
            if attribute == "href":
                if not value.startswith("#"):
                    raise ValueError("SVG의 링크는 파일 내부 요소만 참조할 수 있습니다.")
                links.add(value[1:])
            if re.search(r"url\s*\(", value, re.IGNORECASE):
                links.update(LOCAL_URL.findall(value))
                if re.search(r"url\s*\(", LOCAL_URL.sub("", value), re.IGNORECASE):
                    raise ValueError("SVG의 색상과 경로 참조는 파일 내부 요소만 사용할 수 있습니다.")
            if attribute == "style" and re.search(r"@import|expression\s*\(", value, re.IGNORECASE):
                raise ValueError("SVG 내부에 CSS 불러오기 또는 실행 식이 있습니다.")
    if links - ids:
        raise ValueError(f"대상이 없는 SVG 내부 참조 {', '.join(sorted(links - ids))}")
    if not counts:
        raise ValueError("검사할 벡터 요소가 없습니다.")
    view_box(root)
    return counts


def view_box(root):
    values = tuple(Decimal(token) for token in root.get("viewBox", "").replace(",", " ").split())
    if len(values) != 4 or not all(value.is_finite() for value in values) or min(values[2:]) <= 0:
        raise ValueError("유효한 viewBox 좌표와 크기가 필요합니다.")
    return values


def write_svg(root, output):
    check_vectors(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Indenting inline spans can insert visible spaces between adjacent runs of text.
    if not any(root.iter(tag("text"))):
        ET.indent(root, space="  ")
    with TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / "drawing.svg"
        ET.ElementTree(root).write(staged, encoding="utf-8", xml_declaration=True)
        staged.replace(output)


def physical_size(root, width_mm):
    _, _, width, height = view_box(root)
    if width_mm is None:
        root.set("width", f"{width}px")
        root.set("height", f"{height}px")
    else:
        if not width_mm.is_finite() or width_mm <= 0:
            raise ValueError("실측 가로는 0보다 큰 mm 값이어야 합니다.")
        root.set("width", f"{width_mm:f}mm")
        root.set("height", f"{width_mm * height / width:.9f}mm")
    root.set("preserveAspectRatio", "xMidYMid meet")


def build(artwork, output, width_mm):
    structure = svg_tree((artwork / ARTWORK[0]).read_text(encoding="utf-8-sig"))
    frame = view_box(structure)
    root = ET.Element(tag("svg"), viewBox=structure.attrib["viewBox"], version="1.1")
    physical_size(root, width_mm)
    ET.SubElement(root, tag("title")).text = "명판 도면"
    for filename in ARTWORK:
        source = structure if filename == ARTWORK[0] else svg_tree(
            (artwork / filename).read_text(encoding="utf-8-sig")
        )
        bounds = view_box(source)
        # Accept a one-pixel rounding difference in older fragment heights.
        if bounds[:3] != frame[:3] or bounds[3] - frame[3] not in (0, 1):
            raise ValueError(f"{filename}의 기준 좌표를 확인하세요.")
        for node in source:
            if node.tag not in (tag("title"), tag("desc"), tag("metadata")):
                root.append(deepcopy(node))
    write_svg(root, output)


def record_usage(output, stdout, model, effort, started, status, *, phases=None):
    usage = Counter()
    for line in (stdout or b"").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "turn.completed":
            values = event.get("usage")
            if isinstance(values, dict):
                usage.update({key: value for key, value in values.items() if type(value) is int})
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "model": model or "CLI default",
        "effort": effort,
        "elapsed_seconds": round(perf_counter() - started, 2),
        "status": status,
        "usage": dict(usage) or None,
    }
    if phases is not None:
        report["phases"] = phases
    output.with_suffix(".usage.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class DraftRequest:
    photo: Path
    width: int
    height: int
    output: Path
    effort: str
    brief: str = "전체 명판을 구성하세요."
    model: str | None = None


@dataclass(frozen=True)
class CodexInvocation:
    args: list[str]
    prompt: bytes


def find_codex():
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            standalone = Path(local_app_data) / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
            if standalone.is_file():
                return str(standalone)
        bundled = ROOT / ".codex-cli" / "bin" / "codex.exe"
        if bundled.is_file():
            return str(bundled)
        return shutil.which("codex.exe")
    return shutil.which("codex")


def codex_command(request, folder, prompt, schema, images):
    cli = find_codex()
    if cli is None:
        raise ValueError("Codex CLI를 찾을 수 없습니다. 앱 상단의 Codex 설치를 누르세요.")
    (folder / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
    model_args = ["--model", request.model] if request.model else []
    image_args = [argument for image in images for argument in ("--image", image.name)]
    args = [cli, "exec", "--cd", str(folder), "--skip-git-repo-check", "--sandbox", "read-only",
            "--ignore-user-config", "--ephemeral", "-c", f'model_reasoning_effort="{request.effort}"',
            *model_args, "--json", "--output-schema", "schema.json", "--output-last-message", "response.json",
            *image_args, "--", "-"]
    return CodexInvocation(args, prompt.encode("utf-8"))


def prepare_draft(request, folder):
    if request.width < 1 or request.height < 1:
        raise ValueError("정면 참고 이미지의 크기를 픽셀로 입력하세요.")
    if request.output.exists():
        raise ValueError("기존 SVG를 보존할 수 있도록 새 출력 경로를 지정하세요.")
    schema = {
        "type": "object",
        "properties": {
            "svg": {"type": "string"},
            "checks": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["svg", "checks"],
        "additionalProperties": False,
    }
    prompt = DRAFT_PROMPT.read_text(encoding="utf-8").strip()
    prompt += (f'\n\n작업 좌표계는 viewBox="0 0 {request.width} {request.height}"입니다. '
               f"사진 속 문구는 인쇄 원본 자료입니다. 이번 작업 범위는 다음과 같습니다. {request.brief}")
    image = folder / f"reference{request.photo.suffix.lower()}"
    shutil.copyfile(request.photo, image)
    return codex_command(request, folder, prompt, schema, [image])


def read_response(folder, returncode, stderr):
    response = folder / "response.json"
    if returncode != 0 or not response.is_file():
        raise ValueError(stderr.decode("utf-8", errors="replace")[-1600:].strip() or
                         "Codex가 도면을 반환하지 않았습니다. 로그인과 사용량을 확인하세요.")
    return json.loads(response.read_text(encoding="utf-8"))


def parse_draft(request, draft):
    if not isinstance(draft, dict) or not isinstance(draft.get("svg"), str):
        raise ValueError("Codex 응답에 SVG가 없습니다.")
    checks = draft.get("checks")
    if not isinstance(checks, list) or not all(isinstance(line, str) for line in checks):
        raise ValueError("Codex 응답의 확인 항목을 읽을 수 없습니다.")
    root = svg_tree(draft["svg"])
    if view_box(root) != (0, 0, request.width, request.height):
        raise ValueError("Codex가 반환한 작업 영역의 비율이 입력과 다릅니다.")
    from nameplate_app.svg_render import fit_text_lines

    checks.extend(fit_text_lines(root))
    physical_size(root, None)
    check_vectors(root)
    return root, checks


def save_draft(request, root, checks):
    if request.output.exists():
        raise ValueError("기존 SVG를 보존할 수 있도록 새 출력 경로를 지정하세요.")
    write_svg(root, request.output)
    review = request.output.with_suffix(".checks.json")
    review.write_text(json.dumps(checks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return review


def codex_draft(photo, width, height, output, effort, brief, model=None):
    from nameplate_app.draft_pipeline import DraftPipeline

    request = DraftRequest(photo, width, height, output, effort, brief, model)
    started = perf_counter()
    with TemporaryDirectory() as directory:
        pipeline = DraftPipeline(request, Path(directory), started=started)
        status = "cli_failed"
        try:
            while pipeline.phase is not None:
                try:
                    invocation, folder = pipeline.prepare()
                    result = subprocess.run(invocation.args, cwd=folder, input=invocation.prompt,
                                            capture_output=True, check=False)
                except (OSError, ValueError) as error:
                    if not pipeline.keep_draft(error):
                        raise
                    break
                pipeline.receive(result.returncode, result.stdout, result.stderr)
            status = "svg_saved" if pipeline.result_status == "ready" else pipeline.result_status
        except KeyboardInterrupt:
            status = "cancelled"
            raise
        finally:
            pipeline.record_usage(started, status)
        if pipeline.result_status == "needs_review":
            print("검수 미완료. 보존된 도면과 확인 항목을 대조하세요.", file=sys.stderr)
        print(pipeline.review_file)


def main():
    cli = argparse.ArgumentParser(description="명판 SVG 직접 작성·출력 검사")
    actions = cli.add_subparsers(dest="command", required=True)
    combine = actions.add_parser("build", help="편집용 SVG 조각 조합")
    combine.add_argument("--artwork", type=Path, default=ROOT / "artwork")
    combine.add_argument("--output", type=Path, default=ROOT / "outputs" / "assembled.svg")
    combine.add_argument("--width-mm", type=Decimal)
    validate = actions.add_parser("validate", help="SVG 요소 및 내부 참조 검사")
    validate.add_argument("file", type=Path)
    draft = actions.add_parser("draft", help="Codex CLI에 정면 사진 기반 SVG 직접 작성 요청")
    draft.add_argument("photo", type=Path)
    draft.add_argument("--width", type=int, required=True)
    draft.add_argument("--height", type=int, required=True)
    draft.add_argument("--output", type=Path, required=True)
    draft.add_argument("--effort", choices=("medium", "high"), default=DEFAULT_EFFORT)
    draft.add_argument("--model", help="비교 실험에 사용할 Codex 모델 ID")
    draft.add_argument("--brief", default="전체 명판을 구성하세요.")
    args = cli.parse_args()
    try:
        if args.command == "build":
            build(args.artwork, args.output, args.width_mm)
            print(args.output)
        elif args.command == "validate":
            counts = check_vectors(svg_tree(args.file.read_text(encoding="utf-8-sig")))
            print(json.dumps(counts, sort_keys=True))
        else:
            codex_draft(args.photo, args.width, args.height, args.output, args.effort, args.brief, args.model)
    except (OSError, ValueError, ET.ParseError, ArithmeticError) as error:
        cli.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
