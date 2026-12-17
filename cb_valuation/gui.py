"""전환사채 평가 검토 데스크톱 화면"""
import io
import os
import queue
import sys
import threading
import traceback
import tkinter as tk
from contextlib import redirect_stdout
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from cb_valuation.__main__ import main as cli

FONT = ("맑은 고딕", 9)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("전환사채 공정가치 평가 검토")
        self.geometry("760x560")
        self.option_add("*Font", FONT)
        self.vars = {k: tk.StringVar() for k in ("pdf", "inp", "ext", "out")}
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        rows = [("보고서 PDF", "pdf", "open", [("PDF", "*.pdf")]),
                ("입력/외부평가 엑셀", "inp", "save", [("Excel", "*.xlsx")]),
                ("외부 트리(선택)", "ext", "open", [("Excel", "*.xlsx")]),
                ("결과 파일", "out", "save", [("Excel", "*.xlsx")])]
        for r, (lab, key, mode, ft) in enumerate(rows):
            ttk.Label(frm, text=lab, width=16).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(frm, textvariable=self.vars[key], width=70).grid(row=r, column=1, sticky="we")
            ttk.Button(frm, text="찾기", width=6,
                       command=lambda k=key, m=mode, f=ft: self.pick(k, m, f)).grid(row=r, column=2, padx=4)
        frm.columnconfigure(1, weight=1)
        bar = ttk.Frame(frm)
        bar.grid(row=4, column=0, columnspan=3, pady=10, sticky="w")
        self.btns = []
        for txt, fn in [("1. 입력 템플릿 생성", self.template), ("2. PDF에서 입력 추출", self.extract),
                        ("3. 평가 실행", self.run), ("4. 외부 트리 대사", self.compare),
                        ("PDF 한 번에 평가", self.auto)]:
            b = ttk.Button(bar, text=txt, command=fn)
            b.pack(side="left", padx=3)
            self.btns.append(b)
        self.log = tk.Text(frm, height=20, wrap="word")
        self.log.grid(row=5, column=0, columnspan=3, sticky="nsew")
        frm.rowconfigure(5, weight=1)
        ttk.Button(frm, text="결과 폴더 열기", command=self.open_dir).grid(row=6, column=2, sticky="e", pady=6)
        self.q = queue.Queue()
        self.after(200, self.poll)
        self.write("사용 순서: PDF를 선택해 2번으로 입력 파일 생성, 입력 파일을 엑셀에서 확인/수정 후 저장, 3번 평가 실행.\n"
                   "보고서 PDF가 없으면 1번으로 빈 템플릿을 만들어 직접 입력.\n"
                   "평가기관 트리 백데이터가 있으면 외부 트리에 선택 후 4번 실행.\n"
                   "외부 평가 프로그램 엑셀(계약서, Time Rates, 복합상품 시트)은 입력 파일에 그대로 지정하고 3번 실행.\n"
                   "보고서 금액과 재계산이 다르면 결과 파일에 질의서 시트가 생성됨.\n\n")

    def pick(self, key, mode, ft):
        f = (filedialog.askopenfilename if mode == "open" else filedialog.asksaveasfilename)(
            filetypes=ft, defaultextension=ft[0][1][1:])
        if not f:
            return
        self.vars[key].set(f)
        if key == "pdf" and not self.vars["inp"].get():
            self.vars["inp"].set(str(Path(f).with_name(Path(f).stem + "_입력.xlsx")))
        if key in ("pdf", "inp") and not self.vars["out"].get():
            self.vars["out"].set(str(Path(f).with_name(Path(f).stem.replace("_입력", "") + "_결과.xlsx")))

    def write(self, s):
        self.log.insert("end", s)
        self.log.see("end")

    def need(self, *keys):
        names = {"pdf": "보고서 PDF", "inp": "입력 파일", "ext": "외부 트리", "out": "결과 파일"}
        miss = [names[k] for k in keys if not self.vars[k].get()]
        if miss:
            messagebox.showwarning("확인", ", ".join(miss) + " 경로를 지정하세요.")
        return not miss

    def go(self, args):
        for b in self.btns:
            b.state(["disabled"])
        self.write(f"\n실행 중: {args[0]} (트리 포함 시 수십 초 소요)\n")

        def work():
            buf = io.StringIO()
            try:
                with redirect_stdout(buf):
                    cli(args)
                msg = buf.getvalue() + "완료\n"
            except Exception:
                msg = buf.getvalue() + "오류\n" + traceback.format_exc()
            self.q.put(msg)                   # 화면 갱신은 주 스레드(poll)에서만
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            self.done(self.q.get_nowait())
        except queue.Empty:
            pass
        self.after(200, self.poll)

    def done(self, msg):
        self.write(msg)
        for b in self.btns:
            b.state(["!disabled"])

    def template(self):
        if self.need("inp"):
            self.go(["template", self.vars["inp"].get()])

    def extract(self):
        if self.need("pdf", "inp"):
            self.go(["pdf", self.vars["pdf"].get(), self.vars["inp"].get()])

    def run(self):
        if self.need("inp", "out"):
            self.go(["run", self.vars["inp"].get(), self.vars["out"].get()])

    def compare(self):
        if self.need("inp", "ext", "out"):
            self.go(["compare", self.vars["inp"].get(), self.vars["ext"].get(), self.vars["out"].get()])

    def auto(self):
        if self.need("pdf", "out"):
            self.go(["auto", self.vars["pdf"].get(), self.vars["out"].get()])

    def open_dir(self):
        p = self.vars["out"].get() or self.vars["inp"].get()
        if p and sys.platform == "win32":
            os.startfile(str(Path(p).parent))


if __name__ == "__main__":
    App().mainloop()
