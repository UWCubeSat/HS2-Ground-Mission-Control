"""
validate_xtce.py

Validates an XTCE XML file for correctness and Yamcs compatibility.

Usage:
    python validate_xtce.py --input mission.xml
    python validate_xtce.py --input mission.xml --verbose
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

XTCE_NAMESPACES = (
    "http://www.omg.org/spec/XTCE/20180204",
    "http://www.omg.org/space/xtce",
)


def _xtce(root: ET.Element, tag: str) -> str:
    """Qualify a tag with the same namespace as the document root."""
    namespace, separator, _ = root.tag.rpartition("}")
    return f"{namespace}{separator}{tag}"


def _space_systems(root: ET.Element) -> list[tuple[str, ET.Element]]:
    """Return (qualified path, element) for the root and every nested SpaceSystem."""
    tag = _xtce(root, "SpaceSystem")
    systems: list[tuple[str, ET.Element]] = []

    def walk(system: ET.Element, path: str) -> None:
        systems.append((path, system))
        for child in system.findall(tag):
            walk(child, f"{path}/{child.get('name', '')}")

    walk(root, f"/{root.get('name', '')}")
    return systems


def _own_elements(system: ET.Element) -> list[ET.Element]:
    """Elements that belong to this SpaceSystem, not to SpaceSystems nested in it."""
    nested = system.tag  # nested SpaceSystems share the root's tag
    own: list[ET.Element] = []
    stack = [child for child in system if child.tag != nested]
    while stack:
        el = stack.pop()
        own.append(el)
        stack.extend(el)
    return own


def _defined(root: ET.Element, tags: tuple[str, ...]) -> list[tuple[str, ET.Element]]:
    """Qualified names ('/Root/Sub/name') of the <tags> elements in every SpaceSystem."""
    wanted = {_xtce(root, tag) for tag in tags}
    return [
        (f"{sys_path}/{el.get('name', '')}", el)
        for sys_path, system in _space_systems(root)
        for el in _own_elements(system)
        if el.tag in wanted and el.get("name")
    ]


def _qualify(ref: str, system_path: str) -> str:
    """Turn an XTCE name reference into a qualified name, as seen from system_path."""
    if ref.startswith("/"):
        return ref
    parts = system_path.strip("/").split("/")
    *steps, name = ref.split("/")
    for step in steps:
        if step == "..":
            parts = parts[:-1]
        elif step != ".":
            parts.append(step)
    return "/" + "/".join([*parts, name])


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    """Holds the outcome of a single validation check."""

    name: str
    passed: bool
    message: str


@dataclass
class ValidationReport:
    """Aggregates all validation results for a single XTCE file."""

    path: Path
    results: list[ValidationResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Return True only if every check passed."""
        return all(r.passed for r in self.results)

    def add(self, name: str, passed: bool, message: str) -> None:
        """Append a single result."""
        self.results.append(ValidationResult(name=name, passed=passed, message=message))

    def print_summary(self) -> None:
        """Print a human-readable summary to stdout."""
        width = 60
        print(f"\n{'=' * width}")
        print(f"  XTCE Validation Report: {self.path.name}")
        print(f"{'=' * width}")
        for r in self.results:
            status = "PASS" if r.passed else "FAIL"
            marker = "✓" if r.passed else "✗"
            print(f"  [{status}] {marker} {r.name}")
            if not r.passed or logger.isEnabledFor(logging.DEBUG):
                print(f"         {r.message}")
        print(f"{'=' * width}")
        overall = "ALL CHECKS PASSED" if self.passed else "VALIDATION FAILED"
        print(f"  Overall: {overall}")
        print(f"{'=' * width}\n")


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def check_well_formed(path: Path) -> tuple[bool, str, ET.Element | None]:
    """Parse the XML file and return (ok, message, root_element)."""
    try:
        tree = ET.parse(path)
        return True, "XML is well-formed.", tree.getroot()
    except ET.ParseError as exc:
        return False, f"XML parse error: {exc}", None


