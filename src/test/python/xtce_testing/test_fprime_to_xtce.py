"""
test_fprime_to_xtce.py

pytest test suite for fprime_to_xtce.py — covers JSON loading, parsing,
type conversion, XTCE structure generation, and file writing.
XTCE structural validation is owned by test_pipeline.py.
"""
from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from main.python.fprime_to_xtce import (
    _xtce,
    build_xtce,
    load_json,
    parse_dictionary,
    split_qualified_name,
    validate_xtce,
    write_xml,
)
from main.python.validate_xtce import validate

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _alias(name: str, bits: int) -> dict:
    integer = {"kind": "integer", "name": f"U{bits}", "size": bits, "signed": False}
    return {"kind": "alias", "qualifiedName": name, "type": integer, "underlyingType": integer}


@pytest.fixture
def minimal_dict() -> dict:
    return {
        "metadata": {"deploymentName": "TestMission"},
        "commands": [],
        "telemetryChannels": [],
        "events": [],
    }


@pytest.fixture
def full_dict() -> dict:
    return {
        "metadata": {"deploymentName": "FullMission"},
        "typeDefinitions": [
            {
                "kind": "enum",
                "qualifiedName": "Sys.Status",
                "enumeration": [
                    {"name": "IDLE", "value": 0},
                    {"name": "ACTIVE", "value": 1},
                    {"name": "ERROR", "value": 2},
                ],
            },
            _alias("FwSizeStoreType", 16),
        ],
        "commands": [
            {
                "name": "sys.CMD_NO_OP",
                "opcode": 1,
                "commandKind": "async",
                "formalParams": [],
                "annotation": "No-op",
            },
            {
                "name": "sys.CMD_SET_RATE",
                "opcode": 2,
                "commandKind": "async",
                "formalParams": [
                    {
                        "name": "rate",
                        "type": {"kind": "integer", "name": "U32", "signed": False, "size": 32},
                    }
                ],
                "annotation": "Set rate",
            },
            {
                "name": "sys.CMD_SEND_FILE",
                "opcode": 3,
                "commandKind": "async",
                "formalParams": [
                    {"name": "path", "type": {"kind": "string", "name": "string", "size": 100}},
                    {"name": "flag", "type": {"kind": "bool", "name": "bool"}},
                ],
                "annotation": "Send file",
            },
        ],
        "telemetryChannels": [
            {
                "name": "sys.Temperature",
                "id": 10,
                "type": {"kind": "float", "name": "F32", "size": 32},
                "units": "degC",
                "telemetryUpdate": "ALWAYS",
                "annotation": "MCU temperature",
            },
            {
                "name": "sys.Status",
                "id": 11,
                "type": {
                    "kind": "qualifiedIdentifier",
                    "name": "Sys.Status",
                },
                "telemetryUpdate": "ON_CHANGE",
                "annotation": "System status",
            },
        ],
        "events": [
            {
                "name": "sys.StatusChanged",
                "id": 1,
                "severity": "ACTIVITY_HI",
                "formatString": "Status: %d",
                "formalParams": [
                    {
                        "name": "newStatus",
                        "type": {"kind": "integer", "name": "I32", "signed": True, "size": 32},
                    }
                ],
                "annotation": "Status changed event",
            }
        ],
    }


# ---------------------------------------------------------------------------
# 1. Valid JSON dictionary
# ---------------------------------------------------------------------------

def test_load_json_valid(tmp_path: Path, full_dict: dict) -> None:
    p = tmp_path / "dict.json"
    p.write_text(json.dumps(full_dict), encoding="utf-8")
    data = load_json(p)
    assert data["metadata"]["deploymentName"] == "FullMission"


