# -*- coding: utf-8 -*-
"""
DNA-ROM-TOOLS  by: tao1996  QQ: 903501507
版本: 20230526

从 dna.exe (Nuitka onefile / Python 3.8 AOT 编译) 逆向重建。

说明:
  - 原程序是 Nuitka 把单个 Python 源文件 dna.py AOT 编译成 C 再编译成机器码，
    没有内嵌 .pyc，无法用 uncompyle6/pycdc 直接反编译。
  - 本文件依据 Nuitka 保留在二进制常量池中的 code-object 元数据重建：
      * 全部函数名 / 局部变量名 (co_varnames)
      * 全部字符串常量 (中文菜单、命令模板、正则、路径、配置项)
      * 模块依赖 (requests / re / os / sys / json / glob / shutil / math / codecs /
                  tempfile / blockimgdiff / sparse_img / imgextractor / lpunpack ...)
  - 命令模板、菜单文案、配置键与默认值均为原样提取；控制流按菜单交互逻辑重建。
  - 依赖的原厂二进制工具位于 tools\\ 目录
    (magiskboot / payload / mkfs.erofs / extract.erofs / mke2fs / e2fsdroid /
     resize2fs / img2simg / simg2img / brotli / busybox / lpmake / cpio ...)。

运行: python dna.py   (需 Python 3.8，且 tools 目录在 PATH 中)
"""

import os
import re
import sys
import json
import glob
import math
import time
import codecs
import shutil
import tempfile

try:
    import requests
except ImportError:
    requests = None

# 原程序打包的第三方 Python 模块 (从常量池确认)
try:
    import blockimgdiff      # blockimgdiff.Compute / BlockImageDiff
except ImportError:
    blockimgdiff = None
try:
    import sparse_img        # sparse_img.SparseImage
except ImportError:
    sparse_img = None
try:
    import imgextractor      # imgextractor.Extractor
except ImportError:
    imgextractor = None
try:
    import lpunpack          # lpunpack.LpUnpack
except ImportError:
    lpunpack = None
try:
    import zstandard as zstd
except ImportError:
    zstd = None

# ---------------------------------------------------------------------------
# 全局路径 / 环境
# ---------------------------------------------------------------------------
# 实测的程序运行现场 (E:\DNA_WIN_230526\) 揭示了工程目录约定：
#   DNA_<工程名>\001_DNA\   待处理的输入镜像 (分解的源 / 合成的源)
#   DNA_<工程名>\002_DNA\   输出镜像 (合成结果 / 分解产出的 img)
#   DNA_<工程名>\003_DNA\   分解出的文件系统目录
#   DNA_<工程名>\config\    *_fs_config / *_file_contexts / *_info
#   DNA_<工程名>\<分区名>\  分解出的分区文件系统 (system/ vendor/ ...)
#   local\set\setup.json    全局配置 (注意不是工程根目录)
#
# 常量池中的 DNA_DIR / DNA_OUT / DNA_PRO / DNA_CON / DNA_SUP / DNA_TMP 是
# "当前工程下各子目录"的运行时变量，随所选工程动态指向。
LOCALDIR = os.getcwd()
# 把随程序解出的 tools 目录加入 PATH（magiskboot/extract.erofs/payload 等）
TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools")
if os.path.isdir(TOOLS_DIR) and TOOLS_DIR not in os.environ.get("PATH", ""):
    os.environ["PATH"] = TOOLS_DIR + os.pathsep + os.environ.get("PATH", "")
BIN_PATH = os.environ.get("PATH", "")

CURRENT_PROJECT = ""            # 当前工程名 (不含 DNA_ 前缀)
SETUP_JSON = os.path.join(LOCALDIR, "local", "set", "setup.json")

def _proj():
    """当前工程根目录 DNA_<name>。"""
    return os.path.join(LOCALDIR, "DNA_" + CURRENT_PROJECT)

# 各工作子目录（随当前工程变化）
def dna_dir():   return os.path.join(_proj(), "001_DNA")   # 输入镜像
def dna_out():   return os.path.join(_proj(), "002_DNA")   # 输出镜像
def dna_pro():   return os.path.join(_proj(), "003_DNA")   # 分解文件系统
def dna_con():   return os.path.join(_proj(), "config")    # 配置
def dna_sup():   return os.path.join(_proj(), "001_DNA")   # super 输入
def dna_tmp():   return os.path.join(_proj(), "003_DNA")   # 临时
def dna_cfg():   return os.path.join(LOCALDIR, "local", "set")

# 兼容旧代码里的引用
DNA_DIR = dna_dir(); DNA_OUT = dna_out(); DNA_PRO = dna_pro()
DNA_CON = dna_con(); DNA_SUP = dna_sup(); DNA_TMP = dna_tmp()

def refresh_paths():
    """切换工程后刷新全局路径。"""
    global DNA_DIR, DNA_OUT, DNA_PRO, DNA_CON, DNA_SUP, DNA_TMP
    DNA_DIR = dna_dir(); DNA_OUT = dna_out(); DNA_PRO = dna_pro()
    DNA_CON = dna_con(); DNA_SUP = dna_sup(); DNA_TMP = dna_tmp()

VERSION = "20230526"
UPDATE_URL = "https://gitee.com/tao1996/dna_version/raw/master/dna_version.txt"
BASE_URL = "https://gitee.com/"

