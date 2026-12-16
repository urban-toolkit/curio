"""Typed failures for the Discovery Catalog, each carrying its HTTP status.

The status lives on the exception rather than in the route, so a failure
raised three layers down cannot be reported as the wrong kind of problem by a
handler that has lost the context to tell. ``routes.py`` maps these and
nothing else.
"""

from __future__ import annotations


class DiscoveryError(Exception):
    """Base for every Discovery Catalog failure. 400 unless a subclass says otherwise."""

    status = 400
    #: Whether the source gave no answer this time, which asking again later
    #: may get: Curio's rate limit refused the request, or the portal could
    #: not be reached or answered 408, 429 or a 5xx. A portal that answered
    #: anything else, a 404 among them, answered.
    unanswered = False


class SourceNotFound(DiscoveryError):
    status = 404


class ResourceNotFound(DiscoveryError):
    status = 404


class CredentialRequired(DiscoveryError):
    """The source declares ``auth.mode: required-token`` and this account has none.

    428 rather than 401/403: the request is well-formed and the caller is
    authenticated, but a precondition the *user* can satisfy is missing. A 401
    would suggest their Curio session is the problem, which it is not.
    """

    status = 428


class RateLimited(DiscoveryError):
    status = 429
    unanswered = True


class ProviderError(DiscoveryError):
    """The portal answered, but not in a shape this provider can read.

    502, because the failure is upstream: nothing the caller sent was wrong.
    """

    status = 502


class NoResults(ProviderError):
    """The portal answered a request for one entry with none: what a source's
    ``check`` raises (``application/source_checks.py``) when its cheapest
    request, which asks for one entry, gets an answer that holds none."""


class CapabilityUnsupported(DiscoveryError):
    """The source's manifest does not declare the capability being asked for."""

    status = 400


class UnsupportedFormatError(DiscoveryError):
    status = 400


class DownloadTooLarge(DiscoveryError):
    status = 400


class StorageUnavailable(DiscoveryError):
    """A storage source's folder or bucket cannot be read right now.

    503: the manifest is fine, but the files it names are not reachable, for
    example a folder that is not mounted.
    """

    status = 503


class FolderBeingHandedOver(DiscoveryError):
    """What is read or written in the media folder of an account whose folder
    is not its system account's yet (``media_dirs.handed_over``), in words
    that say its files are not ready yet (``media_dirs.HANDING_OVER``).

    503, as for :class:`StorageUnavailable`: nothing the caller sent was
    wrong, and asking again once a start has handed the folder over
    succeeds.
    """

    status = 503


class FolderNotOpenedNow(DiscoveryError):
    """What is written in the media folder of an account, or read of its
    cached files' size (``cache_collection.used_bytes``), which an open on
    the way to it cannot make now (``reads.cannot_open_now``: out of open
    files or memory among them), the look that tells whether the folder was
    handed over among them, in words that say so and name no folder
    (``cache_collection.reaching``); that size when a folder of those
    files cannot be opened or listed, or a file's details cannot be read
    (``cache_collection.used_bytes``); and a cache that left files it could
    not read, or could not read or remove what an earlier cache left half
    fetched (``cache_collection._cache``).

    503, as for :class:`FolderBeingHandedOver`: nothing the caller sent was
    wrong, and asking again once what could not be read can be read
    succeeds.
    """

    status = 503
