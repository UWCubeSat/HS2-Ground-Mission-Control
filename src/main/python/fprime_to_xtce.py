"""
fprime_to_xtce.py

Converts F Prime deployment dictionary JSON files into XTCE XML
compatible with Yamcs mission database loading.

Each dotted F Prime name ("CdhCore.cmdDisp.CMD_NO_OP") is placed in nested
SpaceSystems (/<deployment>/CdhCore/cmdDisp/CMD_NO_OP), which Yamcs shows as
folders. Shared types stay in the root SpaceSystem.

Usage:
    python fprime_to_xtce.py --input dictionary.json --output mission.xml
    python fprime_to_xtce.py --input dictionary.json --output mission.xml --validate --verbose
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.dom import minidom
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# XTCE namespace constants
# ---------------------------------------------------------------------------
XTCE_NS = "http://www.omg.org/spec/XTCE/20180204"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
FPRIME_OPCODE_SIZE_BYTES = 4  # FlightComputer uses an unsigned 32-bit FwOpcodeType.

# Every command extends this abstract one, which holds the bytes in front of the opcode.
FPRIME_COMMAND = "FPrimeCommand"
FPRIME_COMMAND_APID = 0  # ComCfg.Apid.FW_PACKET_COMMAND
FPRIME_PACKET_DESCRIPTOR_BITS = 16  # FwPacketDescriptorType
FPRIME_COMMAND_HEADER = (  # name, value, size in bits
    ("ccsds_packet_id", 0x1000 | FPRIME_COMMAND_APID, 16),  # version 0, type TC, no secondary header
    ("ccsds_sequence_control", 0xC000, 16),  # unsegmented; FprimeCommandPostprocessor sets the count
    ("ccsds_packet_length", 0, 16),  # set by FprimeCommandPostprocessor
    ("packet_descriptor", FPRIME_COMMAND_APID, FPRIME_PACKET_DESCRIPTOR_BITS),
)
SCHEMA_LOC = (
    "http://www.omg.org/spec/XTCE/20180204 "
    "https://www.omg.org/spec/XTCE/20180204/SpaceSystem.xsd"
)

ET.register_namespace("xtce", XTCE_NS)
ET.register_namespace("xsi", XSI_NS)

def _xtce(tag: str) -> str:
    return f"{{{XTCE_NS}}}{tag}"


# ---------------------------------------------------------------------------
# Data model dataclasses
# ---------------------------------------------------------------------------

@dataclass
class EnumValue:
    label: str
    value: int


@dataclass
class FPrimeType:
    kind: str
    name: str
    signed: bool = True
    size: int = 32
    enum_values: list[EnumValue] = field(default_factory=list)

    # Array support
    element_type: FPrimeType | None = None
    array_size: int | None = None

    # Struct support
    # Ordered: (member name, member type) pairs
    members: list[tuple[str, FPrimeType]] = field(default_factory=list)

    # Strings
    string_size: int | None = None

@dataclass
class FPrimeParam:
    name: str
    fprime_type: FPrimeType
    description: str = ""
    default_value: str | None = None
    units: str | None = None


@dataclass
class FPrimeCommand:
    name: str
    opcode: int
    kind: str
    params: list[FPrimeParam]
    description: str = ""


@dataclass
class FPrimeTelemetry:
    name: str
    channel_id: int
    fprime_type: FPrimeType
    description: str = ""
    units: str | None = None
    update_policy: str = ""
    default_value: str | None = None


@dataclass
class FPrimeEvent:
    name: str
    event_id: int
    severity: str
    format_string: str
    params: list[FPrimeParam]
    description: str = ""


@dataclass
class FPrimeDictionary:
    deployment_name: str
    commands: list[FPrimeCommand] = field(default_factory=list)
    telemetry: list[FPrimeTelemetry] = field(default_factory=list)
    events: list[FPrimeEvent] = field(default_factory=list)
    string_length_bits: int | None = None  # FwSizeStoreType, the length in front of each string


# ---------------------------------------------------------------------------
# JSON loading
# ---------------------------------------------------------------------------

def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    if path.stat().st_size == 0:
        raise ValueError(f"Input file is empty: {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TypeError("Top-level JSON value must be an object.")
    return data


# ---------------------------------------------------------------------------
# Type parsing helpers
# ---------------------------------------------------------------------------

def _parse_enum_values(type_obj: dict[str, Any]) -> list[EnumValue]:

    items = type_obj.get(
        "enumeratedConstants",
        type_obj.get("enumeration", []),
    )

    if not isinstance(items, list):
        raise TypeError("Enum constants must be a list")

    values = []

    for item in items:
        if not isinstance(item, dict):
            raise TypeError(
                f"Invalid enum constant: {item!r}"
            )

        values.append(
            EnumValue(
                label=item.get(
                    "name",
                    item.get("label", "UNKNOWN"),
                ),
                value=int(item["value"]),
            )
        )

    return values

def _parse_type(type_obj: dict[str, Any] | None, context: str = "", type_definitions: dict[str, Any] | None = None, resolving: frozenset[str] = frozenset(),) -> FPrimeType:

    if not isinstance(type_obj, dict):
        raise TypeError(f"Missing or invalid type for {context}")

    kind = type_obj.get("kind", "")
    name = type_obj.get("name", type_obj.get("qualifiedName", ""))

    # Resolve named F Prime types
    if kind == "qualifiedIdentifier":
        definition = (type_definitions or {}).get(name)

        if definition is None:
            raise ValueError(
                f"Unknown named type {name!r} in {context}"
            )

        if name in resolving:
            raise ValueError(
                f"Recursive type definition involving {name!r}"
            )

        resolved = resolving | {name}

        if definition.get("kind") == "alias":
            return _parse_type(
                definition.get("type"),
                context,
                type_definitions,
                resolved,
            )

        return _parse_type(
            definition,
            context,
            type_definitions,
            resolved,
        )

    # Integers
    if kind == "integer":
        signed = bool(type_obj.get("signed", True))
        size = int(type_obj.get("size", 32))

        return FPrimeType(
            kind="integer",
            name=name or f"{'I' if signed else 'U'}{size}",
            signed=signed,
            size=size,
        )

    # Floating-point numbers
    if kind == "float":
        size = int(type_obj.get("size", 32))

        return FPrimeType(
            kind="float",
            name=name or f"F{size}",
            size=size,
        )

    # Booleans
    if kind == "bool":
        return FPrimeType(kind="bool", name="bool")

    # Strings
    if kind == "string":
        size = type_obj.get("size")

        return FPrimeType(
            kind="string",
            name="string",
            string_size=int(size) if size is not None else None,
        )

    # Enums
    if kind == "enum":
        representation = type_obj.get("representationType", {})

        return FPrimeType(
            kind="enum",
            name=name,
            signed=bool(representation.get("signed", False)),
            size=int(representation.get("size", 32)),
            enum_values=_parse_enum_values(type_obj),
        )

    # Arrays
    if kind == "array":
        count = int(type_obj["size"])

        if count < 1:
            raise ValueError(
                f"Invalid array size for {name}: {count}"
            )

        element_type = _parse_type(
            type_obj.get("elementType"),
            context=f"{context}[]",
            type_definitions=type_definitions,
            resolving=resolving,
        )

        return FPrimeType(
            kind="array",
            name=name or context,
            array_size=count,
            element_type=element_type,
        )

    # Structs
    if kind == "struct":
        raw_members = type_obj.get("members")

        if not isinstance(raw_members, dict):
            raise ValueError(
                f"Invalid struct members for {name}"
            )

        ordered = sorted(
            raw_members.items(),
            key=lambda item: int(item[1]["index"]),
        )

        indexes = [
            int(member["index"])
            for _, member in ordered
        ]

        if indexes != list(range(len(indexes))):
            raise ValueError(
                f"Invalid member indexes in {name}"
            )

        members = []

        for member_name, member in ordered:
            member_type = _parse_type(
                member["type"],
                context=f"{context}.{member_name}",
                type_definitions=type_definitions,
                resolving=resolving,
            )

            members.append((member_name, member_type))

        return FPrimeType(
            kind="struct",
            name=name or context,
            members=members,
        )

    raise ValueError(
        f"Unsupported type kind {kind!r} for {context}"
    )


def _parse_formal_params(raw_params: list[dict[str, Any]], type_definitions: dict[str, Any] | None = None,) -> list[FPrimeParam]:
    params: list[FPrimeParam] = []
    for p in raw_params:
        pname = p.get("name", "unnamed")
        ptype = _parse_type(p.get("type"), context=pname, type_definitions=type_definitions,)
        desc = p.get("annotation", p.get("comment", ""))
        default = p.get("default")
        units_obj = p.get("units")
        units = units_obj if isinstance(units_obj, str) else None
        params.append(
            FPrimeParam(
                name=pname,
                fprime_type=ptype,
                description=desc,
                default_value=str(default) if default is not None else None,
                units=units,
            )
        )
    return params


# ---------------------------------------------------------------------------
# Dictionary parsing
# ---------------------------------------------------------------------------

def _integer_type_bits(type_definitions: dict[str, Any], name: str) -> int | None:
    """Return the size of a named F Prime integer type, or None if the dictionary lacks it."""
    if name not in type_definitions:
        return None
    reference = {"kind": "qualifiedIdentifier", "name": name}
    return _parse_type(reference, name, type_definitions).size


def _check_command_framing(type_definitions: dict[str, Any]) -> None:
    """Fail if the flight software's command layout is not the one generated here."""
    expected_bits = {
        "FwPacketDescriptorType": FPRIME_PACKET_DESCRIPTOR_BITS,
        "FwOpcodeType": FPRIME_OPCODE_SIZE_BYTES * 8,
    }
    for name, expected in expected_bits.items():
        actual = _integer_type_bits(type_definitions, name)
        if actual not in (None, expected):
            raise ValueError(f"{name} is {actual} bits, but commands are generated with {expected}")

    for constant in _parse_enum_values(type_definitions.get("ComCfg.Apid", {})):
        if constant.label == "FW_PACKET_COMMAND" and constant.value != FPRIME_COMMAND_APID:
            raise ValueError(
                f"Command APID is {constant.value}, but commands are generated with {FPRIME_COMMAND_APID}"
            )