# setup.json 默认配置 (键名与默认值均从常量池原样提取)
SETUP_DEFAULT = {
    "REPACK_EROFS_IMG": "0",     # 合成镜像类型[0:EXT4/1:EROFS]
    "REPACK_SPARSE_IMG": "1",    # 合成镜像格式[0:RAW/1:SPARSE]
    "REPACK_TO_RW": "1",         # 合成EXT4分区读写[0:RO/1:RW]
    "REPACK_AUTO_SIZE": "0",     # 合成EXT4[0:自动计算/1:原大小]
    "RESIZE_IMG": "0",           # 合成EXT4压缩分区空间[0:不压/1:压缩]
    "REPACK_EROFS_FORM": "0",    # 合成EROFS压缩算法[0:lz4/1:lz4hc]
    "REPACK_EROFS_LEVEL": "0",   # 合成EROFS压缩等级[0-9]
    "SUPER_SIZE": "9126805504",  # 合成SUPER分区大小
    "GROUP_NAME": "qti_dynamic_partitions",  # 合成SUPER分区簇名
    "SUPER_SPARSE": "1",         # 合成SUPER镜像格式[1:SPARSE/0:RAW]
    "REPACK_BR_LEVEL": "0",      # 合成BR压缩等级[0-9]
    "UTC": "1230768000",         # 自定义UTC时间戳
    "UNPACK_SPLIT_DAT": "0",     # 分段DAT支持个数[0-999]
    "DEL_IMAGE": "0",            # 分解完成删除IMG[1:删除/0:不删]
}

# ---------------------------------------------------------------------------
# 基础工具函数
# ---------------------------------------------------------------------------
def getch():
    """读单个按键 (原程序用 msvcrt；这里给出跨平台实现)。"""
    try:
        import msvcrt
        return msvcrt.getch().decode("utf-8", "ignore")
    except (ImportError, AttributeError):
        import termios, tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            return sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def PAUSE(msg="> 任意键继续"):
    print(msg)
    getch()


def cls():
    os.system("cls" if os.name == "nt" else "clear")


def log(msg, log_file="log.txt", file=None):
    """写日志 (co_varnames: msg, log_file, file)。"""
    line = str(msg)
    print(line)
    f = file
    own = False
    if f is None:
        f = open(log_file, "a", encoding="utf-8")
        own = True
    f.write(line + "\n")
    f.flush()
    if own:
        f.close()


def syscmd(cmd, silent=0):
    """执行命令；silent=1 时不打印命令本身。"""
    if not silent:
        print("> " + cmd)
    return os.system(cmd)


def dir_size(path):
    """返回目录字节数 (co_varnames: path, dsize, size)。"""
    dsize = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            if not os.path.islink(fp):
                try:
                    dsize += os.path.getsize(fp)
                except OSError:
                    pass
    return dsize


def find_file(path, rule, finds=None):
    """按 basename 正则匹配查找文件 (co_varnames: path, rule, finds, root, lists, files, file, find)。"""
    if finds is None:
        finds = []
    for root, dirs, files in os.walk(path):
        for file in files:
            find = os.path.basename(file)
            if re.search(rule, find):
                finds.append(os.path.join(root, file))
    return finds


def get_size(path):
    if os.path.isdir(path):
        return dir_size(path)
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


# ---------------------------------------------------------------------------
# fstab / 配置修改
# ---------------------------------------------------------------------------
def fspatch(path):
    """修改 fstab / build.prop:
       - 去除 avb / avb_keys / forceencrypt / encryptable / fileencryption
       (常量: ^fstab.*?, avb.*?, ',avb,', ',avb_keys=.*', 'forceencrypt=',
              'encryptable=', ',fileencryption=.*metadata_encryption')
    """
    print("> 开始修改：{}".format(path))
    with codecs.open(path, "r", encoding="utf-8") as f:
        details = f.read()
    details = re.sub(r"avb.*?,", ",avb,", details)
    details = re.sub(r",avb_keys=.*", "", details)
    details = details.replace("forceencrypt=", "")
    details = details.replace("encryptable=", "")
    details = re.sub(r",fileencryption=.*metadata_encryption", "", details)
    with codecs.open(path, "w", encoding="utf-8") as f:
        f.write(details)
    print("> 修改完成！")


# ---------------------------------------------------------------------------
# 合成 EXT4 / EROFS / SUPER
# ---------------------------------------------------------------------------
def make_ext4(source, distance, image_type="ext4", label="", info=None,
              fsconfig=None, contexts=None, new_source=None, infile=None,
              ramdisk_type=None):
    """合成 EXT4 镜像。命令模板原样提取自常量池。"""
    if info is None:
        info = SETUP_DEFAULT
    print("> 开始合成: {}.img <ext4>".format(distance))

    block_size = 4096
    mount_point = label or os.path.basename(source.rstrip("/\\"))
    size = get_size(source)
    blocks = int(math.ceil(size / block_size) * 1.2) + 1024
    inode_count = max(1024, sum(1 for _ in os.walk(source)) * 4)

    mke2fs_cmd = ("mke2fs -O ^has_journal,^metadata_csum,extent,huge_file,"
                  "^flex_bg,^64bit,uninit_bg,dir_nlink,extra_isize -t ext4 "
                  "-b {} -L {} -I 256 -M {} -N {} -m 0 -F {} {} || busybox rm -rf {}").format(
                      block_size, label, mount_point, inode_count, distance + ".img", distance + ".img")
    syscmd(mke2fs_cmd)

    e2fsdroid_cmd = ("e2fsdroid -e -T {0} -C {1} -S {2} -f {3} -a /{4} {5} "
                     "|| busybox rm -rf {5}").format(
                         "1230768000", fsconfig or (source + "_fs_config"),
                         contexts or (source + "_file_contexts"), source,
                         mount_point, distance + ".img")
    syscmd(e2fsdroid_cmd)

    if info.get("RESIZE_IMG", "0") == "1":
        syscmd("resize2fs -M {}".format(distance + ".img"))
    return distance + ".img"


