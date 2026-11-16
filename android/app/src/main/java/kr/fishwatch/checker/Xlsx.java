package kr.fishwatch.checker;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/**
 * 엑셀(.xlsx) 파일 만들기 — PC 앱 xlsx.py 와 같은 모양(첫 줄 고정, 필터, 링크, 등급 색).
 * 외부 라이브러리 없이 zip + XML 로 쓴다.
 */
final class Xlsx {
    /** 시트 하나 */
    static final class Sheet {
        final String name;
        final String[] headers;
        final int[] widths;
        final List<Object[]> rows = new ArrayList<>();
        int linkCol = -1;
        int sevCol = -1;

        Sheet(String name, String[] headers, int[] widths) {
            this.name = name;
            this.headers = headers;
            this.widths = widths;
        }
    }

    private Xlsx() { }

    private static final String STYLES = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
            + "<styleSheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            + "<fonts count=\"3\">"
            + "<font><sz val=\"10\"/><name val=\"맑은 고딕\"/><family val=\"2\"/></font>"
            + "<font><b/><sz val=\"10\"/><color rgb=\"FFFFFFFF\"/><name val=\"맑은 고딕\"/><family val=\"2\"/></font>"
            + "<font><u/><sz val=\"10\"/><color rgb=\"FF0D5C6C\"/><name val=\"맑은 고딕\"/><family val=\"2\"/></font>"
            + "</fonts><fills count=\"5\">"
            + "<fill><patternFill patternType=\"none\"/></fill><fill><patternFill patternType=\"gray125\"/></fill>"
            + "<fill><patternFill patternType=\"solid\"><fgColor rgb=\"FF0D5C6C\"/><bgColor indexed=\"64\"/></patternFill></fill>"
            + "<fill><patternFill patternType=\"solid\"><fgColor rgb=\"FFFBE0DA\"/><bgColor indexed=\"64\"/></patternFill></fill>"
            + "<fill><patternFill patternType=\"solid\"><fgColor rgb=\"FFFBEFD5\"/><bgColor indexed=\"64\"/></patternFill></fill>"
            + "</fills><borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders>"
            + "<cellStyleXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\"/></cellStyleXfs>"
            + "<cellXfs count=\"5\">"
            + "<xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyAlignment=\"1\"><alignment vertical=\"top\"/></xf>"
            + "<xf numFmtId=\"0\" fontId=\"1\" fillId=\"2\" borderId=\"0\" xfId=\"0\" applyFont=\"1\" applyFill=\"1\" applyAlignment=\"1\"><alignment horizontal=\"center\" vertical=\"center\"/></xf>"
            + "<xf numFmtId=\"0\" fontId=\"0\" fillId=\"3\" borderId=\"0\" xfId=\"0\" applyFill=\"1\" applyAlignment=\"1\"><alignment vertical=\"top\"/></xf>"
            + "<xf numFmtId=\"0\" fontId=\"0\" fillId=\"4\" borderId=\"0\" xfId=\"0\" applyFill=\"1\" applyAlignment=\"1\"><alignment vertical=\"top\"/></xf>"
            + "<xf numFmtId=\"0\" fontId=\"2\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyFont=\"1\" applyAlignment=\"1\"><alignment vertical=\"top\"/></xf>"
            + "</cellXfs><cellStyles count=\"1\"><cellStyle name=\"Normal\" xfId=\"0\" builtinId=\"0\"/></cellStyles></styleSheet>";

    static String col(int n) {
        StringBuilder s = new StringBuilder();
        n += 1;
        while (n > 0) {
            int r = (n - 1) % 26;
            s.insert(0, (char) ('A' + r));
            n = (n - 1) / 26;
        }
        return s.toString();
    }