def parse_dictionary(data: dict[str, Any]) -> FPrimeDictionary:
    metadata = data.get("metadata", {})
    deployment_name = metadata.get("deploymentName", "FPrimeMission")

    # Named types defined in the F Prime dictionary
    type_definitions = {
                        definition["qualifiedName"]: definition
                        for definition in data.get("typeDefinitions", [])
                        }
    _check_command_framing(type_definitions)

    dictionary = FPrimeDictionary(
        deployment_name=deployment_name,
        string_length_bits=_integer_type_bits(type_definitions, "FwSizeStoreType"),
    )

    # Commands
    for raw in data.get("commands", []):
        try:
            opcode = raw.get("opcode", 0)
            cmd = FPrimeCommand(
                name=raw.get("name", "UNKNOWN_CMD"),
                opcode=int(opcode),
                kind=raw.get("commandKind", "async"),
                params=_parse_formal_params(raw.get("formalParams", []), type_definitions=type_definitions),
                description=raw.get("annotation", raw.get("comment", "")),
            )
            dictionary.commands.append(cmd)
            logger.debug("Parsed command: %s (0x%X)", cmd.name, cmd.opcode)
        except Exception as exc:
             raise ValueError(
                f"Cannot parse command {raw.get('name', '?')}: {exc}"
            ) from exc

    # Telemetry channels
    for raw in data.get("telemetryChannels", []):
        try:
            ch_id = raw.get("id", raw.get("channelId", 0))
            units_obj = raw.get("units")
            tlm = FPrimeTelemetry(
                name=raw.get("name", "UNKNOWN_CH"),
                channel_id=int(ch_id),
                fprime_type=_parse_type(raw.get("type"), context=raw.get("name", "?"), type_definitions=type_definitions),
                description=raw.get("annotation", raw.get("comment", "")),
                units=units_obj if isinstance(units_obj, str) else None,
                update_policy=raw.get("telemetryUpdate", ""),
                default_value=str(raw["default"]) if raw.get("default") is not None else None,
            )
            dictionary.telemetry.append(tlm)
            logger.debug("Parsed telemetry: %s (0x%X)", tlm.name, tlm.channel_id)
        except Exception as exc:
             raise ValueError(
                f"Cannot parse telemetry {raw.get('name', '?')}: {exc}"
            ) from exc

    # Events
    for raw in data.get("events", []):
        try:
            ev = FPrimeEvent(
                name=raw.get("name", "UNKNOWN_EVT"),
                event_id=int(raw.get("id", raw.get("eventId", 0))),
                severity=raw.get("severity", "DIAGNOSTIC"),
                format_string=raw.get("formatString", ""),
                params=_parse_formal_params(raw.get("formalParams", []), type_definitions=type_definitions),
                description=raw.get("annotation", raw.get("comment", "")),
            )
            dictionary.events.append(ev)
            logger.debug("Parsed event: %s (0x%X)", ev.name, ev.event_id)
        except Exception as exc:
            raise ValueError(
                f"Cannot parse event {raw.get('name', '?')}: {exc}"
            ) from exc

    logger.info(
        "Parsed dictionary '%s': %d commands, %d telemetry channels, %d events",
        deployment_name,
        len(dictionary.commands),
        len(dictionary.telemetry),
        len(dictionary.events),
    )
    return dictionary


