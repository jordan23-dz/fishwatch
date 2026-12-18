"""엑셀(.xlsx) 파일 쓰기 — 추가 설치 없이 표준 라이브러리만 사용.

write_xlsx(path, sheets)
  sheets: [{"name": 시트 이름, "headers": [...], "rows": [[...], ...],
            "widths": [열 너비...], "link_col": 링크 열 번호(0부터, 없으면 None),
            "sev_col": 등급 열 번호(색칠, 없으면 None), "bold_rows": 굵게 할 행 번호(0부터), "fit": 인쇄 너비 맞춤}]
  보고서형 시트는 {"name", "layout": True, "rows", "merges", "heights", "bars", "widths"} (_layout 참고)
첫 줄 고정, 필터, 링크 클릭, 등급 칸 색 표시를 넣는다.
"""
from __future__ import annotations

import re
import zipfile
from datetime import datetime, timezone
from urllib.parse import quote
from pathlib import Path
from xml.sax.saxutils import escape

_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
SEV_STYLE = {"위반 의심": 2, "확인 필요": 3}  # cellXfs 번호


def _txt(v) -> str:
    s = _BAD.sub("", "" if v is None else str(v))
    return escape(s[:32000])


def _url(u: str) -> str:
    """엑셀 링크 주소: 한글·공백 등은 %로 바꿔 표준 주소로 만든다 (엑셀이 저장할 때 막히지 않게)"""
    return quote(u.strip(), safe=":/?#[]@!$&'()*+,;=%-._~")


def _col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="4"><numFmt numFmtId="167" formatCode="#,##0;-#,##0;&quot;-&quot;"/><numFmt numFmtId="164" formatCode="0.0%"/><numFmt numFmtId="165" formatCode="+#,##0;-#,##0;0"/><numFmt numFmtId="166" formatCode="+0.0%;-0.0%;0.0%"/></numFmts>
<fonts count="9">
<font><sz val="10"/><name val="맑은 고딕"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="맑은 고딕"/><family val="2"/></font>
<font><u/><sz val="10"/><color rgb="FF0D5C6C"/><name val="맑은 고딕"/><family val="2"/></font>
<font><b/><sz val="18"/><color rgb="FF13262C"/><name val="맑은 고딕"/><family val="2"/></font>
<font><sz val="10"/><color rgb="FF5A6A67"/><name val="맑은 고딕"/><family val="2"/></font>
<font><b/><sz val="12"/><color rgb="FF0D5C6C"/><name val="맑은 고딕"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FF13262C"/><name val="맑은 고딕"/><family val="2"/></font>
<font><sz val="9"/><color rgb="FF5A6A67"/><name val="맑은 고딕"/><family val="2"/></font>
<font><b/><sz val="20"/><color rgb="FF0D5C6C"/><name val="맑은 고딕"/><family val="2"/></font>
</fonts>
<fills count="6">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF0D5C6C"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFBE0DA"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFBEFD5"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFEEF3F2"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFC9D3D1"/></left><right style="thin"><color rgb="FFC9D3D1"/></right><top style="thin"><color rgb="FFC9D3D1"/></top><bottom style="thin"><color rgb="FFC9D3D1"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="25">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="0" fillId="4" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="0" fontId="4" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="0" fontId="5" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="bottom"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="167" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="0" fontId="6" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="167" fontId="6" fillId="5" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="0" fontId="7" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="166" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
<xf numFmtId="3" fontId="8" fillId="5" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="4" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="167" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="6" fillId="5" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="167" fontId="6" fillId="5" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="164" fontId="8" fillId="5" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="6" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""
# 보고서 칸 서식 이름 → cellXfs 번호
ST = {"title": 5, "sub": 6, "sec": 7, "th": 8, "td": 9, "int": 10, "pct": 11, "tot": 12, "totint": 13, "note": 14,
      "dint": 15, "dpct": 16, "kpi": 17, "kpilab": 18, "kpipct": 22, "center": 23, "lead": 24}


