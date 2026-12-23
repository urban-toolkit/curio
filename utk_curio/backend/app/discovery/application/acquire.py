"""Download a portal resource into the Data Catalog.

The seam between the two catalogs, and the only place this package writes
anything. What comes out the far end is an **ordinary dataset** - manifest,
preview, schema, ``curio_data_path()`` loader - so nothing downstream has to
learn that portals exist. It carries a ``discoverySource`` block recording where it
came from, which is what makes "do I already hold this?" answerable.

The shape of the work:

    already held? ─ yes ─> return it, having made no request at all
         │ no
         v
    describe ──> download_url ──> stream to a temp file under the user's own
                                  tree, capped, hashed
                                        │
                                        v
                                  a zip or a gzip is unpacked (archives.py)
                                        │
                                        v
                                  resolve the format from what actually arrived
                                        │
                                        v
                                  _install_imported_path  (moves the file into
                                                           the Data Catalog)

An archive Curio does not unpack is refused as early as it can be told apart:
by the resource's name before any request, and by the response's headers
before its body.
"""

from __future__ import annotations

import os
import posixpath
import shutil
import tempfile
import time
import uuid
from functools import partial
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from utk_curio.backend.app.common.safe_paths import validate_component
from utk_curio.backend.app.common.user_storage import user_key_segment, users_base
from utk_curio.backend.app.discovery.application import archives
from utk_curio.backend.app.discovery.application.tile_rules import asked_to_wait
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    DiscoveryError,
    ResourceNotFound,
    UnsupportedFormatError,
)
from utk_curio.backend.app.datasets.domain.constants import (
    GTFS_GROUP_ID_PREFIX,
    SUPPORTED_SUFFIXES,
)
from utk_curio.backend.app.discovery.domain.formats import (
    SNIFF_BYTES,
    archive_kind,
    content_type_of,
    disposition_filename,
    refuse_archives,
    refuse_sniffed_archive,
    resolve_format,
    safe_remote_filename,
    sniff_archive,
)
from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.infrastructure.transport import (
    MAX_DISCOVERY_DOWNLOAD_BYTES,
    failure_without,
)


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class DiscoveryAcquire:
    """Turns a portal resource into a Data Catalog dataset."""

    def __init__(
        self,
        *,
        user,
        user_key: str,
        transport_for: Callable[[DiscoverySourceManifest], Any],
        download_target: Callable[[DiscoverySourceManifest, str, str | None], Any],
        install_path: Callable[..., dict[str, Any]],
        find_held: Callable[[str, str, str | None], dict[str, Any] | None],
        describe: Callable[[DiscoverySourceManifest, str], Any] | None = None,
        find_by_content: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        self.user = user
        self.user_key = user_key
        self._transport_for = transport_for
        self._download_target = download_target
        self._install_path = install_path
        self._find_held = find_held
        self._describe = describe
        self._find_by_content = find_by_content

    def _read_account(self) -> str | None:
        """The account the reads of an acquisition are made for: the one it
        acquires for (``exec_collections.read_account_for``). An acquisition
        runs on a job's thread, which serves no request."""
        from utk_curio.backend.app.discovery.application.exec_collections import read_account_for

        return read_account_for(self.user)

    # ── the check that avoids the network entirely ─────────────────────────

    def already_held(
        self,
        manifest: DiscoverySourceManifest,
        resource_id: str,
        fmt: str | None,
        *,
        parameters_hash: str | None = None,
    ) -> dict[str, Any] | None:
        return self._find_held(manifest.dir_name, resource_id, fmt, parameters_hash)

    # ── the work ───────────────────────────────────────────────────────────

    def acquire(
        self,
        manifest: DiscoverySourceManifest,
        resource_id: str,
        *,
        fmt: str | None = None,
        title: str | None = None,
        refresh: bool = False,
        parameters: dict[str, Any] | None = None,
        progress: Callable[[int, int | None], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
        stage: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Download and register. Returns ``{dataset, alreadyPresent, unchanged}``.

        *parameters* are answers already checked against the manifest
        (``service.start_acquire``): the provider narrows the download by them,
        and the dataset records them. *stage* is told what the work is doing
        once the bytes are in, while an archive is unpacked.
        """
        if not manifest.capabilities.download:
            raise CapabilityUnsupported(f"{manifest.name} does not offer downloads")

        values = dict(parameters or {})
        values_hash = P.values_hash(values) if values else None
        held = self.already_held(manifest, resource_id, fmt, parameters_hash=values_hash)
        if held is not None and not refresh:
            # The whole point of recording the resource id: this path issues no
            # request at all, so re-clicking Download costs a portal nothing.
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}

        def check() -> None:
            if cancelled is not None and cancelled():
                raise _Cancelled()

        target = _answer_of(
            partial(self._download_target, manifest, resource_id, fmt, values), check,
            pause=FIRST_PAUSE_S, deadline=time.monotonic() + MADE_WITHIN_S,
        )
        if not target or not target.url:
            raise ResourceNotFound(f"{resource_id} has no download URL")
        if target.area is not None:
            return self._acquire_area(
                manifest, resource_id, target, values, values_hash,
                title=title, held=held, cancelled=cancelled, stage=stage,
            )

        # An archive Curio does not unpack, named as one, costs no request.
        refuse_archives("", target.filename_hint)
        transport = self._transport_for(manifest)
        # The names and words Curio makes of what the source answered, with
        # the source's key taken out however they spell it: the transport
        # hands back texts that hold none, but a file's name made safe, a
        # file an archive names, or a file the portal makes, can hold it.
        without_keys = getattr(transport, "without_keys", None) or (lambda text: text)
        # A name Curio writes in small letters holds no key in any case.
        holds_a_key = getattr(transport, "holds_a_key_in_any_case", None) or (lambda text: False)
        # A file the portal makes on request is downloaded from where the
        # portal says it is, once it is made: never the portal's word on it.
        url = _made_url(manifest, target, check, stage, without_keys)

        def before_body(headers: dict, final_url: str) -> None:
            # Named or labelled as one by the response: refused before its body.
            refuse_archives(
                content_type_of(headers), disposition_filename(headers) or _url_name(final_url)
            )

        bound = min(manifest.capabilities.max_download_bytes, MAX_DISCOVERY_DOWNLOAD_BYTES)

        tmp_dir = self._tmp_dir()
        tmp_path = tmp_dir / f"{validate_component(_token())}.part"
        work: Path | None = None
        head = bytearray()
        failure: DiscoveryError | None = None

        def sink_factory(handle):
            def sink(chunk: bytes) -> None:
                check()
                if len(head) < SNIFF_BYTES:
                    head.extend(chunk[: SNIFF_BYTES - len(head)])
                handle.write(chunk)

            return sink

        try:
            with open(tmp_path, "wb") as handle:
                result = transport.download(
                    url,
                    sink_factory(handle),
                    max_bytes=bound,
                    progress=progress,
                    before_body=before_body,
                )

            headers = dict(result.headers or {})
            final_url = getattr(result, "final_url", url)
            allowed = tuple(manifest.capabilities.formats)
            discovery_source = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                # What was downloaded: for a file its portal made, the file,
                # never the portal's word on it, with the source's key taken
                # out of where the portal said it is.
                "resourceUrl": without_keys(url),
                "finalUrl": without_keys(final_url),
                "fetchedAt": _iso_now(),
                "contentSha256": result.sha256,
                # What the download was narrowed by, so the Data Catalog
                # can say it and an identical add finds it held.
                **({"parameters": values, "parametersHash": values_hash} if values else {}),
            }
            kind, inner_name = _archive_of(headers, final_url, target.filename_hint, bytes(head))
            source_path = tmp_path
            default_title = target.filename_hint
            if kind is None:
                fmt_detected, filename = resolve_format(
                    declared=target.declared_format,
                    final_url=final_url,
                    headers=headers,
                    head=bytes(head),
                    allowed=allowed,
                    # A gzip's name, and its bytes already unpacked on the way.
                    **({"filename": inner_name} if inner_name else {}),
                )
            else:
                # The archive's bytes decide whether it is held, before the
                # work of unpacking it.
                same = self._held_by_content(held, result.sha256)
                if same is not None:
                    return same
                if stage is not None:
                    stage("Unpacking…")
                work = Path(tempfile.mkdtemp(prefix="unpack", dir=tmp_dir))
                unpacked = archives.unpack(kind, tmp_path, name=inner_name, work=work, check=check)
                # Named after the archive, less its .zip or .gz: the page names
                # a pasted link's download after the link's last segment.
                default_title = _without_archive_suffix(target.filename_hint or "") or None
                title = _without_archive_suffix(title.strip()) if title else title
                if isinstance(unpacked, archives.GtfsFeed):
                    _offers(allowed, "parquet", "a GTFS feed")
                    if stage is not None:
                        stage("Converting the GTFS feed…")
                    dataset = self._add_feed(
                        unpacked, work,
                        prefix=without_keys((title or "").strip() or default_title or "GTFS feed"),
                        discovery_source=discovery_source,
                        check=check,
                        holds_a_key=holds_a_key,
                    )
                    return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}
                if isinstance(unpacked, archives.Shapefile):
                    _offers(allowed, "parquet", "a zipped shapefile")
                    source_path = work / "shapefile.parquet"
                    archives.convert_shapefile(unpacked, source_path, account=self._read_account())
                    fmt_detected = "parquet"
                    filename = safe_remote_filename(
                        f"{Path(unpacked.name).stem}.parquet", fallback="shapefile.parquet"
                    )
                else:
                    with open(unpacked.path, "rb") as inner:
                        inner_head = inner.read(SNIFF_BYTES)
                    named = os.path.splitext(unpacked.name.lower())[1] in SUPPORTED_SUFFIXES
                    fmt_detected, filename = resolve_format(
                        # What the provider asked for, only when the file's own
                        # name says nothing.
                        declared=None if named else target.declared_format,
                        final_url=final_url,
                        headers={},
                        head=inner_head,
                        allowed=allowed,
                        filename=unpacked.name,
                    )
                    source_path = unpacked.path

            # Held again, now that the real format is known: a caller who asked
            # for no particular format may already hold what the portal chose.
            if not refresh:
                held = self.already_held(
                    manifest, resource_id, fmt_detected, parameters_hash=values_hash
                )
                if held is not None:
                    return {"dataset": held, "alreadyPresent": True, "unchanged": True}

            if kind is None:
                same = self._held_by_content(held, result.sha256)
                if same is not None:
                    return same

            # The file moves into the Data Catalog as it is, never through
            # memory: the install consumes the temp file.
            filename = _named_without_keys(filename, fmt_detected, without_keys)
            dataset = self._install_path(
                source_path,
                filename,
                fmt_detected,
                title=without_keys(title or (default_title or filename)),
                discovery_source=discovery_source,
            )
        except _Cancelled:
            raise
        except DiscoveryError as exc:
            # What a failure says of the files the answer holds, an
            # archive's members among them, with the source's key taken out.
            failure = _said_without_keys(exc, without_keys)
            if failure is exc:
                raise
        finally:
            tmp_path.unlink(missing_ok=True)
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)
        if failure is not None:
            raise failure  # outside the handler, so it holds no original exception

        # A changed resource mints a NEW dataset rather than overwriting the
        # held one: a saved dataflow loads that dataset by id, and rewriting its
        # bytes would change that dataflow's results with nothing on screen to
        # explain it.
        return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}

    def _acquire_area(
        self, manifest, resource_id, target, values, values_hash, *, title, held, cancelled, stage,
    ) -> dict[str, Any]:
        """A GeoParquet file read for an area: its footer, then only the row
        groups that meet the area, and the rows inside it, by reads made for
        the account it acquires for (``parquet_area``). The file is never
        downloaded whole, so the limit is on the bytes read, not its size."""
        from utk_curio.backend.app.discovery.application.service_acquire import place_label
        from utk_curio.backend.app.discovery.infrastructure import parquet_area
        from utk_curio.backend.app.discovery.infrastructure.remote_parquet import (
            MAX_FOOTER_BYTES,
            RemoteParquet,
        )

        name = target.filename_hint or _url_name(target.url) or "file.parquet"
        place = place_label(values)
        bound = min(manifest.capabilities.max_download_bytes, MAX_DISCOVERY_DOWNLOAD_BYTES)
        remote = RemoteParquet(
            self._transport_for(manifest), target.url, None,
            max_footer_bytes=MAX_FOOTER_BYTES, cancelled=cancelled,
        )
        if stage is not None:
            stage("Reading the file's index…")
        parts = parquet_area.plan([remote], target.area, bound=bound, what=name, account=self._read_account())
        work = Path(tempfile.mkdtemp(prefix="area", dir=self._tmp_dir()))
        try:
            filename = safe_remote_filename(name, fallback="area.parquet")
            path = work / filename
            rows = parquet_area.write(parts, path, stage=stage, account=self._read_account()).rows
            if not rows:
                raise DiscoveryError(f"{name} has nothing in {place}")
            sha256 = _sha256_of(path)
            same = self._held_by_content(held, sha256)
            if same is not None:
                return same
            discovery_source = {
                "sourceId": manifest.dir_name,
                "sourceName": manifest.name,
                "resourceId": resource_id,
                "resourceUrl": target.url,
                "finalUrl": target.url,
                "fetchedAt": _iso_now(),
                "contentSha256": sha256,
                "parameters": values,
                "parametersHash": values_hash,
            }
            dataset = self._install_path(
                path,
                filename,
                "parquet",
                title=title or f"{name}, {place}",
                discovery_source=discovery_source,
                description=f"The rows of {name} in {place}.",
                row_count=rows,
                feature_count=rows,
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {"dataset": dataset, "alreadyPresent": False, "unchanged": False}

    def _held_by_content(self, held, sha256: str) -> dict[str, Any] | None:
        """The answer when these bytes are already held, else None."""
        if held is not None and held.get("discoverySource", {}).get("contentSha256") == sha256:
            # A refresh that found nothing new. The bytes were paid for; a
            # second identical row would not be.
            return {"dataset": held, "alreadyPresent": True, "unchanged": True}
        # The same bytes may already be here from another path: a file the
        # person downloaded by hand and imported with its origin.
        same = self._find_by_content(sha256) if self._find_by_content else None
        if same is not None:
            return {"dataset": same, "alreadyPresent": True, "unchanged": True}
        return None

    def _add_feed(
        self,
        feed: archives.GtfsFeed,
        work: Path,
        *,
        prefix: str,
        discovery_source: dict[str, Any],
        check: Callable[[], None],
        holds_a_key: Callable[[str], bool] = lambda text: False,
    ) -> dict[str, Any]:
        """A GTFS feed as one layer group: a dataset per table, sharing a
        ``gtfs.x<hex>`` group id, each titled ``<prefix> (<table>)``. A
        table's name is the file its zip holds, in small letters, but a
        table named after the source's key, which is named anew before it is
        read (:func:`_table_names`).

        Returns the first, with how many there are, as an OSM download does.
        """
        from utk_curio.backend.app.discovery.application import gtfs

        layers = gtfs.convert(_table_names(feed, holds_a_key), work, check=check, account=self._read_account())
        # One group per download, never derived from content, so the same feed
        # downloaded again forms its own group.
        group_id = f"{GTFS_GROUP_ID_PREFIX}x{uuid.uuid4().hex[:8]}"
        items = []
        for layer in layers:
            check()
            counts = {"feature_count": layer.rows} if layer.geometry else {"row_count": layer.rows}
            name = layer.name
            items.append(
                self._install_path(
                    layer.path,
                    f"{name}.parquet",
                    "parquet",
                    title=f"{prefix} ({name})",
                    discovery_source=discovery_source,
                    group_id=group_id,
                    layer_name=name,
                    **counts,
                )
            )
        primary = items[0]
        primary["importedDatasetCount"] = len(items)
        return primary

    # ── where the bytes land on the way in ─────────────────────────────────

    def _tmp_dir(self) -> Path:
        """A per-user staging directory, not /tmp.

        These are user data under a tree we already own and can scope, and a
        crashed job leaves an orphan somewhere a sweep can find it rather than
        in a shared system directory.
        """
        # ``user_key_segment`` rather than ``validate_component``: it is
        # stricter, allowing only a numeric id or the guest key, so a username
        # passed where an id belongs cannot become a directory name.
        path = users_base() / user_key_segment(self.user_key) / "discovery" / "tmp"
        path.mkdir(parents=True, exist_ok=True)
        return path


#: How long a download waits for a file its portal makes on request, and its
#: pauses between asks: the first, doubled after each ask up to the longest.
MADE_WITHIN_S = 10 * 60
FIRST_PAUSE_S = 2.0
LONGEST_PAUSE_S = 30.0
#: How many asks in a row may get no answer before the download ends.
ASKS_MISSED = 3


def _answer_of(ask: Callable[[], Any], check: Callable[[], None], *, pause: float, deadline: float) -> Any:
    """What the portal answers *ask*. An ask that gets no answer this time
    (``DiscoveryError.unanswered``) says nothing of the file, so it is made
    again after *pause*, which doubles, and no sooner than a ``Retry-After``
    says. :data:`ASKS_MISSED` of them in a row, or a pause past *deadline*,
    end the download, and a cancelled one (*check*) ends at once."""
    missed = 0
    while True:
        check()
        try:
            return ask()
        except DiscoveryError as exc:
            missed += 1
            said = getattr(exc, "retry_after", None)
            if said is not None:
                pause = max(pause, asked_to_wait(said, time.time()))
            if not exc.unanswered or missed >= ASKS_MISSED or time.monotonic() + pause > deadline:
                raise
        _pause(pause, check)
        pause = min(pause * 2, LONGEST_PAUSE_S)


def _once_it_is_made(
    manifest: DiscoverySourceManifest,
    made: Callable[[bool], str | None],
    check: Callable[[], None],
    stage: Callable[[str], None] | None,
) -> str:
    """Where the file a portal makes on request is, once it is made: its
    portal is asked (*made*, ``DownloadTarget.made``), then asked again after
    each pause while it makes the file, for at most :data:`MADE_WITHIN_S`,
    and a cancelled download (*check*) ends at once. What the portal answers
    meanwhile is its word on the file, never the file."""
    deadline = time.monotonic() + MADE_WITHIN_S
    pause, again = FIRST_PAUSE_S, False
    while True:
        where = _answer_of(partial(made, again), check, pause=pause, deadline=deadline)
        if where:
            return where
        if time.monotonic() + pause > deadline:
            raise DiscoveryError(
                f"{manifest.name} was still making the file after {_minutes(MADE_WITHIN_S)}: download it again later"
            )
        if stage is not None:
            stage(f"{manifest.name} is making the file…")
        _pause(pause, check)
        pause, again = min(pause * 2, LONGEST_PAUSE_S), True


def _pause(seconds: float, check: Callable[[], None]) -> None:
    """Wait *seconds*, ending at once when the download is cancelled."""
    until = time.monotonic() + seconds
    while True:
        check()
        left = until - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(left, 0.25))


def _minutes(seconds: float) -> str:
    """*seconds* in the words a person reads: "10 minutes", "1 minute"."""
    minutes = max(1, round(seconds / 60))
    return f"{minutes} minute{'' if minutes == 1 else 's'}"


class _Cancelled(Exception):
    """The user asked for this download to stop."""


def _token() -> str:
    return f"dl{uuid.uuid4().hex[:16]}"


def _sha256_of(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _url_name(url: str | None) -> str | None:
    """The last segment of *url*'s path, decoded, or None."""
    try:
        name = posixpath.basename(urlparse(url or "").path or "")
    except ValueError:
        return None
    return unquote(name) or None


def _archive_of(
    headers: dict, final_url: str, hint: str | None, head: bytes
) -> tuple[str | None, str | None]:
    """``(kind, name)`` for what arrived.

    ``("zip", name)`` and ``("gzip", inner name)`` are unpacked; any other
    archive raises. ``(None, inner name)`` is a file named or labelled as a
    gzip whose bytes are not one, which a server that compressed it for the
    journey hands over already unpacked; ``(None, None)`` is not an archive.
    """
    content_type = content_type_of(headers)
    name = disposition_filename(headers) or _url_name(final_url) or hint
    refuse_archives(content_type, name)
    refuse_sniffed_archive(head)
    kind = archive_kind(content_type, name, head)
    sniffed = sniff_archive(head)
    if kind == "zip":
        if sniffed != "zip":
            raise UnsupportedFormatError(
                "that resource is labelled a zip archive, and its bytes are not a zip archive"
            )
        return "zip", name
    if kind == "gzip":
        inner = archives.gzip_member_name(name, head)
        return ("gzip", inner) if sniffed == "gzip" else (None, inner)
    return None, None


def _made_url(manifest, target, check, stage, without_keys: Callable[[str], str]) -> str:
    """Where *target*'s file is: its URL, or, for a file its portal makes on
    request (``DownloadTarget.made``), where the portal says it is once it is
    made (:func:`_once_it_is_made`); refused when its name names an archive
    Curio does not unpack. What a failure of either says has the source's
    key taken out (:func:`_said_without_keys`)."""
    failure: DiscoveryError | None = None
    try:
        url = target.url
        if getattr(target, "made", None) is not None:
            url = _once_it_is_made(manifest, target.made, check, stage)
        refuse_archives("", _url_name(url))
        return url
    except DiscoveryError as exc:
        failure = _said_without_keys(exc, without_keys)
        if failure is exc:
            raise
    raise failure  # outside the handler, so it holds no original exception


def _said_without_keys(exc: DiscoveryError, without_keys: Callable[[str], str]) -> DiscoveryError:
    """*exc*, or, when what it says or anything it carries holds the
    source's key, a failure of its kind made anew with the key taken out
    (*without_keys*) of its words and of each text it carries, with no
    notes and no cause, by the rule the transport's own failures are made
    by (``transport.failure_without``)."""
    return failure_without(exc, without_keys)


def _table_names(feed: archives.GtfsFeed, holds_a_key: Callable[[str], bool]) -> dict[str, Path]:
    """*feed*'s tables by the names Curio reads them under, and names their
    datasets and what it says of them after: each its own, which Curio
    writes in small letters, but a table whose name, as the feed's archive
    spells it or in small letters, holds the source's key in any case
    (*holds_a_key*), which is named ``table``, or ``table_2`` and on where
    another table has that name or the name holds the key."""
    named: dict[str, Path] = {}
    for table, path in feed.tables.items():
        if not any(holds_a_key(text) for text in (table, feed.spelled.get(table, table))):
            named[table] = path
            continue
        at, renamed = 1, "table"
        while renamed in feed.tables or renamed in named or holds_a_key(renamed):
            at += 1
            renamed = f"table_{at}"
        named[renamed] = path
    return named


def _named_without_keys(name: str, fmt: str, without_keys: Callable[[str], str]) -> str:
    """*name*, the file a download is stored under, with the source's key
    taken out however the name spells it (*without_keys*), made a safe name
    again with its format's extension (``resolve_format``)."""
    kept = without_keys(name)
    if kept == name:
        return name
    return resolve_format(declared=fmt, final_url="", headers={}, allowed=(fmt,), filename=kept)[1]


def _without_archive_suffix(name: str) -> str:
    lowered = name.lower()
    for suffix in (".zip", ".gz"):
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _offers(allowed: tuple[str, ...], fmt: str, what: str) -> None:
    """Refuse *what* when the source does not deliver *fmt*, the format it lands as."""
    if fmt not in allowed:
        raise UnsupportedFormatError(
            f"that resource is {what}, which lands as {fmt.upper()}, and this source is "
            f"not configured to deliver it (it offers {', '.join(allowed) or 'nothing'})."
        )
