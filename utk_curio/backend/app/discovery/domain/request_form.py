"""The request form: a service that answers one request with one file.

A ``request`` source's resource describes, in its manifest, the request the
``request`` provider sends for it (``providers/request.py``): the source's
``baseUrl`` joined with ``path``, and a query whose names the manifest lists,
each with a value that may hold placeholders a person's answers fill:

- ``{area.west}``, ``{area.south}``, ``{area.east}`` and ``{area.north}``: the
  sides of the ``area`` parameter's box, in degrees (EPSG:4326);
- ``{width}`` and ``{height}``: the box's ground size at ``pixelSize`` metres
  a pixel, in pixels (:func:`image_size`);
- ``{<id>}``: the answer to any other parameter the resource takes.

The manifest's check, as it loads, refuses a placeholder no parameter fills
and a parameter no placeholder reads (:func:`check_parameters`), so a request
never fails for a value it lacks, and no question is asked and then ignored.
``returns`` is what the answer must be, and ``largestImage`` the widest and
tallest image the service sends, by which a box too large for it is refused
before it is asked (:func:`check_image_size`).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from utk_curio.backend.app.discovery.domain import parameters as P

#: What the answer to a request can be.
RETURNS = ("geotiff",)

#: The sides of the area's box a placeholder names, in a box's order.
AREA_SIDES = ("west", "south", "east", "north")

#: The placeholders filled from the area and the pixel size.
SIZE_NAMES = ("width", "height")

#: The parameters ``{width}`` and ``{height}`` are measured from.
AREA_ID = "area"
PIXEL_SIZE_ID = "pixelSize"

#: The parameter types whose answer a ``{<id>}`` placeholder sends: one value.
SCALAR_TYPES = ("number", "integer", "boolean", "choice", "text", "url")

#: A path under the base: names of letters, digits and ``._~-`` joined by
#: ``/``, none starting with a dot, so none is ``.`` or ``..``.
PATH_RE = re.compile(r"^[A-Za-z0-9_~-][A-Za-z0-9._~-]*(/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)*$")

#: The name of a query parameter.
QUERY_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")

#: A placeholder in a value: ``{name}``, or ``{area.<side>}``.
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z][A-Za-z0-9]*(?:\.[a-z]+)?)\}")

MAX_QUERY = 32
MAX_VALUE_CHARS = 2000

#: The most decimals a coordinate or a number is sent with.
_DECIMALS = 10

#: The fields of a request.
_FIELDS = ("path", "query", "returns", "largestImage")


class RequestFormError(ValueError):
    """A manifest describes its request badly. Raised while reading it."""


@dataclass(frozen=True)
class RequestSpec:
    """The request a resource sends: ``<baseUrl>/<path>?<query>``."""

    #: ``(name, value)`` in the manifest's order, each value with its placeholders.
    query: tuple[tuple[str, str], ...]
    returns: str
    #: Under the source's ``baseUrl``; empty for the base itself.
    path: str = ""
    #: ``(width, height)``: the largest image the service sends, in pixels.
    largest_image: tuple[int, int] | None = None

    @property
    def placeholders(self) -> tuple[str, ...]:
        """Each placeholder the query's values hold, once, in order."""
        return tuple(dict.fromkeys(
            name for _name, value in self.query for name in PLACEHOLDER_RE.findall(value)
        ))

    @property
    def sized(self) -> bool:
        """Whether it sends the image's size in pixels, ``{width}`` or ``{height}``."""
        return any(name in SIZE_NAMES for name in self.placeholders)


# ── reading a manifest ────────────────────────────────────────────────────