def test_parse_commands(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    assert len(d.commands) == 3
    assert d.commands[0].name == "sys.CMD_NO_OP"
    assert d.commands[0].opcode == 1
    assert d.commands[1].params[0].name == "rate"
    assert d.commands[1].params[0].fprime_type.kind == "integer"


def test_parse_telemetry(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    assert len(d.telemetry) == 2
    assert d.telemetry[0].name == "sys.Temperature"
    assert d.telemetry[0].fprime_type.kind == "float"
    assert d.telemetry[0].units == "degC"


def test_parse_events(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    assert len(d.events) == 1
    assert d.events[0].severity == "ACTIVITY_HI"
    assert d.events[0].params[0].name == "newStatus"


# ---------------------------------------------------------------------------
# 2. Nested telemetry definitions
# ---------------------------------------------------------------------------

def test_nested_telemetry_name_preserved(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    names = [t.name for t in d.telemetry]
    assert "sys.Temperature" in names
    assert "sys.Status" in names


def test_telemetry_type_integer_unsigned() -> None:
    data = {
        "metadata": {"deploymentName": "X"},
        "commands": [],
        "telemetryChannels": [
            {
                "name": "ch.Counter",
                "id": 99,
                "type": {"kind": "integer", "name": "U16", "signed": False, "size": 16},
                "telemetryUpdate": "ALWAYS",
            }
        ],
        "events": [],
    }
    d = parse_dictionary(data)
    assert d.telemetry[0].fprime_type.size == 16
    assert d.telemetry[0].fprime_type.signed is False


# ---------------------------------------------------------------------------
# 3. Enum conversion
# ---------------------------------------------------------------------------

def test_enum_values_parsed(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    status_ch = next(t for t in d.telemetry if "Status" in t.name)
    assert status_ch.fprime_type.kind == "enum"
    labels = [ev.label for ev in status_ch.fprime_type.enum_values]
    assert "IDLE" in labels
    assert "ACTIVE" in labels
    assert "ERROR" in labels


def test_enum_values_in_xtce(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    enum_types = list(root.iter(_xtce("EnumeratedParameterType")))
    assert len(enum_types) >= 1
    assert [child.tag for child in enum_types[0]] == [
        _xtce("IntegerDataEncoding"),
        _xtce("EnumerationList"),
    ]
    enum_list = enum_types[0].find(_xtce("EnumerationList"))
    assert enum_list is not None
    labels = [e.get("label") for e in enum_list.findall(_xtce("Enumeration"))]
    assert len(labels) > 0


def test_command_enum_arg_type(full_dict: dict) -> None:
    full_dict["commands"][1]["formalParams"].append(
        {"name": "status", "type": {"kind": "qualifiedIdentifier", "name": "Sys.Status"}}
    )
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    enum_arg_types = {el.get("name"): el for el in root.iter(_xtce("EnumeratedArgumentType"))}
    assert set(enum_arg_types) == {"Arg_Enum_Sys_StatusType", "Arg_BooleanType"}
    assert [child.tag for child in enum_arg_types["Arg_Enum_Sys_StatusType"]] == [
        _xtce("IntegerDataEncoding"),
        _xtce("EnumerationList"),
    ]
    status_arg = root.find(f".//{_xtce('Argument')}[@name='status']")
    assert status_arg is not None
    # The command lives in the "sys" SpaceSystem, so it refers to the root type by path.
    assert status_arg.get("argumentTypeRef") == "/FullMission/Arg_Enum_Sys_StatusType"


# ---------------------------------------------------------------------------
# 4. Invalid JSON
# ---------------------------------------------------------------------------

def test_load_json_invalid(tmp_path: Path) -> None:
    p = tmp_path / "bad.json"
    p.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        load_json(p)


def test_load_json_wrong_type(tmp_path: Path) -> None:
    p = tmp_path / "arr.json"
    p.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(TypeError, match="Top-level JSON value must be an object"):
        load_json(p)


def test_load_json_missing_file() -> None:
    with pytest.raises(FileNotFoundError):
        load_json(Path("/nonexistent/path/dict.json"))


# ---------------------------------------------------------------------------
# 5. Empty input
# ---------------------------------------------------------------------------

def test_empty_commands_and_telemetry(minimal_dict: dict) -> None:
    d = parse_dictionary(minimal_dict)
    assert d.commands == []
    assert d.telemetry == []
    assert d.events == []
    assert d.deployment_name == "TestMission"


def test_empty_dict_builds_xtce(minimal_dict: dict) -> None:
    d = parse_dictionary(minimal_dict)
    root = build_xtce(d)
    assert root.tag == _xtce("SpaceSystem")
    assert root.get("name") == "TestMission"


def test_empty_file_raises(tmp_path: Path) -> None:
    p = tmp_path / "empty.json"
    p.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        load_json(p)


def test_missing_metadata_defaults() -> None:
    data = {"commands": [], "telemetryChannels": [], "events": []}
    d = parse_dictionary(data)
    assert d.deployment_name == "FPrimeMission"


# ---------------------------------------------------------------------------
# 6. XTCE structure (converter output, not validation logic)
# ---------------------------------------------------------------------------

def test_xml_has_space_system_root(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    assert root.tag == _xtce("SpaceSystem")
    header = root.find(_xtce("Header"))
    assert header is not None
    assert header.get("validationStatus") == "Unknown"


def test_xml_has_telemetry_meta(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    assert root.find(_xtce("TelemetryMetaData")) is not None


def test_xml_has_command_meta(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    assert root.find(_xtce("CommandMetaData")) is not None


def test_xml_parameters_present(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    assert len(list(root.iter(_xtce("Parameter")))) >= 2


def test_xml_metacommands_present(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    names = [mc.get("name") for mc in root.iter(_xtce("MetaCommand")) if mc.get("abstract") == "false"]
    assert names == ["CMD_NO_OP", "CMD_SET_RATE", "CMD_SEND_FILE"]


def test_xml_opcode_ancillary_data(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    for command in root.findall(f".//{_xtce('MetaCommand')}[@abstract='false']"):
        tags = [child.tag for child in command]
        assert tags.index(_xtce("AncillaryDataSet")) < tags.index(_xtce("CommandContainer"))
        if _xtce("ArgumentList") in tags:
            assert tags.index(_xtce("AncillaryDataSet")) < tags.index(_xtce("ArgumentList"))
    opcodes = [
        ad for ad in root.iter(_xtce("AncillaryData"))
        if ad.get("name") == "opcode"
    ]
    assert len(opcodes) == 3
    values = {int(ad.text) for ad in opcodes}
    assert 1 in values
    assert 2 in values


@pytest.mark.parametrize(
    ("index", "opcode", "expected_hex", "argument_names"),
    [
        (0, 1, "00000001", []),
        (2, 0x89ABCDEF, "89ABCDEF", ["path", "flag"]),
    ],
)
def test_xml_opcode_precedes_arguments(
    full_dict: dict, index: int, opcode: int, expected_hex: str, argument_names: list[str]
) -> None:
    command = full_dict["commands"][index]
    command["opcode"] = opcode
    root = build_xtce(parse_dictionary(full_dict))
    name = command["name"].split(".")[-1]
    container = root.find(f".//{_xtce('CommandContainer')}[@name='{name}_CC']")
    assert container is not None
    entries = container.find(_xtce("EntryList"))
    assert entries is not None
    assert [entry.tag for entry in entries] == [
        _xtce("FixedValueEntry"),
        *[_xtce("ArgumentRefEntry") for _ in argument_names],
    ]
    assert entries[0].get("sizeInBits") == "32"
    assert entries[0].get("binaryValue") == expected_hex
    assert [entry.get("argumentRef") for entry in entries[1:]] == argument_names


def test_commands_extend_packet_header(full_dict: dict) -> None:
    root = build_xtce(parse_dictionary(full_dict))
    base, *commands = root.iter(_xtce("MetaCommand"))
    assert (base.get("name"), base.get("abstract")) == ("FPrimeCommand", "true")
    header = "".join(entry.get("binaryValue") for entry in base.iter(_xtce("FixedValueEntry")))
    # TC packet for APID 0, unsegmented, length left to the postprocessor, FW_PACKET_COMMAND
    assert header == "1000" "C000" "0000" "0000"

    assert len(commands) == 3
    for mc in commands:
        tags = [child.tag.rpartition("}")[2] for child in mc]
        order = ["LongDescription", "AncillaryDataSet", "BaseMetaCommand", "ArgumentList", "CommandContainer"]
        assert tags == sorted(tags, key=order.index)
        assert mc.find(_xtce("BaseMetaCommand")).get("metaCommandRef") == "/FullMission/FPrimeCommand"
        base_container = mc.find(_xtce("CommandContainer") + "/" + _xtce("BaseContainer"))
        assert base_container.get("containerRef") == "/FullMission/FPrimeCommand_CC"


@pytest.mark.parametrize(
    "definition",
    [
        _alias("FwPacketDescriptorType", 32),
        _alias("FwOpcodeType", 16),
        {
            "kind": "enum",
            "qualifiedName": "ComCfg.Apid",
            "enumeratedConstants": [{"name": "FW_PACKET_COMMAND", "value": 9}],
        },
    ],
)
def test_unexpected_command_framing_is_rejected(full_dict: dict, definition: dict) -> None:
    full_dict["typeDefinitions"].append(definition)
    with pytest.raises(ValueError, match="commands are generated with"):
        parse_dictionary(full_dict)


def test_no_duplicate_parameters(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    names = [el.get("name") for el in root.iter(_xtce("Parameter"))]
    assert len(names) == len(set(names))


def test_no_duplicate_metacommands(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    names = [el.get("name") for el in root.iter(_xtce("MetaCommand"))]
    assert len(names) == len(set(names))


def test_containers_match_telemetry_count(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    containers = list(root.iter(_xtce("SequenceContainer")))
    assert len(containers) == len(d.telemetry)


def test_argument_list_for_parameterized_command(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    meta_cmds = {el.get("name"): el for el in root.iter(_xtce("MetaCommand"))}
    cmd_rate = meta_cmds.get("CMD_SET_RATE")
    assert cmd_rate is not None
    arg_list = cmd_rate.find(_xtce("ArgumentList"))
    assert arg_list is not None
    args = arg_list.findall(_xtce("Argument"))
    assert len(args) == 1
    assert args[0].get("name") == "rate"


def test_bool_argument_type(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    meta_cmds = {el.get("name"): el for el in root.iter(_xtce("MetaCommand"))}
    send_file = meta_cmds.get("CMD_SEND_FILE")
    assert send_file is not None
    arg_list = send_file.find(_xtce("ArgumentList"))
    args = {a.get("name"): a for a in arg_list.findall(_xtce("Argument"))}
    assert "flag" in args
    assert args["flag"].get("argumentTypeRef") == "/FullMission/Arg_BooleanType"

    # F Prime only accepts 0xFF as true
    [bool_type] = root.findall(f".//{_xtce('EnumeratedArgumentType')}[@name='Arg_BooleanType']")
    values = {e.get("label"): e.get("value") for e in bool_type.iter(_xtce("Enumeration"))}
    assert values == {"False": "0", "True": "255"}
    encoding = bool_type.find(_xtce("IntegerDataEncoding"))
    assert (encoding.get("sizeInBits"), encoding.get("encoding")) == ("8", "unsigned")


@pytest.mark.parametrize("length_bits", [16, 64])
def test_string_argument_has_length_prefix(full_dict: dict, length_bits: int) -> None:
    full_dict["typeDefinitions"][-1] = _alias("FwSizeStoreType", length_bits)
    root = build_xtce(parse_dictionary(full_dict))
    [string_type] = root.iter(_xtce("StringArgumentType"))
    assert string_type.find(f".//{_xtce('Fixed')}") is None
    variable = string_type.find(f".//{_xtce('Variable')}")
    assert variable.get("maxSizeInBits") == str(length_bits + 100 * 8)
    assert variable.find(_xtce("LeadingSize")).get("sizeInBitsOfSizeTag") == str(length_bits)


def test_string_argument_without_length_type_is_rejected(full_dict: dict) -> None:
    del full_dict["typeDefinitions"][-1]
    with pytest.raises(ValueError, match="FwSizeStoreType"):
        build_xtce(parse_dictionary(full_dict))


def test_float_parameter_type(full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    float_types = list(root.iter(_xtce("FloatParameterType")))
    assert len(float_types) >= 1
    sizes = {el.find(_xtce("FloatDataEncoding")).get("sizeInBits") for el in float_types}
    assert "32" in sizes


def test_string_parameter_type_present() -> None:
    data = {
        "metadata": {"deploymentName": "Str"},
        "commands": [],
        "telemetryChannels": [
            {
                "name": "ch.Version",
                "id": 1,
                "type": {"kind": "string", "name": "string"},
                "telemetryUpdate": "ON_CHANGE",
            }
        ],
        "events": [],
    }
    d = parse_dictionary(data)
    root = build_xtce(d)
    assert len(list(root.iter(_xtce("StringParameterType")))) >= 1


def test_unknown_type_is_rejected() -> None:
    data = {
        "metadata": {"deploymentName": "Unk"},
        "commands": [],
        "telemetryChannels": [
            {
                "name": "ch.X",
                "id": 1,
                "type": {"kind": "COMPLETELY_UNKNOWN_KIND", "name": "WeirdType"},
                "telemetryUpdate": "ALWAYS",
            }
        ],
        "events": [],
    }
    with pytest.raises(ValueError, match="Unsupported type kind 'COMPLETELY_UNKNOWN_KIND' for ch.X"):
        parse_dictionary(data)


def test_write_xml_creates_parent_dirs(tmp_path: Path, minimal_dict: dict) -> None:
    d = parse_dictionary(minimal_dict)
    root = build_xtce(d)
    nested = tmp_path / "a" / "b" / "c" / "out.xml"
    write_xml(root, nested)
    assert nested.exists()


def test_write_xml_is_parseable(tmp_path: Path, full_dict: dict) -> None:
    d = parse_dictionary(full_dict)
    root = build_xtce(d)
    out = tmp_path / "out.xml"
    write_xml(root, out)
    tree = ET.parse(out)
    assert tree.getroot() is not None


# ---------------------------------------------------------------------------
# 7. SpaceSystem grouping (one folder per F Prime module and component)
# ---------------------------------------------------------------------------

def _system(root: ET.Element, *names: str) -> ET.Element:
    """Return the nested SpaceSystem root/names[0]/names[1]/..., failing if absent."""
    system = root
    for name in names:
        found = system.find(f"{_xtce('SpaceSystem')}[@name='{name}']")
        assert found is not None, f"SpaceSystem {'/'.join(names)} missing at {name}"
        system = found
    return system


def _own(system: ET.Element, tag: str) -> list[ET.Element]:
    """<tag> elements of this SpaceSystem, excluding nested SpaceSystems."""
    return [
        el
        for section in system
        if section.tag != _xtce("SpaceSystem")
        for el in section.iter(_xtce(tag))
    ]


@pytest.fixture
def grouped_dict() -> dict:
    u32 = {"kind": "integer", "name": "U32", "signed": False, "size": 32}
    return {
        "metadata": {"deploymentName": "FlightComputer_FlightComputer"},
        "commands": [
            {"name": "CdhCore.cmdDisp.CMD_NO_OP", "opcode": 0x01000000, "formalParams": []},
            {
                "name": "FlightComputer.tlmSend.SET_LEVEL",
                "opcode": 0x10009000,
                "formalParams": [{"name": "level", "type": u32}],
            },
            {"name": "DataProducts.dpMgr.CLEAR_EVENT_THROTTLE", "opcode": 0x04001000, "formalParams": []},
            {"name": "DataProducts.dpWriter.CLEAR_EVENT_THROTTLE", "opcode": 0x04002000, "formalParams": []},
            {"name": "TOP_LEVEL_CMD", "opcode": 7, "formalParams": [{"name": "n", "type": u32}]},
        ],
        "telemetryChannels": [
            {"name": "FlightComputer.tlmSend.SendLevel", "id": 1, "type": u32},
        ],
        "events": [
            {
                "name": "FlightComputer.tlmSend.PacketSent",
                "id": 2,
                "formalParams": [{"name": "packetId", "type": u32}],
            },
        ],
    }


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("CdhCore.cmdDisp.CMD_NO_OP", (("CdhCore", "cmdDisp"), "CMD_NO_OP")),
        ("sys.Temperature", (("sys",), "Temperature")),
        ("CMD_NO_OP", ((), "CMD_NO_OP")),
        ("My Module.my-comp.X", (("My_Module", "my_comp"), "X")),
    ],
)
def test_split_qualified_name(name: str, expected: tuple) -> None:
    assert split_qualified_name(name) == expected


def test_commands_grouped_by_component(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    tlm_send = _system(root, "FlightComputer", "tlmSend")
    assert [mc.get("name") for mc in _own(tlm_send, "MetaCommand")] == ["SET_LEVEL"]
    cmd_disp = _system(root, "CdhCore", "cmdDisp")
    assert [mc.get("name") for mc in _own(cmd_disp, "MetaCommand")] == ["CMD_NO_OP"]


def test_same_command_name_in_two_components_kept(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    opcodes = {}
    for component in ("dpMgr", "dpWriter"):
        [mc] = _own(_system(root, "DataProducts", component), "MetaCommand")
        assert mc.get("name") == "CLEAR_EVENT_THROTTLE"
        cc = mc.find(_xtce("CommandContainer"))
        opcodes[component] = cc.find(_xtce("EntryList"))[0].get("binaryValue")
    assert opcodes == {"dpMgr": "04001000", "dpWriter": "04002000"}


def test_duplicate_command_in_same_component_skipped(grouped_dict: dict) -> None:
    grouped_dict["commands"].append(
        {"name": "CdhCore.cmdDisp.CMD_NO_OP", "opcode": 99, "formalParams": []}
    )
    root = build_xtce(parse_dictionary(grouped_dict))
    [mc] = _own(_system(root, "CdhCore", "cmdDisp"), "MetaCommand")
    opcode = next(ad for ad in mc.iter(_xtce("AncillaryData")) if ad.get("name") == "opcode")
    assert opcode.text == str(0x01000000)


def test_unqualified_command_stays_in_root(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    base, mc = _own(root, "MetaCommand")
    assert base.get("name") == "FPrimeCommand"
    assert mc.get("name") == "TOP_LEVEL_CMD"
    assert mc.find(_xtce("BaseMetaCommand")).get("metaCommandRef") == "FPrimeCommand"
    [arg] = mc.iter(_xtce("Argument"))
    assert arg.get("argumentTypeRef") == "Arg_Unsigned_32Type"


def test_types_only_in_root_and_referenced_by_path(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    root_types = {
        el.get("name")
        for el in root.find(_xtce("TelemetryMetaData")).find(_xtce("ParameterTypeSet"))
    } | {
        el.get("name")
        for el in root.find(_xtce("CommandMetaData")).find(_xtce("ArgumentTypeSet"))
    }
    prefix = "/FlightComputer_FlightComputer/"
    nested = root.findall(f".//{_xtce('SpaceSystem')}")
    assert nested
    for system in nested:
        assert system.find(_xtce("TelemetryMetaData") + "/" + _xtce("ParameterTypeSet")) is None
        assert system.find(_xtce("CommandMetaData") + "/" + _xtce("ArgumentTypeSet")) is None
        refs = [p.get("parameterTypeRef") for p in _own(system, "Parameter")]
        refs += [a.get("argumentTypeRef") for a in _own(system, "Argument")]
        for ref in refs:
            assert ref.startswith(prefix), ref
            assert ref.removeprefix(prefix) in root_types


def test_telemetry_and_event_parameters_grouped(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    tlm_send = _system(root, "FlightComputer", "tlmSend")
    names = [p.get("name") for p in _own(tlm_send, "Parameter")]
    assert names == ["SendLevel", "PacketSent_packetId"]
    [container] = _own(tlm_send, "SequenceContainer")
    assert container.get("name") == "SendLevel_Container"
    [entry] = container.iter(_xtce("ParameterRefEntry"))
    assert entry.get("parameterRef") == "SendLevel"


def test_space_system_children_in_schema_order(grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    order = ["Header", "TelemetryMetaData", "CommandMetaData", "SpaceSystem"]
    for system in [root, *root.iter(_xtce("SpaceSystem"))]:
        tags = [child.tag.rpartition("}")[2] for child in system]
        assert tags == sorted(tags, key=order.index), (system.get("name"), tags)


def test_generated_grouped_xtce_passes_validators(tmp_path: Path, grouped_dict: dict) -> None:
    out = tmp_path / "commands.xml"
    write_xml(build_xtce(parse_dictionary(grouped_dict)), out)
    assert validate_xtce(out) is True
    report = validate(out)
    assert report.passed, [r for r in report.results if not r.passed]


def test_validate_xtce_catches_broken_nested_ref(tmp_path: Path, grouped_dict: dict) -> None:
    root = build_xtce(parse_dictionary(grouped_dict))
    arg = next(
        a for a in _system(root, "FlightComputer", "tlmSend").iter(_xtce("Argument"))
    )
    arg.set("argumentTypeRef", "/FlightComputer_FlightComputer/Arg_Missing")
    out = tmp_path / "broken.xml"
    write_xml(root, out)
    assert validate_xtce(out) is False