# ---------------------------------------------------------------------------
# XTCE type name mapping
# ---------------------------------------------------------------------------

_SEEN_ENUM_TYPES: dict[str, str] = {}

def _xtce_type_name(fprime_type: FPrimeType, param_name: str = "",) -> str:
    kind = fprime_type.kind

    if kind == "integer":
        prefix = "Integer" if fprime_type.signed else "Unsigned"
        return f"{prefix}_{fprime_type.size}Type"

    if kind == "float":
        return f"Float_{fprime_type.size}Type"

    if kind == "bool":
        return "BooleanType"

    if kind == "string":
        if fprime_type.string_size is not None:
            return f"String_{fprime_type.string_size}Type"
        return "StringType"

    if kind == "array":
        return f"Array_{_safe_param_name(fprime_type.name)}Type"

    if kind == "struct":
        return f"Struct_{_safe_param_name(fprime_type.name)}Type"

    if kind == "enum":
        return f"Enum_{_safe_param_name(fprime_type.name)}Type"

    raise ValueError(f"Unsupported type: {kind}")


def _argument_type_name(fprime_type: FPrimeType, param_name: str = "",) -> str:
    return f"Arg_{_xtce_type_name(fprime_type, param_name)}"

def _add_string_argument_size(enc: ET.Element, string_size: int | None, length_bits: int | None) -> None:
    """Encode a string as F Prime does: its length in bytes, then only the bytes it uses."""
    if string_size is None or length_bits is None:
        raise ValueError("String arguments need a maximum size and the FwSizeStoreType definition")
    variable = ET.SubElement(
        enc,
        _xtce("Variable"),
        {"maxSizeInBits": str(length_bits + string_size * 8)},
    )
    # The schema requires a DynamicValue. Yamcs skips this name and reads the size from LeadingSize.
    dynamic = ET.SubElement(variable, _xtce("DynamicValue"))
    ET.SubElement(dynamic, _xtce("ParameterInstanceRef"), {"parameterRef": "_yamcs_ignore"})
    ET.SubElement(variable, _xtce("LeadingSize"), {"sizeInBitsOfSizeTag": str(length_bits)})


