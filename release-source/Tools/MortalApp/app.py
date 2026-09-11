"""Mortal Local GUI. SPDX-License-Identifier: AGPL-3.0-or-later"""
import json
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

class App:
    def __init__(self,root):
        self.root=root
        self.server=None
        self.busy=False
        self.closed=False
        self.own_token=None
        self.messages=queue.Queue()
        root.title('V雀 AIエンジン')
        root.geometry('640x540')
        icon=Path(__file__).resolve().parent/'app-icon.png'
        if icon.exists():
            self.icon=tk.PhotoImage(file=str(icon))
            root.iconphoto(True,self.icon)
        root.minsize(600,460)
        root.configure(bg='#101827')
        style=ttk.Style(); style.theme_use('clam')
        style.configure('TFrame',background='#101827')
        style.configure('TLabel',background='#101827',foreground='#e6edf5',font=('Yu Gothic UI',11))
        style.configure('Title.TLabel',font=('Yu Gothic UI',24,'bold'))
        style.configure('TButton',font=('Yu Gothic UI',11),padding=9)
        panel=ttk.Frame(root,padding=24); panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='V雀 AIエンジン',style='Title.TLabel').pack(anchor='w')
        ttk.Label(panel,text='四人打ち麻雀AI  •  このPCだけで動作').pack(anchor='w',pady=(0,20))
        form=ttk.Frame(panel); form.pack(fill='x')
        ttk.Label(form,text='起動時のモデル').grid(row=0,column=0,sticky='w',pady=6)
        self.model=tk.StringVar(value='298k')
        self.models=ttk.Combobox(form,textvariable=self.model,values=['298k','582500','両方'],state='readonly',width=25)
        self.models.grid(row=0,column=1,padx=18)
        ttk.Label(form,text='実行デバイス').grid(row=1,column=0,sticky='w',pady=6)
        self.device=tk.StringVar(value='CPU（推奨）')
        self.devices=ttk.Combobox(form,textvariable=self.device,values=['CPU（推奨）'],state='readonly',width=25)
        self.devices.grid(row=1,column=1,padx=18)
        ttk.Label(form,text='APIポート').grid(row=2,column=0,sticky='w',pady=6)
        self.port=tk.StringVar(value='17864')
        self.port_entry=ttk.Entry(form,textvariable=self.port,width=28)
        self.port_entry.grid(row=2,column=1,padx=18)
        self.status=tk.StringVar(value='停止中 — 開始するとモデルを読み込みます')
        ttk.Label(panel,textvariable=self.status,wraplength=575).pack(anchor='w',pady=(20,10))
        self.endpoint=tk.StringVar(value='http://127.0.0.1:17864')
        ttk.Label(panel,textvariable=self.endpoint).pack(anchor='w')
        ttk.Label(panel,text='APIトークン（接続するアプリに設定）').pack(anchor='w',pady=(10,2))
        self.token=tk.StringVar()
        ttk.Entry(panel,textvariable=self.token,state='readonly').pack(fill='x')
        buttons=ttk.Frame(panel); buttons.pack(fill='x',pady=16)
        self.start=ttk.Button(buttons,text='APIを開始',command=self.launch); self.start.pack(side='left')
        self.stop=ttk.Button(buttons,text='停止',command=self.halt,state='disabled'); self.stop.pack(side='left',padx=8)
        ttk.Button(buttons,text='接続情報をコピー',command=self.copy).pack(side='right')
        ttk.Label(panel,text='ネット接続不要。対局画面は含みません。',font=('Yu Gothic UI',10)).pack(anchor='w')
        ttk.Button(panel,text='ライセンス・ソース',command=lambda: os.startfile(str(Path(__file__).resolve().parent/'licenses'))).pack(anchor='w',pady=(8,0))
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.poll)

    def launch(self):
        if self.busy or self.server: return
        try:
            port=int(self.port.get())
            if not 1024<=port<=65535: raise ValueError()
        except ValueError:
            messagebox.showerror('ポート番号','1024〜65535を入力してください'); return
        choice=self.device.get()
        device='cpu' if choice.startswith('CPU') else 'cuda:'+choice[-1]
        names=['298k','582500'] if self.model.get()=='両方' else [self.model.get()]
        self.busy=True
        self.start.configure(state='disabled')
        self.status.set('モデルを読み込み中… 初回は少し時間がかかります')
        def work():
            server=None
            try:
                from backend import Service,server_for
                service=Service(device)
                server=server_for(service,port)
                for name in names: service.engine(name)
                if self.closed:
                    server.server_close(); return
                threading.Thread(target=server.serve_forever,daemon=True).start()
                self.messages.put(('ready',(server,service)))
            except Exception as exc:
                if server: server.server_close()
                self.messages.put(('error',str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        try:
            while True:
                kind,value=self.messages.get_nowait()
                self.busy=False
                if kind=='ready':
                    self.server,service=value
                    self.token.set(service.token)
                    self.endpoint.set('http://127.0.0.1:'+str(self.server.server_port))
                    self.own_token=service.token
                    connection=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'MortalLocal'/'connection.json'
                    try:
                        connection.parent.mkdir(parents=True,exist_ok=True)
                        temporary=connection.with_suffix('.tmp')
                        temporary.write_text(json.dumps({'url':self.endpoint.get(),'token':service.token}),encoding='utf-8')
                        temporary.replace(connection)
                    except OSError:
                        pass  # Manual copy remains available if automatic discovery cannot be written.
                    self.status.set('稼働中  •  '+service.device+'  •  '+', '.join(service.models))
                    self.stop.configure(state='normal')
                    for widget in [self.models,self.devices,self.port_entry]: widget.configure(state='disabled')
                elif kind=='stopped':
                    self.clear_connection()
                    self.server=None; self.token.set(''); self.status.set('停止中 — 全セッションを終了しました')
                    self.start.configure(state='normal')
                    self.models.configure(state='readonly'); self.devices.configure(state='readonly'); self.port_entry.configure(state='normal')
                else:
                    self.status.set('起動できません: '+value)
                    self.start.configure(state='normal')
        except queue.Empty: pass
        if not self.closed: self.root.after(100,self.poll)

    def halt(self):
        if not self.server or self.busy: return
        self.busy=True; self.stop.configure(state='disabled'); self.status.set('停止しています…')
        server=self.server
        def work():
            server.shutdown(); server.server_close()
            self.messages.put(('stopped',None))
        threading.Thread(target=work,daemon=True).start()

    def copy(self):
        if not self.token.get(): return
        self.root.clipboard_clear()
        self.root.clipboard_append(json.dumps({'url':self.endpoint.get(),'token':self.token.get()},ensure_ascii=False))

    def close(self):
        self.closed=True
        self.clear_connection()
        if self.server: self.server.server_close()
        self.root.destroy()

    def clear_connection(self):
        connection=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'MortalLocal'/'connection.json'
        try:
            if json.loads(connection.read_text(encoding='utf-8')).get('token')==self.own_token:
                connection.unlink()
        except (OSError,ValueError): pass
        self.own_token=None

if __name__=='__main__':
    import sys
    root=tk.Tk(); gui=App(root)
    if '--start' in sys.argv: root.after(200,gui.launch)
    root.mainloop()