def parse_request(raw: object, *, where: str) -> RequestSpec:
    """A resource's ``request``, its shape checked. Its placeholders are
    checked against the parameters by :func:`check_parameters`."""
    if not isinstance(raw, dict):
        raise RequestFormError(f"{where} must be an object: the request the resource sends")
    unknown = sorted(set(raw) - set(_FIELDS))
    if unknown:
        raise RequestFormError(f"{where} has no field {', '.join(unknown)}; it takes {', '.join(_FIELDS)}")
    path = raw.get("path", "")
    if not isinstance(path, str) or (path and not PATH_RE.match(path)):
        raise RequestFormError(
            f"{where}.path must stay under provider.baseUrl: names of letters, digits and ._~- "
            f"joined by /, none starting with a dot; got {path!r}"
        )
    query = raw.get("query")
    if not isinstance(query, dict) or not query or len(query) > MAX_QUERY:
        raise RequestFormError(f"{where}.query must name 1 to {MAX_QUERY} query parameters")
    pairs = []
    for name, value in query.items():
        if not QUERY_NAME_RE.match(name):
            raise RequestFormError(f"{where}.query: {name!r} is not a query parameter's name")
        if not isinstance(value, str) or len(value) > MAX_VALUE_CHARS:
            raise RequestFormError(f"{where}.query.{name} must be text of at most {MAX_VALUE_CHARS} characters")
        rest = PLACEHOLDER_RE.sub("", value)
        if "{" in rest or "}" in rest:
            raise RequestFormError(
                f"{where}.query.{name} holds a brace that is no placeholder: {value!r}. A placeholder "
                "is {area.west}, {area.south}, {area.east}, {area.north}, {width}, {height} or {<parameter id>}"
            )
        pairs.append((name, value))
    returns = raw.get("returns")
    if returns not in RETURNS:
        raise RequestFormError(f"{where}.returns must be one of {list(RETURNS)}")
    largest = raw.get("largestImage")
    if largest is not None:
        if (
            not isinstance(largest, list) or len(largest) != 2
            or any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in largest)
        ):
            raise RequestFormError(f"{where}.largestImage must be [width, height], two whole numbers of pixels")
        largest = (largest[0], largest[1])
    return RequestSpec(query=tuple(pairs), returns=returns, path=path, largest_image=largest)


def check_parameters(request: RequestSpec, parameters: tuple[P.ParameterSpec, ...], *, where: str) -> None:
    """Refuse a placeholder no parameter of *parameters* fills, a parameter
    no placeholder reads, and one read that may go unanswered: neither
    required nor given a default. ``{width}`` and ``{height}`` need the area
    and a pixel size in metres above 0, and ``largestImage`` with them."""
    by_id = {spec.id: spec for spec in parameters}
    taken = sorted(set(by_id) & set(SIZE_NAMES))
    if taken:
        raise RequestFormError(
            f"{where}: {{{taken[0]}}} is filled from the area and the pixel size, so no parameter is named {taken[0]}"
        )
    read: list[str] = []
    for name in request.placeholders:
        if name in SIZE_NAMES:
            _need_size(by_id, name, where)
            read += [AREA_ID, PIXEL_SIZE_ID]
        elif "." in name:
            owner, side = name.split(".", 1)
            if owner != AREA_ID or side not in AREA_SIDES:
                raise RequestFormError(
                    f"{where}: {{{name}}} is no side of the area; write {{area.west}}, {{area.south}}, "
                    "{area.east} or {area.north}"
                )
            _need_area(by_id, name, where)
            read.append(AREA_ID)
        else:
            spec = by_id.get(name)
            if spec is None:
                raise RequestFormError(f"{where}: no parameter fills {{{name}}}")
            if spec.type not in SCALAR_TYPES:
                raise RequestFormError(
                    f"{where}: one query value cannot send {{{name}}}, a parameter of type {spec.type}"
                    + ("; name the area's sides, such as {area.west}" if spec.type == "area" else "")
                )
            read.append(name)
    unread = sorted(set(by_id) - set(read))
    if unread:
        raise RequestFormError(
            f"{where} reads no parameter named {', '.join(unread)}: each parameter fills a placeholder"
        )
    for pid in dict.fromkeys(read):
        spec = by_id[pid]
        if not spec.required and spec.default is None:
            raise RequestFormError(f"{where}: {pid} fills a placeholder, so it is required or has a default")
    if request.sized and request.largest_image is None:
        raise RequestFormError(f"{where}.largestImage must give the largest image the service sends, [width, height]")
    if not request.sized and request.largest_image is not None:
        raise RequestFormError(f"{where}.largestImage bounds {{width}} and {{height}}, which the query does not send")


def _need_area(by_id: dict, name: str, where: str) -> None:
    spec = by_id.get(AREA_ID)
    if spec is None or spec.type != "area":
        raise RequestFormError(f"{where}: {{{name}}} needs an area parameter named {AREA_ID}")


def _need_size(by_id: dict, name: str, where: str) -> None:
    _need_area(by_id, name, where)
    spec = by_id.get(PIXEL_SIZE_ID)
    if spec is None or spec.type != "number" or spec.unit != "m" or spec.minimum is None or spec.minimum <= 0:
        raise RequestFormError(
            f"{where}: {{{name}}} needs a number parameter named {PIXEL_SIZE_ID}, in metres "
            "(unit m), whose min is above 0"
        )


def as_dict(request: RequestSpec) -> dict[str, Any]:
    """The request as a manifest writes it."""
    out: dict[str, Any] = {}
    if request.path:
        out["path"] = request.path
    out["query"] = dict(request.query)
    out["returns"] = request.returns
    if request.largest_image is not None:
        out["largestImage"] = list(request.largest_image)
    return out


# ── sending one ───────────────────────────────────────────────────────────