    /** XML 안에 넣을 수 없는 제어 문자를 빼고 특수 문자를 바꾼다 */
    static String esc(Object v) {
        String s = v == null ? "" : String.valueOf(v);
        if (s.length() > 32000) s = s.substring(0, 32000);
        StringBuilder b = new StringBuilder(s.length() + 16);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if ((c < 0x20 && c != '\t' && c != '\n' && c != '\r') || c == 0xFFFE || c == 0xFFFF) continue;
            switch (c) {
                case '&': b.append("&amp;"); break;
                case '<': b.append("&lt;"); break;
                case '>': b.append("&gt;"); break;
                case '"': b.append("&quot;"); break;
                default: b.append(c);
            }
        }
        return b.toString();
    }

    private static int sevStyle(Object v) {
        String s = String.valueOf(v);
        if ("위반 의심".equals(s)) return 2;
        if ("확인 필요".equals(s)) return 3;
        return 0;
    }

    private static String[] sheetXml(Sheet sh) {
        int ncol = sh.headers.length;
        String last = col(ncol - 1);
        StringBuilder x = new StringBuilder(64 * 1024);
        x.append("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>")
                .append("<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" ")
                .append("xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">")
                .append("<dimension ref=\"A1:").append(last).append(sh.rows.size() + 1).append("\"/>")
                .append("<sheetViews><sheetView workbookViewId=\"0\"><pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/>")
                .append("<selection pane=\"bottomLeft\" activeCell=\"A2\" sqref=\"A2\"/></sheetView></sheetViews>")
                .append("<sheetFormatPr defaultRowHeight=\"15\"/><cols>");
        for (int i = 0; i < ncol; i++) {
            int w = sh.widths != null && i < sh.widths.length ? sh.widths[i] : 14;
            x.append("<col min=\"").append(i + 1).append("\" max=\"").append(i + 1).append("\" width=\"").append(w).append("\" customWidth=\"1\"/>");
        }
        x.append("</cols><sheetData><row r=\"1\">");
        for (int i = 0; i < ncol; i++) {
            x.append("<c r=\"").append(col(i)).append("1\" t=\"inlineStr\" s=\"1\"><is><t>").append(esc(sh.headers[i])).append("</t></is></c>");
        }
        x.append("</row>");
        List<String[]> links = new ArrayList<>();
        int ri = 2;
        for (Object[] row : sh.rows) {
            x.append("<row r=\"").append(ri).append("\">");
            for (int ci = 0; ci < row.length; ci++) {
                Object v = row[ci];
                String ref = col(ci) + ri;
                int style = ci == sh.sevCol ? sevStyle(v) : 0;
                String s = v == null ? "" : String.valueOf(v);
                if (ci == sh.linkCol && (s.startsWith("http://") || s.startsWith("https://")) && s.length() < 2000) {
                    style = 4;
                    links.add(new String[]{ref, s});
                }
                if (v instanceof Number) {
                    x.append("<c r=\"").append(ref).append("\" s=\"").append(style).append("\"><v>").append(v).append("</v></c>");
                } else if (s.isEmpty()) {
                    if (style != 0) x.append("<c r=\"").append(ref).append("\" s=\"").append(style).append("\"/>");
                } else {
                    x.append("<c r=\"").append(ref).append("\" t=\"inlineStr\" s=\"").append(style)
                            .append("\"><is><t xml:space=\"preserve\">").append(esc(s)).append("</t></is></c>");
                }
            }
            x.append("</row>");
            ri++;
        }
        x.append("</sheetData><autoFilter ref=\"A1:").append(last).append(Math.max(sh.rows.size(), 1) + 1).append("\"/>");
        StringBuilder rels = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">");
        if (!links.isEmpty()) {
            x.append("<hyperlinks>");
            for (int i = 0; i < links.size(); i++) {
                x.append("<hyperlink ref=\"").append(links.get(i)[0]).append("\" r:id=\"rId").append(i + 1).append("\"/>");
                rels.append("<Relationship Id=\"rId").append(i + 1)
                        .append("\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink\" Target=\"")
                        .append(esc(links.get(i)[1])).append("\" TargetMode=\"External\"/>");
            }
            x.append("</hyperlinks>");
        }
        x.append("<pageMargins left=\"0.5\" right=\"0.5\" top=\"0.6\" bottom=\"0.6\" header=\"0.3\" footer=\"0.3\"/></worksheet>");
        rels.append("</Relationships>");
        return new String[]{x.toString(), rels.toString()};
    }

    private static void put(ZipOutputStream z, String name, String text) throws IOException {
        z.putNextEntry(new ZipEntry(name));
        z.write(text.getBytes(StandardCharsets.UTF_8));
        z.closeEntry();
    }

    static byte[] build(List<Sheet> sheets) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (ZipOutputStream z = new ZipOutputStream(bos)) {
            int n = sheets.size();
            StringBuilder ct = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">"
                    + "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>"
                    + "<Default Extension=\"xml\" ContentType=\"application/xml\"/>"
                    + "<Override PartName=\"/xl/workbook.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>"
                    + "<Override PartName=\"/xl/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml\"/>");
            for (int i = 0; i < n; i++) {
                ct.append("<Override PartName=\"/xl/worksheets/sheet").append(i + 1)
                        .append(".xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>");
            }
            put(z, "[Content_Types].xml", ct.append("</Types>").toString());
            put(z, "_rels/.rels", "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">"
                    + "<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"xl/workbook.xml\"/>"
                    + "</Relationships>");
            StringBuilder wb = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" "
                    + "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\"><sheets>");
            StringBuilder dn = new StringBuilder("<definedNames>");
            StringBuilder wr = new StringBuilder("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
                    + "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">");
            for (int i = 0; i < n; i++) {
                Sheet sh = sheets.get(i);
                String nm = sh.name.replaceAll("[\\[\\]*?/\\\\:]", " ");
                if (nm.length() > 31) nm = nm.substring(0, 31);
                if (nm.isEmpty()) nm = "Sheet" + (i + 1);
                wb.append("<sheet name=\"").append(esc(nm)).append("\" sheetId=\"").append(i + 1).append("\" r:id=\"rId").append(i + 1).append("\"/>");
                dn.append("<definedName name=\"_xlnm._FilterDatabase\" localSheetId=\"").append(i).append("\" hidden=\"1\">'")
                        .append(esc(nm)).append("'!$A$1:$").append(col(sh.headers.length - 1)).append("$")
                        .append(Math.max(sh.rows.size(), 1) + 1).append("</definedName>");
                wr.append("<Relationship Id=\"rId").append(i + 1)
                        .append("\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet\" Target=\"worksheets/sheet")
                        .append(i + 1).append(".xml\"/>");
            }
            put(z, "xl/workbook.xml", wb.append("</sheets>").append(dn).append("</definedNames></workbook>").toString());
            wr.append("<Relationship Id=\"rId").append(n + 1)
                    .append("\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles\" Target=\"styles.xml\"/></Relationships>");
            put(z, "xl/_rels/workbook.xml.rels", wr.toString());
            put(z, "xl/styles.xml", STYLES);
            for (int i = 0; i < n; i++) {
                String[] xr = sheetXml(sheets.get(i));
                put(z, "xl/worksheets/sheet" + (i + 1) + ".xml", xr[0]);
                put(z, "xl/worksheets/_rels/sheet" + (i + 1) + ".xml.rels", xr[1]);
            }
        }
        return bos.toByteArray();
    }
}