def check_root_element(root: ET.Element) -> tuple[bool, str]:
    """Verify the root element is xtce:SpaceSystem."""
    if any(root.tag == f"{{{namespace}}}SpaceSystem" for namespace in XTCE_NAMESPACES):
        name = root.get("name", "<unnamed>")
        return True, f"Root is SpaceSystem name='{name}'."
    return False, f"Root element is <{root.tag}>, expected <xtce:SpaceSystem>."


def check_required_sections(root: ET.Element) -> list[ValidationResult]:
    """
    Check that TelemetryMetaData and CommandMetaData exist with sub-sections.

    A section counts as present if any SpaceSystem in the file has it, since
    nested SpaceSystems can hold parameters and commands the root does not.
    """
    results: list[ValidationResult] = []

    required: list[tuple[str, str | None]] = [
        ("TelemetryMetaData", None),
        ("TelemetryMetaData/ParameterTypeSet", "TelemetryMetaData"),
        ("TelemetryMetaData/ParameterSet", "TelemetryMetaData"),
        ("TelemetryMetaData/ContainerSet", "TelemetryMetaData"),
        ("CommandMetaData", None),
        ("CommandMetaData/MetaCommandSet", "CommandMetaData"),
    ]

    systems = [system for _, system in _space_systems(root)]

    for path_str, _parent_str in required:
        parts = path_str.split("/")
        xpath = "/".join(_xtce(root, part) for part in parts)
        found = any(system.find(xpath) is not None for system in systems)

        short = parts[-1]
        if found:
            results.append(ValidationResult(short, True, f"<{short}> section present."))
        else:
            results.append(
                ValidationResult(short, False, f"<{short}> section is missing.")
            )

    return results


def _check_duplicates(root: ET.Element, tag: str) -> tuple[list[str], set[str]]:
    """Return all qualified names of <tag> elements and the ones defined twice."""
    names = [name for name, _ in _defined(root, (tag,))]
    seen: set[str] = set()
    duplicates: set[str] = set()
    for n in names:
        if n in seen:
            duplicates.add(n)
        seen.add(n)
    return names, duplicates


def check_duplicate_parameters(root: ET.Element) -> tuple[bool, str]:
    """Detect parameters defined twice in the same SpaceSystem."""
    names, duplicates = _check_duplicates(root, "Parameter")
    if not duplicates:
        return True, f"No duplicate parameter names found ({len(names)} parameters)."
    return False, f"Duplicate parameter names: {sorted(duplicates)}"


def check_duplicate_commands(root: ET.Element) -> tuple[bool, str]:
    """Detect MetaCommands defined twice in the same SpaceSystem."""
    names, duplicates = _check_duplicates(root, "MetaCommand")
    if not duplicates:
        return True, f"No duplicate command names found ({len(names)} commands)."
    return False, f"Duplicate MetaCommand names: {sorted(duplicates)}"


def check_parameter_refs(root: ET.Element) -> tuple[bool, str]:
    """
    Verify every parameterRef inside a SequenceContainer/EntryList
    points to a defined Parameter.
    """
    defined = {name for name, _ in _defined(root, ("Parameter",))}
    broken: list[str] = []

    for sys_path, system in _space_systems(root):
        for ref_el in _own_elements(system):
            if ref_el.tag != _xtce(root, "ParameterRefEntry"):
                continue
            ref = ref_el.get("parameterRef", "")
            if ref and _qualify(ref, sys_path) not in defined:
                broken.append(ref)

    if not broken:
        return True, "All parameterRef entries resolve to defined parameters."
    return False, f"Unresolved parameterRef(s): {broken}"


def _check_refs(
    root: ET.Element, ref_tag: str, ref_attr: str, type_tags: tuple[str, ...]
) -> tuple[set[str], list[str]]:
    """Return the defined type names and the <ref_tag ref_attr=...> refs that miss them."""
    defined_types = {name for name, _ in _defined(root, type_tags)}
    broken: list[str] = []
    for sys_path, system in _space_systems(root):
        for el in _own_elements(system):
            if el.tag != _xtce(root, ref_tag):
                continue
            ref = el.get(ref_attr, "")
            if ref and _qualify(ref, sys_path) not in defined_types:
                broken.append(f"{sys_path}/{el.get('name')} → {ref}")
    return defined_types, broken


