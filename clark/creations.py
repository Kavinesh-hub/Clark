"""Pictures and 3D models that Clark makes on request, saved in the data folder and shown in the chat."""
from __future__ import annotations

import json
import math
import os
import re
import struct
import time
from pathlib import Path

_S = {"type": "string"}
_NUMS = {"type": "array", "items": {"type": "number"}}
MODEL_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["title", "parts"],
    "properties": {"title": _S, "parts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["name", "shape", "position", "size", "rotation", "color"],
        "properties": {"name": _S,
                       "shape": {"type": "string", "enum": ["box", "sphere", "cylinder", "cone", "torus"]},
                       "position": _NUMS, "size": _NUMS, "rotation": _NUMS, "color": _S}}}},
}
SHAPES = ("box", "sphere", "cylinder", "cone", "torus")
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
NAME = re.compile(r"(image|model)-\d+\.(png|jpg|webp|glb)")
CONTENT_TYPE = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "glb": "model/gltf-binary"}


# ---------------------------------------------------------------- shapes (unit size, centred on the origin)

def _box():
    faces = [((0, 0, 1), (-.5, -.5, .5), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (.5, -.5, -.5), (-1, 0, 0), (0, 1, 0)),
             ((1, 0, 0), (.5, -.5, .5), (0, 0, -1), (0, 1, 0)), ((-1, 0, 0), (-.5, -.5, -.5), (0, 0, 1), (0, 1, 0)),
             ((0, 1, 0), (-.5, .5, .5), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (-.5, -.5, -.5), (1, 0, 0), (0, 0, 1))]
    v, n, i = [], [], []
    for normal, origin, u, w in faces:
        base = len(v)
        for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
            v.append(tuple(origin[k] + u[k] * a + w[k] * b for k in range(3)))
            n.append(normal)
        i += [base, base + 1, base + 2, base, base + 2, base + 3]
    return v, n, i


def _sphere(rings=14, segments=24):
    v, n, i = [], [], []
    for r in range(rings + 1):
        phi = math.pi * r / rings
        for s in range(segments + 1):
            theta = 2 * math.pi * s / segments
            x, y, z = math.sin(phi) * math.cos(theta), math.cos(phi), math.sin(phi) * math.sin(theta)
            v.append((x * .5, y * .5, z * .5))
            n.append((x, y, z))
    for r in range(rings):
        for s in range(segments):
            a = r * (segments + 1) + s
            b = a + segments + 1
            i += [a, b, a + 1, a + 1, b, b + 1]
    return v, n, i


def _round(top_radius, segments=28):
    """A cylinder (top_radius .5) or a cone (top_radius 0): height 1 along Y, base radius .5."""
    v, n, i = [], [], []
    slope = .5 / 1.0 if top_radius == 0 else 0.0
    for s in range(segments + 1):
        theta = 2 * math.pi * s / segments
        c, sn = math.cos(theta), math.sin(theta)
        length = math.sqrt(1 + slope * slope)
        normal = (c / length, slope / length, sn / length)
        v.append((c * .5, -.5, sn * .5)); n.append(normal)
        v.append((c * top_radius, .5, sn * top_radius)); n.append(normal)
    for s in range(segments):
        a = s * 2
        i += [a, a + 1, a + 2, a + 2, a + 1, a + 3]
    for y, ny, flip in ((-.5, -1, False), (.5, 1, True)):
        if y > 0 and top_radius == 0:
            continue
        centre = len(v)
        v.append((0, y, 0)); n.append((0, ny, 0))
        radius = .5 if y < 0 else top_radius
        for s in range(segments + 1):
            theta = 2 * math.pi * s / segments
            v.append((math.cos(theta) * radius, y, math.sin(theta) * radius)); n.append((0, ny, 0))
        for s in range(segments):
            a, b = centre + 1 + s, centre + 2 + s
            i += [centre, b, a] if not flip else [centre, a, b]
    return v, n, i


def _torus(major=.35, minor=.15, rings=28, sides=14):
    v, n, i = [], [], []
    for r in range(rings + 1):
        u = 2 * math.pi * r / rings
        for s in range(sides + 1):
            w = 2 * math.pi * s / sides
            x = (major + minor * math.cos(w)) * math.cos(u)
            z = (major + minor * math.cos(w)) * math.sin(u)
            y = minor * math.sin(w)
            v.append((x, y, z))
            n.append((math.cos(w) * math.cos(u), math.sin(w), math.cos(w) * math.sin(u)))
    for r in range(rings):
        for s in range(sides):
            a = r * (sides + 1) + s
            b = a + sides + 1
            i += [a, b, a + 1, a + 1, b, b + 1]
    return v, n, i


