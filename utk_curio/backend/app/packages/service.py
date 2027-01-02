"""Public facade of the packages application layer (memo dev/143, B2).

The implementation lives in the layered ``application/`` modules; this module is the
single stable entry point for routes, ``projects``, ``testing``, the agents and the app
factory. Nothing is defined here. Mirrors ``datasets/service.py`` and ``agents/service.py``.
"""

from __future__ import annotations

from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.domain.package_id import PackageIdError
from utk_curio.backend.app.packages.domain.versions import ResolverError
from utk_curio.backend.app.packages.repositories.archive import InstallerError
from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
from utk_curio.backend.app.packages.infrastructure.backend_runtime import BackendRuntimeError
from utk_curio.backend.app.packages.infrastructure.pip_runner import (
    PipInstallError,
    PipSpecError,
)
from utk_curio.backend.app.packages.application.agent_reads import (
    agent_catalog_overview,
    agent_resolve_report,
    template_for_writing,
    template_landscape,
)
from utk_curio.backend.app.packages.application.defaults_install import (
    install_to_defaults,
    uninstall_from_defaults,
)
from utk_curio.backend.app.packages.application.guest_packages import add_guest_packages
from utk_curio.backend.app.packages.domain.errors import PackageServiceError
from utk_curio.backend.app.packages.application.project_packages import (
    OwnersPackages,
    RunsPackages,
    detach_from_all_projects,
    get_project_lockfile,
    install_to_project,
    uninstall_from_project,
)
from utk_curio.backend.app.packages.application.provisioning import (
    InstallOutcome,
    assert_may_install,
    provision_declared_deps,
    provision_python_deps,
)
from utk_curio.backend.app.packages.application.libraries import (
    give_way_to_the_image,
    install_user_library,
    take_back_what_was_left,
    uninstall_user_library,
    user_library_import_failure,
)
from utk_curio.backend.app.packages.application.prune import prune_unreferenced_packages
from utk_curio.backend.app.packages.application.python_modules import (
    document_rules_for_node,
    module_index,
    modules_for_node,
    package_of_node,
    package_a_link_lacks,
)
from utk_curio.backend.app.packages.application.seeding import (
    seed_dev_packages,
    ensure_user_packages_initialized,
    seed_spec_with_defaults,
)
from utk_curio.backend.app.packages.application.store_install import install_to_store
from utk_curio.backend.app.packages.application.template_packages import template_slug
from utk_curio.backend.app.packages.application.workflow_deps import add_shared_packages
from utk_curio.backend.app.packages.application.templates import (
    available_templates,
    available_templates_report,
    canonical_template_id,
    catalog_template_flags,
    CONTENT_KIND_CODE,
    CONTENT_KIND_GRAMMAR,
    CONTENT_KIND_NONE,
    CONTENT_KIND_NOTE,
    input_capacity,
    installed_templates_not_in_project,
    is_note_template,
    presentation_templates,
    resolve_template,
    resolve_templates,
    roster_templates,
    TEMPLATE_FLAGS,
    catalog_template_behaviors,
    catalog_template_grammars,
    catalog_template_labels,
    template_content_kind,
    template_flags,
    template_is_executable,
)
from utk_curio.backend.app.packages.application.node_templates import installed_template, template_behavior
from utk_curio.backend.app.packages.application.package_skills import (
    dataflow_skill_folders,
    package_name,
    package_skill_folders,
    package_skill_names,
    shipped_skill_folder,
)
from utk_curio.backend.app.packages.application.package_tools import (
    PackageTools,
    dataflow_tools,
    shipped_tools,
    tool_modules,
)
from utk_curio.backend.app.packages.builder.factory import FactoryError

from utk_curio.backend.app.packages.application.store_install import (
    install_package_from_archive,
    install_package_from_directory,
    install_what_it_needs,
    remove_package,
    uninstall_package,
    export_package_archive,
)
from utk_curio.backend.app.packages.application.starters import (
    catalog_starters,
    content_starters,
    declared_widgets,
    generate_package_starters,
)
from utk_curio.backend.app.packages.application.model_packages import (
    ListedModelPackage,
    fetched_weights_probe_url,
    held_model_packages,
    list_model_packages,
    model_default_cell,
    resolve_model_dirs,
    resolve_model_weights,
)
from utk_curio.backend.app.packages.application.model_downloads import (
    ModelNode,
    downloaded_model_ids,
    downloaded_model_package,
    install_downloaded_model,
    model_add_refusal,
    model_library_refusal,
    model_node,
    model_package_row,
)
from utk_curio.backend.app.packages.domain.default_cells import model_loader_line