def check_type_refs(root: ET.Element) -> tuple[bool, str]:
    """
    Verify every parameterTypeRef on a Parameter points to a defined type.
    """
    type_tags = (
        "IntegerParameterType",
        "FloatParameterType",
        "BooleanParameterType",
        "StringParameterType",
        "EnumeratedParameterType",
        "BinaryParameterType",
        "ArrayParameterType",
        "AggregateParameterType",
        "AbsoluteTimeParameterType",
        "RelativeTimeParameterType",
    )
    defined_types, broken = _check_refs(root, "Parameter", "parameterTypeRef", type_tags)

    if not broken:
        return True, f"All parameterTypeRef entries resolve ({len(defined_types)} types defined)."
    return False, f"Unresolved parameterTypeRef(s): {broken}"


def check_argument_type_refs(root: ET.Element) -> tuple[bool, str]:
    """Verify every argumentTypeRef on an Argument points to a defined type."""
    arg_type_tags = (
        "IntegerArgumentType",
        "FloatArgumentType",
        "EnumeratedArgumentType",
        "StringArgumentType",
        "BooleanArgumentType",
        "ArrayArgumentType",
        "AggregateArgumentType",
        "BinaryArgumentType",
        "AbsoluteTimeArgumentType",
        "RelativeTimeArgumentType",
    )
    defined_types, broken = _check_refs(root, "Argument", "argumentTypeRef", arg_type_tags)

    if not broken:
        return True, f"All argumentTypeRef entries resolve ({len(defined_types)} arg types defined)."
    return False, f"Unresolved argumentTypeRef(s): {broken}"


def check_counts(root: ET.Element) -> tuple[bool, str]:
    """Report counts of key elements as an informational check."""
    params = list(root.iter(_xtce(root, "Parameter")))
    cmds = list(root.iter(_xtce(root, "MetaCommand")))
    containers = list(root.iter(_xtce(root, "SequenceContainer")))
    systems = _space_systems(root)
    msg = (
        f"{len(params)} parameters, {len(cmds)} commands, "
        f"{len(containers)} sequence containers, {len(systems)} space systems."
    )
    return True, msg


# ---------------------------------------------------------------------------
# Main validation orchestrator
# ---------------------------------------------------------------------------

def validate(path: Path) -> ValidationReport:
    """
    Run all validation checks against the given XTCE file.

    Returns a ValidationReport with pass/fail details for each check.
    """
    report = ValidationReport(path=path)

    # 1. Well-formed XML
    ok, msg, root = check_well_formed(path)
    report.add("Well-formed XML", ok, msg)
    if not ok or root is None:
        return report

    # 2. Root element
    ok, msg = check_root_element(root)
    report.add("Root element", ok, msg)

    # 3. Required sections
    for result in check_required_sections(root):
        report.results.append(result)

    # 4. Duplicate parameters
    ok, msg = check_duplicate_parameters(root)
    report.add("No duplicate parameters", ok, msg)

    # 5. Duplicate commands
    ok, msg = check_duplicate_commands(root)
    report.add("No duplicate commands", ok, msg)

    # 6. Parameter refs in containers
    ok, msg = check_parameter_refs(root)
    report.add("Container parameterRefs", ok, msg)

    # 7. Parameter type refs
    ok, msg = check_type_refs(root)
    report.add("Parameter type refs", ok, msg)

    # 8. Argument type refs
    ok, msg = check_argument_type_refs(root)
    report.add("Argument type refs", ok, msg)

    # 9. Counts (always passes, informational)
    ok, msg = check_counts(root)
    report.add("Element counts", ok, msg)

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
    )
    logging.getLogger().setLevel(level)
    logging.getLogger().addHandler(handler)


def main(argv: list[str] | None = None) -> int:
    """Entry point for the XTCE validator CLI."""
    parser = argparse.ArgumentParser(
        description="Validate an XTCE XML file for Yamcs compatibility."
    )
    parser.add_argument("--input", required=True, help="Path to XTCE XML file")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args(argv)

    _configure_logging(args.verbose)

    path = Path(args.input)
    if not path.exists():
        logger.error("File not found: %s", path)
        return 2

    logger.info("Validating %s ...", path)
    report = validate(path)
    report.print_summary()

    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())