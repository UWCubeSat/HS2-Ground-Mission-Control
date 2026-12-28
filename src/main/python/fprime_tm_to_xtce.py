"""Build a Yamcs telemetry database for hs2-sim's `per_channel` downlink.

Reuses the type parsing in fprime_to_xtce.py (same folder). Root container:
/HS2Sim/FPrimePacket, with one child per telemetry channel and per event.

    python fprime_tm_to_xtce.py --input <...TopologyDictionary.json> --output fprime_tm.xml
    python3 src/main/python/fprime_tm_to_xtce.py \
    --input "$(find ~/hs2-sim/fsw -name '*TopologyDictionary.json' | head -1)" \
    --output src/main/yamcs/mdb/fprime_tm.xml
"""
import argparse
from pathlib import Path
from xml.etree import ElementTree as ET

import fprime_to_xtce as f

ROOT = "HS2Sim"
TELEM, LOG = 1, 2   # F' packet descriptors

# Unit conversions shown in Yamcs: end of the channel name -> (multiply by, unit).
# Add a line for each channel you want converted.
SCALE = {
    "currentSensor.CH1_CURRENT": (0.001, "A"),
    "currentSensor.CH2_CURRENT": (0.001, "A"),
    "currentSensor.CH3_CURRENT": (0.001, "A"),
}
HEADER = [          # name, bits
    ("ccsds_word0", 16), ("ccsds_word1", 16), ("ccsds_length", 16),
    ("packet_type", 16), ("id", 32),
    ("time_base", 16), ("time_context", 8), ("time_seconds", 32), ("time_useconds", 32),
]


def sub(parent, tag, **attrs):
    return ET.SubElement(parent, f._xtce(tag), {k: str(v) for k, v in attrs.items()})


def fix_strings(type_set):
    """F' sends a string as a U16 length followed by that many bytes."""
    for enc in type_set.iter(f._xtce("StringDataEncoding")):
        size = enc.find(f._xtce("SizeInBits"))
        max_bits = 65535 * 8
        if size is not None:
            max_bits = int(size.find(f"{f._xtce('Fixed')}/{f._xtce('FixedValue')}").text)
            enc.remove(size)
        variable = sub(enc, "Variable", maxSizeInBits=max_bits + 16)
        sub(variable, "LeadingSize", sizeInBitsOfSizeTag=16)


def fix_numbers(type_set):
    """Declare width and sign, or Yamcs assumes signed 32-bit values."""
    for t in type_set:
        for kind in ("Integer", "Float"):
            if t.tag == f._xtce(f"{kind}ParameterType"):
                enc = t.find(f._xtce(f"{kind}DataEncoding"))
                t.set("sizeInBits", enc.get("sizeInBits"))
                if kind == "Integer":
                    t.set("signed", "true" if enc.get("encoding") == "twosComplement" else "false")


def expand_member_arrays(data):
    """A struct member with "size" is an inline array; make that explicit."""
    for d in data.get("typeDefinitions", []):
        if d.get("kind") != "struct":
            continue
        for mname, m in d["members"].items():
            if "size" in m:
                m["type"] = {"kind": "array", "name": f"{d['qualifiedName']}.{mname}",
                             "size": m.pop("size"), "elementType": m["type"]}
    return data


def scaled_type(types, ch):
    """A copy of the channel's type that multiplies the raw number and carries a unit."""
    factor, unit = next((v for k, v in SCALE.items() if ch.name.endswith(k)), (None, None))
    if factor is None:
        return None
    t = ch.fprime_type
    assert t.kind in ("integer", "float"), f"{ch.name} is not a number"
    name = f"Scaled_{f._safe_param_name(ch.name)}Type"
    ptype = sub(types, "FloatParameterType", name=name, sizeInBits=64)
    sub(sub(ptype, "UnitSet"), "Unit").text = unit
    if t.kind == "float":
        enc = sub(ptype, "FloatDataEncoding", sizeInBits=t.size, encoding="IEEE754_1985")
    else:
        enc = sub(ptype, "IntegerDataEncoding", sizeInBits=t.size,
                  encoding="twosComplement" if t.signed else "unsigned")
    poly = sub(sub(enc, "DefaultCalibrator"), "PolynomialCalibrator")
    sub(poly, "Term", coefficient=factor, exponent=1)
    return name


def build(dictionary):
    root = f._make_root(ROOT)
    meta = sub(root, "TelemetryMetaData")
    types = sub(meta, "ParameterTypeSet")
    params = sub(meta, "ParameterSet")
    containers = sub(meta, "ContainerSet")

    f._add_telemetry_parameter_types(types, dictionary.telemetry, dictionary.events)
    fix_strings(types)
    fix_numbers(types)

    for bits in (8, 16, 32):
        t = sub(types, "IntegerParameterType", name=f"Header_U{bits}", signed="false")
        sub(t, "IntegerDataEncoding", sizeInBits=bits, encoding="unsigned")

    base = sub(containers, "SequenceContainer", name="FPrimePacket")
    entries = sub(base, "EntryList")
    for name, bits in HEADER:
        sub(params, "Parameter", name=name, parameterTypeRef=f"Header_U{bits}")
        sub(entries, "ParameterRefEntry", parameterRef=name)

    used = set()

    def param(name, fprime_type):
        sub(params, "Parameter", name=name, parameterTypeRef=f._xtce_type_name(fprime_type))
        return name, fprime_type

    def container(name, packet_type, ident, fields):
        assert name not in used, f"duplicate name {name}"
        used.add(name)
        c = sub(containers, "SequenceContainer", name=name)
        entries = sub(c, "EntryList")
        for pname, ptype in fields:
            tag = "ArrayParameterRefEntry" if ptype.kind == "array" else "ParameterRefEntry"
            entry = sub(entries, tag, parameterRef=pname)
            if ptype.kind == "array":
                dim = sub(sub(entry, "DimensionList"), "Dimension")
                sub(sub(dim, "StartingIndex"), "FixedValue").text = "0"
                sub(sub(dim, "EndingIndex"), "FixedValue").text = str(ptype.array_size - 1)
        criteria = sub(sub(c, "BaseContainer", containerRef="FPrimePacket"), "RestrictionCriteria")
        comparisons = sub(criteria, "ComparisonList")
        sub(comparisons, "Comparison", parameterRef="packet_type", value=packet_type)
        sub(comparisons, "Comparison", parameterRef="id", value=ident)

    # Names keep the F' path, with "_" for "."
    for ch in dictionary.telemetry:
        name = f._safe_param_name(ch.name)
        field = param(name, ch.fprime_type)
        scaled = scaled_type(types, ch)
        if scaled:
            params[-1].set("parameterTypeRef", scaled)
        container(name, TELEM, ch.channel_id, [field])

    for ev in dictionary.events:
        name = f._safe_param_name(ev.name)
        fields = [param(f._safe_param_name(f"{name}_{a.name}"), a.fprime_type) for a in ev.params]
        container(f"{name}_Event", LOG, ev.event_id, fields)

    return root


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    dictionary = f.parse_dictionary(expand_member_arrays(f.load_json(args.input)))
    f.write_xml(build(dictionary), args.output)
    print(f"{args.output}: {len(dictionary.telemetry)} channels, {len(dictionary.events)} events")


if __name__ == "__main__":
    main()