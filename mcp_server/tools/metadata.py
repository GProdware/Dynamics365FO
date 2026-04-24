"""X++ metadata manipulation tools: create/read/update AOT objects."""

import json
import os
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from config import get_settings


def _aot_path(object_type: str, name: str, model: str | None = None) -> Path:
    s = get_settings()
    model_name = model or s.d365_model_name
    base = Path(s.d365_aot_root) / model_name / model_name
    type_dirs = {
        "Table": "AxTable",
        "TableExtension": "AxTableExtension",
        "Form": "AxForm",
        "FormExtension": "AxFormExtension",
        "Class": "AxClass",
        "Query": "AxQuery",
        "DataEntity": "AxDataEntityView",
        "DataEntityExtension": "AxDataEntityViewExtension",
        "Enum": "AxEnum",
        "EnumExtension": "AxEnumExtension",
        "ExtendedDataType": "AxEdt",
        "MenuItemDisplay": "AxMenuItemDisplay",
        "MenuItemAction": "AxMenuItemAction",
        "SecurityPrivilege": "AxSecurityPrivilege",
        "SecurityDuty": "AxSecurityDuty",
        "SecurityRole": "AxSecurityRole",
    }
    type_dir = type_dirs.get(object_type, f"Ax{object_type}")
    return base / type_dir / f"{name}.xml"


# ------------------------------------------------------------------
# Table tools
# ------------------------------------------------------------------

