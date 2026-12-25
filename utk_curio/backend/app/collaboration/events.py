"""Socket.IO event handlers for real-time collaboration.

Mounted on the namespace declared by ``COLLAB_NAMESPACE`` (default
``/collab``). Every handler enforces these before it changes any state:

1. The sid has a saved session from the handshake (i.e. the user is
   authenticated). Identity is always read from that saved session,
   never from the client-supplied event payload.
2. For room-scoped events, the sid is a current member of the room it
   targets. This is defence-in-depth on top of Socket.IO's own room
   bookkeeping.
3. For an event that changes the room (taking a lock), the participant edits
   the dataflow: ``access.room_role``, asked again for each such event, says
   owner or editor (an account the owner invited). A watcher's is refused with
   ``read_only``.

The dataflow itself, its nodes, connections, code, widgets and scenarios, is
the server's Yjs doc, which tabs sync with the ``yjs`` event
(``dataflow_docs.py``).

A join takes the same ``room_role``, which the room's list shows, and a change
to the editors reaches the room at once (``roles.py``). A join is refused for
a dataflow that does not exist, and for one of Curio's to whoever only watches
it (``access.joins_room``): everyone has those open, and nobody works on one
with others. A hosted guest's join to a dataflow every hosted guest opens, one
of Curio's among them, is its join to the room of
its own copy of it (``visitor_copies.room_for``), which it owns: the join
answers with the copy's id (``projectId``), which every later event of the
socket names. In a start of several backend processes that room is kept by
the process the copy's own id names, which the socket's handshake names
(``owner_guard.py``); another process refuses the join. The copy is made on
the guest's first change in its doc, not here. A hosted guest joins no other guest's copy (``access.joins_room``). A
hosted guest's own new dataflow (File > New) has a room of its own, its id's,
which only that guest joins: to anyone else it is an unknown dataflow.

Each socket is one participant, with an id of its own that its join answers
with: two tabs of one account, or two hosted guests on the one guest account,
are told apart by it (``room_state.py``). A tab of the guest account is
numbered in the room too, and the join and the leave name it by its number in
the room's events and its Activity.

The room key is always ``project:<uuid>``; the project UUID matches the
canonical project identifier surfaced by the frontend
``projectPackagesStore``.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Optional

from flask import request
from flask_socketio import ConnectionRefusedError, join_room

from utk_curio.backend.app.collaboration import owner_guard, room_state
from utk_curio.backend.app.collaboration.auth import authenticate_handshake
from utk_curio.backend.config import COLLAB_NAMESPACE


_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
    r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

#: What a watcher's edit is answered with.
READ_ONLY_REFUSAL = (
    "You are watching this dataflow: only its owner and the editors they "
    "invited can change it."
)
#: What a hosted guest's join to a dataflow a guest owns that is not its own
#: copy of it is answered with: another guest's copy.
GUEST_OWNED_REFUSAL = "A guest edits only its own copy of this dataflow."
#: What a join to one of Curio's dataflows is answered with, but Curio's own.
CURIO_OWNED_REFUSAL = "This is Curio's dataflow. Copy it to your account to work on it with others."


def _valid_project_id(value) -> bool:
    return isinstance(value, str) and bool(_UUID_RE.match(value))


def _sign_in(sess: dict) -> Optional[str]:
    """The token of a guest socket's sign-in, which names its own copy of a
    dataflow every guest opens (``visitor_copies.copy_id``): read from the
    session row its handshake signed in with, never kept beside the socket.
    ``None`` for an account's socket."""
    if not sess.get("is_guest") or sess.get("token_session_id") is None:
        return None
    from utk_curio.backend.app.users.models import UserSession
    from utk_curio.backend.extensions import db

    row = db.session.get(UserSession, sess["token_session_id"])
    return row.token if row is not None else None


