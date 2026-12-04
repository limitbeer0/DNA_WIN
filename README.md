# DNA-ROM-TOOLS (逆向重建源码)

> **本仓库不是原作者发布的源码。**
> 这里的 Python 源码是从原作者发布的 Windows 可执行程序 **`dna.exe`** 逆向重建而来。

---

## 源码来源

| 项 | 说明 |
|---|---|
| **原始程序** | `dna.exe`（DNA-ROM-TOOLS） |
| **原作者** | **tao1996**（QQ: 903501507） |
| **原程序版本** | `20230526` |
| **原程序内嵌标识** | `title   DNA-ROM-TOOLS  by: tao1996  QQ: 903501507` |
| **原程序更新地址** | `https://gitee.com/tao1996/dna_version/raw/master/dna_version.txt`（作者已停止维护） |
| **原始样本 SHA256** | `DC4D7DE41BB13EC2EDB84015B2B1E1877F431155337216462DA6251EFB9B1801` |
| **原始样本大小** | 12,941,824 字节 |

原作者**从未公开过 Python 源码**（其 Gitee 仅有 `tao1996/dna_version` 版本号仓库）。
本仓库的源码是通过逆向工程从编译产物还原出来的，**版权归原作者 tao1996 所有**。

---

## 原程序的打包方式

`dna.exe` 是 **Nuitka onefile** 模式编译（**不是** PyInstaller）：

```
dna.exe (12.94 MB, Nuitka onefile 壳)
  └─ .rsrc 段 RT_RCDATA 中的 zstd 压缩载荷（3 字节前缀 "KAY" + zstd frame）
       └─ 解压得 45.86 MB 自定义容器 → 43 个文件
            ├─ dna.exe (12.38 MB, 真正的程序体, Nuitka AOT 编译)
            ├─ python38.dll + 各 .pyd 运行库（Python 3.8）
            └─ tools\ 下 Android 刷机工具（magiskboot / payload / mkfs.erofs /
                extract.erofs / mke2fs / e2fsdroid / resize2fs / img2simg /
                simg2img / brotli / busybox / lpmake / cpio + cygwin DLL）
```

内层 `dna.exe` 是 Nuitka 把单个 Python 源文件 `dna.py` **AOT 编译成 C 再编译成机器码**，
没有内嵌 `.pyc` / CArchive / PYZ —— 所以**不能用 uncompyle6 / pycdc 直接反编译**。

---

## 还原方法

关键突破口：Nuitka AOT 会把 **code object 元数据以明文保留在二进制常量池**中
（文件偏移 `0xB30000–0xB3F000`，位于 `.rsrc` 段），包括：

| 保留的信息 | 编码格式 | 例子 |
|---|---|---|
| code object 名 | `u` + 字符串 + `\0` | `dna.py` / `<module>` / `<listcomp>` |
| 变量名表（co_varnames） | `T` + u32 n + n×(`a`+name+`\0`) | `T\x03...ainfo\0agetch\0achar\0` → `(info, getch, char)` |
| 字符串常量 | `u` + UTF-8 + `\0` | 中文菜单、命令模板、正则、URL |
| 标识符/属性名 | `a` + ASCII + `\0` | `requests` / `status_code` / `mkstemp` |

从中提取出：全部函数名与局部变量名、14 项配置键与默认值、全部命令模板、
全部中文菜单文案、全部正则、依赖模块清单。

配套的动态验证：用 `pywinpty` 驱动原程序抓屏（raw 字节，保留 ANSI 与空行），
逐页与重建版做**逐字节对比**，确保 UI（含 ANSI 配色、空行位置）一致。

---

## 还原程度（诚实标注）

| 部分 | 还原程度 |
|---|---|
| 函数名、变量名 | **精确**（Nuitka code object 元数据原样保留） |
| 字符串常量、命令模板、菜单文案、配置键与默认值 | **精确**（明文原样提取） |
| 模块依赖、第三方库 | **精确** |
| UI 布局（含 ANSI 配色 `0;31m`~`0;35m`、空行位置、分隔线） | **精确**（raw 字节级对比 6/6 页面一致） |
| 工程目录约定与前置逻辑（`001_DNA`/`002_DNA`/`003_DNA`） | **精确**（来自原程序运行现场实测） |
| 函数内部的控制流分支与语句顺序 | **重建**（依据菜单交互逻辑与常量组合，等价实现） |
| 逐字节原始源码 | **无法还原**（Nuitka AOT 编译成机器码，不存在原始 .py/.pyc） |

