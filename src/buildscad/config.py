import fnmatch
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from jproperties import Properties
from buildscad.types import OutputType, ColorScheme
from buildscad.error import (
    BuildscadAssemblyParseError,
    BuildscadMissingConfigFile,
    BuildscadInvalidProperty,
    BuildscadMissingProperty,
    BuildscadInvalidOutputType,
    BuildscadInvalidColorScheme,
)


def _sanitize_filename(value: str) -> str:
    sanitized = re.sub(r"[^a-zA-Z0-9]", "_", value)
    sanitized = re.sub(r"_+", "_", sanitized)
    sanitized = sanitized.strip("_")
    return sanitized


PROP_PROJECT = "BUILDSCAD_PROJECT"
PROP_VERSION = "BUILDSCAD_VERSION"
PROP_AUTHOR = "BUILDSCAD_AUTHOR"
PROP_ASSEMBLIES = "BUILDSCAD_ASSEMBLIES"
PROP_LOG_LEVEL = "BUILDSCAD_LOG_LEVEL"
PROP_OPENSCAD_PATH = "BUILDSCAD_OPENSCAD_PATH"
PROP_OUTPUT_FORMAT = "BUILDSCAD_OUTPUT_FORMAT"
PROP_OPENSCAD_COLORSCHEME = "BUILDSCAD_OPENSCAD_COLORSCHEME"
PROP_OPENSCAD_VERSION = "BUILDSCAD_OPENSCAD_VERSION"
PROP_IMAGESIZE = "BUILDSCAD_IMAGESIZE"
PROP_THREADS = "BUILDSCAD_THREADS"
PROP_ENABLE_EXPERIMENTAL = "BUILDSCAD_ENABLE_EXPERIMENTAL"

REQUIRED_PROPS = [PROP_PROJECT, PROP_VERSION, PROP_AUTHOR, PROP_ASSEMBLIES]
OPTIONAL_PROPS = [
    PROP_LOG_LEVEL,
    PROP_OPENSCAD_PATH,
    PROP_OUTPUT_FORMAT,
    PROP_OPENSCAD_COLORSCHEME,
    PROP_OPENSCAD_VERSION,
    PROP_IMAGESIZE,
    PROP_THREADS,
    PROP_ENABLE_EXPERIMENTAL,
]
ENV_OVERRIDABLE_PROPS = [
    PROP_LOG_LEVEL,
    PROP_OPENSCAD_PATH,
    PROP_OPENSCAD_COLORSCHEME,
]

DEFAULT_VALUES = {
    PROP_PROJECT: "my-project",
    PROP_VERSION: "1.0.0",
    PROP_AUTHOR: "me",
    PROP_ASSEMBLIES: "scad/main.scad",
    PROP_LOG_LEVEL: "INFO",
    PROP_OPENSCAD_PATH: "/usr/bin/openscad",
    PROP_OUTPUT_FORMAT: "stl",
    PROP_OPENSCAD_COLORSCHEME: "Cornfield",
    PROP_IMAGESIZE: "1280,720",
    PROP_THREADS: "1",
    PROP_ENABLE_EXPERIMENTAL: "false",
}

SCAD_DIR = "scad"
BUILD_DIR = "build"
DEP_DIR = "dependencies"
DEPS_FILE = "deps.json"

DEP_URL = "url"
DEP_REF = "ref"
DEP_DEFAULT_REF = "main"
DEP_IS_OPTIONAL = "is_optional_dep"
DEP_INCLUDE_OPTIONAL = "include_optional_deps"

PROPERTIES_FILE = "buildscad.properties"
DEFAULT_MAIN_FILE = "main.scad"
GITIGNORE_FILE = ".gitignore"

DEFAULT_GITIGNORE_CONTENTS = """
# buildscad
build/
dependencies/

# Python
__pycache__/
*.pyc
*.pyo

# Editors
*.swp
*.swo
*~
.idea/
.vscode/
*.sublime-*

# OS
.DS_Store
Thumbs.db
"""


@dataclass
class Assembly:
    path: str
    variables: dict[str, str]

    def get_filename_suffix(self) -> str:
        if not self.variables:
            return ""
        parts = []
        for key, value in self.variables.items():
            parts.append(f"{key}_{_sanitize_filename(value)}")

        return "__" + "__".join(parts)


