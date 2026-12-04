# dna.exe 逆向报告：从 EXE 到可编译 Python 源文件

## 1. 结论

`E:\DNA_WIN_230526\dna.exe` 是 **Nuitka onefile** 模式编译的 Windows 程序，
原始源码是单个 Python 3.8 文件 **`dna.py`**（DNA-ROM-TOOLS，作者 tao1996，版本 20230526）。

已完成从 exe 到 Python 源文件的完整链路：

```
dna.exe (12.94 MB, 外层 Nuitka onefile 壳)
  └─ zstd 解压 .rsrc 中的 RT_RCDATA payload
       └─ 45.86 MB 自定义容器 → 43 个文件
            ├─ dna.exe (12.38 MB, 内层真程序体, Nuitka AOT 编译)
            ├─ python38.dll / python3.dll + .pyd 运行库
            └─ tools\ 下 Android 刷机工具 (magiskboot/payload/mkfs.erofs/...)
  └─ 从内层 exe 的 Nuitka 常量池提取 code object 元数据
       └─ 重建出可编译的 dna.py
```

**产出**：`E:\Neko_DNA\dna.py`（29 个函数，`python -m py_compile` 通过）。

---

## 2. 分阶段证据

### 2.1 Triage

| 项 | 值 |
|---|---|
| 文件 | `E:\DNA_WIN_230526\dna.exe` |
| 大小 | 12,941,824 字节 |
| MD5 | `338F38DB33F7CDBB81FC2BC9D0A1938E` |
| SHA256 | `DC4D7DE41BB13EC2EDB84015B2B1E1877F431155337216462DA6251EFB9B1801` |
| 格式 | PE64 (machine 0x8664), 12 节, MinGW-W64 GCC 11.3.0 |
| 入口 | RVA 0x1125 |

### 2.2 打包器判定：Nuitka onefile（非 PyInstaller）

决定性证据（见 `bootloader_analysis.md`）：

1. **独占字符串**：`.rdata` 0x1CCBC = `NUITKA_ONEFILE_PARENT`，
   0x1CD18 = `%TEMP%\onefile_%PID%_%TIME%` —— Nuitka onefile 独有。
2. **反汇编魔数校验**：bootloader 主函数 0x140010B00–0x140011130，
   0x14010F86–0x14010FB7 逐字节比较 `KAY`(`0x4B 0x41 0x59`)，
   随后 `lea rcx,[rax+3]` 从 payload+3 起按 zstd 解压。
3. **排除 PyInstaller**：标准 cookie `MEI\x0c\x0b\x0a\x0b\x0e` 全文件零命中；
   `PYZ\0`/`PYZ0`/`PYZB`、`pyi-`、`pyimod` 均为 0 或压缩数据中的偶然字节。

### 2.3 解包 onefile payload

- payload 位于 `.rsrc` RT_RCDATA，文件偏移 `0x32758`，大小 `0xC24D48`。
- 结构：**3 字节前缀 `KAY` + zstd frame**（zstd magic `28 B5 2F FD` 在 offset 3，
  之前从 offset 4 解压失败是因为丢了 magic 首字节 0x28）。