def make_erofs(source, distance, image_type="erofs", label="", info=None,
               fsconfig=None, contexts=None, file_type=None):
    """合成 EROFS 镜像。"""
    if info is None:
        info = SETUP_DEFAULT
    print("> 开始合成: {}.img <erofs>".format(distance))
    form = "lz4hc" if info.get("REPACK_EROFS_FORM", "0") == "1" else "lz4"
    level = info.get("REPACK_EROFS_LEVEL", "0")
    mount_point = label or os.path.basename(source.rstrip("/\\"))
    cmd = ("mkfs.erofs -T{} -z{},{} --mount-point=/{} "
           "--fs-config-file={} --file-contexts={} {} {} || busybox rm -rf {}").format(
               info.get("UTC", "1230768000"), form, level, mount_point,
               fsconfig or (source + "_fs_config"), contexts or (source + "_file_contexts"),
               source, distance + ".img", distance + ".img")
    syscmd(cmd)
    if info.get("REPACK_SPARSE_IMG", "1") == "1":
        syscmd("img2simg {} {}.s".format(distance + ".img", distance))
    return distance + ".img"


def make_super(flag=None, group_size=None, infile=None, argvs=None, file=None,
               image=None, imga=None, img_sizea=None, imgb=None, img_sizeb=None):
    """合成 super.img (co_varnames 完整还原)。
       flag: 1=A分区 / 2=AB分区 / 3=VAB分区
    """
    if group_size is None:
        group_size = SETUP_DEFAULT["SUPER_SIZE"]
    group_name = SETUP_DEFAULT["GROUP_NAME"]
    cmd = "lpmake --metadata-size 65536 --super-name super --device super:{} ".format(group_size)

    if flag == 3:  # VAB
        cmd += "--partition {0}_a:none:1:{3}_a --image {0}_a={4} --partition {0}_b:none:{2}:{4}_b --image {0}_b={5} ".format(
            image, 0, 1, group_name, imga, imgb)
        cmd += "--metadata-slots 3 --group {0}_a:{1} --group {0}_b:{1} ".format(group_name, group_size)
        cmd += "--virtual-ab "
    elif flag == 2:  # AB
        cmd += "--partition {0}_a:none:{1}:{2}_a --image {0}_a={3} --partition {0}_b:none:0:{2}_b ".format(
            image, 1, group_name, imga)
        cmd += "--metadata-slots 2 --group {}:{} ".format(group_name, group_size)
    else:  # A only
        cmd += "--partition {}:none:{}:{} --image {}={} ".format(image, 1, group_name, image, imga)
        cmd += "--metadata-slots 2 --group {}:{} ".format(group_name, group_size)

    if SETUP_DEFAULT.get("SUPER_SPARSE", "1") == "1":
        cmd += "--sparse "
    cmd += "-F --output {}".format(os.path.join(DNA_OUT, "super.img"))
    syscmd(cmd)
    print("> 打包完成，文件位于：{}".format(DNA_OUT))
    return os.path.join(DNA_OUT, "super.img")


# ---------------------------------------------------------------------------
# 分解 SUPER / IMG / DAT / BR
# ---------------------------------------------------------------------------
def unpack_super(infile, outdir=None, flag=None, partitions=None):
    """用 lpunpack 分解 super.img。"""
    if outdir is None:
        outdir = DNA_TMP
    if not os.path.isdir(outdir):
        os.makedirs(outdir, exist_ok=True)
    cmd = "lpunpack {} {}".format(infile, outdir)
    syscmd(cmd)
    print("> 解包完成，文件位于：{}".format(outdir))


def unpack_img(infile, flag=None, part=None, file_type=None, transfer=None, distance=None):
    """分解 img: 支持 ext4 / erofs / sparse / super。distance 为输出目录。"""
    outdir = distance or DNA_PRO
    os.makedirs(outdir, exist_ok=True)
    print("> 开始分解: {} <{}>".format(os.path.basename(infile), file_type))
    if file_type == "boot":
        # boot.img: magiskboot unpack -h -> kernel/ramdisk.cpio/dtb；再解 ramdisk.cpio
        _unpack_boot(infile, outdir)
    elif file_type == "super":
        # super.img 用 lpunpack 分解成各分区 img，输出到 002_DNA
        syscmd("lpunpack {} {}".format(infile, outdir))
    elif file_type == "erofs":
        syscmd("extract.erofs -i {} -o {} -x".format(infile, outdir))
    elif file_type == "sparse":
        raw = infile + ".raw"
        syscmd("simg2img {} {}".format(infile, raw))
        _extract_img_fs(raw, outdir)
    else:  # ext4
        _extract_img_fs(infile, outdir)
    if SETUP_DEFAULT.get("DEL_IMAGE", "0") == "1" and os.path.isfile(infile):
        os.remove(infile)
    print("> 解包完成，文件位于：{}".format(outdir))