def _unit(shape: str):
    return {"box": _box, "sphere": _sphere, "cylinder": lambda: _round(.5), "cone": lambda: _round(0.0),
            "torus": _torus}[shape]()


def _rotation(degrees):
    rx, ry, rz = (math.radians(a) for a in degrees)
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    # R = Rz * Ry * Rx
    return [[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
            [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
            [-sy, cy * sx, cy * cx]]


def _apply(m, p):
    return tuple(m[r][0] * p[0] + m[r][1] * p[1] + m[r][2] * p[2] for r in range(3))


def _vec3(values, default):
    try:
        found = [float(x) for x in values][:3]
    except (TypeError, ValueError):
        found = []
    return tuple(found + list(default[len(found):])) if found else tuple(default)


def _colour(text: str):
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(text or "").strip())
    value = match[1] if match else "9aa7bd"
    return [int(value[k:k + 2], 16) / 255 for k in (0, 2, 4)] + [1.0]


def part_mesh(part: dict):
    shape = part.get("shape") if part.get("shape") in SHAPES else "box"
    size = tuple(max(0.01, min(20.0, abs(x))) for x in _vec3(part.get("size"), (1, 1, 1)))
    position = _vec3(part.get("position"), (0, 0, 0))
    rotation = _rotation(_vec3(part.get("rotation"), (0, 0, 0)))
    vertices, normals, indices = _unit(shape)
    out_v, out_n = [], []
    for v, n in zip(vertices, normals):
        scaled = (v[0] * size[0], v[1] * size[1], v[2] * size[2])
        r = _apply(rotation, scaled)
        out_v.append((r[0] + position[0], r[1] + position[1], r[2] + position[2]))
        inverse = _apply(rotation, (n[0] / size[0], n[1] / size[1], n[2] / size[2]))
        length = math.sqrt(sum(c * c for c in inverse)) or 1.0
        out_n.append(tuple(c / length for c in inverse))
    return out_v, out_n, indices


# ---------------------------------------------------------------- the .glb file

def build_glb(parts: list[dict]) -> bytes:
    """One binary glTF (.glb) with a coloured mesh for every part. Opens in Blender, Windows 3D Viewer, phones."""
    binary = bytearray()
    views, accessors, primitives, materials = [], [], [], []

    def add(data: bytes, target: int, kind: str, component: int, count: int, extra=None):
        while len(binary) % 4:
            binary.append(0)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data), "target": target})
        binary.extend(data)
        accessor = {"bufferView": len(views) - 1, "componentType": component, "count": count, "type": kind}
        accessor.update(extra or {})
        accessors.append(accessor)
        return len(accessors) - 1

    for part in parts[:80]:
        vertices, normals, indices = part_mesh(part)
        flat = [c for v in vertices for c in v]
        low = [min(v[k] for v in vertices) for k in range(3)]
        high = [max(v[k] for v in vertices) for k in range(3)]
        position = add(struct.pack(f"<{len(flat)}f", *flat), 34962, "VEC3", 5126, len(vertices),
                       {"min": low, "max": high})
        normal = add(struct.pack(f"<{len(vertices) * 3}f", *[c for n in normals for c in n]), 34962, "VEC3", 5126,
                     len(normals))
        index = add(struct.pack(f"<{len(indices)}I", *indices), 34963, "SCALAR", 5125, len(indices))
        materials.append({"name": str(part.get("name", "part"))[:40],
                          "pbrMetallicRoughness": {"baseColorFactor": _colour(part.get("color", "")),
                                                   "metallicFactor": 0.1, "roughnessFactor": 0.6}})
        primitives.append({"attributes": {"POSITION": position, "NORMAL": normal}, "indices": index,
                           "material": len(materials) - 1})
    if not primitives:
        raise ValueError("The model came back empty. Please try again.")
    document = {"asset": {"version": "2.0", "generator": "Clark"}, "scene": 0, "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0}], "meshes": [{"primitives": primitives}], "materials": materials,
                "buffers": [{"byteLength": len(binary)}], "bufferViews": views, "accessors": accessors}
    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    binary.extend(b"\0" * (-len(binary) % 4))
    total = 12 + 8 + len(text) + 8 + len(binary)
    return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(binary), b"BIN\0") + bytes(binary))


# ---------------------------------------------------------------- the maker

