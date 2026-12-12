import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TypedDict


class SegmentDefinition(TypedDict):
    info: str
    elements: list[str]


def build_dictionary() -> None:
    """Builds the canonical X12 JSON dictionary from local XML grammar definitions."""
    repo_root = Path(__file__).resolve().parents[3]
    xml_path = repo_root / "apps/edi/packages/edi/src/edi/core/grammar/x12/5011/X12.Segment"
    # Note: 5011 is currently the base definition for X12, so we save it as x12.json
    output_path = repo_root / "apps/edi/packages/ui/src/features/edi_document/dictionaries/x12.json"

    if not xml_path.is_file():
        raise FileNotFoundError(f"X12 segment grammar file not found: {xml_path}")

    # Safe: build script parsing trusted static local files only
    tree = ET.parse(xml_path)  # noqa: S314
    root = tree.getroot()

    elements_dict: dict[str, str] = {}
    segments_dict: dict[str, SegmentDefinition] = {}

    elements_node = root.find("Elements")
    if elements_node is not None:
        for data_node in elements_node.findall("Data"):
            name = data_node.get("name")
            info = data_node.get("info")
            if name and info:
                elements_dict[name] = info

    for segment_node in tree.iter("Segment"):
        name = segment_node.get("name")
        info = segment_node.get("info")

        elements_list: list[str] = []
        for data_node in segment_node.findall("Data"):
            ref = data_node.get("ref")
            if ref:
                elements_list.append(ref)

        if name and info:
            segments_dict[name] = {"info": info, "elements": elements_list}

    output: dict[str, object] = {"segments": segments_dict, "elements": elements_dict}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)


if __name__ == "__main__":
    build_dictionary()