def _sheet(sh: dict) -> tuple[str, str]:
    headers, rows = sh["headers"], sh["rows"]
    link_col, sev_col = sh.get("link_col"), sh.get("sev_col")
    ncol = len(headers)
    last = _col(ncol - 1)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">',
           f'<dimension ref="A1:{last}{len(rows) + 1}"/>',
           f'<sheetViews><sheetView workbookViewId="0" tabSelected="{1 if sh.get("_first") else 0}"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>',
           '<sheetFormatPr defaultRowHeight="15"/>']
    widths = sh.get("widths") or [14] * ncol
    out.append("<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)) + "</cols>")
    out.append("<sheetData>")
    out.append('<row r="1">' + "".join(f'<c r="{_col(i)}1" t="inlineStr" s="1"><is><t>{_txt(h)}</t></is></c>'
                                        for i, h in enumerate(headers)) + "</row>")
    links = []
    bold_rows = set(sh.get("bold_rows") or ())
    for ri, row in enumerate(rows, start=2):
        cells = []
        for ci, v in enumerate(row):
            ref = f"{_col(ci)}{ri}"
            style = 0
            if ci == sev_col:
                style = SEV_STYLE.get(str(v), 0)
            if ci == link_col and v and str(v).startswith(("http://", "https://")):
                u = _url(str(v))
                if len(u) <= 2000 and len(links) < 60000:   # 엑셀 링크 한도(주소 2,079자, 시트당 65,530개) 안에서만
                    style = 4
                    links.append((ref, u))
            if ri - 2 in bold_rows and not style:
                style = 21 if isinstance(v, (int, float)) and not isinstance(v, bool) else 20
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if not style and isinstance(v, int):
                    style = 19   # 천 단위 쉼표
                cells.append(f'<c r="{ref}" s="{style}"><v>{v}</v></c>')
            elif v is None or v == "":
                if style:
                    cells.append(f'<c r="{ref}" s="{style}"/>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{_txt(v)}</t></is></c>')
        out.append(f'<row r="{ri}">' + "".join(cells) + "</row>")
    out.append("</sheetData>")
    out.append(f'<autoFilter ref="A1:{last}{max(len(rows), 1) + 1}"/>')
    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    if links:
        out.append("<hyperlinks>" + "".join(f'<hyperlink ref="{ref}" r:id="rId{i + 1}"/>' for i, (ref, _) in enumerate(links)) + "</hyperlinks>")
        rels += [f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                 f'Target="{escape(url, {chr(34): "&quot;"})}" TargetMode="External"/>' for i, (_, url) in enumerate(links)]
    out.append('<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>')
    out.append('<pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/>')
    out.append("</worksheet>")
    rels.append("</Relationships>")
    xml = "".join(out)
    if sh.get("fit"):   # 인쇄할 때 가로를 한 장 너비에 맞춤
        xml = xml.replace("<dimension ", '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><dimension ', 1)
    return xml, "".join(rels)


def _layout(sh: dict) -> tuple[str, str]:
    """보고서형 시트: 칸을 자유롭게 배치한다.
    rows: [[값 또는 {"v": 값, "s": 서식이름}], ...] (None 은 빈칸), merges: ["A1:F1"],
    heights: {행번호(1부터): 높이}, bars: [("C5:C9", "FF5DB0BF")] 데이터 막대, widths: [열 너비]"""
    rows = sh["rows"]
    ncol = max((len(r) for r in rows), default=1)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">',
           '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
           f'<dimension ref="A1:{_col(ncol - 1)}{max(len(rows), 1)}"/>',
           f'<sheetViews><sheetView workbookViewId="0" showGridLines="0" tabSelected="{1 if sh.get("_first") else 0}">'
           '<selection activeCell="A1" sqref="A1"/></sheetView></sheetViews>',
           '<sheetFormatPr defaultRowHeight="16.5"/>']
    widths = sh.get("widths") or [14] * ncol
    out.append("<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)) + "</cols>")
    out.append("<sheetData>")
    heights = sh.get("heights") or {}
    for ri, row in enumerate(rows, start=1):
        cells = []
        for ci, c in enumerate(row):
            if c is None:
                continue
            v, st = (c.get("v"), ST.get(c.get("s"), 0)) if isinstance(c, dict) else (c, 0)
            ref = f"{_col(ci)}{ri}"
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}" s="{st}"><v>{v}</v></c>')
            elif v is None or v == "":
                cells.append(f'<c r="{ref}" s="{st}"/>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr" s="{st}"><is><t xml:space="preserve">{_txt(v)}</t></is></c>')
        ht = f' ht="{heights[ri]}" customHeight="1"' if ri in heights else ""
        out.append(f'<row r="{ri}"{ht}>' + "".join(cells) + "</row>")
    out.append("</sheetData>")
    if sh.get("merges"):
        out.append(f'<mergeCells count="{len(sh["merges"])}">' + "".join(f'<mergeCell ref="{m}"/>' for m in sh["merges"]) + "</mergeCells>")
    for i, (ref, color) in enumerate(sh.get("bars") or [], start=1):
        out.append(f'<conditionalFormatting sqref="{ref}"><cfRule type="dataBar" priority="{i}"><dataBar>'
                   f'<cfvo type="num" val="0"/><cfvo type="max"/><color rgb="{color}"/></dataBar></cfRule></conditionalFormatting>')
    out.append('<printOptions horizontalCentered="1"/>')
    out.append('<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>')
    out.append(f'<pageSetup paperSize="9" orientation="portrait" fitToWidth="1" fitToHeight="{1 if sh.get("one_page") else 0}"/>')
    out.append('<headerFooter><oddFooter>&amp;C&amp;P / &amp;N</oddFooter></headerFooter>')
    out.append("</worksheet>")
    return "".join(out), ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                          '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>')


