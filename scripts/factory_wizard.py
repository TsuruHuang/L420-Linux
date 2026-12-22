"""Offline Windows wizard for the L420D. No telemetry and no automatic reboots."""
import ctypes
from pathlib import Path
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from scripts import factory_client as client
from scripts.factory_prepare import PACK_NAME
from scripts.factory_version import VERSION

NAVY='#202039'
ORANGE='#cf4616'
TEXT='#25233b'
MUTED='#575973'
PALE='#f2f3f8'
WHITE='#ffffff'
STEPS=[
    ('检查安装包','准备安装介质','在 Windows 上校验离线文件。本步不会连接 L420。','检查安装包'),
    ('连接 UOS','检查这台 L420','只读检查机型、分区和启动文件，并在 Windows 试组装。','连接并检查'),
    ('准备启动','添加临时启动入口','重新核对目标，在 Windows 保存原始启动文件。确认后才写入。','复查并准备'),
    ('维护环境','进入 Install RAM','缩小 Data 需要先停止使用它。临时系统在内存中运行，无需 U 盘。','检查维护环境'),
    ('备份与安装','备份后安装 Ubuntu','先在内存试装，再把备份保存到 Windows 并逐块核验。','开始备份'),
    ('首次开机','写盘和读回已通过','最后一步在 L420 上操作。请保留 Windows 的 L420-Data 备份目录。','退出向导'),
]
ACTIONS=('local','inspect','stage','preview','install')


class Cancelled(Exception):
    pass


def message(exc):
    reason=str(exc)
    if isinstance(exc,Cancelled):
        return '已取消当前操作。如已生成备份，请保留。'
    if 'inspection changed' in reason:
        return '设备、网络或设置已改变。未准备启动，请返回第二步重新检查。'
    if 'installer source changed' in reason or 'stage mismatch' in reason:
        return '准备记录与此版安装器不匹配。请用当时的安装器、备份位置和 Windows 账号，勿重新写入启动项。'
    if 'remote operation stopped' in reason:
        return 'L420 未返回成功结果。请保留窗口、供电和备份，记录当前步骤。不要重新分区。'
    if 'seven-partition' in reason:
        labels={'board':'主板型号或版本','firmware':'固件或启动模式','kernel':'原厂内核',
                'uos_release':'UOS 版本','memory':'内存','seven_partitions_and_mounts':'七分区布局、挂载或容量'}
        failed='、'.join(label for key,label in labels.items() if key in reason)
        return '未通过兼容性检查（'+(failed or '分区')+'）。请保留现有系统，勿自行删除分区。'
    if 'supplement' in reason:
        return '补充包不完整或版本不匹配。请重新选择，或改用 UOS 原件。'
    if isinstance(exc,client.host.backup.CapacityError):
        need=(exc.need+(1<<30)-1)>>30
        return f'此阶段需约 {need} GiB 可用空间，当前可用 {exc.free>>30} GiB。已停止，未调整分区。请保留原备份。'
    if 'size:' in reason or 'digest:' in reason:
        return '安装介质缺失或损坏，请重新完整解压。'
    if isinstance(exc,(TimeoutError,ConnectionError)):
        return '无法连接。请检查地址、局域网和 L420 上的 SSH 窗口。'
    if type(exc).__name__=='AuthenticationException':
        return '登录未通过，请核对本阶段的用户名、密码或配对记录。'
    if 'UOS username' in reason or 'IPv4' in reason or 'private LAN' in reason:
        return '请填写正确的局域网 IPv4 地址和 UOS 用户名。'
    if 'invalid enrollment' in reason or 'enrollment name' in reason:
        return '找不到可继续的准备记录，或已开始写盘。请勿重复安装。'
    if isinstance(exc,PermissionError):
        return 'Windows 文件权限不足。请将完整目录解压到可以写入的位置。'
    return '检查未通过，向导已停止。请保留已有文件。错误类型为 '+type(exc).__name__


