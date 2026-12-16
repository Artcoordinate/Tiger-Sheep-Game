"""Local Windows training panel. No remote service or scheduler."""
import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk, messagebox
from train_loop import ROOT, read, exclusive

BG = "#eef3f6"
INK = "#142d3d"
SEA = "#006b61"
FONT = "Microsoft YaHei UI"
HOME = ROOT/"training"


def running():
    if not HOME.exists():
        return False
    try:
        with exclusive(HOME):
            return False
    except SystemExit:
        return True


def summary(report):
    scores = report["results"]
    if "selected" in report:
        o = report["outcomes"]
        lines = [f"第 {report['round']} 轮    自对弈   黑胜 {o['king']}    白胜 {o['minister']}    未结束 {o['unfinished']}"]
        for key,title in (("best","原组合"),("black_only","只换黑"),("white_only","只换白"),("both","都更换")):
            s = scores[key]
            flag = "  ✓ 采用" if key==report["selected"] else ""
            lines.append(f"{title}    双胜 {s['sweeps']}     一胜一负 {s['split']}     双负 {s['swept']}     未完组 {s['incomplete']}"+flag)
        for name,title in (("king","黑棋"),("minister","白棋")):
            s = scores["both"][name]
            t = report["training"][name]
            lines.append(f"{title}候选    {s['wins']} 胜   {s['losses']} 负   {s['unfinished']} 未结束       复盘 {t['examined']} 处，采纳 {t['corrections']} 条建议")
        return "\n".join(lines)
    def show(key):
        s = scores[key]
        return f"{s['wins']} 胜   {s['losses']} 负   {s['unfinished']} 未结束"
    o = report["outcomes"]
    lines = [f"第 {report['round']} 轮     自对弈   王胜 {o['king']}    大臣胜 {o['minister']}    未结束 {o['unfinished']}",
             "候选 vs 原最佳      "+show("challenger_vs_best"),
             "候选 vs Alpha-Beta   "+show("challenger_vs_ab"),
             "原最佳 vs Alpha-Beta   "+show("best_vs_ab")]
    if "challenger_vs_history" in scores:
        lines.append("候选 vs 历史版      "+show("challenger_vs_history"))
    reason = "、".join(report["reasons"]).replace("minister ","大臣").replace("king ","王")
    lines.append("已晋级" if report["promote"] else "保留原最佳    "+reason)
    return "\n".join(lines)


class Panel:
    def __init__(self,root):
        self.root = root
        self.child = None
        self.closing = False
        self.pending = False
        root.title("国王与大臣棋  ·  黑白专项训练")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.option_add("*Font",(FONT,10))
        main = tk.Frame(root,bg=BG,padx=26,pady=20)
        main.pack(fill="both",expand=True)
        def label(text,size=11,color=INK,**opts):
            item = tk.Label(main,text=text,bg=BG,fg=color,font=(FONT,size),
                            anchor="w",justify="left",**opts)
            item.pack(fill="x",pady=4)
            return item
        label("国王与大臣棋    /    黑白专项训练",18)
        self.status = label("读取进度中",13,SEA)
        self.bar = ttk.Progressbar(main,maximum=100,length=600)
        self.bar.pack(fill="x",pady=7)
        self.counts = label("",11)
        self.best = label("",10)
        tools = tk.Frame(main,bg=BG)
        tools.pack(fill="x",pady=12)
        def button(name,callback,color=INK):
            b = tk.Button(tools,text=name,command=callback,bg=color,fg="white",
                          relief="flat",padx=12,pady=7,cursor="hand2")
            b.pack(side="left",padx=(0,8))
            return b
        self.once = button("训练一轮",lambda:self.start(False),SEA)
        self.repeat = button("持续训练",lambda:self.start(True),SEA)
        self.stop = button("保存并暂停",self.pause)
        button("查看记录",self.files)
        button("启动游戏",lambda:os.startfile(str(ROOT/"启动最佳模型.cmd")))
        label("最近完成的一轮",12,SEA)
        self.report = label("",10,wraplength=610)
        self.report.configure(bg="white",padx=12,pady=12)
        label("换边两局中只要一局没结束，就列入未完组。暂停在当前步骤结束后生效。",10,"#45616f")
        self.refresh()

    def start(self,forever):
        if running() or self.child is not None:
            return
        HOME.mkdir(exist_ok=True)
        args = [sys.executable,"-X","utf8","-u","train_loop.py"]
        if forever:
            args.append("--forever")
        with (HOME/"训练日志.txt").open("ab") as log:
            self.child = subprocess.Popen(args,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.pending = False
        self.status.config(text="正在启动训练…")
        self.once.config(state="disabled")
        self.repeat.config(state="disabled")

    def pause(self):
        if self.child is not None or running():
            self.pending = True
            (HOME/"STOP").touch()

    def files(self):
        HOME.mkdir(exist_ok=True)
        os.startfile(str(HOME))

    def close(self):
        if self.child is None:
            self.root.destroy()
        elif messagebox.askokcancel("保存并退出","等当前步骤完成后暂停训练并关闭控制台？"):
            self.closing = True
            self.pause()

    def refresh(self):
        if self.child is not None and self.child.poll() is not None:
            rc = self.child.returncode
            self.child = None
            if rc:
                messagebox.showerror("训练中断","请查看 training 文件夹里的训练日志.txt")
        if self.closing and self.child is None:
            self.root.destroy()
            return
        active = self.child is not None or running()
        if not active:
            self.pending = False
        if self.pending:
            (HOME/"STOP").touch()
        info = read(HOME/"status.json",{})
        completed = info.get("completed",0)
        phase = info.get("phase","尚未开始")
        n = info.get("game",info.get("finished",0))
        total = info.get("total",0)
        text = f"第 {info.get('round',completed+1)} 轮    {phase}"
        if total:
            text += f"   {n} / {total}"
        if not active:
            text = "已停止    可继续训练" if phase!="已完成" else f"第 {completed} 轮已完成    下次从第 {completed+1} 轮开始"
        elif self.pending:
            text = "正在等待安全暂停…"
        elif phase in ("已完成","已暂停"):
            text = "正在准备下一轮…"
        self.status.config(text=text)
        self.bar["value"] = 100*n/total if total else (100 if phase=="已完成" else 0)
        self.counts.config(text=f"累计 {completed} 轮     自对弈 {info.get('games',0)} 局     开局记录 {info.get('openings',0)} 条     终局解 {info.get('proofs',0)} 条")
        best = info.get("best","initial")
        def version(k):
            ref = best[k] if isinstance(best,dict) else best
            return "原始双网络" if ref=="initial" else ref
        self.best.config(text=f"比赛版本    黑棋 · 王    {version('king')}       白棋 · 大臣    {version('minister')}")
        self.once.config(state="disabled" if active else "normal")
        self.repeat.config(state="disabled" if active else "normal")
        self.stop.config(state="normal" if active and not self.pending else "disabled")
        report = read(HOME/f"round_{completed:05}"/"report.json")
        self.report.config(text=summary(report) if report else "完成第一轮后，这里会显示换边评测结果。")
        self.root.after(1000,self.refresh)


if __name__=="__main__":
    from restore_snapshot import restore
    restore()
    root = tk.Tk()
    Panel(root)
    root.mainloop()