# The names other features take from the package (memo dev/143 B5: the agents, the
# projects service, the launcher and the testing routes import THESE from here, never
# from a layer module). Domain readers, store paths and the two runtime seams.
from utk_curio.backend.app.packages.domain.package_id import (
    PACKAGE_DIR_RE,
    PackageId,
)
from utk_curio.backend.app.packages.domain.manifest import PackageManifest
from utk_curio.backend.app.packages.domain.dataflow_categories import declared_dataflow_categories
from utk_curio.backend.app.packages.domain.spec_packages import (
    backfilled_packages,
    dir_name_from_model_ref,
    dir_name_from_node_type,
    is_package_node_type,
    preserve_project_packages,
    project_packages,
    set_project_packages,
    unversioned_node_type,
)
from utk_curio.backend.app.packages.domain.tools import ToolManifest
from utk_curio.backend.app.packages.domain.versions import merge_python_deps
from utk_curio.backend.app.packages.repositories.archive import (
    member_refusal,
    refresh_package_integrity,
)
from utk_curio.backend.app.packages.repositories.manifests import (
    load_package_manifest,
)
from utk_curio.backend.app.packages.repositories.store import (
    package_dir,
    user_packages_dir,
)
from utk_curio.backend.app.packages.infrastructure.backend_runtime import (
    dep_destinations,
    dep_destinations_raw,
    per_user_node_envs,
    user_node_overlay_dir,
)
from utk_curio.backend.app.packages.infrastructure.pip_runner import install_python_deps
from utk_curio.backend.app.packages.application.example_downloads import download_for_examples
from utk_curio.backend.app.packages.application.seeding import example_dep_package_ids
from utk_curio.backend.app.packages.application.package_dependencies import catalog_packages_to_add

__all__ = [
    "PACKAGE_DIR_RE",
    "PackageId",
    "PackageManifest",
    "declared_dataflow_categories",
    "backfilled_packages",
    "dir_name_from_model_ref",
    "dir_name_from_node_type",
    "is_package_node_type",
    "preserve_project_packages",
    "project_packages",
    "set_project_packages",
    "unversioned_node_type",
    "merge_python_deps",
    "member_refusal",
    "refresh_package_integrity",
    "load_package_manifest",
    "package_dir",
    "user_packages_dir",
    "dep_destinations",
    "dep_destinations_raw",
    "install_python_deps",
    "download_for_examples",
    "example_dep_package_ids",
    "catalog_packages_to_add",
    "catalog_starters",
    "content_starters",
    "declared_widgets",
    "generate_package_starters",
    "seed_dev_packages",
    "install_package_from_archive",
    "install_package_from_directory",
    "remove_package",
    "uninstall_package",
    "export_package_archive",
    "agent_catalog_overview",
    "agent_resolve_report",
    "template_for_writing",
    "template_landscape",
    "install_to_defaults",
    "uninstall_from_defaults",
    "add_guest_packages",
    "add_shared_packages",
    "PackageServiceError",
    "InstallerError",
    "get_project_lockfile",
    "install_to_project",
    "uninstall_from_project",
    "OwnersPackages",
    "RunsPackages",
    "InstallOutcome",
    "provision_declared_deps",
    "provision_python_deps",
    "prune_unreferenced_packages",
    "document_rules_for_node",
    "module_index",
    "modules_for_node",
    "package_of_node",
    "package_a_link_lacks",
    "ResolverError",
    "ensure_user_packages_initialized",
    "seed_spec_with_defaults",
    "install_to_store",
    "template_slug",
    "CONTENT_KIND_CODE",
    "CONTENT_KIND_GRAMMAR",
    "CONTENT_KIND_NONE",
    "CONTENT_KIND_NOTE",
    "available_templates",
    "available_templates_report",
    "canonical_template_id",
    "catalog_template_flags",
    "installed_templates_not_in_project",
    "is_note_template",
    "presentation_templates",
    "resolve_template",
    "resolve_templates",
    "roster_templates",
    "TEMPLATE_FLAGS",
    "catalog_template_behaviors",
    "catalog_template_grammars",
    "installed_template",
    "template_behavior",
    "dataflow_skill_folders",
    "package_name",
    "package_skill_folders",
    "package_skill_names",
    "shipped_skill_folder",
    "PackageTools",
    "ToolManifest",
    "dataflow_tools",
    "shipped_tools",
    "tool_modules",
    "template_content_kind",
    "template_flags",
    "template_is_executable",
    "FactoryError",
    "ManifestError",
    "BackendRuntimeError",
    "PipInstallError",
    "PipSpecError",
    "catalog_root",
    "PackageIdError",
    "assert_may_install",
    "give_way_to_the_image",
    "install_user_library",
    "take_back_what_was_left",
    "uninstall_user_library",
    "user_library_import_failure",
    "detach_from_all_projects",
    "input_capacity",
    "per_user_node_envs",
    "user_node_overlay_dir",
    "ListedModelPackage",
    "fetched_weights_probe_url",
    "held_model_packages",
    "list_model_packages",
    "model_default_cell",
    "resolve_model_dirs",
    "resolve_model_weights",
    "install_downloaded_model",
    "install_what_it_needs",
    "downloaded_model_ids",
    "downloaded_model_package",
    "model_add_refusal",
    "model_library_refusal",
    "model_package_row",
    "model_loader_line",
    "ModelNode",
    "model_node",
]