- 用 `zstandard 0.25.0` 从 `p[3:]` 解压得 **45,862,465 字节**。
- 容器格式：`UTF-16LE 文件名 + 00 00 + uint64-LE 长度 + 数据`，切出 43 个条目：
  - `dna.exe` 12,383,232 B（内层程序体）
  - `python38.dll` 4,211,376 B、`python3.dll`、各类 `.pyd`
  - `tools\`：magiskboot / e2fsdroid / mkfs.erofs / extract.erofs / payload /
    mke2fs / resize2fs / img2simg / simg2img / brotli / busybox / lpmake / cpio + cygwin DLL
  - zstandard 的 `_cffi.pyd` / `backend_c.pyd`

### 2.4 内层 exe 分析：Nuitka AOT

- 内层 `extracted\000_dna.exe`：PE64，无符号表（PointerToSymbolTable=0），`.text` 6.8 MB。
- 含 `Nuitka`/`__nuitka__`/`__compiled__` 标记，`python38.dll` 依赖。
- **没有内嵌 pyc / CArchive / PYZ** —— Python 源码已被 AOT 编译成 C 再编译成机器码，
  不能用 uncompyle6/pycdc 直接反编译。

### 2.5 源码重建的关键：Nuitka 常量池

Nuitka AOT 会把以下内容以**明文**形式保留在二进制常量池（文件偏移 `0xB30000–0xB3E000`，属 `.rsrc` 段），
这是能重建源码的根本原因：

| 保留的信息 | 编码 | 例子 |
|---|---|---|
| code object 名 | `u` + 字符串 + `\0` | `dna.py` / `<module>` / `<listcomp>` |
| 变量名表 | `T` + u32 n + n×(`a`+name+`\0`) | `T\x03...ainfo\0agetch\0achar\0` → `(info, getch, char)` |
| 字符串常量 | `u` + UTF-8 + `\0` | 中文菜单、命令模板、正则、URL |
| 标识符/属性名 | `a` + ASCII + `\0` | `requests` / `status_code` / `mkstemp` |

提取到的关键信息：

- **code object 函数**（20 个，含 varnames）：
  `check_version(timeout)`, `log(msg,log_file,file)`, `dir_size(path,dsize,size)`,
  `find_file(path,rule,finds,...)`, `make_super(flag,group_size,infile,argvs,...)`,
  `unpack_super(infile,outdir,flag,partitions)`, `unpack_img(infile,flag,part,file_type,transfer,distance)`,
  `unpack_dat(transfer,source,distance)`, `patch_vbmeta(infile,label)`,
  `patch_magisk(project,choice,infile,file,label)` 等。
- **14 项配置**（setup.json，键名+默认值原样）：
  `REPACK_EROFS_IMG=0`, `REPACK_SPARSE_IMG=1`, `REPACK_TO_RW=1`,
  `SUPER_SIZE=9126805504`, `GROUP_NAME=qti_dynamic_partitions`, `UTC=1230768000` 等。
- **全部命令模板**（原样，例）：
  ```
  lpmake --metadata-size 65536 --super-name super --device super:{}
  --partition {0}_a:none:1:{3}_a --image {0}_a={4} ...
  mke2fs -O ^has_journal,^metadata_csum,... -t ext4 -b {} -L {} ...
  e2fsdroid -e -T {0} -C {1} -S {2} -f {3} -a /{4} {5} || busybox rm -rf {5}
  mkfs.erofs -T{} -z{},{} --mount-point=/{} --fs-config-file={} ...
  magiskboot hexpatch {} 0000000000000000617662746F6F6C20 0000000200000000...
  extract.erofs -i {} -o {} -x
  brotli -{}jfo {} {}
  ```
- **全部中文菜单/提示**（原样）：如 `网络连接成功！！！`、`当前版本：20230526 作者已停止使用！！！`、
  `<1> 分解img  <2> 合成img`、`<1> 去除avb data加密` 等。
- **正则**：`[\w]*.new.dat.br$`、`[\w]*.new.dat$`、`[\w]*.img$`、`^fstab.*?`、`avb.*?,` 等。
- **依赖模块**：requests / re / os / sys / json / glob / math / codecs / shutil /
  tempfile / blockimgdiff / sparse_img / imgextractor / lpunpack / zstandard。

---

## 3. 还原程度说明（诚实标注）

| 部分 | 还原程度 |
|---|---|
| 函数名、变量名 | 精确（Nuitka code object 元数据原样保留） |
| 字符串常量、命令模板、菜单、配置键和默认值 | 精确（明文原样提取） |
| 模块依赖、第三方库 | 精确 |
| 函数内部的控制流分支与语句顺序 | 依据菜单交互逻辑与常量组合**重建**（等价实现） |
| 工程目录约定与前置逻辑 | 精确（来自运行现场 `DNA_*` 目录实测，见 §3.6） |
| 逐字节原始源码 | **无法还原** —— Nuitka AOT 把 Python 编译成 C/机器码，不存在原始 .py 或 .pyc |

也就是说：`dna.py` 是**功能等价、可编译、结构忠实**的重建版本，但不是原作者逐字节的原始文件。
对于 Nuitka 编译的程序，这已是能得到的最大还原度（除非拿到作者未公开的源码仓库；
作者 Gitee 仅有 `tao1996/dna_version` 版本号仓库，源码未开源）。

---

## 3.6 运行现场证据：工程目录约定（关键修正）

`E:\DNA_WIN_230526\` 下留有原程序真实运行过的工程目录，这是比静态常量更硬的证据：

```
E:\DNA_WIN_230526\
├─ dna.exe
├─ local\set\setup.json        ← 全局配置（注意：不是工程根目录）
├─ pstore\                     ← pstore/ramoops 数据
└─ DNA_<工程名>\               ← 每个工程一个目录，如 DNA_1 / DNA_beryl / DNA_camellia / DNA_cannon
   ├─ 001_DNA\                 ← 待处理的输入镜像（分解的源 / 合成的源）
   │     DNA_beryl: super.img
   │     DNA_camellia: boot.img, fstab.emmc, fstab.mt6833
   ├─ 002_DNA\                 ← 输出镜像（合成结果 / 分解产出的 img）
   │     DNA_beryl: system.img / vendor.img / product.img / ...
   ├─ 003_DNA\                 ← 分解出的文件系统（运行时填充）
   ├─ config\                  ← *_fs_config / *_file_contexts / *_info
   └─ <分区名>\                ← 分解出的分区文件系统树（system/ vendor/ ...）
