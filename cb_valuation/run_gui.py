import io
import sys

from cb_valuation.__main__ import main as cli

if len(sys.argv) > 1:
    if sys.stdout is None:  # 창 모드 exe에서 명령줄 실행 시
        sys.stdout = sys.stderr = io.StringIO()
    cli(sys.argv[1:])
else:
    from cb_valuation.gui import App
    App().mainloop()