**结论**：本仓库的 `dna.py` 是**功能等价、可编译、结构忠实**的重建版本，
但不是原作者逐字节的原始文件。对 Nuitka 编译的程序，这是静态+动态手段能达到的最大还原度。

---

## 依赖的第三方 Python 模块（未包含在本仓库）

原程序把以下模块也 AOT 编进了 exe，本仓库无法提供其源码（常量池仅保留类名/API）：

| 模块 | 用途 | 用到的 API |
|---|---|---|
| `imgextractor` | ext4 镜像分解 | `imgextractor.Extractor().extract(img, outdir)` |
| `lpunpack` | super.img 分解 | `lpunpack.LpUnpack` |
| `blockimgdiff` | .dat 差分合成 | `blockimgdiff.BlockImageDiff(...).Compute()` |
| `sparse_img` | sparse 镜像处理 | `sparse_img.SparseImage` |
| `zstandard` | zstd 压缩 | `zstandard` |
| `requests` | 版本检查联网 | `requests.get(url, timeout=...)` |

**影响**：ext4 镜像分解依赖 `imgextractor`，缺失时会明确提示而非假装成功。
erofs / sparse / super / boot 走命令行工具链，可正常工作。

---

## 运行依赖

`tools/` 目录已包含在原程序内嵌的全部命令行工具（18 个文件，约 19.6 MB）：

```
magiskboot.exe   payload.exe      mkfs.erofs.exe   extract.erofs.exe
mke2fs.exe       e2fsdroid.exe    resize2fs.exe    img2simg.exe
simg2img.exe     brotli.exe       busybox.exe      lpmake.exe
cpio.exe
+ cygwin 运行库：cygwin1.dll / cygiconv-2.dll / cygintl-8.dll /
                 cyguuid-1.dll / cyggcc_s-seh-1.dll
```

> 这些工具版权归各自作者（Magisk / AOSP / erofs-utils / e2fsprogs / brotli /
> busybox / Cygwin），仅为保证本源码可独立运行与自动构建而随仓库分发。

运行环境：**Python 3.8**（原程序版本），Windows。

```bash
python dna.py
```

程序启动时会自动把 `tools/` 加入 `PATH`，无需手动配置。

### 自动构建

仓库内置 GitHub Actions 工作流（`.github/workflows/build.yml`），
推送 tag 或在 Actions 页面手动触发即可产出 Windows 可执行文件（PyInstaller onefile，
`tools/` 一并打包），产物在 workflow 的 Artifacts 中下载。

本地构建：

```bash
pip install pyinstaller
pyinstaller --onefile --console --name dna --add-data "tools;tools" dna.py
```

---

## 程序功能

DNA-ROM-TOOLS 是 Android ROM 镜像打包/解包工具箱，工程驱动：

```
DNA_<工程名>\
├─ 001_DNA\   待处理的输入镜像（分解源 / 合成源）
├─ 002_DNA\   输出镜像（合成结果 / 分解产出的 img）
├─ 003_DNA\   分解出的文件系统 / 工作目录
├─ config\    *_fs_config / *_file_contexts / *_info
└─ <分区名>\  分解出的分区文件系统树
```

支持：
- 分解/合成 img（ext4 / erofs / sparse）
- 分解/合成 super（lpmake，A/AB/VAB 三种分区方案）
- 分解/合成 dat、br
- 分解 boot.img（magiskboot）
- 去除 avb / vbmeta 验证、修补 magisk
- 插件机制

---

## 免责声明

- 本仓库内容**仅供学习逆向工程与 Nuitka 编译产物分析技术**使用。
- 源码版权归原作者 **tao1996** 所有。若原作者要求，请立即删除本仓库内容。
- **不包含**原程序二进制 `dna.exe` 与任何解包产物。
- `tools/` 下的第三方命令行工具版权归各自作者（Magisk / AOSP / erofs-utils /
  e2fsprogs / brotli / busybox / Cygwin），仅为保证源码可独立运行与自动构建而分发。
- 使用本源码刷机造成的任何设备损坏、数据丢失，由使用者自行承担。
- 请遵守当地法律法规，仅对自己拥有合法权限的设备使用。

---

## 致谢

- **原作者 tao1996** — DNA-ROM-TOOLS 的设计与实现
- 原程序内嵌的第三方工具作者 — Magisk (magiskboot)、AOSP (lpmake/payload)、
  erofs-utils、e2fsprogs、brotli、busybox、cygwin 等