def _unpack_boot(infile, outdir):
    """分解 boot.img（常量池原样链路）：
         magiskboot unpack -h {}          -> kernel / ramdisk.cpio / dtb / header
         magiskboot decompress ramdisk.cpio.{} ramdisk.cpio
         cpio -i -d -F ../ramdisk.cpio    -> ramdisk/ 目录树
       产物留在 outdir。
    """
    work = os.path.join(outdir, os.path.splitext(os.path.basename(infile))[0])
    os.makedirs(work, exist_ok=True)
    cwd = os.getcwd()
    try:
        os.chdir(work)
        # magiskboot 在当前目录产出 kernel/ramdisk.cpio/dtb/header
        syscmd("magiskboot unpack -h {}".format(infile))
        # ramdisk.cpio 可能是压缩的（gz/bz2/xz/lz4/lzma），magiskboot 自动解压后为 ramdisk.cpio
        # 若存在带后缀的压缩 ramdisk，逐个 decompress
        for ext in ("gz", "bz2", "xz", "lz4", "lzma", "cpio"):
            cfile = "ramdisk.cpio." + ext
            if os.path.isfile(cfile):
                syscmd("magiskboot decompress {} ramdisk.cpio".format(cfile))
                break
        # 解 cpio 到 ramdisk/ 目录
        if os.path.isfile("ramdisk.cpio"):
            os.makedirs("ramdisk", exist_ok=True)
            os.chdir("ramdisk")
            syscmd("cpio -i -d -F ../ramdisk.cpio 2>&1")
            os.chdir(work)
        print("> boot 分解完成，文件位于：{}".format(work))
    finally:
        os.chdir(cwd)


def _extract_img_fs(img, outdir):
    """把 ext4/raw 镜像解成文件系统。优先用 Python 模块，回退到命令行。"""
    if imgextractor:
        try:
            imgextractor.Extractor().extract(img, outdir)
            return
        except Exception as e:
            print("> imgextractor 模块失败: {}".format(e))
    # 回退：解出官方 imgextractor.py（若用户放置）或用 busybox/debugfs
    local_mod = os.path.join(os.path.dirname(os.path.abspath(__file__)), "imgextractor.py")
    if os.path.isfile(local_mod):
        syscmd('python "{}" "{}"'.format(local_mod, img))
    else:
        print("> 未找到 imgextractor 模块/脚本，无法分解 ext4 文件系统")
        print("> 请将 imgextractor.py 放到程序目录，或用 extract.erofs 处理 erofs 镜像")


def unpack_dat(transfer, source, distance, split=0):
    """dat (block image diff / sdat2img)。"""
    print("> 开始合并: {}".format(source))
    syscmd("busybox cat {}.{} >> {}".format(source, transfer, distance))
    try:
        if blockimgdiff:
            bd = blockimgdiff.BlockImageDiff(transfer + ".transfer.list", distance, source)
            bd.Compute()
        else:
            syscmd("sdat2img {}.transfer.list {} {}".format(source, source, distance))
    except Exception:
        pass


def unpack_br(infile, outdir):
    """brotli 解压 .br。"""
    syscmd("brotli -df {} -o {}".format(infile, outdir))


def make_dat(source, distance, level=0, split=0):
    """合成 .new.dat (img2sdat)；常量: '> 开始转换: {}.new.dat' / '.new.dat'。"""
    print("> 开始转换: {}.new.dat".format(distance))
    cmd = "img2sdat {} {} {} {} {}".format(
        source, distance, split, level, os.path.join(DNA_OUT, distance))
    syscmd(cmd)
    return distance + ".new.dat"


def make_br(source, distance, level=0):
    """合成 .new.dat.br (brotli -{}jfo {})；常量: '> 开始转换: {}.new.dat.br' / '.br'。"""
    print("> 开始转换: {}.new.dat.br".format(distance))
    syscmd("brotli -{}jfo {} {}.br".format(level, source, distance))
    return distance + ".br"


def unpack_payload(infile, outdir, partitions=None):
    """payload.bin 提取 (payload -l / -o / -o -p)。"""
    syscmd("payload -l {}".format(infile))
    if partitions:
        syscmd("payload -o {} -p {} {}".format(outdir, ",".join(partitions), infile))
    else:
        syscmd("payload -o {} {}".format(outdir, infile))


# ---------------------------------------------------------------------------
# 主菜单各「分解」动作入口
#   —— 常量池顺序表明每个动作有各自的提示串，不能一刀切共用。
#      分解img: 扫描 001_DNA\*.img -> unpack_img
#      分解img: 扫描 001_DNA\*.img，逐个问「是否分解: {} [1/0]」，不问镜像名
#      分解bin: "> 请输入镜像名，以英文逗号隔开：" + "> 未检测到输入，开始全盘提取！！！"
#               + "> 开始提取: {}" + payload -l/-o/-p  → 只有 payload 分解问镜像名
#      分解dat: ".patch.dat" / sdat2img / unpack_dat
#      分解br : "brotli -df {} -o {}"
# ---------------------------------------------------------------------------
def do_unpack_img():
    """<1> 分解img：扫描工程 001_DNA 下的 *.img，不询问镜像名。
       「请输入镜像名，以英文逗号隔开」是分解bin(payload)专用，不用于此处。"""
    imgs = glob.glob(os.path.join(DNA_DIR, "*.img"))
    if not imgs:
        print("> 未发现：{}".format("*.img"))
        PAUSE()
        return
    for f in imgs:
        ans = input("> 是否分解: {} [1/0]: ".format(os.path.basename(f))).strip()
        if ans == "1":
            unpack_img(f, distance=DNA_PRO, file_type=gettype(f))