def _add_types(
    type_set: ET.Element,
    types: list[FPrimeType],
    argument: bool,
    string_length_bits: int | None = None,
) -> None:
    """Generate XTCE types, including nested arrays and structs."""

    added: set[str] = set()

    suffix = "ArgumentType" if argument else "ParameterType"

    def ref(t: FPrimeType) -> str:
        if argument:
            return _argument_type_name(t)
        return _xtce_type_name(t)

    def add(t: FPrimeType) -> None:
        tname = ref(t)

        if tname in added:
            return

        # Generate dependencies first
        if t.kind == "array":
            if t.element_type is None or t.array_size is None:
                raise ValueError(f"Incomplete array {t.name}")

            add(t.element_type)

        elif t.kind == "struct":
            for _, member_type in t.members:
                add(member_type)

        added.add(tname)

        kind_tags = {
            "integer": "Integer",
            "float": "Float",
            "bool": "Boolean",
            "string": "String",
            "enum": "Enumerated",
            "array": "Array",
            "struct": "Aggregate",
        }

        if t.kind == "bool" and argument:
            # F Prime rejects a true value other than 0xFF, and Yamcs encodes booleans as 1.
            true_and_false = [EnumValue("False", 0x00), EnumValue("True", 0xFF)]
            t = FPrimeType("enum", t.name, signed=False, size=8, enum_values=true_and_false)

        if t.kind not in kind_tags:
            raise ValueError(
                f"Cannot generate XTCE type for {t.kind}: {t.name}"
            )

        el = ET.SubElement(
            type_set,
            _xtce(kind_tags[t.kind] + suffix),
            {"name": tname},
        )

        # Integer, enum, and boolean encoding
        if t.kind in ("integer", "enum", "bool"):

            # Define binary encoding
            enc = ET.SubElement(
                el,
                _xtce("IntegerDataEncoding"),
            )

            enc.set(
                "sizeInBits",
                str(8 if t.kind == "bool" else t.size),
            )

            enc.set(
                "encoding",
                "twosComplement"
                if t.signed and t.kind != "bool"
                else "unsigned",
            )

            # XTCE places enum values after the binary encoding.
            if t.kind == "enum":
                enum_list = ET.SubElement(
                    el,
                    _xtce("EnumerationList"),
                )

                for ev in t.enum_values:
                    ET.SubElement(
                        enum_list,
                        _xtce("Enumeration"),
                        {
                            "label": ev.label,
                            "value": str(ev.value),
                        },
                    )

        # Floating-point encoding
        elif t.kind == "float":
            enc = ET.SubElement(
                el,
                _xtce("FloatDataEncoding"),
            )

            enc.set("sizeInBits", str(t.size))
            enc.set("encoding", "IEEE754_1985")

        # String encoding
        elif t.kind == "string":
            enc = ET.SubElement(
                el,
                _xtce("StringDataEncoding"),
            )

            enc.set("encoding", "UTF-8")

            if argument:
                _add_string_argument_size(enc, t.string_size, string_length_bits)
            elif t.string_size is not None:
                size = ET.SubElement(
                    enc,
                    _xtce("SizeInBits"),
                )

                fixed = ET.SubElement(
                    size,
                    _xtce("Fixed"),
                )

                ET.SubElement(
                    fixed,
                    _xtce("FixedValue"),
                ).text = str(t.string_size * 8)

        # Array encoding
        elif t.kind == "array":
            el.set("arrayTypeRef", ref(t.element_type))

            dimensions = ET.SubElement(
                el,
                _xtce("DimensionList"),
            )

            dim = ET.SubElement(
                dimensions,
                _xtce("Dimension"),
            )

            starting = ET.SubElement(
                dim,
                _xtce("StartingIndex"),
            )

            ET.SubElement(
                starting,
                _xtce("FixedValue"),
            ).text = "0"

            ending = ET.SubElement(
                dim,
                _xtce("EndingIndex"),
            )

            ET.SubElement(
                ending,
                _xtce("FixedValue"),
            ).text = str(t.array_size - 1)

        # Struct encoding
        elif t.kind == "struct":
            member_list = ET.SubElement(
                el,
                _xtce("MemberList"),
            )

            for member_name, member_type in t.members:
                ET.SubElement(
                    member_list,
                    _xtce("Member"),
                    {
                        "name": member_name,
                        "typeRef": ref(member_type),
                    },
                )

    for t in types:
        add(t)