def create_table(
    name: str,
    label: str,
    fields: list[dict[str, Any]],
    primary_index: str = "RecId",
    model: str | None = None,
    cluster_index: str = "",
    config_key: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Create a new X++ table definition in the AOT."""
    path = _aot_path("Table", name, model)
    path.parent.mkdir(parents=True, exist_ok=True)

    root = ET.Element("AxTable", xmlns="Microsoft.Dynamics.AX.Metadata.V6")
    _sub(root, "Name", name)
    _sub(root, "SourceCode", "")
    _sub(root, "Label", label)
    if description:
        _sub(root, "DeveloperDocumentation", description)
    if config_key:
        _sub(root, "ConfigurationKey", config_key)

    fields_el = ET.SubElement(root, "Fields")
    for f in fields:
        fe = ET.SubElement(fields_el, "AxTableField", {"xsi:type": f"AxTableField_{f.get('edt_type', 'String')}"})
        _sub(fe, "Name", f["name"])
        _sub(fe, "ExtendedDataType", f.get("edt", "Name"))
        _sub(fe, "Label", f.get("label", f["name"]))
        if f.get("mandatory"):
            _sub(fe, "Mandatory", "Yes")

    index_group = ET.SubElement(root, "FieldGroups")
    auto_fg = ET.SubElement(index_group, "AxTableFieldGroup")
    _sub(auto_fg, "Name", "AutoReport")
    _sub(auto_fg, "Label", "@SYS21215")

    indexes = ET.SubElement(root, "Indexes")
    idx = ET.SubElement(indexes, "AxTableIndex")
    _sub(idx, "Name", "RecId")
    _sub(idx, "AllowDuplicates", "No")
    fi = ET.SubElement(idx, "Fields")
    fif = ET.SubElement(fi, "AxTableIndexField")
    _sub(fif, "DataField", "RecId")

    _sub(root, "PrimaryIndex", primary_index)
    if cluster_index:
        _sub(root, "ClusterIndex", cluster_index)

    _write_xml(path, root)
    return {"created": True, "path": str(path), "name": name}


def get_table(name: str, model: str | None = None) -> dict[str, Any]:
    """Read table metadata from the AOT XML."""
    path = _aot_path("Table", name, model)
    if not path.exists():
        return {"found": False, "name": name}
    tree = ET.parse(path)
    root = tree.getroot()
    ns = _ns(root)
    fields = [
        {"name": f.findtext(f"{ns}Name", ""), "edt": f.findtext(f"{ns}ExtendedDataType", "")}
        for f in root.findall(f".//{ns}AxTableField")
    ]
    return {"found": True, "name": name, "label": root.findtext(f"{ns}Label", ""), "fields": fields, "path": str(path)}


def add_field_to_table(
    table_name: str,
    field_name: str,
    edt: str,
    label: str = "",
    mandatory: bool = False,
    model: str | None = None,
) -> dict[str, Any]:
    """Add a field to an existing table."""
    path = _aot_path("Table", table_name, model)
    if not path.exists():
        return {"success": False, "error": f"Table {table_name} not found at {path}"}
    tree = ET.parse(path)
    root = tree.getroot()
    ns = _ns(root)
    fields_el = root.find(f"{ns}Fields")
    if fields_el is None:
        fields_el = ET.SubElement(root, "Fields")
    fe = ET.SubElement(fields_el, "AxTableField", {"xsi:type": "AxTableField_String"})
    _sub(fe, "Name", field_name)
    _sub(fe, "ExtendedDataType", edt)
    _sub(fe, "Label", label or field_name)
    if mandatory:
        _sub(fe, "Mandatory", "Yes")
    _write_xml(path, root)
    return {"success": True, "table": table_name, "field": field_name}


# ------------------------------------------------------------------
# Class tools
# ------------------------------------------------------------------

def create_class(
    name: str,
    extends: str = "",
    implements: list[str] | None = None,
    methods: list[dict[str, str]] | None = None,
    model: str | None = None,
    abstract: bool = False,
    final: bool = False,
) -> dict[str, Any]:
    """Create a new X++ class with optional base class, interfaces, and method stubs."""
    path = _aot_path("Class", name, model)
    path.parent.mkdir(parents=True, exist_ok=True)

    root = ET.Element("AxClass", xmlns="Microsoft.Dynamics.AX.Metadata.V6")
    _sub(root, "Name", name)

    source_lines = [f"class {name}"]
    if extends:
        source_lines[0] += f" extends {extends}"
    if implements:
        source_lines[0] += f" implements {', '.join(implements)}"
    if abstract:
        source_lines.insert(0, "[Abstract]")
    if final:
        source_lines.insert(0, "[Final]")
    source_lines[0] += "\n{"

    for m in methods or []:
        method_body = m.get("body", "throw Error(Exception::NotImplemented);")
        source_lines.append(
            textwrap.dedent(f"""
                {m.get('visibility', 'public')} {m.get('return_type', 'void')} {m['name']}({m.get('params', '')})
                {{
                    {method_body}
                }}
            """)
        )
    source_lines.append("}")

    source_el = ET.SubElement(root, "SourceCode")
    methods_el = ET.SubElement(source_el, "Methods")
    class_decl = ET.SubElement(methods_el, "Method")
    _sub(class_decl, "Name", "classDeclaration")
    _sub(class_decl, "Source", "\n".join(source_lines))

    _write_xml(path, root)
    return {"created": True, "path": str(path), "name": name}


def add_method_to_class(
    class_name: str,
    method_name: str,
    source: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Add a new method to an existing X++ class."""
    path = _aot_path("Class", class_name, model)
    if not path.exists():
        return {"success": False, "error": f"Class {class_name} not found"}
    tree = ET.parse(path)
    root = tree.getroot()
    ns = _ns(root)
    methods_el = root.find(f".//{ns}Methods")
    if methods_el is None:
        return {"success": False, "error": "Methods element not found in class XML"}
    m = ET.SubElement(methods_el, "Method")
    _sub(m, "Name", method_name)
    _sub(m, "Source", source)
    _write_xml(path, root)
    return {"success": True, "class": class_name, "method": method_name}


def get_class_source(class_name: str, model: str | None = None) -> dict[str, Any]:
    """Read all method sources from an existing X++ class."""
    path = _aot_path("Class", class_name, model)
    if not path.exists():
        return {"found": False, "name": class_name}
    tree = ET.parse(path)
    root = tree.getroot()
    ns = _ns(root)
    methods = {
        m.findtext(f"{ns}Name", ""): m.findtext(f"{ns}Source", "")
        for m in root.findall(f".//{ns}Method")
    }
    return {"found": True, "name": class_name, "methods": methods}


# ------------------------------------------------------------------
# Form tools
# ------------------------------------------------------------------

def create_form(
    name: str,
    label: str,
    data_sources: list[dict[str, str]] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Create a new X++ form with data sources."""
    path = _aot_path("Form", name, model)
    path.parent.mkdir(parents=True, exist_ok=True)

    root = ET.Element("AxForm", xmlns="Microsoft.Dynamics.AX.Metadata.V6")
    _sub(root, "Name", name)
    _sub(root, "Label", label)

    ds_el = ET.SubElement(root, "DataSources")
    for ds in data_sources or []:
        d = ET.SubElement(ds_el, "AxFormDataSource")
        _sub(d, "Name", ds.get("name", ""))
        _sub(d, "Table", ds.get("table", ""))
        _sub(d, "AllowCreate", ds.get("allow_create", "Yes"))
        _sub(d, "AllowDelete", ds.get("allow_delete", "Yes"))
        _sub(d, "AllowEdit", ds.get("allow_edit", "Yes"))

    design = ET.SubElement(root, "Design")
    _sub(design, "Caption", label)
    _sub(design, "Style", "SimpleList")
    ET.SubElement(design, "Controls")

    _write_xml(path, root)
    return {"created": True, "path": str(path), "name": name}


def add_control_to_form(
    form_name: str,
    control_type: str,
    control_name: str,
    data_source: str = "",
    data_field: str = "",
    model: str | None = None,
) -> dict[str, Any]:
    """Add a UI control to an existing form's design."""
    path = _aot_path("Form", form_name, model)
    if not path.exists():
        return {"success": False, "error": f"Form {form_name} not found"}
    tree = ET.parse(path)
    root = tree.getroot()
    ns = _ns(root)
    controls_el = root.find(f".//{ns}Controls")
    if controls_el is None:
        return {"success": False, "error": "Controls element not found"}
    ctrl = ET.SubElement(controls_el, f"AxFormControl", {"xsi:type": f"AxFormControl_{control_type}"})
    _sub(ctrl, "Name", control_name)
    if data_source:
        _sub(ctrl, "DataSource", data_source)
    if data_field:
        _sub(ctrl, "DataField", data_field)
    _write_xml(path, root)
    return {"success": True, "form": form_name, "control": control_name}


# ------------------------------------------------------------------
# General search
# ------------------------------------------------------------------

def search_objects(
    object_type: str | None = None,
    name_pattern: str = "",
    model: str | None = None,
) -> list[dict[str, str]]:
    """Search for AOT objects by type and/or name pattern."""
    s = get_settings()
    model_name = model or s.d365_model_name
    base = Path(s.d365_aot_root) / model_name / model_name
    results: list[dict[str, str]] = []
    if not base.exists():
        return results
    for xml_file in base.rglob("*.xml"):
        if name_pattern and name_pattern.lower() not in xml_file.stem.lower():
            continue
        type_dir = xml_file.parent.name
        obj_type = type_dir.replace("Ax", "", 1) if type_dir.startswith("Ax") else type_dir
        if object_type and obj_type.lower() != object_type.lower():
            continue
        results.append({"type": obj_type, "name": xml_file.stem, "path": str(xml_file)})
    return results


def get_object_xml(object_type: str, name: str, model: str | None = None) -> str:
    """Return the raw XML content of any AOT object."""
    path = _aot_path(object_type, name, model)
    if not path.exists():
        return f"<!-- {object_type} '{name}' not found at {path} -->"
    return path.read_text(encoding="utf-8")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _sub(parent: ET.Element, tag: str, text: str) -> ET.Element:
    el = ET.SubElement(parent, tag)
    el.text = text
    return el


def _ns(root: ET.Element) -> str:
    if root.tag.startswith("{"):
        return root.tag.split("}")[0] + "}"
    return ""


def _write_xml(path: Path, root: ET.Element) -> None:
    ET.indent(root, space="    ")
    tree = ET.ElementTree(root)
    tree.write(path, encoding="utf-8", xml_declaration=True)