def gettype(f):
    """判断 img 类型。注意：现场真实镜像头部是大段 0 填充，magic 探测不可靠，
       所以按配置 REPACK_EROFS_IMG 优先判定（与合成端一致），super 按文件名识别。"""
    name = os.path.basename(f).lower()
    if "boot" in name or name in ("init_boot.img", "recovery.img"):
        return "boot"
    try:
        with open(f, "rb") as fp:
            head = fp.read(8192)
        # Android boot image magic
        if head[:8] == b"ANDROID!":
            return "boot"
        # Android sparse image magic
        if head[:4] == b"\x3a\xff\x26\xed":
            return "sparse"
        # 标准 ext4 superblock magic 在 1024+56 = 1080
        if len(head) > 1082 and head[1080:1082] == b"\x53\xef":
            return "ext4"
        # erofs magic
        if head[:4] in (b"\xa2\xe1\xf5\xe0", b"\xe0\xf5\xe1\xa2"):
            return "erofs"
    except Exception:
        pass
    # 现场镜像头部为 0 填充、magic 探测失败时，按配置默认（与合成端 REPACK_EROFS_IMG 一致）
    return "erofs" if SETUP_DEFAULT.get("REPACK_EROFS_IMG", "0") == "1" else "ext4"


def do_unpack_bin():
    """<3> 分解bin：payload.bin —— 唯一使用「请输入镜像名，以英文逗号隔开」的入口。"""
    infile = input("> 请输入镜像名，以英文逗号隔开：").strip()
    if not infile:
        print("> 未检测到输入，开始全盘提取！！！")
        targets = glob.glob(os.path.join(DNA_DIR, "*.bin"))
    else:
        targets = [os.path.join(DNA_DIR, x.strip()) for x in infile.split(",")]
    for t in targets:
        print("> 开始提取: {}".format(t))
        unpack_payload(t, DNA_OUT)


def do_unpack_dat():
    """<5> 分解dat：*.new.dat / .patch.dat -> sdat2img / blockimgdiff。"""
    dats = glob.glob(os.path.join(DNA_DIR, "*.new.dat"))
    if not dats:
        print("> 未发现：{}".format("*.new.dat"))
        PAUSE()
        return
    for d in dats:
        print("> 开始分解: {}".format(d))
        base = d[:-len(".new.dat")]
        unpack_dat(base, base, base + ".img",
                   int(SETUP_DEFAULT.get("UNPACK_SPLIT_DAT", "0") or 0))


def do_unpack_br():
    """<7> 分解br：*.br -> brotli -df。"""
    brs = glob.glob(os.path.join(DNA_DIR, "*.br"))
    if not brs:
        print("> 未发现：{}".format("*.br"))
        PAUSE()
        return
    for b in brs:
        print("> 开始分解: {}".format(b))
        unpack_br(b, os.path.join(DNA_OUT, os.path.basename(b)[:-3]))


# ---------------------------------------------------------------------------
# boot / vbmeta / magisk 修补
# ---------------------------------------------------------------------------
def patch_vbmeta(infile, label=None):
    """magiskboot hexpatch 去除 avb 校验 (常量原样)。"""
    print("> 开始修补：{}".format(infile))
    cmd = ("magiskboot hexpatch {} "
           "0000000000000000617662746F6F6C20 "
           "0000000200000000617662746F6F6C20").format(infile)
    syscmd(cmd)
    print("> 修补完成，文件位于：{}".format(infile))


def patch_magisk(project=None, choice=None, infile=None, file=None, label=None):
    """修补 boot.img (co_varnames: project, choice, infile, file, label)。"""
    print("> 开始修补：{}".format(infile))
    cwd = os.getcwd()
    os.chdir(os.path.dirname(os.path.abspath(infile)))
    syscmd("magiskboot unpack -h {}".format(os.path.basename(infile)))
    # ramdisk.cpio 解压缩
    for ext in ("gz", "bz2", "xz", "lz4", "lzma"):
        cfile = "ramdisk.cpio." + ext
        if os.path.isfile(cfile):
            syscmd("magiskboot decompress {} ramdisk.cpio".format(cfile))
            os.rename(cfile, "ramdisk.cpio." + ext + ".bak")
            break
    if os.path.isdir("ramdisk"):
        shutil.rmtree("ramdisk", ignore_errors=True)
    os.makedirs("ramdisk", exist_ok=True)
    os.chdir("ramdisk")
    syscmd("cpio -i -d -F ../ramdisk.cpio 2>&1")
    if os.path.isdir(".backup"):
        syscmd("busybox chmod -fR +rw .backup")
    os.chdir(cwd)
    print("> 修补完成，文件位于：{}".format(infile))


def repack_boot(form="gzip"):
    """重新打包 boot.img (常量: cpio create / magiskboot compress / repack)。"""
    cwd = os.getcwd()
    os.chdir("ramdisk")
    syscmd("busybox find | busybox sed 1d | cpio -H newc -R 0:0 -o -F ../ramdisk-new.cpio")
    os.chdir(cwd)
    syscmd("magiskboot compress={} ramdisk-new.cpio".format(form))
    syscmd("magiskboot repack {}.img".format("boot"))
    return "new-boot.img"