def _add_telemetry_parameter_types(type_set: ET.Element, tlm_list: list[FPrimeTelemetry], events: list[FPrimeEvent],) -> set[str]:

    types = [
        tlm.fprime_type
        for tlm in tlm_list
    ]

    types.extend(
        p.fprime_type
        for evt in events
        for p in evt.params
    )

    _add_types(
        type_set,
        types,
        argument=False,
    )

    return {
        el.get("name", "")
        for el in type_set
    }


def _add_argument_types(type_set: ET.Element, dictionary: FPrimeDictionary) -> None:

    types = [
        p.fprime_type
        for cmd in dictionary.commands
        for p in cmd.params
    ]

    _add_types(
        type_set,
        types,
        argument=True,
        string_length_bits=dictionary.string_length_bits,
    )

def _arg_type_ref(fprime_type: FPrimeType) -> str:
    return _argument_type_name(fprime_type)


def _safe_param_name(name: str) -> str:
    return name.replace(".", "_").replace(" ", "_").replace("-", "_")


# ---------------------------------------------------------------------------
# SpaceSystem tree
# ---------------------------------------------------------------------------
#
# F Prime names commands, channels and events "<module>.<instance>.<NAME>",
# e.g. "CdhCore.cmdDisp.CMD_NO_OP". Each dotted prefix becomes a nested
# <SpaceSystem>, so Yamcs shows them as folders: /<deployment>/CdhCore/cmdDisp/
# holds CMD_NO_OP. Shared parameter and argument types stay in the root
# SpaceSystem, and items in nested systems refer to them by absolute path.

# XTCE fixes the order of these children (only the elements written here).
_CHILD_ORDER: dict[str, tuple[str, ...]] = {
    "SpaceSystem": ("Header", "TelemetryMetaData", "CommandMetaData", "SpaceSystem"),
    "TelemetryMetaData": ("ParameterTypeSet", "ParameterSet", "ContainerSet"),
    "CommandMetaData": ("ArgumentTypeSet", "MetaCommandSet"),
}


def _local_tag(el: ET.Element) -> str:
    return el.tag.rpartition("}")[2]


def _child(parent: ET.Element, tag: str) -> ET.Element:
    """Return parent's <tag> child, creating it in XTCE schema order if missing."""
    existing = parent.find(_xtce(tag))
    if existing is not None:
        return existing
    order = _CHILD_ORDER[_local_tag(parent)]
    rank = order.index(tag)
    index = next(
        (i for i, sibling in enumerate(parent) if order.index(_local_tag(sibling)) > rank),
        len(parent),
    )
    el = ET.Element(_xtce(tag))
    parent.insert(index, el)
    return el


def split_qualified_name(name: str) -> tuple[tuple[str, ...], str]:
    """Split 'CdhCore.cmdDisp.CMD_NO_OP' into (('CdhCore', 'cmdDisp'), 'CMD_NO_OP')."""
    parts = [_safe_param_name(part) for part in name.split(".") if part]
    if not parts:
        return (), _safe_param_name(name)
    return tuple(parts[:-1]), parts[-1]


class _SpaceSystemTree:
    """Creates nested <SpaceSystem> elements under the root as they are needed."""

    def __init__(self, root: ET.Element) -> None:
        self.root = root
        self._systems: dict[tuple[str, ...], ET.Element] = {(): root}

    def get(self, path: tuple[str, ...]) -> ET.Element:
        system = self._systems.get(path)
        if system is None:
            # Nested systems come last among a SpaceSystem's children.
            system = ET.SubElement(self.get(path[:-1]), _xtce("SpaceSystem"), {"name": path[-1]})
            self._systems[path] = system
        return system

    def root_ref(self, path: tuple[str, ...], name: str) -> str:
        """Reference a root-level item from the SpaceSystem at path."""
        if not path:
            return name
        return f"/{self.root.get('name')}/{name}"

    def __len__(self) -> int:
        return len(self._systems)


