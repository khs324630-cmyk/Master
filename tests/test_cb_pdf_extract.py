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


def test_report_summary_table_per_unit():
    """'평가가격 (10,000원 기준)' 요약 표의 금액을 읽고, 기준 금액 10,000을 값으로 잡지 않는다."""
    from cb_valuation.pdf_extract import _report_table
    lines = [(6, "2026년 9월 30일 평가가격 (10,000원 기준)", 1.0, False),
             (6, "종목명 채권가치 전환권가치 풋옵션가치 콜옵션가치 공정가치", 1.0, False),
             (6, "㈜가나", 1.0, False),
             (6, "6,445.54원 3,892.32원 2,195.68원 -2,438.80원 10,094.74원", 1.0, False)]
    vals, base, pno, _ = _report_table(lines)
    assert base == 10000 and pno == 6
    assert vals == {"주채무가치": 6445.54, "전환가치(전환권)": 3892.32, "상환가치(조기상환청구권)": 2195.68,
                    "매도청구권가치": -2438.80, "복합금융상품가치": 10094.74}