```

**关键结论**：程序是**工程驱动**的——必须先新建/选择工程（`DNA_<name>`），
"分解img/合成img"等操作都在当前工程的子目录间流转，**不能脱离工程直接分解**。
这修正了初版源码的一个错误假设（曾把 001/002/003_DNA 当成独立全局目录、
且允许无工程直接分解 img）。

`local\set\setup.json` 实测内容（14 个键，与常量池提取的 keymap 完全吻合）：
```json
{"REPACK_EROFS_IMG":"1","REPACK_TO_RW":"1","RESIZE_IMG":"0",
 "REPACK_EROFS_FORM":"1","REPACK_EROFS_LEVEL":"8","REPACK_SPARSE_IMG":"0",
 "REPACK_BR_LEVEL":"3","SUPER_SIZE":"9126805504",
 "GROUP_NAME":"qti_dynamic_partitions","SUPER_SPARSE":"1",
 "UTC":"1230768000","UNPACK_SPLIT_DAT":"15","REPACK_AUTO_SIZE":"0","DEL_IMAGE":"0"}
```

据此已修正 `dna.py`：新增 `CURRENT_PROJECT` / `make_project()` / `menu_project()` /
`need_project()`，所有操作前强制校验工程，路径随工程动态切换。

**动态验证（pywinpty 抓屏实证，见 `probe_session_*.txt`）**：原程序启动第一屏即工程列表页：
```
> 工程列表：
  <0> 新建工程
  <1> DNA_1   <2> DNA_beryl   <3> DNA_camellia   <4> DNA_cannon
------------------------------------------------
  [55] 解压   [66] 删除   [77] 设置   [88] 退出