def _add_telemetry_meta(tree: _SpaceSystemTree, dictionary: FPrimeDictionary) -> None:
    # Shared ParameterTypeSet in the root
    type_set = _child(_child(tree.root, "TelemetryMetaData"), "ParameterTypeSet")
    _add_telemetry_parameter_types(type_set, dictionary.telemetry, dictionary.events)

    seen: set[tuple[tuple[str, ...], str]] = set()

    def add_parameter(
        path: tuple[str, ...], pname: str, fprime_type: FPrimeType, description: str
    ) -> bool:
        if (path, pname) in seen:
            return False
        seen.add((path, pname))
        tlm_meta = _child(tree.get(path), "TelemetryMetaData")
        p = ET.SubElement(_child(tlm_meta, "ParameterSet"), _xtce("Parameter"))
        p.set("name", pname)
        p.set("parameterTypeRef", tree.root_ref(path, _xtce_type_name(fprime_type)))
        if description:
            desc = ET.SubElement(p, _xtce("LongDescription"))
            desc.text = description
        return True

    for tlm in dictionary.telemetry:
        path, pname = split_qualified_name(tlm.name)
        if not add_parameter(path, pname, tlm.fprime_type, tlm.description):
            logger.warning("Duplicate telemetry parameter name '%s', skipping", tlm.name)

    for evt in dictionary.events:
        path, ename = split_qualified_name(evt.name)
        for ep in evt.params:
            add_parameter(path, _safe_param_name(f"{ename}_{ep.name}"), ep.fprime_type, "")

    # ContainerSet — one sequence container per telemetry channel, next to its parameter
    containers: set[tuple[tuple[str, ...], str]] = set()
    for tlm in dictionary.telemetry:
        path, pname = split_qualified_name(tlm.name)
        container_name = f"{pname}_Container"
        if (path, container_name) in containers:
            continue
        containers.add((path, container_name))
        tlm_meta = _child(tree.get(path), "TelemetryMetaData")
        sc = ET.SubElement(_child(tlm_meta, "ContainerSet"), _xtce("SequenceContainer"))
        sc.set("name", container_name)
        if tlm.description:
            ld = ET.SubElement(sc, _xtce("LongDescription"))
            ld.text = tlm.description
        entry_list = ET.SubElement(sc, _xtce("EntryList"))
        pe = ET.SubElement(entry_list, _xtce("ParameterRefEntry"))
        pe.set("parameterRef", pname)

    logger.info(
        "Built TelemetryMetaData: %d parameters, %d containers",
        len(seen),
        len(containers),
    )


