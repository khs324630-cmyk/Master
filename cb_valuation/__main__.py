"""사용법
  python -m cb_valuation template 입력.xlsx          입력 템플릿 생성(예시값 포함)
  python -m cb_valuation run 입력.xlsx 결과.xlsx      평가 실행
"""
import sys

from .xlio import make_template, read_input, write_result


def main(argv):
    if len(argv) >= 2 and argv[0] == "template":
        make_template(argv[1])
        print(f"템플릿 생성: {argv[1]}")
    elif len(argv) >= 3 and argv[0] == "run":
        out = write_result(read_input(argv[1]), argv[2])
        for k, v in out["res"].items():
            print(f"{k:<24}{v:>22,.0f}")
        print(f"결과 저장: {argv[2]}")
    else:
        print(__doc__)


main(sys.argv[1:])
