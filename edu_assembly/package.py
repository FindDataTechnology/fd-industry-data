"""IMS Common Cartridge 1.1 最小导出（web link 资源 + 许可清单随包）。

不引入厂商扩展；包内不放任何正文/媒体——课件的素材一律指向原站外链，
许可与署名随包（license_manifest.json + 每项标题内的署名）。
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from .schema import validate_course, validate_license_manifest

CC_NS = "http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1"
LOM_NS = "http://ltsc.ieee.org/xsd/imsccv1p1/LOM/manifest"
WL_NS = "http://www.imsglobal.org/xsd/imsccv1p1/imswl_v1p1"
SAFE_SCHEMES = ("http://", "https://")


def _safe_url(url: str) -> bool:
    return str(url).strip().lower().startswith(SAFE_SCHEMES)


def _zip_write(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    # 不得用 PurePosixPath(name).as_posix() 规范化：会把 URL 形 item_id 的 `https://`
    # 塌成 `https:/`，与清单 href / 课程引用不一致 → 正常导出被判「有差异」。name 已是 posix。
    info = zipfile.ZipInfo(name)
    info.date_time = (1980, 1, 1, 0, 0, 0)  # 确定性：同一输入同一包内容
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, data)


def _link_xml(title: str, url: str) -> bytes:
    root = ET.Element("webLink", xmlns=WL_NS)
    ET.SubElement(root, "title").text = title
    ET.SubElement(root, "url", {"href": url})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _manifest_xml(course: dict, resources: list[dict], included: set[str]) -> bytes:
    ET.register_namespace("", CC_NS)
    ET.register_namespace("lom", LOM_NS)
    root = ET.Element(f"{{{CC_NS}}}manifest", {"identifier": course["course_id"]})
    meta = ET.SubElement(root, f"{{{CC_NS}}}metadata")
    ET.SubElement(meta, f"{{{CC_NS}}}schema").text = "IMS Common Cartridge"
    ET.SubElement(meta, f"{{{CC_NS}}}schemaversion").text = "1.1.0"
    ET.SubElement(meta, f"{{{LOM_NS}}}lom")

    orgs = ET.SubElement(root, f"{{{CC_NS}}}organizations")
    org = ET.SubElement(orgs, f"{{{CC_NS}}}organization",
                        {"identifier": "org_1", "structure": "rooted-hierarchy"})
    # CC 1.1 顶层 item（ItemOrg.Type）没有 title，只作容器。
    root_item = ET.SubElement(org, f"{{{CC_NS}}}item", {"identifier": "root"})
    for section in course["outline"]:
        sec = ET.SubElement(root_item, f"{{{CC_NS}}}item", {"identifier": f"sec_{section['section_id']}"})
        ET.SubElement(sec, f"{{{CC_NS}}}title").text = section["title"]
        for item in section["items"]:
            if item["item_id"] not in included:
                continue  # 不写空占位：导不出去的素材不挂进章节
            node = ET.SubElement(sec, f"{{{CC_NS}}}item", {
                # 同一素材可被多章节引用：item 标识按章节限定，避免重复 identifier
                # 违反 IMS/CC 唯一性（reference 仍指向同一个 res_）。
                "identifier": f"item_{section['section_id']}_{item['item_id']}",
                "identifierref": f"res_{item['item_id']}",
            })
            ET.SubElement(node, f"{{{CC_NS}}}title").text = (
                f"{item['citation']['attribution']} [{item['item_id']}]")

    res_el = ET.SubElement(root, f"{{{CC_NS}}}resources")
    for r in resources:
        node = ET.SubElement(res_el, f"{{{CC_NS}}}resource", {
            "identifier": r["identifier"], "type": r["type"], "href": r["href"]})
        ET.SubElement(node, f"{{{CC_NS}}}file", {"href": r["href"]})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def export(result: dict, path: str | Path) -> dict:
    """把 assemble() 的输出写成 .imscc；返回导出报告（含未包含项与原因）。"""
    course, manifest = result["course"], result["license_manifest"]
    validate_course(course)
    validate_license_manifest(manifest)

    resources: list[dict] = []
    files: dict[str, bytes] = {}
    unsupported: list[dict] = []
    included: list[str] = []

    for section in course["outline"]:
        for item in section["items"]:
            iid = item["item_id"]
            url = item["citation"]["source_url"]
            if not _safe_url(url):
                unsupported.append({"item_id": iid, "reason": "unsupported_url_scheme"})
                continue
            # 两种 delivery 都只出外链：目录不携带正文时，包内不得凭空造正文。
            name = f"links/{iid}.xml"
            if name in files:
                continue  # 同一素材被多章节引用：文件与 res_ 资源只写一次（identifier 唯一）
            files[name] = _link_xml(item["citation"]["attribution"], url)
            resources.append({"identifier": f"res_{iid}", "type": "imswl_xmlv1p1", "href": name})
            included.append(iid)

    files["course.json"] = json.dumps(course, ensure_ascii=False, indent=2).encode("utf-8")
    files["license_manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    resources.append({"identifier": "res_license", "type": "webcontent", "href": "license_manifest.json"})
    resources.append({"identifier": "res_course", "type": "webcontent", "href": "course.json"})

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        _zip_write(zf, "imsmanifest.xml", _manifest_xml(course, resources, set(included)))
        for name in sorted(files):
            _zip_write(zf, name, files[name])

    return {
        "path": str(out),
        "course_id": course["course_id"],
        "included": sorted(included),
        "unsupported": unsupported,
    }