def _unescape_value(value: str) -> str:
    value = value.replace("\\\\", "\x00")
    value = value.replace("\\;", ";")
    value = value.replace("\\=", "=")
    value = value.replace("\x00", "\\")
    return value


def parse_assembly(entry: str) -> Assembly:
    entry = entry.strip()

    if not entry:
        raise BuildscadAssemblyParseError("Empty assembly entry")

    bracket_start = entry.find("[")
    if bracket_start == -1:
        return Assembly(path=entry, variables={})

    bracket_end = entry.rfind("]")
    if bracket_end == -1:
        raise BuildscadAssemblyParseError(f"Missing closing bracket in assembly entry: {entry}")
    if bracket_end != len(entry) - 1:
        raise BuildscadAssemblyParseError(
            f"Unexpected characters after closing bracket in assembly entry: {entry}"
        )

    path = entry[:bracket_start]
    vars_str = entry[bracket_start + 1 : bracket_end]

    if not vars_str:
        return Assembly(path=path, variables={})

    variables = {}
    pairs = re.split(r"(?<!\\);", vars_str)

    for pair in pairs:
        pair = pair.strip()
        if not pair:
            continue
        equals_index = pair.find("=")
        if equals_index == -1:
            raise BuildscadAssemblyParseError(f"Invalid variable format in assembly entry: {entry}")
        if equals_index == 0:
            raise BuildscadAssemblyParseError(f"Empty variable key in assembly entry: {entry}")
        key = pair[:equals_index].strip()
        value = _unescape_value(pair[equals_index + 1 :].strip())
        variables[key] = value

    return Assembly(path=path, variables=variables)


def get_project_root() -> Path:
    root = Path.cwd()
    if not root.joinpath(PROPERTIES_FILE).exists():
        raise BuildscadMissingConfigFile(
            f"{PROPERTIES_FILE} not found in {root}. Run 'buildscad init' first."
        )
    return root


def load_properties(project_root: Path | None = None) -> dict[str, str]:
    root = project_root or get_project_root()
    props_path = root.joinpath(PROPERTIES_FILE)
    if not props_path.exists():
        raise BuildscadMissingConfigFile(f"{PROPERTIES_FILE} not found in {root}")

    props = Properties()
    with open(props_path, "rb") as f:
        props.load(f)
    return {k: v.data for k, v in props.items()}


def get_property(
    key: str, default: str | None = None, project_root: Path | None = None
) -> str | None:
    if key in ENV_OVERRIDABLE_PROPS:
        env_value = os.environ.get(key)
        if env_value is not None:
            return env_value
    props = load_properties(project_root)
    return props.get(key, default)


def get_openscad_path(project_root: Path | None = None) -> str:
    path = get_property(PROP_OPENSCAD_PATH, project_root=project_root)
    if path:
        return path
    return "openscad"


def get_log_level(project_root: Path | None = None) -> str | None:
    return get_property(PROP_LOG_LEVEL, project_root=project_root)


def get_output_formats(
    cli_types: tuple[str, ...] | None = None, project_root: Path | None = None
) -> list[OutputType]:
    if cli_types:
        return [_parse_output_type(t) for t in cli_types]

    format = get_property(PROP_OUTPUT_FORMAT, project_root=project_root)
    if format:
        return [_parse_output_type(t.strip()) for t in format.split(",") if t.strip()]

    return [OutputType.STL]


def _parse_output_type(value: str) -> OutputType:
    try:
        return OutputType(value)
    except ValueError:
        valid = ", ".join([t.value for t in OutputType])
        raise BuildscadInvalidOutputType(value, valid)


def get_colorscheme(project_root: Path | None = None) -> ColorScheme:
    colorscheme = get_property(PROP_OPENSCAD_COLORSCHEME, project_root=project_root)
    if not colorscheme:
        return ColorScheme.CORNFIELD
    try:
        return ColorScheme(colorscheme)
    except ValueError:
        valid = ", ".join([c.value for c in ColorScheme])
        raise BuildscadInvalidColorScheme(colorscheme, valid)