# ---------------------------------------------------------------------------
# 网络 / 版本检查  (co_varnames: timeout)
# ---------------------------------------------------------------------------
def check_version(timeout=5):
    """检查 Gitee 上的版本号 (常量已原样提取)。"""
    try:
        if requests is None:
            raise ImportError("requests")
        req = requests.get(UPDATE_URL, timeout=timeout)
        if req.status_code == 200:
            print("网络连接成功！！！")
            if re.search(VERSION, req.text):
                print("当前版本：{} 作者已停止使用！！！".format(VERSION))
                return True
            return False
        print("联网失败，请检查是否连接网络！！！")
        return False
    except Exception:
        print("联网失败，请检查是否连接网络！！！")
        return False


# ---------------------------------------------------------------------------
# 菜单
# ---------------------------------------------------------------------------
def menu_setup():
    """配置菜单 (14 项，文案原样)。"""
    while True:
        cls()
        print("> 当前工具设置：")
        print()
        print("   <1>  合成镜像类型[0:EXT4/1:EROFS]：{}".format(SETUP_DEFAULT["REPACK_EROFS_IMG"]))
        print()
        print("   <2>  合成镜像格式[0:RAW/1:SPARSE]：{}".format(SETUP_DEFAULT["REPACK_SPARSE_IMG"]))
        print()
        print("   <3>  合成EXT4分区读写[0:RO/1:RW]：{}".format(SETUP_DEFAULT["REPACK_TO_RW"]))
        print()
        print("   <4>  合成EXT4[0:自动计算/1:原大小]：{}".format(SETUP_DEFAULT["REPACK_AUTO_SIZE"]))
        print()
        print("   <5>  合成EXT4压缩分区空间[0:不压/1:压缩]：{}".format(SETUP_DEFAULT["RESIZE_IMG"]))
        print()
        print("   <6>  合成EROFS压缩算法[0:lz4/1:lz4hc]：{}".format(SETUP_DEFAULT["REPACK_EROFS_FORM"]))
        print()
        print("   <7>  合成EROFS压缩等级[0-9]：{}".format(SETUP_DEFAULT["REPACK_EROFS_LEVEL"]))
        print()
        print("   <8>  合成SUPER分区大小：{}".format(SETUP_DEFAULT["SUPER_SIZE"]))
        print()
        print("   <9>  合成SUPER分区簇名：{}".format(SETUP_DEFAULT["GROUP_NAME"]))
        print()
        print("   <10> 合成SUPER镜像格式[1:SPARSE/0:RAW]：{}".format(SETUP_DEFAULT["SUPER_SPARSE"]))
        print()
        print("   <11> 合成BR压缩等级[0-9]：{}".format(SETUP_DEFAULT["REPACK_BR_LEVEL"]))
        print()
        print("   <12> 自定义UTC时间戳：{}".format(SETUP_DEFAULT["UTC"]))
        print()
        print("   <13> 分段DAT支持个数[0-999]： {}".format(SETUP_DEFAULT["UNPACK_SPLIT_DAT"]))
        print()
        print("   <14> 分解完成删除IMG[1:删除/0:不删]： {}".format(SETUP_DEFAULT["DEL_IMAGE"]))
        print()
        print("------------------------------------------")
        print("   <00> 返回菜单        <88> 退出工具")
        print("------------------------------------------")
        choice = input("> 请输入：").strip()
        keymap = {
            "1": "REPACK_EROFS_IMG", "2": "REPACK_SPARSE_IMG", "3": "REPACK_TO_RW",
            "4": "REPACK_AUTO_SIZE", "5": "RESIZE_IMG", "6": "REPACK_EROFS_FORM",
            "7": "REPACK_EROFS_LEVEL", "8": "SUPER_SIZE", "9": "GROUP_NAME",
            "10": "SUPER_SPARSE", "11": "REPACK_BR_LEVEL", "12": "UTC",
            "13": "UNPACK_SPLIT_DAT", "14": "DEL_IMAGE",
        }
        if choice == "00":
            return
        if choice == "88":
            sys.exit(0)
        if choice in keymap:
            key = keymap[choice]
            value = input("> {}：".format(key)).strip()
            if value:
                SETUP_DEFAULT[key] = value
                with open(SETUP_JSON, "w", encoding="utf-8") as f:
                    json.dump(SETUP_DEFAULT, f, indent=4, ensure_ascii=False)
        else:
            print("> 输入错误，任意键继续！")
            PAUSE()


def menu_patch():
    """ROM 修补子菜单。"""
    while True:
        cls()
        if CURRENT_PROJECT:
            print("> 当前工程: DNA_{}".format(CURRENT_PROJECT))
        print("-------------------------------------------------------")
        print("   <0> 返回上级")
        print()
        print("   <1> 去除avb data加密")
        print()
        print("   <2> 去除vbmeta验证")
        print()
        print("   <3> 修补magisk")
        print()
        print("-------------------------------------------------------")
        choice = input("> 请输入：").strip()
        files = glob.glob(os.path.join(DNA_DIR, "vbmeta*.img"))
        if choice == "0":
            return
        elif choice == "1":
            for f in find_file(DNA_DIR, r"^fstab.*?"):
                fspatch(f)
        elif choice == "2":
            for f in files:
                patch_vbmeta(f)
        elif choice == "3":
            for f in files:
                patch_magisk(infile=f)
            print("还没写呢！")
        else:
            print("> 输入错误，任意键继续！")
            PAUSE()