def _account(sess: dict):
    """The socket's account, as ``access.room_role`` reads one, with the
    sign-in a hosted guest's copy is named by (``visitor_copies.is_room_of``)."""
    return SimpleNamespace(
        id=sess.get("user_id"), is_guest=bool(sess.get("is_guest")),
        username=sess.get("username"), sign_in=_sign_in(sess),
    )


def _project(project_id: str):
    """The dataflow *project_id* names: its row, or a hosted guest's copy,
    which has none (``visitor_copies.as_row``)."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, project_id)
    return project if project is not None else visitor_copies.as_row(project_id)


def _who(participant: dict) -> dict:
    """Who a join's or a leave's Activity record names, and the leave's event:
    the account, its name, and a tab of the guest account's number, so a line
    names a tab that has left as it named it while it was here."""
    return {
        "user_id": participant.get("user_id"),
        "username": participant.get("username"),
        "name": participant.get("name"),
        **room_state.numbered(participant),
    }


def register(sio):
    """Attach every collaboration handler to the SocketIO singleton."""
    ns = COLLAB_NAMESPACE

    def _session() -> Optional[dict]:
        # Identity is stored in room_state (our own dict) rather than via
        # ``sio.server.save_session`` so we don't depend on the engineio
        # session-lifecycle quirks that vary between transports / test
        # clients. The store is populated only after a successful Bearer
        # handshake in the ``connect`` handler below.
        return room_state.get_identity(request.sid)

    def _gated(payload, *, require_room: bool = True):
        """Common entry guard. Returns (sess, room, ack_err) where ack_err
        is non-None when the call should be rejected.
        """
        sess = _session()
        if not sess:
            return None, None, {"ok": False, "error": "unauthorized"}
        if not require_room:
            return sess, None, None
        project_id = (payload or {}).get("projectId")
        if not _valid_project_id(project_id):
            return None, None, {"ok": False, "error": "invalid_project_id"}
        room = room_state.room_for(project_id)
        if not room_state.is_member(room, request.sid):
            return None, None, {"ok": False, "error": "not_joined"}
        return sess, room, None

    def _editing(payload):
        """``_gated``, for an event that changes the room: returns (room,
        participant, ack_err), refusing a watcher's. The role is asked again
        here (``access.room_role``), not taken from the join."""
        from utk_curio.backend.app.projects import access

        sess, room, err = _gated(payload)
        if err:
            return None, None, err
        me = room_state.participant(room, request.sid)
        if me is None:
            return None, None, {"ok": False, "error": "not_joined"}
        role = access.room_role(_account(sess), _project(payload["projectId"]))
        if role not in access.EDIT_ROLES:
            return None, None, {"ok": False, "error": "read_only", "message": READ_ONLY_REFUSAL}
        return room, me, None

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    @sio.on("connect", namespace=ns)
    def _connect(auth):
        try:
            session, user = authenticate_handshake(auth, request.environ)
        except ConnectionRefusedError:
            raise
        except Exception as exc:  # noqa: BLE001 — never leak details to client
            raise ConnectionRefusedError("unauthorized") from exc
        room_state.set_identity(request.sid, {
            "user_id": user.id,
            "username": user.username,
            "name": user.name or user.username,
            "profile_image": user.profile_image,
            "is_guest": bool(user.is_guest),
            "token_session_id": session.id,
            "participant_id": room_state.new_participant_id(),
        })

    @sio.on("disconnect", namespace=ns)
    def _disconnect():
        # The one disconnect handler of the namespace: the socket's tab also
        # leaves each dataflow doc it synced, and its awareness is cleared.
        from utk_curio.backend.app.collaboration import dataflow_docs

        dataflow_docs.leave(request.sid)
        rooms_left = room_state.release_all_for_sid(request.sid)
        room_state.drop_identity(request.sid)
        for room, info in rooms_left.items():
            users = room_state.users_in(room)
            sio.emit(
                "user_left",
                {
                    **_who(info),
                    "participant_id": info.get("participant_id"),
                    "released_locks": info.get("released_locks", []),
                    "users": users,
                },
                to=room, namespace=ns,
            )
            room_state.record_activity(room, "user_left", _who(info))

    # ------------------------------------------------------------------
    # Room membership
    # ------------------------------------------------------------------

    @sio.on("join_session", namespace=ns)
    def _join(payload):
        from utk_curio.backend.app.projects import access, visitor_copies
        from utk_curio.backend.app.users.capabilities import is_curio

        sess, _room, err = _gated(payload, require_room=False)
        if err:
            return err
        project_id = (payload or {}).get("projectId")
        if not _valid_project_id(project_id):
            return {"ok": False, "error": "invalid_project_id"}
        project = _project(project_id)
        if project is None:
            return {"ok": False, "error": "unknown_project"}
        account = _account(sess)
        # A hosted guest on a dataflow every guest opens joins its own copy's room.
        project = visitor_copies.room_for(account, project, account.sign_in) or project
        # The room, its presence and its locks are kept by the process that
        # owns the dataflow whose room it is alone: a hosted guest's copy's
        # process is its own id's, which the socket's handshake names.
        try:
            owner_guard.refuse(project.id, what="joining its room")
        except owner_guard.NotTheOwner as exc:
            return {"ok": False, "error": "not_the_owner", "message": exc.description}
        if not access.joins_room(account, project):
            # A guest's new dataflow is its own: to anyone else, it is none.
            if isinstance(project, visitor_copies.Copy) and project.new:
                return {"ok": False, "error": "unknown_project"}
            if is_curio(project.owner):
                return {"ok": False, "error": "curio_owned", "message": CURIO_OWNED_REFUSAL}
            return {"ok": False, "error": "guest_owned", "message": GUEST_OWNED_REFUSAL}
        role = access.room_role(account, project)
        project_id = project.id
        room = room_state.room_for(project_id)
        join_room(room, namespace=ns)
        user_info = {
            "user_id": sess["user_id"],
            "username": sess["username"],
            "name": sess.get("name") or sess["username"],
            "profile_image": sess.get("profile_image"),
            "participant_id": sess["participant_id"],
            "role": role,
        }
        me = room_state.add_user(room, request.sid, user_info)
        room_state.record_activity(room, "user_joined", {**_who(me), "role": role})
        snap = room_state.snapshot(room)
        sio.emit(
            "user_joined",
            {**user_info, **room_state.numbered(me), "users": snap["users"]},
            to=room, skip_sid=request.sid, namespace=ns,
        )
        return {
            "ok": True,
            "snapshot": snap,
            "participant_id": sess["participant_id"],
            "role": role,
            # The id the room's events name: the dataflow's, or a hosted
            # guest's own copy's.
            "projectId": project_id,
        }

    # ------------------------------------------------------------------
    # Per-node soft locks
    # ------------------------------------------------------------------

    @sio.on("node_lock", namespace=ns)
    def _node_lock(payload):
        room, me, err = _editing(payload)
        if err:
            return err
        node_id = (payload or {}).get("nodeId")
        if not node_id:
            return {"ok": False, "error": "invalid_payload"}
        lock = room_state.try_lock(room, node_id, me)
        if lock is None:
            return {"ok": False, "error": "locked_by_other"}
        sio.emit(
            "node_locked",
            {"nodeId": node_id, "lock": lock},
            to=room, namespace=ns,
        )
        return {"ok": True, "lock": lock}

    @sio.on("node_unlock", namespace=ns)
    def _node_unlock(payload):
        sess, room, err = _gated(payload)
        if err:
            return err
        node_id = (payload or {}).get("nodeId")
        if not node_id:
            return {"ok": False, "error": "invalid_payload"}
        released = room_state.release_lock(room, node_id, sess.get("participant_id"))
        if not released:
            return {"ok": False, "error": "not_lock_owner"}
        sio.emit(
            "node_unlocked",
            {"nodeId": node_id},
            to=room, namespace=ns,
        )
        return {"ok": True}