class Creations:
    def __init__(self, folder: Path, brain):
        self.folder = Path(folder) / "creations"
        self.brain = brain

    def _path(self, kind: str, extension: str) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        number = int(time.time() * 1000) % 10**10
        return self.folder / f"{kind}-{number}.{extension}"

    def picture(self, prompt: str) -> dict:
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("What should the picture show?")
        try:
            data, media = self.brain.generate_image(prompt)
        except Exception as error:               # the key may not include image drawing: try the free backup
            data, media = _backup_picture(prompt, error)
        path = self._path("image", IMAGE_TYPES.get(media, "png"))
        path.write_bytes(data)
        return {"kind": "image", "title": prompt[:80], "url": f"/creations/{path.name}"}

    def model(self, description: str) -> dict:
        """A realistic textured 3D model: draw the object, then a free picture-to-3D service builds it."""
        description = (description or "").strip()
        if not description:
            raise ValueError("What should the 3D model be?")
        shot = (f"{description}. One single object, full view from a three-quarter angle, centred, "
                "plain white background, soft even studio lighting, highly detailed, realistic, no shadow on the floor.")
        data, media = self.brain.generate_image(shot)
        source = self._path("image", IMAGE_TYPES.get(media, "png"))
        source.write_bytes(data)
        glb = image_to_glb(source, SPACES)
        path = self._path("model", "glb")
        path.write_bytes(glb)
        return {"kind": "model", "title": description[:80], "url": f"/creations/{path.name}",
                "preview": f"/creations/{source.name}"}

    def file(self, name: str) -> Path | None:
        if not NAME.fullmatch(name or ""):
            return None
        path = self.folder / name
        return path if path.is_file() else None


# ---------------------------------------------------------------- free picture-to-3D services

SPACES = [s.strip() for s in os.environ.get("CLARK_3D_SPACES", "tencent/Hunyuan3D-2,stabilityai/stable-fast-3d,"
                                            "trellis-community/TRELLIS,VAST-AI/TripoSR").split(",") if s.strip()]


class ThreeDError(Exception):
    pass


def _backup_picture(prompt: str, first_error) -> tuple[bytes, str]:
    import urllib.parse
    import urllib.request
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:600])
           + "?width=1024&height=1024&nologo=true")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Clark"}), timeout=90) as r:
            data, media = r.read(), r.headers.get("Content-Type", "image/png").split(";")[0]
    except Exception:
        raise first_error from None
    if media not in IMAGE_TYPES or len(data) < 1000:
        raise first_error
    return data, media


def _find_glb(value):
    """The first .glb path found anywhere in whatever the service returned."""
    if isinstance(value, str) and value.lower().endswith(".glb"):
        return value
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            found = _find_glb(item)
            if found:
                return found
    return None


def _endpoints(client):
    """Endpoints that take a picture, best guesses first (the ones that look like 3D building)."""
    info = client.view_api(return_format="dict", print_info=False) or {}
    found = []
    for group in ("named_endpoints", "unnamed_endpoints"):
        for name, spec in (info.get(group) or {}).items():
            params = spec.get("parameters") or []
            if any((p.get("python_type", {}).get("type") or "").lower() in ("filepath", "file") or
                   "image" in str(p.get("component", "")).lower() for p in params):
                found.append((name, params))
    keywords = ("generat", "shape", "3d", "run", "predict", "image")
    found.sort(key=lambda e: next((i for i, k in enumerate(keywords) if k in str(e[0]).lower()), 9))
    return found


def image_to_glb(image: Path, spaces=SPACES, connect=None, timeout=240) -> bytes:
    """Sends the picture to free Hugging Face Spaces until one returns a .glb model."""
    try:
        from gradio_client import Client, handle_file
    except ImportError:
        raise ThreeDError("The 3D service library is not installed on the server (add gradio_client).") from None
    connect = connect or (lambda name: Client(name, verbose=False))
    notes = []
    for name in spaces:
        try:
            client = connect(name)
            for endpoint, params in _endpoints(client)[:3]:
                arguments, used_image = [], False
                for p in params:
                    kind = (p.get("python_type", {}).get("type") or "").lower()
                    if not used_image and (kind in ("filepath", "file") or "image" in str(p.get("component", "")).lower()):
                        arguments.append(handle_file(str(image)))
                        used_image = True
                    elif p.get("parameter_has_default"):
                        arguments.append(p.get("parameter_default"))
                    else:
                        arguments.append(None)
                job = client.submit(*arguments, api_name=endpoint)
                result = job.result(timeout=timeout)
                path = _find_glb(result)
                if path and Path(path).is_file():
                    data = Path(path).read_bytes()
                    if data[:4] == b"glTF":
                        return data
        except Exception as error:
            notes.append(f"{name}: {type(error).__name__}")
    raise ThreeDError("The free 3D services are busy or unavailable right now (" + "; ".join(notes[:4]) +
                      "). Please try again in a few minutes. Your picture was made: ask me for it as a picture.")