def write_xlsx(path: Path, sheets: list[dict]) -> Path:
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        n = len(sheets)
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                   '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                             'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(n))
                   + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                   '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
                   "</Relationships>")
        names = []
        for sh in sheets:
            nm = re.sub(r"[\[\]\*\?/\\:]", " ", sh["name"])[:31] or "Sheet"
            names.append(nm)
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<bookViews><workbookView xWindow="0" yWindow="0" windowWidth="28800" windowHeight="15000" activeTab="0"/></bookViews><sheets>'
                   + "".join(f'<sheet name="{escape(nm)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, nm in enumerate(names))
                   + "</sheets><definedNames>"
                   + "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">'
                             f"'{escape(nm)}'!$A$1:${_col(len(sh['headers']) - 1)}${max(len(sh['rows']), 1) + 1}</definedName>"
                             f'<definedName name="_xlnm.Print_Titles" localSheetId="{i}">\'{escape(nm)}\'!$1:$1</definedName>'
                             for i, (nm, sh) in enumerate(zip(names, sheets)) if not sh.get("layout"))
                   + "</definedNames></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                             f'Target="worksheets/sheet{i + 1}.xml"/>' for i in range(n))
                   + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   "</Relationships>")
        z.writestr("xl/styles.xml", STYLES)
        for i, sh in enumerate(sheets):
            xml, rels = (_layout if sh.get("layout") else _sheet)({**sh, "_first": i == 0})
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", xml)
            if "<Relationship " in rels:
                z.writestr(f"xl/worksheets/_rels/sheet{i + 1}.xml.rels", rels)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        z.writestr("docProps/core.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                   'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                   '<dc:title>FishWatch 점검 결과</dc:title><dc:creator>FishWatch</dc:creator>'
                   f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
                   f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
        z.writestr("docProps/app.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                   '<Application>Microsoft Excel</Application></Properties>')
    tmp.replace(path)
    return path