def ground_size(box: list[float]) -> tuple[float, float]:
    """A WGS84 box's ground size in metres, west to east and south to
    north, measured along its middle latitude and a meridian, on the WGS84
    ellipsoid."""
    west, south, east, north = box
    phi = math.radians((south + north) / 2)
    along_a_parallel = 111_412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi) + 0.118 * math.cos(5 * phi)
    along_a_meridian = (
        111_132.92 - 559.82 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi) - 0.0023 * math.cos(6 * phi)
    )
    return (east - west) * along_a_parallel, (north - south) * along_a_meridian


def image_size(box: list[float], pixel_size: float) -> tuple[int, int]:
    """``(width, height)`` in pixels: *box*'s ground size at *pixel_size*
    metres a pixel, at least 1 each."""
    width_m, height_m = ground_size(box)
    return max(1, round(width_m / pixel_size)), max(1, round(height_m / pixel_size))


def check_image_size(request: RequestSpec, values: dict[str, Any], *, name: str) -> tuple[int, int]:
    """The size of the image a sized request asks for with *values*, or a
    refusal that says the largest box the source *name* takes at that pixel
    size, when the image is wider or taller than ``largestImage``."""
    box, pixel = _box(values), _pixel_size(values)
    width, height = image_size(box, pixel)
    most_wide, most_tall = request.largest_image or (width, height)
    if width > most_wide or height > most_tall:
        width_m, height_m = ground_size(box)
        raise P.ParameterError(
            f"At {_decimal(pixel)} m a pixel, {name} takes a box of at most {_km(most_wide * pixel)} "
            f"west to east and {_km(most_tall * pixel)} south to north ({most_wide:,} by {most_tall:,} "
            f"pixels); this box is {_km(width_m)} by {_km(height_m)} ({width:,} by {height:,} pixels). "
            "Draw a smaller box or choose a larger pixel size."
        )
    return width, height


def request_url(base: str, request: RequestSpec, parameters: tuple[P.ParameterSpec, ...],
                values: dict[str, Any]) -> str:
    """The URL the request is sent to for *values*, answers already checked
    against *parameters*: each placeholder filled with its value's text, and
    every name and value percent-encoded."""
    texts = _texts(request, {spec.id: spec for spec in parameters}, values)
    query = [(key, PLACEHOLDER_RE.sub(lambda found: texts[found.group(1)], value)) for key, value in request.query]
    url = f"{base}/{request.path}" if request.path else base
    return f"{url}?{urlencode(query, safe='', quote_via=quote)}"


def _texts(request: RequestSpec, by_id: dict, values: dict[str, Any]) -> dict[str, str]:
    """Each placeholder's text for *values*."""
    texts: dict[str, str] = {}
    for name in request.placeholders:
        if name in SIZE_NAMES:
            texts["width"], texts["height"] = (str(n) for n in image_size(_box(values), _pixel_size(values)))
        elif "." in name:
            texts[name] = _decimal(_box(values)[AREA_SIDES.index(name.split(".", 1)[1])])
        else:
            spec = by_id[name]
            if values.get(name) is None:
                raise P.ParameterError(f"{spec.label} is required")
            texts[name] = _text(spec, values[name])
    return texts


def _text(spec: P.ParameterSpec, value: Any) -> str:
    """One answer as a query value: a number in plain decimals, a yes or no
    as ``true`` or ``false``, the choices of a multiple choice joined by commas."""
    if spec.type == "boolean":
        return "true" if value else "false"
    if spec.type == "integer":
        return str(int(value))
    if spec.type == "number":
        return _decimal(float(value))
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    return str(value)


def _box(values: dict[str, Any]) -> list[float]:
    box = (values.get(AREA_ID) or {}).get("box")
    if not box:
        raise P.ParameterError("this request needs an area: a box")
    return box


def _pixel_size(values: dict[str, Any]) -> float:
    pixel = values.get(PIXEL_SIZE_ID)
    if isinstance(pixel, bool) or not isinstance(pixel, (int, float)) or not pixel > 0:
        raise P.ParameterError("this request needs a pixel size above 0 m")
    return float(pixel)


def _decimal(number: float) -> str:
    """*number* in plain decimals, with no exponent and no trailing zeros:
    ``-87.6305``, ``0.3``, ``15``."""
    text = f"{number:.{_DECIMALS}f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _km(metres: float) -> str:
    return f"{metres / 1000:,.2f} km"


__all__ = [
    "AREA_ID", "AREA_SIDES", "PIXEL_SIZE_ID", "RETURNS", "SIZE_NAMES", "RequestFormError", "RequestSpec",
    "as_dict", "check_image_size", "check_parameters", "ground_size", "image_size", "parse_request",
    "request_url",
]