------------------------------------------------
> 请选择:
```
选 `<0>` → 提示 `> 请输入工程名(不能有空格、特殊符号): DNA_`（注意用户只需输名字，
程序自动拼 `DNA_` 前缀）→ 输入后进入功能页 `> 当前工程: DNA_probe123`，功能页提示语
是 `> 请输入：`。这彻底坐实了"必须先建/选工程才能分解 img"。重建 exe 的第一屏与之逐字一致。

完整动态探测见 `dynamic_flow.md`（agent-4）：新建工程只建 `001/002/003_DNA` 三个子目录；
主菜单 `<0>` 进插件页 `[55]安装 [66]删除 [88]退出`；版本检查走 raw.giteeusercontent.com，
不通时等约 15s 超时。分解 img 下级 `> 选择提取方式` 因 getch+cls 时序未稳定抓到，
按静态字符串还原，报告中已逐项标注动态/静态来源。

## 3.7 「无法分解」问题修复（用户实测反馈 → 已跑通）

用户反馈重建版"无法分解"。直接调用分解函数诊断，定位到三个真实根因并修复：

1. **命令行工具缺位**：`extract.erofs`/`magiskboot`/`payload`/`lpmake` 等 18 个工具原本在解包的
   `extracted/` 里带编号文件名（`032_tools_extract.erofs.exe` 等），不在 PATH。
   → 用 `setup_tools.py` 还原成正常文件名到 `tools/`，`dna.py` 启动时把 `tools/` 加入 PATH；
   PyInstaller 用 `--add-data "tools;tools"` 把工具打进 exe（运行时释放到 `_MEI*` 目录）。
2. **gettype 判断错误**：现场真实镜像头部是大段 0 填充（magic 探测失败），被误判。
   → 改为：sparse magic → ext4(1080) → erofs magic，都失败则按配置 `REPACK_EROFS_IMG` 默认判定。
3. **路径 bug**：`unpack_img` 打印把输出目录拼成 `003_DNA.img`。→ 修正。

**端到端验证（打包后的 exe，pywinpty 驱动）**：
用现场真镜像 `system_dlkm.img`（7.7MB，erofs）放入 `DNA_real\001_DNA`，
驱动 exe：选工程 → `<1>分解img` → `是否分解: system_dlkm.img [1/0]` 回 1 →
`extract.erofs -i ... -o 003_DNA -x` 执行 → **解出 92 个文件**（含 config/fs_config、
system_dlkm/etc/build.prop、lib/modules/*.ko），落盘正确。输出结构 `003_DNA/config/` +
`003_DNA/<分区>/`，与现场 `DNA_beryl` 一致。

**仍有的诚实限制**：ext4 镜像分解依赖 `imgextractor` Python 模块，该模块是 Nuitka 编进原 exe 的，
常量池只保留了类名/API（`imgextractor.Extractor().extract()`），没有源码。重建版对 ext4 会在
`imgextractor.py` 缺失时给出明确提示，不假装成功；erofs/sparse(经 simg2img)/super(lpunpack) 走工具链可用。

## 3.12 全页面 raw 逐字节对齐（用户反复指出 UI → 一次性查净）

用户指出设置页还有空行差异，并质疑为何不主动检查。改用 `raw_diff_all.py` 对 6 个页面
**一次性 raw 逐字节对比**（保留 ANSI + 空行，从页面起始标志截取），又查出 4 处此前
被过滤脚本（`if not ls: continue`）掩盖的差异：

| 页面 | 差异 | 修正 |
|---|---|---|
| 设置页 | 每项间缺空行；`<00> 返回菜单` 后缺一条 `----------` 分隔线 | 补 14 个空行 + 末尾分隔线 |
| 其他功能 | 每项间缺空行；底部分隔线被我上轮误改成 23 个 `-`（应 55 个） | 补空行、分隔线改回 55 `-` |
| 合成super | 每项间缺空行；菜单项应 4 空格前缀 | 补空行、改 4 空格 |
| 插件页 | 标题后/`<0>` 后缺空行；多了一条分隔线 | 补空行、删多余分隔线 |

最终 `raw_diff_all.py`：工程列表/功能页/设置页/其他功能/合成super/插件页
**6/6 页面 raw 逐字节一致**。教训固化：UI 对比必须用 raw（不过滤 ANSI/空行），
此前用 `clean()` 过滤版反复误判"一致"，是被用户逐个指出才暴露。

## 3.11 功能页空行（用户实测 → raw 字节级对齐）

用户贴出原版功能页，指出每项菜单间有空行而重建版没有。抓 raw 字节确认：原版菜单字符串
常量自带结尾 `\n`（如 `\x1b[0;31m  <1>...\x1b[0m\n`），`print()` 再加一个 → 每项后空行。
注意 `<00> 返回主页` 行后**没有**空行（直接跟分隔线）。修正后 raw 对比：重建版功能页
18 行与原文逐行一致（空行位置、颜色码、分隔线全同）。此前 `ui_diff_clean.py` 的 `clean()`
过滤了空行 `if not ls: continue`，导致误判"一致"——教训：UI 对比不能过滤空行/ANSI。

## 3.10 换行 / 颜色 / 空工程名（用户实测 → raw 字节级对齐）

用户指出工程列表页三点差异：①重建版出现空白 `DNA_` 项；②缺空行；③颜色不同。
用 `raw_screen.py` 抓**原始 ANSI 字节**对比（不做过滤），从常量池提取到原版的完整配色方案：

**颜色方案**（功能页每行一个颜色，原样来自常量池 0xB3B451–0xB3B5A4）：
```
<1>分解img <2>合成img       \033[0;31m (红)
<3>分解bin <4>合成super     \033[0;32m (绿)
<5>分解dat <6>合成dat       \033[0;33m (黄)
<7>分解br  <8>合成br        \033[0;34m (蓝)
<9>其他功能 <0>插件功能      \033[0;35m (紫)
<00>返回主页 <88>退出工具    \033[0;31m (红)
工程列表标题 / [55]行 / 插件列表标题 / [55]安装行   \033[0;33m (黄)
```
**换行**：原版每个工程项后有一个空行（`print()` 空行），`<0> 新建工程` 前后也各一个。
**空工程名**：工程列表 glob 过滤掉空名 `DNA_`（避免显示 `DNA_` 空项）。

修正后 raw 字节对比：工程列表页 17 行与原文逐字节一致（颜色码 `0;33m`、空行、顺序全同）。

## 3.9 UI 逐页对齐（用户问"和原版还差哪些 UI"→ 已逐字对比修正）

用 pywinpty 对原版与重建版做逐页抓屏 diff（`ui_diff_clean.py`，每页独立启动避免按键错位），
发现并修正以下 UI 差异，最终 6 个页面全部文本一致：

| 页面 | 原版 vs 重建版差异 | 修正 |
|---|---|---|
| 功能页 | 我多加了标题/版本/`====`；分隔线应为 37 个 `-`；当前工程显示应为 `DNA_1` 全名 | 去掉多余标题，分隔线改 37 `-`，显示完整工程名 |
| 其他功能子菜单 | 缺 `> 当前工程: DNA_1` 顶行；提示应为 `> 请输入：` | 已补 |
| 合成super | 缺 `>> 注意：请将需要打包的img放入：<path>\`；多了 `<0> 返回上级`；提示语 | 已补注意行、去掉返回项、路径改为 `003_DNA\` |
| 插件页(主菜单选0) | 原文案 `> 插件列表：` / `<0> 返回上级` / `[55] 安装  [66] 删除  [88] 退出` | 我之前误删了 `0`→插件页绑定，已恢复并按原版文案重写 |
| 设置页 | 缺 `> 当前工具设置：` 标题；`<13>/<14>` 数值前少一个空格 | 已补 |
| 工程列表页 | `<0> 新建工程` 应在列表最前 | 已调整顺序 |

另发现 `os.system("title ...")` 的 OSC 序列会与紧随的 print 输出在 pywinpty 抓屏中时序错乱，
把 `> 当前工程` 行吞进噪声——把 title/mode 设置移到程序启动时执行一次后消失（实际运行本无问题）。

结论：主要 UI 页面现已与原版逐字一致（`ui_diff_clean.txt` 中 6/6 页判定"—致"）。
仍未逐字验证的深入页面：分解img 的选择提取方式下级、各合成动作的输入提示、
插件安装/删除的确认流程——这些因 getch+cls 时序或写盘操作未动态抓通，按常量字符串还原。

## 3.8 boot.img 分解支持（用户实测反馈 → 已跑通）

用户指出不支持分解 boot.img。根因：`gettype()` 没识别 Android boot 镜像的 `ANDROID!` magic，
把它当普通 ext4/erofs 处理。boot.img 结构完全不同，必须用 magiskboot 拆。

修复：`gettype()` 增加 `ANDROID!` magic 检测（文件名含 boot / init_boot / recovery 也识别）；
`unpack_img()` 增加 boot 分支，按常量池原样链路实现 `_unpack_boot()`：
```
magiskboot unpack -h <boot.img>              → kernel / ramdisk.cpio / dtb / header
magiskboot decompress ramdisk.cpio.<ext> ramdisk.cpio   （若压缩）
cpio -i -d -F ../ramdisk.cpio                → ramdisk/ 目录树
```

**验证（现场真 boot.img，DNA_camellia\001_DNA\boot.img，50MB，header v2）**：
```
gettype = boot
magiskboot unpack -h → HEADER_VER[2] KERNEL_FMT[gzip] RAMDISK_FMT[gzip]
产物: boot/kernel(13MB) + boot/ramdisk.cpio(36MB) + boot/dtb + boot/header
      + boot/ramdisk/ 完整目录树（init.rc / fstab.emmc / first_stage_ramdisk/ ...）
```
彻底支持。现在 gettype 支持：boot(ANDROID!) / super(按名) / sparse / ext4 / erofs。

**关于「请输入镜像名，以英文逗号隔开」的归属（已澄清）**：该提示在常量池中紧跟
`payload -l/-o/-p`，属于 payload.bin 分解（分解bin）专用。分解img 扫描工程 `001_DNA`
下的 `*.img` 逐个处理，不问镜像名。曾一度把它误套给分解img（源于把用户贴出的重建版
输出误认作原版输出），现已改回：只有分解bin 用该提示。教训：区分"原版实测"与"重建版
输出"再下结论；常量池物理排列顺序仅供参考，提示归属以运行实证为准。

---

## 3.5 反汇编交叉验证（独立验证，见 `disasm_findings.md`）

对内层 exe 做了 capstone 反汇编，独立印证了上述方法：

- **函数边界**：`.pdata`（RAW `0x6A6000`, size `0xBC00`, 每项 `<III begin,end,unwind>`）
  是完整 RUNTIME_FUNCTION 表，解出 **3910 个函数边界**。
- **常量引用方式（关键）**：全 `.text` 扫描 `lea→.rsrc` = 0 次、`movabs→常量池` = 0 次、
  指向关键字符串 VA 的 8 字节指针 = 0 个、`.reloc` 指向常量池 = 0 项。
  `lea [rip]` 目标段直方图：`.rdata 5870 / .text 1247 / .data 219 / .bss 134 / .rsrc 0`。
  证实业务字符串是 Nuitka marshal 常量 blob，运行时解包成 PyObject，代码中不存在指向
  字符串的静态地址引用 —— 这解释了为何静态 xref 追踪不到，也说明常量池提取是唯一可行的源码重建路径。
- **常量确有两份**：如 title 在 `0xB3BD9C` 与 `0xB3EA33`，第二份带完整 `T`/`l` 容器前缀，
  是运行时解包用的正式常量表。
- **AOT 确认**：Python 3.9 `marshal.loads` 尝试从常量区还原 `co_filename='dna.py'` 的
  code object 全部失败 —— 源码确已被编译成机器码，无原始 .py/.pyc。
- **main/菜单函数地址（基于引用密度的判断，非硬绑定）**：main 候选
  `0x5CB0B0`–`0x5D09B6`（164 refs）或 `0x5DDE70`–`0x5FB872`；菜单辅助候选
  `0x602410`–`0x60253C`（反汇编中可见 `lea r9,[rip]+cmp+je` 常量对象分派结构）。
- **无法静态确认**：字符串→函数的精确 xref 因 blob 解包机制而断；`input()`/`os.system()`
  经 `python38.dll` 间接调用且 IAT 无符号，圈不到具体指令。彻底坐实需动态下断点或 hook。

这与 §3 的还原程度标注一致：**常量/菜单/命令/配置/函数签名是精确提取，函数内部控制流是按菜单逻辑重建**。

---

## 4. 产出文件清单

全部位于 `E:\Neko_DNA\`：

**核心交付**
- `dna.py` —— 重建的可编译 Python 源码（29 函数）

**解包产物**
- `payload_decompressed.bin` —— 45.86 MB 解压容器
- `extracted\000_dna.exe` —— 内层程序体
- `extracted\` —— 43 个文件（运行库 + tools）
- `onefile_extracted.bin` —— bootloader agent 的解压副本

**分析报告**
- `REVERSE_REPORT.md` —— 本报告
- `bootloader_analysis.md` —— bootloader 逆向（agent-1）
- `payload_analysis.md` —— zstd 解包分析（agent-2）

**提取数据**
- `all_app_strings.txt` —— 1395 条应用字符串（含中文）
- `business_full.txt` / `constpool_full.txt` —— 常量池字符串
- `groups.txt` —— 按函数分组的常量
- `pe_imports.txt` / `strings_keyword.txt` —— 导入表与字符串
- `bootloader_disasm.txt` —— bootloader 反汇编

**分析脚本**（可复现）
- `parse_resources.py` / `dump_decompressed.py` / `analyze_container.py`（解包链）
- `parse_nuitka_consts.py` / `extract_codeobjects.py` / `map_codeobjects.py` /
  `group_by_function.py` / `extract_all_strings.py` / `get_full_strings.py`（常量提取）
- `rebuild_skeleton.py`（骨架生成）