def get_openscad_version(project_root: Path | None = None) -> str | None:
    return get_property(PROP_OPENSCAD_VERSION, project_root=project_root)


def get_imagesize(project_root: Path | None = None) -> str | None:
    value = get_property(
        PROP_IMAGESIZE, default=DEFAULT_VALUES[PROP_IMAGESIZE], project_root=project_root
    )
    if not value:
        return None
    return value


def get_worker_threads(project_root: Path | None = None) -> int:
    value = get_property(
        PROP_THREADS, default=DEFAULT_VALUES[PROP_THREADS], project_root=project_root
    )
    try:
        threads = int(value)
    except (ValueError, TypeError):
        raise BuildscadInvalidProperty(f"{PROP_THREADS} must be an integer, got '{value}'")
    if threads < 1:
        raise BuildscadInvalidProperty(f"{PROP_THREADS} must be at least 1, got {threads}")
    return threads


def is_experimental_enabled(project_root: Path | None = None) -> bool:
    value = get_property(
        PROP_ENABLE_EXPERIMENTAL,
        default=DEFAULT_VALUES[PROP_ENABLE_EXPERIMENTAL],
        project_root=project_root,
    )
    return value.lower() == "true"


def parse_assemblies(entries: tuple[str, ...]) -> list[Assembly]:
    result = []
    for entry in entries:
        result.extend([parse_assembly(a) for a in entry.split(",") if a.strip()])
    return result


def filter_assemblies(assemblies: list[Assembly], filter_str: str) -> list[Assembly]:
    return [a for a in assemblies if fnmatch.fnmatchcase(a.path, filter_str)]


def get_assemblies(project_root: Path | None = None) -> list[Assembly]:
    assemblies_str = get_property(
        PROP_ASSEMBLIES, DEFAULT_VALUES[PROP_ASSEMBLIES], project_root=project_root
    )
    if assemblies_str is None:
        raise BuildscadMissingProperty("Project properties does not contain an assembly property")

    return [parse_assembly(a) for a in assemblies_str.split(",") if a.strip()]


def dep_is_optional(dep: dict) -> bool:
    return dep.get(DEP_IS_OPTIONAL, False) is True


def dep_includes_optional(dep: dict) -> bool:
    return dep.get(DEP_INCLUDE_OPTIONAL, False) is True


def _validate_dep(dep: dict, index: int) -> None:
    if not isinstance(dep, dict):
        raise BuildscadInvalidProperty(f"{DEPS_FILE} entry {index} must be a JSON object")

    for key in (DEP_IS_OPTIONAL, DEP_INCLUDE_OPTIONAL):
        if key in dep and not isinstance(dep[key], bool):
            raise BuildscadInvalidProperty(
                f"{DEPS_FILE} entry {index} attribute '{key}' must be a boolean"
            )


def load_deps(project_root: Path | None = None) -> list[dict]:
    if project_root is None:
        project_root = get_project_root()

    deps_path = project_root.joinpath(f"{DEPS_FILE}")

    if not deps_path.exists():
        raise BuildscadMissingConfigFile(f"{DEPS_FILE} not found in {project_root}.")

    with open(deps_path) as f:
        deps = json.load(f)

    if not isinstance(deps, list):
        raise BuildscadInvalidProperty(f"{DEPS_FILE} must contain a JSON array")

    for index, dep in enumerate(deps):
        _validate_dep(dep, index)

    return deps


def write_properties(properties: dict[str, str], project_root: Path | None = None) -> None:
    if project_root is None:
        project_root = get_project_root()

    props_path = project_root.joinpath(PROPERTIES_FILE)

    lines = []
    for key in REQUIRED_PROPS:
        if key in properties:
            lines.append(f"{key}={properties[key]}")

    for key in OPTIONAL_PROPS:
        if key in properties:
            lines.append(f"# {key}={properties[key]}")

    with open(props_path, "w") as f:
        f.write("\n".join(lines) + "\n")


def write_deps(deps: list[dict], project_root: Path | None = None) -> None:
    if project_root is None:
        project_root = get_project_root()

    deps_path = project_root.joinpath(DEPS_FILE)
    with open(deps_path, "w") as f:
        json.dump(deps, f, indent=2)