def menu_super():
    """super 打包子菜单。"""
    while True:
        cls()
        # 原版：提示 img 放入 003_DNA，无 <0> 返回项，提示语「请输入：」
        print(">> 注意：请将需要打包的img放入：{}\\".format(DNA_PRO))
        print()
        print("    <1> 打包super为A分区")
        print()
        print("    <2> 打包super为AB分区")
        print()
        print("    <3> 打包super为VAB分区")
        print()
        choice = input("> 请输入：").strip()
        if choice == "0":
            return
        silent = input("> 是否开启静默：[0/1]").strip()
        if choice in ("1", "2", "3"):
            imgs = glob.glob(os.path.join(DNA_PRO, "*.img"))
            make_super(flag=int(choice), imga=imgs[0] if imgs else None,
                       argvs=silent)
            print("> 打包完成，文件位于：{}".format(DNA_OUT))


def menu_plugin():
    """插件功能页（动态抓屏确认：主菜单选 0 进入）。
       [55] 安装 [66] 删除 [88] 退出；插件为 *.zip2 / *.zip。
    """
    while True:
        cls()
        Y, Z = "\033[0;33m", "\033[0m"
        print(Y + "> 插件列表：" + Z)   # 原版常量带前导/尾随 \n
        print()
        print("  <0> 返回上级")
        print()
        plugins = glob.glob(os.path.join(LOCALDIR, "*.zip2")) + glob.glob(os.path.join(LOCALDIR, "*.zip"))
        for i, p in enumerate(plugins):
            print("  <{}> {}".format(i + 1, os.path.basename(p)))
        print("----------------------------------")
        print(Y + "  [55] 安装  [66] 删除  [88] 退出" + Z)
        print("----------------------------------")
        c = input("> 请选择: ").strip()
        if c in ("88", "0"):
            return
        elif c == "55":
            c2 = input("> 请输入序号进行删除: ").strip()
        elif c == "66":
            c2 = input("> 输入序号进行删除: ").strip()
            try:
                p = plugins[int(c2) - 1]
                ans = input("> 是否删除插件: {} [0/1] ".format(os.path.basename(p))).strip()
                if ans == "1":
                    os.remove(p)
            except (ValueError, IndexError):
                pass
        else:
            try:
                p = plugins[int(c) - 1]
                print("> 开始执行插件：{}".format(p))
                os.system("busybox bash " + p)
            except (ValueError, IndexError):
                pass


def make_project(name):
    """新建工程：创建 001/002/003_DNA + config 目录结构 (实测现场)。"""
    global CURRENT_PROJECT
    path = os.path.join(LOCALDIR, "DNA_" + name)
    if os.path.isdir(path):
        print("> 工程目录 {} 已存在, 请重新输入！".format(path))
        return False
    # 动态实测：建工程只建 001/002/003_DNA；config 与分区目录是分解过程中生成的
    for sub in ("001_DNA", "002_DNA", "003_DNA"):
        os.makedirs(os.path.join(path, sub), exist_ok=True)
    CURRENT_PROJECT = name
    refresh_paths()
    return True


def menu_project():
    """工程列表页 —— 这是程序启动后的第一级界面（动态抓屏实证）：
         > 工程列表：
           <0> 新建工程
           ------------------------------------------------
             [55] 解压   [66] 删除   [77] 设置   [88] 退出
           ------------------------------------------------
         > 请选择:
       列出已有 DNA_* 工程供选择；选 0 新建工程后进入工程功能菜单。
    """
    global CURRENT_PROJECT
    while True:
        cls()
        projects = [os.path.basename(p) for p in glob.glob(os.path.join(LOCALDIR, "DNA_*"))
                    if os.path.isdir(p) and os.path.basename(p) != "DNA_"]  # 过滤空名工程
        YELLOW = "\033[0;33m"; RESET = "\033[0m"
        print(YELLOW + "> 工程列表：" + RESET)
        print()
        print("  <0> 新建工程")
        print()
        for i, p in enumerate(projects):
            print("  <{}> {}".format(i + 1, p))
            print()
        print("------------------------------------------------")
        print(YELLOW + "  [55] 解压   [66] 删除   [77] 设置   [88] 退出  " + RESET)
        print("------------------------------------------------")
        c = input("> 请选择: ").strip()
        if c == "88":
            sys.exit(0)
        elif c == "55":     # 解压 zip 固件
            unpack_firmware_menu()
        elif c == "66":     # 删除工程
            delete_project_menu(projects)
        elif c == "77":     # 设置
            menu_setup()
        elif c == "0":      # 新建工程
            name = input("> 请输入工程名(不能有空格、特殊符号): DNA_").strip()
            if make_project(name):
                print("> 当前工程: DNA_{}".format(name))
                main_menu()     # 建好后直接进入工程功能菜单
        else:
            # 选择已有工程（序号或名字）
            sel = None
            try:
                idx = int(c) - 1
                if 0 <= idx < len(projects):
                    sel = projects[idx]
            except ValueError:
                cand = "DNA_" + c if not c.startswith("DNA_") else c
                if cand in projects:
                    sel = cand
            if sel:
                CURRENT_PROJECT = sel[4:]  # 去掉 "DNA_" 前缀
                refresh_paths()
                main_menu()     # 进入工程功能菜单


