"""사용법
  python -m cb_valuation template 입력.xlsx              입력 템플릿 생성(예시값 포함)
  python -m cb_valuation pdf 보고서.pdf 입력.xlsx          보고서 PDF에서 조건 추출 후 입력 파일 생성(검토용)
  python -m cb_valuation run 입력.xlsx 결과.xlsx           평가 실행
  python -m cb_valuation auto 보고서.pdf 결과.xlsx         PDF 추출부터 평가까지 한 번에
  python -m cb_valuation compare 입력.xlsx 외부트리.xlsx 결과.xlsx
                                                    평가 + 평가기관 트리(전체/지분/부채가치 등) 노드 대조, 정합성 점검
"""
import sys
from pathlib import Path

from .xlio import make_template, read_input, write_result


def _extract(pdf, xlsx):
    from .pdf_extract import extract
    ex = extract(pdf)
    make_template(xlsx, ex["values"], ex["opts"], ex["report"], ex["notes"], ex["log"], ex["curve"] or [])
    for e in ex["log"]:
        if e["status"] in ("미인식", "확인필요"):
            print(f"[{e['status']}] {e['label']}")
    print(f"입력 파일 생성: {xlsx}")
    return ex


def _run(inp, out, log=None, ext=None):
    res = write_result(read_input(inp), out, log, ext)
    n = res["좌수"]
    print(f"{'구분':<24}{'1좌 기준':>16}{'총액 환산':>22}")
    for k, v in res["res"].items():
        tot = "" if k in ("전환가능주식수",) else f"{v * n:>22,.0f}"
        print(f"{k:<24}{v:>16,.2f}{tot}")
    print(f"결과 저장: {out}")


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "template" and len(argv) >= 2:
        make_template(argv[1])
        print(f"템플릿 생성: {argv[1]}")
    elif cmd == "pdf" and len(argv) >= 3:
        _extract(argv[1], argv[2])
    elif cmd == "run" and len(argv) >= 3:
        from openpyxl import load_workbook
        wb = load_workbook(argv[1], data_only=True)
        log = None
        if "PDF추출내역" in wb.sheetnames:
            ws = wb["PDF추출내역"]
            log = [{"label": r[0], "value": r[1], "status": r[2], "page": r[3], "text": r[4], "alt": r[5]}
                   for r in ws.iter_rows(min_row=5, values_only=True) if r[0]]
        _run(argv[1], argv[2], log)
    elif cmd == "compare" and len(argv) >= 4:
        _run(argv[1], argv[3], None, argv[2])
    elif cmd == "auto" and len(argv) >= 3:
        inp = str(Path(argv[2]).with_name(Path(argv[2]).stem + "_입력.xlsx"))
        ex = _extract(argv[1], inp)
        need = [k for k, n in ex["notes"].items() if n == "미인식, 입력 필요"
                and k not in ("u_report", "d_report", "p_report", "redemption_pct")]
        if need:
            print("필수 항목 미인식으로 평가 중단. 입력 파일을 보완한 뒤 run 실행: " + ", ".join(need))
            return
        _run(inp, argv[2], ex["log"])
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
