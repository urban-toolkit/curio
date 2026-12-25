"""Database access layer for projects."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Set

from utk_curio.backend.extensions import db, retry_on_write_conflict
from utk_curio.backend.app.collaboration import placement
from utk_curio.backend.app.projects.models import Project, ProjectEditor
from utk_curio.backend.app.projects.schemas import _slugify


class NotFoundError(Exception):
    pass


def get_for_user(project_id: str, user_id: int) -> Project:
    project = db.session.get(Project, project_id)
    if project is None or project.user_id != user_id:
        raise NotFoundError(f"Project {project_id} not found")
    return project


def list_for_user(
    user_id: int,
    sort: str = "last_opened",
) -> List[Project]:
    # No ``scope``. It only ever varied the ``archived_at`` filter, which #261
    # removed, leaving "mine" and "recent" returning identical sets — so the
    # "Recent" tab and the parameter behind it both went (#286).
    return _in_order(Project.query.filter_by(user_id=user_id), sort).all()


def names_for_user(user_id: int) -> Dict[str, str]:
    """The name of each of the account's dataflows, by its id."""
    rows = db.session.query(Project.id, Project.name).filter(Project.user_id == user_id)
    return {row.id: row.name for row in rows}


def existing(project_ids: Iterable[str]) -> Set[str]:
    """Those of *project_ids* that are dataflows now, whoever's."""
    return {row.id for row in db.session.query(Project.id).filter(Project.id.in_(list(project_ids)))}


def list_with_curios(user_id: int, curio_id: Optional[int], sort: str = "last_opened") -> List[Project]:
    """The dataflows of the account *user_id* and those of Curio's own,
    *curio_id* (None for none), in the order a gallery lists them: by name or
    by date all together, and by recent activity the account's own first, then
    Curio's from the newest, whoever opened them last."""
    if curio_id is None or curio_id == user_id:
        return list_for_user(user_id, sort)
    if sort in ("name", "created"):
        return _in_order(Project.query.filter(Project.user_id.in_((user_id, curio_id))), sort).all()
    return list_for_user(user_id, sort) + list_for_user(curio_id, "created")


def _in_order(q, sort: str):
    if sort == "name":
        return q.order_by(Project.name.asc())
    if sort == "created":
        return q.order_by(Project.created_at.desc())
    return q.order_by(Project.last_opened_at.desc().nullslast(), Project.created_at.desc())


def _unique_slug(user_id: int, base_slug: str, exclude_id: Optional[str] = None) -> str:
    slug = base_slug
    counter = 2
    while True:
        q = Project.query.filter_by(user_id=user_id, slug=slug)
        if exclude_id:
            q = q.filter(Project.id != exclude_id)
        if q.first() is None:
            return slug
        slug = f"{base_slug}-{counter}"
        counter += 1


def upsert_project(
    user_id: int,
    name: str,
    folder_path: str,
    description: Optional[str] = None,
    thumbnail_accent: str = "peach",
    project_id: Optional[str] = None,
) -> Project:
    """Insert a new project or update an existing one (bumps spec_revision).

    The whole body is retried on a lost write race rather than just the flush:
    a rollback throws away the pending row along with the transaction, and the
    row has to be rebuilt from these arguments to be written at all. Saving a
    dataflow while other people are saving theirs is the commonest way to hit
    that -- 25 of the failures in the first 100-user run were this flush.

    A new dataflow's id is taken once, before that write: it names the backend
    process with the fewest open rooms and recent placements, and each take
    counts as one of those placements and passes the turn on
    (``collaboration/placement.py``), which a retried write must not do again.
    """
    new_id = None if project_id else placement.new_dataflow_id()

    def _apply() -> Project:
        if project_id:
            project = get_for_user(project_id, user_id)
            if name:
                project.name = name
                project.slug = _unique_slug(user_id, _slugify(name), exclude_id=project_id)
            if description is not None:
                project.description = description
            if thumbnail_accent:
                project.thumbnail_accent = thumbnail_accent
            project.folder_path = folder_path
            project.spec_revision = (project.spec_revision or 0) + 1
            project.updated_at = datetime.now(timezone.utc)
        else:
            slug = _unique_slug(user_id, _slugify(name))
            project = Project(
                id=new_id,
                user_id=user_id,
                name=name,
                slug=slug,
                description=description,
                folder_path=folder_path,
                thumbnail_accent=thumbnail_accent,
            )
            db.session.add(project)

        db.session.flush()
        return project

    return retry_on_write_conflict(_apply)


def delete_project_row(project_id: str, user_id: int) -> Project:
    def _apply() -> Project:
        project = get_for_user(project_id, user_id)
        db.session.delete(project)
        db.session.flush()
        return project

    return retry_on_write_conflict(_apply)


def touch_last_opened(project_id: str, user_id: int) -> Project:
    def _apply() -> Project:
        project = get_for_user(project_id, user_id)
        project.last_opened_at = datetime.now(timezone.utc)
        db.session.flush()
        return project

    return retry_on_write_conflict(_apply)


# ---------------------------------------------------------------------------
# A dataflow's editors (projects/access.py)
# ---------------------------------------------------------------------------

def editors_of(project_id: str) -> List[ProjectEditor]:
    """The dataflow's editors, the earliest invited first."""
    return (
        ProjectEditor.query.filter_by(project_id=project_id)
        .order_by(ProjectEditor.added_at.asc(), ProjectEditor.id.asc())
        .all()
    )


def editor_row(project_id: str, user_id: int) -> Optional[ProjectEditor]:
    return ProjectEditor.query.filter_by(project_id=project_id, user_id=user_id).first()


def add_editor_row(project_id: str, user_id: int, added_by: int) -> ProjectEditor:
    def _apply() -> ProjectEditor:
        row = ProjectEditor(project_id=project_id, user_id=user_id, added_by=added_by)
        db.session.add(row)
        db.session.flush()
        return row

    return retry_on_write_conflict(_apply)


def delete_editor_row(project_id: str, user_id: int) -> bool:
    """Whether a row was there to delete."""
    def _apply() -> bool:
        row = editor_row(project_id, user_id)
        if row is None:
            return False
        db.session.delete(row)
        db.session.flush()
        return True

    return retry_on_write_conflict(_apply)