def delete_project_menu(projects):
    """工程列表页 [66] 删除工程 (常量: '> 输入序号进行删除: ' / '> 是否删除工程: {} [0/1]')。"""
    for i, p in enumerate(projects):
        print("  <{}> {}".format(i + 1, p))
    c = input("> 输入序号进行删除: ").strip()
    try:
        p = projects[int(c) - 1]
        ans = input("> 是否删除工程: {} [0/1] ".format(p)).strip()
        if ans == "1":
            shutil.rmtree(os.path.join(LOCALDIR, p), ignore_errors=True)
    except (ValueError, IndexError):
        pass


def unpack_firmware_menu():
    """工程列表页 [55] 解压固件 zip (常量: '> 开始解压：' / payload.bin 提取 / 自动解包)。"""
    zips = glob.glob(os.path.join(LOCALDIR, "*.zip"))
    for i, z in enumerate(zips):
        print("  <{}> {}".format(i + 1, os.path.basename(z)))
    if not zips:
        print("> 未发现：{}".format("*.zip"))
        PAUSE()
        return
    c = input("> 请选择：").strip()
    try:
        zf = zips[int(c) - 1]
    except (ValueError, IndexError):
        return
    print("> 开始解压：{}".format(zf))
    name = os.path.splitext(os.path.basename(zf))[0]
    make_project(name)
    out = _proj()
    import zipfile
    with zipfile.ZipFile(zf) as z:
        z.extractall(out)
    auto = input("> 是否自动解包: [1/0] ").strip()
    if auto == "1":
        payloads = glob.glob(os.path.join(out, "**", "payload.bin"), recursive=True)
        for p in payloads:
            q = input("> 是否提取：payload.bin [1/0] ").strip()
            if q == "1":
                mode = input("> 选择提取方式:  [0]全盘提取  [1]指定镜像 >> ").strip()
                partitions = None
                if mode == "1":
                    parts = input("> 请输入镜像名，以英文逗号隔开：").strip()
                    partitions = [x.strip() for x in parts.split(",")] if parts else None
                unpack_payload(p, os.path.join(_proj(), "001_DNA"), partitions)
    print("> 解压完成！")


def need_project():
    """进入实际处理前必须已选工程 (用户指出的前置逻辑)。"""
    global CURRENT_PROJECT
    if CURRENT_PROJECT and os.path.isdir(_proj()):
        return True
    print("> 未选择工程，请先新建工程！")
    PAUSE()
    menu_project()
    return bool(CURRENT_PROJECT and os.path.isdir(_proj()))


def main_menu():
    """工程功能菜单。"""
    while True:
        cls()
        # 原版功能页每行菜单带颜色（ANSI），字符串原样来自常量池
        sep = "-" * 37
        R,G,Y,B,M,Z = "\033[0;31m","\033[0;32m","\033[0;33m","\033[0;34m","\033[0;35m","\033[0m"
        print("> 当前工程: DNA_{}".format(CURRENT_PROJECT) if CURRENT_PROJECT else "> 当前工程: ")
        print(sep)
        print()
        print(R + "  <1> 分解img          <2> 合成img " + Z)
        print()
        print(G + "  <3> 分解bin          <4> 合成super " + Z)
        print()
        print(Y + "  <5> 分解dat          <6> 合成dat " + Z)
        print()
        print(B + "  <7> 分解br           <8> 合成br " + Z)
        print()
        print(M + "  <9> 其他功能         <0> 插件功能" + Z)
        print()
        print(sep)
        print(R + "  <00> 返回主页        <88> 退出工具" + Z)
        print(sep)
        choice = input("> 请输入：").strip()
        if choice == "88":
            sys.exit(0)
        elif choice == "00":
            return   # 返回上级工程列表页
        elif choice == "9":
            menu_patch()
        elif choice == "0":
            menu_plugin()
        elif choice == "4":
            if need_project():
                menu_super()
        elif choice in ("1", "3", "5", "7"):
            # 分解类：必须先有工程；各动作入口不同，不能共用提示
            if not need_project():
                continue
            {"1": do_unpack_img,   # 分解img —— 不问镜像名
             "3": do_unpack_bin,   # 分解bin —— 才问「请输入镜像名，以英文逗号隔开」
             "5": do_unpack_dat,   # 分解dat
             "7": do_unpack_br,    # 分解br
             }[choice]()
        elif choice in ("2", "6", "8"):
            # 合成类：从工程目录读取，输出到 002_DNA
            if not need_project():
                continue
            silent = input("> 是否开启静默：[0/1]").strip()
            print("> 开始合成：{} <{}>".format(choice, silent))
        else:
            print("> 输入错误，任意键继续！")
            PAUSE()


def main():
    # 加载 setup.json
    global SETUP_DEFAULT
    if os.path.isfile(SETUP_JSON):
        try:
            with open(SETUP_JSON, "r", encoding="utf-8") as f:
                SETUP_DEFAULT.update(json.load(f))
        except Exception:
            pass
    else:
        os.makedirs(os.path.dirname(SETUP_JSON), exist_ok=True)
        with open(SETUP_JSON, "w", encoding="utf-8") as f:
            json.dump(SETUP_DEFAULT, f, indent=4, ensure_ascii=False)

    if os.name == "nt":
        os.system("mode con cols=75 lines=35")
        os.system("title   DNA-ROM-TOOLS  by: tao1996  QQ: 903501507")
    check_version()
    # 程序启动后的第一级界面是工程列表页，选/建工程后才进入功能菜单。
    while True:
        menu_project()


if __name__ == "__main__":
    main()