class Wizard:
    def __init__(self,root,home):
        self.win=root
        self.home=home
        self.work=home/'L420-Data'
        self.events=queue.Queue()
        self.busy=False
        self.writing=False
        self.ip=tk.StringVar()
        self.user=tk.StringVar()
        self.machine=tk.StringVar()
        default=home/PACK_NAME
        self.pack=tk.StringVar(value=str(default) if os.path.lexists(default) else '')
        self.pinned=None
        self.checked=None
        self.binding=None
        self.data_gib=0
        self.stopped=False
        self.estimate=0
        self.warning=''
        self.internet=tk.BooleanVar(value=True)
        self.scale=min(root.winfo_fpixels('1i')/96,root.winfo_screenwidth()/920,root.winfo_screenheight()/690)
        self.px=lambda n:round(self.scale*n)
        root.title('L420  ·  Ubuntu 22.04 安装向导  '+VERSION)
        root.geometry(f'{self.px(910)}x{self.px(612)}')
        root.minsize(self.px(880),self.px(590))
        root.configure(bg=WHITE)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.nav=tk.Frame(root,bg=NAVY,width=self.px(226))
        self.nav.pack(side='left',fill='y')
        self.nav.pack_propagate(False)
        self.page=tk.Frame(root,bg=WHITE)
        self.page.pack(fill='both',expand=True,padx=self.px(36),pady=self.px(28))
        self.render(0)
        root.after(100,self.poll)

    def font(self,size,bold=False):
        return ('Microsoft YaHei UI',-self.px(size),'bold' if bold else 'normal')

    def label(self,parent,text,size=15,color=TEXT,bold=False,pad=0):
        widget=tk.Label(parent,text=text,fg=color,bg=parent['bg'],font=self.font(size,bold),
                        anchor='w',justify='left',wraplength=self.px(560),bd=0)
        widget.pack(fill='x',pady=(self.px(pad),0))
        return widget

    def button(self,parent,text,command,primary=False,side='left'):
        widget=tk.Button(parent,text=text,command=command,font=self.font(15,True),
                         bg=ORANGE if primary else PALE,fg=WHITE if primary else TEXT,
                         activebackground='#af3710' if primary else '#e4e4ef',
                         activeforeground=WHITE if primary else TEXT,bd=0,cursor='hand2',
                         padx=self.px(19),pady=self.px(9))
        widget.pack(side=side)
        return widget

    def box(self,title,description):
        area=tk.Frame(self.body,bg=PALE,padx=self.px(18),pady=self.px(14))
        area.pack(fill='x',pady=(self.px(14),0))
        self.label(area,title,16,TEXT,True)
        self.label(area,description,14,MUTED,pad=5)

    def field(self,label,var,options=None):
        self.label(self.body,label,14,MUTED,True,12)
        if options is None:
            widget=tk.Entry(self.body,textvariable=var,font=self.font(17),fg=TEXT,relief='flat',
                            bg=PALE,highlightthickness=1,highlightbackground='#d5d7e4',highlightcolor=ORANGE)
        else:
            widget=ttk.Combobox(self.body,textvariable=var,values=options,state='readonly',font=self.font(15))
        widget.pack(fill='x',ipady=self.px(5),pady=(self.px(4),0))

    def machines(self):
        try:
            return sorted(p.name for p in self.work.glob('machine-*') if p.is_dir()
                          and (p/'staged.dpapi').is_file() and not (p/'started.dpapi').exists())
        except OSError:
            return []

    def render(self,index):
        self.index=index
        for area in (self.nav,self.page):
            for child in area.winfo_children():
                child.destroy()
        nav=tk.Frame(self.nav,bg=NAVY)
        nav.pack(fill='both',expand=True,padx=self.px(23),pady=self.px(32))
        self.label(nav,'L420D',25,WHITE,True)
        self.label(nav,'Ubuntu 22.04   /   ARM64',13,'#c8c9de',pad=3)
        for i,(name,*_) in enumerate(STEPS):
            prefix='✓' if i<index else f'0{i+1}'
            self.label(nav,prefix+'    '+name,16,'#ffa47a' if i==index else (WHITE if i<index else '#adb0ce'),
                       i==index,40 if i==0 else 23)
        tk.Label(nav,text=VERSION+'   ·   预发布',bg=NAVY,fg='#c8c9de',font=self.font(13)).pack(side='bottom',anchor='w')
        _,title,subtitle,button=STEPS[index]
        self.label(self.page,f'步骤  {index+1} / 6',14,ORANGE,True)
        self.label(self.page,title,29,TEXT,True,8)
        self.label(self.page,subtitle,15,MUTED,pad=8)
        foot=tk.Frame(self.page,bg=WHITE)
        foot.pack(side='bottom',fill='x')
        self.next=self.button(foot,button,self.go,True,'right')
        if self.stopped:
            self.next.config(state='disabled')
        elif index in (1,2,4):
            self.button(foot,'上一步',lambda:self.render(index-1))
        if index==0 and self.machines():
            self.button(foot,'继续已准备的安装',lambda:self.render(3))
        if index==3:
            self.button(foot,'回到首页',lambda:self.render(0))
        panel=tk.Frame(self.page,bg=WHITE)
        panel.pack(side='bottom',fill='x',pady=self.px(13))
        self.bar=ttk.Progressbar(panel,mode='indeterminate')
        self.status=self.label(panel,'',14,MUTED)
        self.body=tk.Frame(self.page,bg=WHITE)
        self.body.pack(fill='both',expand=True,pady=self.px(6))
        try:
            free=shutil.disk_usage(self.work if self.work.is_dir() else self.work.parent).free//2**30
        except OSError:
            free=0
        if index==0:
            self.box('适用于兼容 L420D 的七分区设备',
                     '保留 UOS 默认启动，为 Ubuntu 新建 48 GiB 独立分区。请提前另存个人文件，并接通电源。已有独立 Ubuntu 的机器请勿重装。')
            tk.Checkbutton(self.body,text='安装后自动联网和校时（Wi-Fi 自动获取网关和 DNS）',
                           variable=self.internet,font=self.font(15),bg=WHITE,fg=TEXT,
                           activebackground=WHITE).pack(anchor='w',pady=self.px(5))
            self.box('原厂驱动来源',Path(self.pack.get()).name if self.pack.get() else '从目标 UOS 读取 30 个原厂文件（默认）')
            row=tk.Frame(self.body,bg=WHITE)
            row.pack(fill='x',pady=self.px(10))
            self.button(row,'选择补充包…',self.choose)
            self.button(row,'选择备份位置…',self.choose_backup)
            if self.pack.get():
                self.button(row,'改用 UOS',lambda:self.choose(True),side='right')
            self.status.config(text=f'{self.work.drive} 备份盘可用 {free} GiB，按需使用，另保留 8 GiB 空闲。')
        elif index==1:
            self.box('两台电脑接入同一局域网，在 UOS 终端依次输入','sudo systemctl start ssh\nhostname -I\nwhoami')
            self.field('L420 的局域网 IPv4 地址',self.ip)
            self.field('UOS 用户名',self.user)
            self.status.config(text='第二行查局域网地址，第三行查用户名。这一步不会写入 L420。')
        elif index==2:
            mode='自动联网和校时' if self.internet.get() else '仅安装时的局域网'
            self.box('已通过只读检查',f'{self.user.get()}  ·  {self.ip.get()}  ·  {mode}\n后续 Data 从 {self.data_gib:.1f} GiB 缩至 {self.data_gib-48:.1f} GiB。默认仍进 UOS。')
            self.box('请核对兼容性提示' if self.warning else '此阶段不会调整分区',
                     self.warning or '把安装镜像放入 Data，附加启动文件放入 Boot。请保持两台电脑联网，不要关闭向导或切换网络。')
            suggested=(self.estimate+(1<<30)-1)>>30
            self.status.config(text=f'建议可用 {suggested} GiB（含余量），当前 {free} GiB。空间偏少时会在维护环境试压缩。')
        elif index==3:
            self.box('本次只选 Ubuntu 22.04 Install RAM','保存工作并接电，重启后先别选 Independent。输入两遍临时密码（至少 10 个英文字符或数字）。登录后连回同一 Wi-Fi，按 Ctrl+Alt+T 输入 kmaint，保持窗口打开。')
            values=self.machines()
            if self.machine.get() not in values:
                self.machine.set(values[0] if len(values)==1 else '')
            self.field('本机准备记录',self.machine,values)
            self.field('维护系统的局域网 IPv4 地址',self.ip)
            self.status.config(text='电量至少 65%。若地址变了，在另一个终端运行 hostname -I 查看。')
        elif index==4:
            self.box('将保存加密备份',f'{self.work}\n请保留整个目录，恢复时需要这个 Windows 账号。')
            self.box('核验后需要再次确认','确认后才会把 Data 缩小 48 GiB，新建第八分区并安装 Ubuntu。请保持电源和网络连接，过程可能持续较久。')
            self.status.config(text=f'备份盘可用 {free} GiB。空间不足时会在调整分区前停止。')
        else:
            self.box('01    手动重启','保存工作，保持接电，在启动菜单选择 Ubuntu 22.04 Independent。超时会进入 UOS。')
            self.box('02    创建正式密码','黑底提示时输入两遍新密码（至少 10 个英文字符或数字，输入时不显示），以 ubuntu 登录。临时密码不会带过来。')
            self.box('03    首次自检','右上角连接 Wi-Fi，等约一分钟，按 Ctrl+Alt+T 输入 kcheck。若有 CHECK，请稍后复查，勿重装。试播声音，再正常关机开机复查。')

    def choose_backup(self):
        path=filedialog.askdirectory(parent=self.win,mustexist=True,title='选择本地备份盘上的目录，自动使用 L420-Data 子目录')
        if not path:
            return
        parent=Path(path)
        folder=parent if parent.name.lower()=='l420-data' else parent/'L420-Data'
        if (not parent.is_absolute() or ctypes.windll.kernel32.GetDriveTypeW(parent.anchor) not in (2,3)
                or folder.resolve()!=folder or (os.path.lexists(folder) and not folder.is_dir())):
            messagebox.showwarning('位置不可用','请选择本机或外接硬盘上的普通目录。',parent=self.win)
            return
        self.work=folder
        self.machine.set('')
        self.checked=None
        self.render(0)

    def choose(self,clear=False):
        path='' if clear else filedialog.askopenfilename(parent=self.win,filetypes=[('ZIP','*.zip')])
        if path or clear:
            self.pack.set(path)
            self.render(0)

    def close(self):
        if self.busy:
            messagebox.showinfo('任务进行中','请等待当前步骤完成，保持电源和连接。',parent=self.win)
        else:
            self.win.destroy()

    def prompt(self,kind,value):
        if kind=='PASSWORD':
            return simpledialog.askstring('登录','请输入 UOS 密码' if value=='UOS' else '请输入本次维护系统的临时密码',
                                          show='●',parent=self.win)
        if kind in ('UOS','RAM'):
            if self.pinned==(kind,value,self.ip.get().strip()):
                return True
            if self.index in (2,4):
                messagebox.showwarning('设备身份变化','请返回上一步重新核对设备。',parent=self.win)
                return
            guide=('在 UOS 终端运行以下命令，核对显示的完整指纹。\n'
                   'ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub' if kind=='UOS' else '请与 L420 的 kmaint 窗口逐字核对。')
            if messagebox.askyesno('核对 '+kind+' 主机身份',guide+'\n\n'+value+'\n\n完全一致吗？',
                                   default='no',parent=self.win):
                self.pinned=(kind,value,self.ip.get().strip())
                return True
            return
        if kind=='COMPAT':
            return messagebox.askyesno('与实测样机有差异',value+'\n\n已通过分区、主板、内核与启动文件检查。是否继续准备？',
                                       default='no',parent=self.win)
        if kind=='STAGE':
            prompt='请确认已另存个人资料、接通电源，并同意向 L420 写入安装文件和两个附加启动项。不会自动重启。'
        elif kind=='INSTALL':
            prompt='备份已读回核对。将缩小 Data，创建并格式化新分区。确认在场、接电、工作已保存。断电可能导致资料丢失。'
        else:
            raise ValueError('unexpected prompt')
        reply=simpledialog.askstring('确认写入',prompt+'\n\n输入 '+kind+' 继续，取消则停止。',parent=self.win)
        if reply==kind:
            self.writing=True
            return True

    def go(self):
        if self.busy or self.stopped:
            return
        if self.index==5:
            return self.close()
        action=ACTIONS[self.index]
        internet=self.internet.get()
        args=(action,self.ip.get().strip(),self.user.get().strip(),self.home/'media',self.work,
              Path(self.pack.get()) if self.pack.get() else None,self.machine.get())
        if action=='stage' and self.checked!=(args[1:6],internet):
            self.render(1)
            return
        self.busy=True
        self.writing=False
        self.status.config(text='正在准备…',fg=MUTED)
        self.bar.pack(fill='x',pady=self.px(6))
        self.bar.start(15)
        for area in (self.body,self.next.master):
            for widget in (area.winfo_children()+[item for w in area.winfo_children() for item in w.winfo_children()]):
                if isinstance(widget,(tk.Button,tk.Entry,tk.Checkbutton,ttk.Combobox)):
                    widget.config(state='disabled')
        def ask(kind,value):
            reply=queue.Queue()
            self.events.put(('ask',(kind,value,reply)))
            answer=reply.get()
            if not answer:
                raise Cancelled()
            return answer
        def worker():
            try:
                result=client.perform(*args,ask,lambda text:self.events.put(('status',text)),
                                      internet=internet,expected=self.binding)
                self.events.put(('done',(args,result,internet)))
            except Exception as exc:
                self.events.put(('error',message(exc)))
        threading.Thread(target=worker,daemon=False).start()

    def poll(self):
        while not self.events.empty():
            event,data=self.events.get()
            if event=='ask':
                kind,value,reply=data
                reply.put(self.prompt(kind,value))
            elif event=='status':
                self.status.config(text=data)
            else:
                self.busy=False
                self.bar.stop()
                if event=='error':
                    unsafe=self.writing
                    self.stopped=unsafe
                    self.render(self.index)
                    if unsafe:
                        self.next.config(state='disabled')
                        data+=' 已确认写入，请勿重试或强制重启。保留电源、备份和现场。'
                    self.status.config(text=data,fg=ORANGE)
                    messagebox.showwarning('流程已停止',data,parent=self.win)
                else:
                    args,result,internet=data
                    if args[0]=='inspect':
                        self.checked=(args[1:6],internet)
                        self.binding=result['binding']
                        self.data_gib=result['data_gib']
                        self.estimate=result['estimate']
                        self.warning=result['warning']
                    elif result:
                        self.machine.set(result)
                    self.render(self.index+1)
        self.win.after(100,self.poll)


def main():
    home=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]
    if sys.platform=='win32':
        ctypes.windll.user32.SetProcessDPIAware()
    win=tk.Tk()
    win.withdraw()
    wizard=Wizard(win,home)
    if sys.argv[1:]==['--self-check']:
        for step in range(len(STEPS)):
            wizard.render(step)
            win.update_idletasks()
        win.destroy()
        import io
        import paramiko
        import tempfile
        pack=home/PACK_NAME
        client.local_check(home/'media',client.host.prep.load_pack(pack) if pack.exists() else None)
        client.host.prep.kit.worker()
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            key,public=client.boot.net.identity(Path(tmp))
            loaded=paramiko.Ed25519Key.from_private_key(io.StringIO(key.decode('ascii')))
            client.check(public.split()[1].decode()==loaded.get_base64(),'pairing key')
            client.host.backup.seal(Path(tmp)/'test.dpapi',os.urandom(2048))
        return
    win.deiconify()
    win.mainloop()


if __name__=='__main__':
    main()