def _add_fixed_value(entry_list: ET.Element, name: str, value: int, size_in_bits: int) -> None:
    ET.SubElement(
        entry_list,
        _xtce("FixedValueEntry"),
        name=name,
        binaryValue=value.to_bytes(size_in_bits // 8, "big").hex().upper(),
        sizeInBits=str(size_in_bits),
    )


def _add_base_command(root: ET.Element) -> None:
    """Add the abstract command holding the CCSDS primary header and F Prime packet descriptor."""
    mc = ET.SubElement(
        _child(_child(root, "CommandMetaData"), "MetaCommandSet"),
        _xtce("MetaCommand"),
        {"name": FPRIME_COMMAND, "abstract": "true"},
    )
    ET.SubElement(mc, _xtce("LongDescription")).text = (
        "CCSDS space packet header and F Prime packet descriptor shared by all commands"
    )
    cc = ET.SubElement(mc, _xtce("CommandContainer"), {"name": f"{FPRIME_COMMAND}_CC"})
    entry_list = ET.SubElement(cc, _xtce("EntryList"))
    for name, value, size_in_bits in FPRIME_COMMAND_HEADER:
        _add_fixed_value(entry_list, name, value, size_in_bits)


def _add_command_meta(tree: _SpaceSystemTree, dictionary: FPrimeDictionary) -> None:
    # Shared ArgumentTypeSet in the root
    arg_type_set = _child(_child(tree.root, "CommandMetaData"), "ArgumentTypeSet")
    _add_argument_types(arg_type_set, dictionary)
    if dictionary.commands:
        _add_base_command(tree.root)

    seen: set[tuple[tuple[str, ...], str]] = set()

    for cmd in dictionary.commands:
        path, cname = split_qualified_name(cmd.name)
        if (path, cname) in seen:
            logger.warning("Duplicate command name '%s', skipping", cmd.name)
            continue
        seen.add((path, cname))

        cmd_meta = _child(tree.get(path), "CommandMetaData")
        mc = ET.SubElement(_child(cmd_meta, "MetaCommandSet"), _xtce("MetaCommand"))
        mc.set("name", cname)
        mc.set("abstract", "false")

        if cmd.description:
            ld = ET.SubElement(mc, _xtce("LongDescription"))
            ld.text = cmd.description

        # Ancillary data for opcode
        ancillary = ET.SubElement(mc, _xtce("AncillaryDataSet"))
        ad = ET.SubElement(ancillary, _xtce("AncillaryData"))
        ad.set("name", "opcode")
        ad.text = str(cmd.opcode)

        ad_hex = ET.SubElement(ancillary, _xtce("AncillaryData"))
        ad_hex.set("name", "opcode_hex")
        ad_hex.text = hex(cmd.opcode)

        ad_kind = ET.SubElement(ancillary, _xtce("AncillaryData"))
        ad_kind.set("name", "commandKind")
        ad_kind.text = cmd.kind

        base = ET.SubElement(mc, _xtce("BaseMetaCommand"))
        base.set("metaCommandRef", tree.root_ref(path, FPRIME_COMMAND))

        # Argument list
        if cmd.params:
            arg_list = ET.SubElement(mc, _xtce("ArgumentList"))
            for p in cmd.params:
                arg = ET.SubElement(arg_list, _xtce("Argument"))
                arg.set("name", _safe_param_name(p.name))
                arg.set("argumentTypeRef", tree.root_ref(path, _arg_type_ref(p.fprime_type)))
                if p.description:
                    ld = ET.SubElement(arg, _xtce("LongDescription"))
                    ld.text = p.description

        # F Prime command data starts with the big-endian opcode before arguments.
        cc = ET.SubElement(mc, _xtce("CommandContainer"))
        cc.set("name", f"{cname}_CC")
        entry_list = ET.SubElement(cc, _xtce("EntryList"))
        try:
            _add_fixed_value(entry_list, "opcode", cmd.opcode, FPRIME_OPCODE_SIZE_BYTES * 8)
        except OverflowError as exc:
            raise ValueError(f"Opcode for {cmd.name} is outside the unsigned 32-bit range: {cmd.opcode}") from exc

        for p in cmd.params:
            ae = ET.SubElement(entry_list, _xtce("ArgumentRefEntry"))
            ae.set("argumentRef", _safe_param_name(p.name))

        base_container = ET.SubElement(cc, _xtce("BaseContainer"))
        base_container.set("containerRef", tree.root_ref(path, f"{FPRIME_COMMAND}_CC"))

    logger.info("Built CommandMetaData: %d commands", len(seen))


def _make_root(deployment_name: str) -> ET.Element:
    """Create the XTCE SpaceSystem root element."""
    # XTCE identifiers cannot contain dots or spaces.
    safe_name = _safe_param_name(deployment_name)
    root = ET.Element(
        _xtce("SpaceSystem"),
        {
            "name": safe_name,
            f"{{{XSI_NS}}}schemaLocation": SCHEMA_LOC,
        },
    )
    header = ET.SubElement(root, _xtce("Header"))
    header.set("version", "1.0")
    header.set("date", "2026-11-18")
    header.set("validationStatus", "Unknown")
    return root


def build_xtce(dictionary: FPrimeDictionary) -> ET.Element:
    root = _make_root(dictionary.deployment_name)
    tree = _SpaceSystemTree(root)
    _add_telemetry_meta(tree, dictionary)
    _add_command_meta(tree, dictionary)
    logger.info("Built %d SpaceSystems under /%s", len(tree), root.get("name"))
    return root


# ---------------------------------------------------------------------------
# XML writing
# ---------------------------------------------------------------------------

def write_xml(root: ET.Element, output_path: Path) -> None:
    try:
        raw = ET.tostring(root, encoding="unicode", xml_declaration=False)
        dom = minidom.parseString(raw)
        pretty = dom.toprettyxml(indent="  ", encoding="UTF-8")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(pretty)
        logger.info("XTCE written to %s", output_path)
    except Exception as exc:
        raise RuntimeError(f"Failed to write XML: {exc}") from exc


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _space_systems(root: ET.Element) -> list[tuple[str, ET.Element]]:
    """Return (qualified path, element) for the root and every nested SpaceSystem."""
    systems: list[tuple[str, ET.Element]] = []

    def walk(system: ET.Element, path: str) -> None:
        systems.append((path, system))
        for child in system.findall(_xtce("SpaceSystem")):
            walk(child, f"{path}/{child.get('name', '')}")

    walk(root, f"/{root.get('name', '')}")
    return systems


def _own_elements(system: ET.Element) -> list[ET.Element]:
    """Elements that belong to this SpaceSystem, not to SpaceSystems nested in it."""
    own: list[ET.Element] = []
    stack = [child for child in system if child.tag != _xtce("SpaceSystem")]
    while stack:
        el = stack.pop()
        own.append(el)
        stack.extend(el)
    return own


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


def validate_xtce(path: Path) -> bool:
    from xml.etree import ElementTree as _ET

    logger.info("Validating %s ...", path)
    ok = True

    try:
        tree = _ET.parse(path)
        root = tree.getroot()
        logger.info("XML is well-formed.")
    except _ET.ParseError as exc:
        logger.error("XML is NOT well-formed: %s", exc)
        return False

    # Check root element
    expected_tag = _xtce("SpaceSystem")
    if root.tag != expected_tag:
        logger.warning(
            "Root element is <%s>, expected <xtce:SpaceSystem>", root.tag
        )
        ok = False

    systems = [(sys_path, _own_elements(system)) for sys_path, system in _space_systems(root)]

    # Collect qualified names. Names only need to be unique within one SpaceSystem.
    defined: dict[str, list[str]] = {
        "Parameter": [],
        "MetaCommand": [],
        "ParameterType": [],
        "ArgumentType": [],
    }
    for sys_path, elements in systems:
        for el in elements:
            tag = _local_tag(el)
            if tag in ("Parameter", "MetaCommand"):
                kind = tag
            elif tag.endswith("ParameterType"):
                kind = "ParameterType"
            elif tag.endswith("ArgumentType"):
                kind = "ArgumentType"
            else:
                continue
            defined[kind].append(f"{sys_path}/{el.get('name', '')}")

    for kind, label in (("Parameter", "parameter"), ("MetaCommand", "MetaCommand")):
        names = defined[kind]
        duplicates = {n for n in names if names.count(n) > 1}
        if duplicates:
            logger.error("Duplicate %s names detected: %s", label, sorted(duplicates))
            ok = False

    parameters = set(defined["Parameter"])
    parameter_types = set(defined["ParameterType"])
    argument_types = set(defined["ArgumentType"])

    def resolves(ref: str | None, sys_path: str, valid: set[str]) -> bool:
        return bool(ref) and _qualify(ref, sys_path) in valid

    for sys_path, elements in systems:
        for el in elements:
            tag = _local_tag(el)

            # Telemetry parameter and container references
            if tag == "Parameter":
                ref = el.get("parameterTypeRef")
                if not resolves(ref, sys_path, parameter_types):
                    logger.error(
                        "Parameter '%s/%s' references undefined type '%s'",
                        sys_path,
                        el.get("name"),
                        ref,
                    )
                    ok = False
            elif tag == "ParameterRefEntry":
                ref = el.get("parameterRef")
                if not resolves(ref, sys_path, parameters):
                    logger.error(
                        "Container entry in '%s' references undefined parameter '%s'",
                        sys_path,
                        ref,
                    )
                    ok = False

            # Command argument references
            elif tag == "Argument":
                ref = el.get("argumentTypeRef")
                if not resolves(ref, sys_path, argument_types):
                    logger.error(
                        "Argument '%s' in '%s' references undefined type '%s'",
                        el.get("name"),
                        sys_path,
                        ref,
                    )
                    ok = False

            # Nested array and struct type references
            elif tag in ("ArrayParameterType", "ArrayArgumentType"):
                valid = parameter_types if tag == "ArrayParameterType" else argument_types
                ref = el.get("arrayTypeRef")
                if not resolves(ref, sys_path, valid):
                    logger.error(
                        "Array type '%s' references undefined element type '%s'",
                        el.get("name"),
                        ref,
                    )
                    ok = False
            elif tag in ("AggregateParameterType", "AggregateArgumentType"):
                valid = parameter_types if tag == "AggregateParameterType" else argument_types
                for member in el.findall(_xtce("MemberList") + "/" + _xtce("Member")):
                    ref = member.get("typeRef")
                    if not resolves(ref, sys_path, valid):
                        logger.error(
                            "Struct '%s' member '%s' references undefined type '%s'",
                            el.get("name"),
                            member.get("name"),
                            ref,
                        )
                        ok = False

    if ok:
        logger.info("Validation passed.")
    else:
        logger.warning("Validation completed with issues.")
    return ok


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
    parser = argparse.ArgumentParser(
        description="Convert F Prime JSON dictionary to XTCE XML for Yamcs."
    )
    parser.add_argument("--input", required=True, help="Path to F Prime dictionary JSON")
    parser.add_argument("--output", required=True, help="Path for generated XTCE XML")
    parser.add_argument(
        "--validate", action="store_true", help="Validate the generated XTCE XML"
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args(argv)

    _configure_logging(args.verbose)

    input_path = Path(args.input)
    output_path = Path(args.output)

    try:
        logger.info("Loading JSON: %s", input_path)
        raw = load_json(input_path)

        logger.info("Parsing F Prime dictionary...")
        dictionary = parse_dictionary(raw)

        logger.info("Building XTCE...")
        xtce_root = build_xtce(dictionary)

        logger.info("Writing XTCE XML: %s", output_path)
        write_xml(xtce_root, output_path)

        if args.validate:
            ok = validate_xtce(output_path)
            if not ok:
                logger.error("Validation failed.")
                return 1

    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 2
    except ValueError as exc:
        logger.error("Input error: %s", exc)
        return 3
    except RuntimeError as exc:
        logger.error("Runtime error: %s", exc)
        return 4
    except Exception:
        logger.exception("Unexpected error")
        return 99

    logger.info("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
