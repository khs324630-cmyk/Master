import os

import pytest

FONT = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"


@pytest.mark.skipif(not os.path.exists(FONT), reason="한글 폰트 없음")
def test_extract_ruled_table_report(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("pdfplumber")
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    from cb_valuation.pdf_extract import extract

    pdfmetrics.registerFont(TTFont("K", FONT))
    st = ParagraphStyle("k", fontName="K", fontSize=9)
    rows = [["권면총액", "5,000,000,000원"], ["발행일", "2025.06.30"], ["만기일", "2028.06.30"],
            ["최초 전환가액", "20,000원"], ["조정 후 전환가액", "16,000원"],
            ["전환청구기간", "2026.06.30 ~ 2028.05.30"],
            ["전환가액 조정", "매 3개월마다, 최저조정가액은 최초 전환가액의 70%"],
            ["기초자산 가격", "14,250원"], ["역사적 변동성", "52.30%"], ["무위험이자율", "2.65%"],
            ["위험조정할인율", "9.12%"], ["(단위: 천원)", ""], ["공정가치", "6,033,664"]]
    t = Table([[Paragraph(c, st) for c in r] for r in rows])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")]))
    pdf = tmp_path / "r.pdf"
    SimpleDocTemplate(str(pdf)).build([Paragraph("평가기준일: 2026.12.31", st), t])

    v = extract(str(pdf))["values"]
    assert v["face"] == 5e9 and v["initial_cp"] == 20000 and v["current_cp"] == 16000
    assert v["stock_price"] == 14250 and v["volatility"] == 0.523 and v["risky_rate"] == 0.0912
    assert v["refix_floor_pct"] == 0.7 and v["refix_months"] == 3
    assert str(v["conv_end"]) == "2028-05-30"
