# Inkling 2 Mini Base · Colab G4 独立实验与反馈手册

2026-12-12 · 执行端为 lky 的 Mac 和一台单独命名的 Colab G4。只用这一份手册即可组织一次试跑。

**可以与 4090 全程并行。** 29 按自己的计划运行。Mac 只读取本地冻结的加载器和两版公开模型的清单。G4 从已核验的 Drive 副本或公开仓库把权重放到本地盘，先验证 Base 与 Mini 各自在 R2、R3 下的行为。每个组合运行完立即把小回执下载到 Mac，同时分阶段存入已建的 Google Drive 目录。即使没有任何 4090 空档，也能得出下一步该测什么、该停什么的结论。

> **执行边界**　本文是计划及供后续使用的命令。本次只核对过本地 CLI、安装源码、模型和静态数据。已只读核验 Drive 目录。没有挂载、分配 G4、上传文件、消耗 CU 或跑模型。第 3 节起会占用账号额度并将一个本地加载器传至 Colab，等决定实际执行和额度后再操作。第 2–5 节与附录组成可提取的短样本试跑草案。第 6 节的正式题集、干预和训练仍需实现，不会由试跑自动触发。

| 执行者的入口 | 对应动作 |
|---|---|
| [额度与排期](#budget) | 先决定本轮能覆盖哪些完整对照 |
| [离线准备](#prepare) → [分配与检查](#admit) → [逐格执行](#run) → [结束与恢复](#finish) | 同一个 Mac 终端内按小节执行，别把整份文档拼成脚本 |
| [已有 5 TB Drive 的使用方法](#drive) | 存档、复用、断点续训，全部计时读写虚机本地盘 |
| [下一轮怎样做](#research) | 做正式配对、决定是否训练及如何截断 |
| [反馈格式与交接](#report) | 不用等所有训练完才给第一份反馈 |
| [试跑代码](#pilot) · [来源与静态实测](static-comparison.json) · [完整研究方案](README.md) | 代码段由第 2 节提取，供开机前审阅 |

<a id="budget"></a>
## 1. 用同一份 20 小时预算，与 29 分开排期

**唯一共享的是本机操作时间和现有 Colab 预算。** 不从 29 scp，不连 29 的服务，不用它的 HF 缓存、测试题、GPU、二进制、日志目录或调度锁。不上载整个仓库、Git 配置、登录信息、历史问答、封存题或私有业务数据。不把 G4 的输出直接写入 Lab、引擎或研究语料库。新跑次在 `$HOME/Documents/inkling-results/colab/<run_id>` 保存。VM 的 `/content/<run_id>` 属于一次性副本。Drive 的 `colab-lab/qwen4` 保存版本化资产和每个阶段的可恢复结果。

本机 `$HOME/.local/bin/colab` 来自 uv 安装的 [google-colab-cli 0.8.1](https://pypi.org/project/google-colab-cli/0.8.1/)。分配前用 `colab usage` 在本机查看可用 CU 和活动分配。空闲时的读数不能作 G4 单价。[Colab FAQ](https://research.google.com/colaboratory/faq.html) 说明资源和时长会动态变化。[Google Cloud G4](https://docs.cloud.google.com/compute/docs/gpus/#g4-gpus) 标称 RTX PRO 6000 Blackwell 96 GB，最终以本次会话、驱动和 torch 可见资源为准。

**建议分账**。用启动前的总预算计算，预留 10%，剩余部分的 30% 作为 Inkling 首轮上限。以 200 CU 为例，预留 20 CU，Inkling 分到 54 CU，给[原 Qwen4、Swift 与 FITQ 计划](../Qwen4_4090_Audit_20261212/README.md#g4)留 126 CU。两条 Colab 研究线合计最多约 20 小时。本轮最多 6 小时，原计划按最多 14 小时重排，优先保留 Swift 同题对照，压缩大范围 FITQ 和扩题。若原计划已经开销，先扣已用量。未用的时间和 CU 可归还，不开第二个并发 Colab 实例抢同一预算。

```text
可用小时 = max(0, min(6 − 本方向累计小时, 20 − 全部累计小时,
                       (本方向初始 CU 上限 − 本方向已用 CU) / r,
                       (最新余额 − 预留 − 其他方向尚需保留的 CU) / r))
r 为本次 G4 每小时消耗，若有多个可信读数，用较高值做排期
可计算小时 = max(0, 可用小时 − max(0.25, 0.10 × 可用小时))
```

按上例，若实报 12 CU/h，54 CU 只够 4 小时 30 分，扣回收余量后约 4 小时 3 分用于准备和计算。实例分配到释放间的安装、拉模型、失败重跑、等待都计入。新分配后看 `usage`，首次小批后再以实际扣量校正。前台长任务运行时用第二个终端每 15 分钟执行一次 `colab usage`，每次换模型和阶段结束也复核。费率是账号合计，若有其他实例同时出现，需重新核对分配前后的增量和保留额度。余额延迟时取保守估计。无法确认费率或剩余量，结束现场检查后释放。下面的命令没有自动扣费上限，操作人要在启动前设好停止时刻。

| 累计墙钟上限 | 本段上限 | 完整交付 | 预算不足就停在哪 |
|---|---:|---|---|
| 0:30 | 30 分 | G0 身份、GPU、RAM、磁盘、驱动、文件往返、依赖 | 硬件、额度、解释器不合适就释放 |
| 2:00 | 90 分 | G1 先 B3/B2，再 M3/M2，8 条原文 × 4 格。含两次下载和哈希 | 先交 B 的完整一对，M 缺项时不比较两模型 |
| 3:00 | 60 分 | 同深度重放、R1 负控，已有独立数据和评分器才做正式开发筛查 | 没有正式题就先结束，把回执带回本机 |
| 4:45 | 105 分 | G2 观测与单支消融。若已具备训练工具和信号，G3 只做梯度与一对小试 | 保留无改动/干预配对。训练未准备好不等待 |
| 5:24 | 39 分 | 确认最有信息的一项、重载、复算、失败样本 | 在剩余时间足够完成整对时才开新格 |
| 6:00 | 36 分 | 回收、核对费用、按名释放、反馈 | 一旦不足回收余量，立即结束计算 |

这张表是工作量上限。按前式预留回收时间，六小时整档至少留 36 分钟，最后一项计算至迟在 5:24 前结束。仅有本手册和当前仓库时，**第一场以 G0/G1 和短样本负控为终点**。正式实验包在 Mac 写好、离线检查过再申请后续时段，所有时段累计记账。

<a id="prepare"></a>
## 2. Mac 先做齐离线准备

使用同一个 Bash 终端。macOS 默认 zsh 可先进入 `/bin/bash`。每段单独核对返回值。下方只读探测可以先执行。此版命令是 `colab version`，会话名一律显式带 `-s`。若版本变了，先重看对应 `-h`。本机设置和日志在用户目录，受限终端可能连帮助页也会因为日志不可写而失败。

```bash
command -v colab
colab version
colab sessions
colab usage
colab new -h
colab exec -h
colab upload -h
colab download -h
colab stop -h
```

下一段只创建持久的本机目录，读取 Git 对象，提取附录的四段 Python，校验来源和语法。无需在 Mac 安装 torch。脚本放在自己的跑次下，不修改当前分支。第一次执行前核对附录和三个待传文件。下文的 `$S` 既是唯一会话名，也是回执标识。

```bash
set -o pipefail
REPO="$HOME/Documents/github/CodexGame"
DOC="$REPO/docs/Inkling_2_Mini_Base_Exploration_20261212"
BASE=67679764fc46a9e666e61d40a2b301dcb2a09a41
S="ib-$(date -u +%Y%m%d%H%M%S)-$(python3 -c 'import secrets;print(secrets.token_hex(3))')"
RUN="$HOME/Documents/inkling-results/colab/$S"
(
  set -eu
  umask 077
  mkdir -p "$HOME/Documents/inkling-results/colab"
  mkdir "$RUN" "$RUN/kit"
  printf '%s\n' "$S" > "$RUN/session.txt"
  git -C "$REPO" show "$BASE:docs/inkling-4090-lab-v3.0/tools/t52/lpw_model.py" > "$RUN/kit/lpw_model.py"
  python3 -IB - "$DOC" "$RUN" <<'PY'
import hashlib, json, pathlib, re, sys, zipfile
doc, run = map(pathlib.Path, sys.argv[1:])
kit = run / "kit"
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
assert sha(kit/"lpw_model.py") == "059964f6abea156bd2d234c033417679f6720249bf613426ed3e1f8dfe9b1fdc"
src = doc/"static-comparison.json"
assert sha(src) == "9904df5ce14f3f1253fb0d25d5b70c46ad8f66ceb5111d3c21aa967cd31ed6f8"
models = json.loads(src.read_text())["models"]
pins = {k:models["thinkingmachines/Inkling-2-Mini"+s] for k,s in [("B","-Base"),("M","")]}
(kit/"pins.json").write_text(json.dumps(pins, sort_keys=True)+"\n")
data = (doc/"COLAB_G4.md").read_text()
fence = chr(96)*3
blocks = re.findall(fence+r"python\n# file: ([a-z_/.]+)\n(.*?)\n"+fence, data, re.S)
assert sorted(k for k,_ in blocks) == ["drive_io.py","entry.py","kit/score.py","verify.py"]
for name, body in blocks:
    compile(body, name, "exec")
    (run/name).write_text(body+"\n")
with zipfile.ZipFile(run/"kit.zip","w",zipfile.ZIP_DEFLATED) as z:
    for name in ["lpw_model.py","pins.json","score.py"]:
        z.writestr(zipfile.ZipInfo(name), (kit/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
(run/"kit.sha").write_text(sha(run/"kit.zip")+"\n")
(run/"manual.sha").write_text(sha(doc/"COLAB_G4.md")+"\n")
print("READY_LOCAL", run, sha(run/"kit.zip"))
PY
)
```

只有看到 `READY_LOCAL` 才继续。压缩包白名单为 `lpw_model.py`、两份公开清单 `pins.json`、含 8 条合成文本的 `score.py`。`entry.py`、`drive_io.py` 由 `exec -f` 发送，`verify.py` 留在 Mac。加载器冻结在 [Lab T52](../inkling-4090-lab-v3.0/tools/t52/lpw_model.py) 基线，代码若缺失或哈希不符，先在本机解决。不要临时从 29 的工作树复制。


<a id="admit"></a>
## 3. 分配一台 G4 并检查入场条件

**到这里才需要使用云端。** 先确认只有本次所需的新名字。此版 CLI 重用本地名字可能覆盖旧映射，旧实例仍可能计费。已有同名会话时查清归属，禁止用同名 `new` 连接。分配失败先看 `sessions`，不能假定后端一定没分配。若排不到 G4，离线完成下一批测试题，保留 29 原排期。

```bash
colab sessions | tee "$RUN/before-sessions.txt"
colab usage | tee "$RUN/before.txt"
date -u +%FT%TZ | tee "$RUN/start.utc"
colab new --gpu G4 -s "$S" || colab sessions | tee "$RUN/after-assign-attempt.txt"
```

若分配异常，先停止后续步骤。对照分配前后两份清单，查明有没有新增的匿名 `[?]` 实例。只有能排除其他并发分配、由后端确认属于本跑次，才把其 endpoint 记入 `assigned.txt` 并按第 5 节单独释放。归属不清时先核对 Colab 管理界面。

执行成功后查实例。把 `sessions` 的指定行留在本机用于释放时核对，反馈只发脱敏信息。观察费率，记录实际型号和显存、主机余量、网络下载时间。以下检查不安装包。

```bash
colab sessions | tee "$RUN/assigned.txt"
colab status -s "$S" | tee "$RUN/status.txt"
colab usage | tee "$RUN/allocated.txt"
colab ls -s "$S" content
colab exec -s "$S" --timeout 120 <<'PY' | tee "$RUN/admit.txt"
import os, shutil, subprocess, sys, psutil
print(sys.version, os.getcwd(), os.cpu_count())
print("RAM available GiB", psutil.virtual_memory().available/2**30)
print("free GiB", shutil.disk_usage("/content").free/2**30)
subprocess.run(["nvidia-smi","--query-gpu=name,driver_version,memory.total,memory.free",
                "--format=csv"],check=True)
subprocess.run([sys.executable,"-c",
    "import torch as t;print(t.__version__,t.version.cuda,t.cuda.get_device_name(),"
    "t.cuda.get_device_capability(),t.cuda.is_bf16_supported());"
    "print((t.ones((16,16),device='cuda',dtype=t.bfloat16) @ "
    "t.ones((16,16),device='cuda',dtype=t.bfloat16))[0,0].item())"],check=True)
PY
```

**开跑判定**。分配行是 G4、设备与分配一致，CUDA 可用、BF16 支持且小乘法为 16。模型主文件各 19.526 GB，两份约 36.37 GiB。建议此试跑空盘 ≥55 GiB、空闲 GPU ≥32 GiB、主机可用 ≥24 GiB，给 Xet、页缓存、环境和临时张量留余量。这是起步余量，真实峰值要测。若空盘只够一份，先做一套 B3/B2 后释放，补 M 时重新做一项 B 锚点或单列批次差异。不要为腾空间清理其他目录。持续 50 MB/s 时两份主文件理论下载约 13 分钟，10 MB/s 约 65 分钟，均未计重试和哈希。首次下载无进展且剩余时间无法完成一对，提前止损。

**先验证文件通路**。本机 CLI 的 `ls` 默认目录是 `content`。`upload`/`download` 各处理一个文件，在内存中读完整内容；JSON 还可能重新序列化。传输只用小 zip、gzip 和摘要。没有 Drive 副本时，固定权重由 VM 通过 [HF snapshot_download](https://huggingface.co/docs/huggingface_hub/en/guides/download) 直接获取。Drive 只用于复制和存档。不使用 SSH，不传 HF Token。

```bash
REMOTE=content
KIT_SHA=$(cat "$RUN/kit.sha")
colab upload -s "$S" "$RUN/kit.zip" "$REMOTE/$S.zip" &&
colab exec -s "$S" --timeout 90 --env "IB_RUN=$S" --env "IB_SHA=$KIT_SHA" <<'PY'
from pathlib import Path
import os, hashlib
p = Path("/content")/(os.environ["IB_RUN"]+".zip")
assert hashlib.sha256(p.read_bytes()).hexdigest() == os.environ["IB_SHA"]
print("VM_PATH_OK", p)
PY
colab download -s "$S" "$REMOTE/$S.zip" "$RUN/roundtrip.zip" &&
cmp "$RUN/kit.zip" "$RUN/roundtrip.zip"
```

需同时看到 `VM_PATH_OK` 和 `cmp` 返回 0。若 Contents 路径与 `/content` 未对应，先比较 `colab ls -s "$S"` 和 VM 中 `Path.cwd()` 的可见文件名，在同一实例内用这个小包确认映射。两端未对齐不要下载权重。路径若调整，后续同步修改 `REMOTE`。

<a id="drive"></a>
### 3.1 Google Drive 的存储约定

**Drive 保存可复用资产，`/content` 提供本轮工作副本，Mac 保留小回执和恢复索引。** 按你给出的 5 TB 规划。总配额、剩余空间、当日实际传输能力、Colab 分配到的本地盘和 VRAM 要分别核实。已通过 Drive 只读元数据核对 `qwen4` 的父目录是 `colab-lab`。这不能证明 CLI 与连接器登录的是同一账号。本次没有新建任何云端目录。

脚本要求已有根路径 `我的云端硬盘/colab-lab/qwen4/`。在这个根下，权重按来源去重，数据、结果和检查点按研究方向隔离。根目录缺失时停止，严禁自动创建同名根。只有下面的子目录才在保存时按需生成。已有其他结构的资料先确认版本、名称、哈希和归属再导入，不移动旧目录。

```text
colab-lab/qwen4/
  models/thinkingmachines/Inkling-2-Mini-Base/<revision>/<首存跑次>/   主文件、分词器和配置
  models/thinkingmachines/Inkling-2-Mini/<revision>/<首存跑次>/        同上
  datasets/inkling2/<cases.sha256>/                                   合成输入，只存一份
  runs/inkling2/<run_id>/
    G0/                                                               环境、公开 pins、输入版本
    B3/ B2/ M3/ M2/ B3r/ ...                                          每格原始回执、校验值
    report/                                                           当前跑次的配对摘要
    C22-u000002/ C32-u000002/ ...                                     后续训练的独立检查点包
  runs/swift/  runs/fitq/                                             原计划保留，当前脚本不写
```

发布时先在同级临时目录校验再改名。所有已完成目录内都有 `manifest.json` 和最后写入的 `READY.sha256`。后者是前者的哈希。模型路径的跑次表示**首次验证来源**，后续直接读取同一份，不按新跑次复制。两套主文件加两份分词器、配置约 39.1 GB 十进制。优先保存小回执、数据、增量和恢复状态。可公开再下载的权重在预计重复使用且时间与空间足够时再存。清单仅含本次文本路径需要的三个文件，不包含草稿、视觉处理或聊天模板等其他仓库文件。

| 什么时候保存 | Drive 保存什么 | 还要保留什么 |
|---|---|---|
| G0 验收后 | 环境、固定 pins、8 条原文与输入摘要 | Mac 保留手册版本、kit、会话和 CU 记录，云端不传账号、浏览器授权、原始 CLI 历史或整个仓库 |
| 每格完成后 | 一格一个已关闭的 gzip 包及校验值。含分词 ID、逐 token 分数与实际深度 | 每格先验 Mac 副本，再写 Drive。失败保留 Mac，优先补传，不重算成功格 |
| 首次取得权重 | 可复用的 revision 目录，含整文件哈希 | 下次先复制到 `/content` 并全量校验。记录从 HF 还是 Drive 取得、传输耗时与本地加载耗时 |
| 正式数据每次冻结 | 以输入内容摘要分版，保存题源划分、许可证或来源、编码、评分器版本和分片清单 | 开发、训练、确认分离。正式数据另行打包，试跑代码只处理 8 条合成文本 |
| 每次训练里程碑 | 首次更新、随后每 2 次更新或 15 分钟后到达的第一个完整更新边界、切臂前和最终包 | 另保留上一份验证通过的状态与最佳开发候选。小模型增量另存为 safetensors，不能仅靠它恢复优化器 |
| 结束前 | 汇总表、候选说明和失败分母 | 释放后的准确时刻和结算先记在 Mac。下次已授权的会话追加或用 Drive 网页补传脱敏反馈，不为补记再申请 GPU |

**不要把挂载等同于写入成功。** [Colab FAQ](https://research.google.com/colaboratory/faq.html) 说明 Drive 挂载和大量小文件存在超时、I/O 与配额限制。将 JSONL、训练状态按分片打包后再传，避免每个 token、每步各开文件。计时前把需要的输入全部放到虚机本地并等待传输结束。`HF_HOME`、torch 临时目录、模型映射、训练、日志和测速路径均保持在本地盘。存档、回读与 flush 单列时间，仍计入 CU。恢复大权重时还要考虑 DriveFS 本地缓存和临时空间，55 GiB 不是容量保证，按每次复制前的实际余量决定。5 TB 不会增加虚机空间。

### 3.2 先验收 G0 并下载到 Mac

先在同一个 Bash 定义下面两个函数并运行 G0。此时还不需要 Drive。`inkling_fetch` 只下载并校验，可单独用于断线后补回执。`inkling_cell` 的第二个参数是本格允许的**秒数**，由执行者在当时余量内设定，不能吃掉下载与释放时间。参数示例只是上限。G0 先建立独立 venv，复用镜像的 CUDA torch，安装 [Transformers 5.24.1](https://pypi.org/project/transformers/5.24.1/)，校验其建模源码。其他格都用全新子进程，退出即释放模型和类替换。检查 `lpw_model.py` 的加载器会发现它会替换 Transformers 专家类，直接在同一 Jupyter 全局反复加载会污染比较。

```bash
inkling_fetch() {
  local cell="$1"
  colab download -s "$S" "$REMOTE/$S/$cell.json.gz" "$RUN/$cell.json.gz.part" &&
  colab download -s "$S" "$REMOTE/$S/$cell.sha256" "$RUN/$cell.sha256" &&
  python3 -IB "$RUN/verify.py" "$cell"
}
inkling_cell() {
  local cell="$1" seconds="$2"
  date -u +%FT%TZ | tee -a "$RUN/$cell.log"
  colab exec -s "$S" --timeout "$((seconds+90))" \
    --env "IB_RUN=$S" --env "IB_SHA=$KIT_SHA" \
    --env "IB_CELL=$cell" --env "IB_LIMIT=$seconds" \
    -f "$RUN/entry.py" 2>&1 | tee -a "$RUN/$cell.log" &&
  inkling_fetch "$cell" &&
  { if [ "$cell" != G0 ]; then inkling_drive put "$cell" "$S"; fi; } &&
  colab usage | tee -a "$RUN/$cell.usage"
}
inkling_cell G0 600
```

看 `VERIFIED G0`、版本、torch CUDA、显存、盘和余量。若 `venv`、wheel、`modeling_inkling2_loop` 或哈希不匹配，收下错误，停止大下载。不能偷偷换成最新版本或 29 的 CPU 环境。`colab exec --timeout` 是**静默超时**，默认 30 秒，0 为不限。它只管 CLI 等输出；附录另给子进程设总时限，二者均不会释放实例。

### 3.3 挂载与复用命令

把安装依赖和加载器导入检查放在挂载之前。Google 授权会让该 VM 内的代码具备访问账号文件的能力。只在可信的独立会话执行已审阅代码，路径白名单限制本脚本的写入范围，无法隔离 VM 的其他进程。

```bash
colab whoami
colab drivemount -h
colab drivemount -s "$S"
```

[官方 CLI 命令表](https://github.com/googlecolab/google-colab-cli#command-index) 和本机 `commands/automation.py` 的 `drivemount` 默认挂在 `/content/drive`。在 Mac 终端按浏览器提示选择与 `colab whoami` 一致、具备 5 TB 配额的账户。授权传播失败先检查账号，不要把 OAuth 链接、cookie 或令牌复制进脚本或反馈。若命令未显示邮箱，在授权页和 Drive 网页人工核对，避免把身份输出写入日志。账号不一致时先释放当前分配并核实身份。不要再执行 `new` 来挂载。

在同一个 Bash 定义下列函数。`probe` 只检查实际挂载及专用目录，若找不到真实挂载则报错，禁止用 `mkdir /content/drive/MyDrive` 冒充。`put` 和 `get` 分别保存、恢复一个版本。`list` 只列本实验对应的资产。`IB_FROM` 默认是当前跑次。Mac 的 `drive.log` 是下一次寻找源跑次和清单摘要的索引，另存其中的 `ARCHIVE` 行。第 4 个参数是传输秒数预算，默认 600 秒，大权重示例 1800 秒。按现场剩余量调整，不够就跳过权重。大文件每约 30 秒输出进度并在块间检查预算。单次 I/O 阻塞时检查会延后，命令超时先查远端状态。

```bash
inkling_drive() {
  local action="$1" item="$2" source="${3:-}"
  if [ -z "$source" ]; then source="$S"; fi
  local limit="${4:-600}"
  colab exec -s "$S" --timeout "$((limit+90))" --env "IB_TRANSFER_LIMIT=$limit" \
    --env "IB_RUN=$S" --env "IB_SHA=$KIT_SHA" \
    --env "IB_ACTION=$action" --env "IB_ITEM=$item" --env "IB_FROM=$source" \
    -f "$RUN/drive_io.py" 2>&1 | tee -a "$RUN/drive.log"
}
inkling_drive probe root "$S"
```

看到 `MOUNT_OK` 后按下列顺序操作。首次写入 G0 同时保存 `cases.json`。`list` 返回存在完成标记的来源，正式使用仍需逐文件核验。仅列出可选来源不代表验证通过。

```bash
inkling_drive put G0 "$S"
inkling_drive list B "$S"
inkling_drive list M "$S"
```

- **首次使用且没有已验证副本**。跳过 `get`，第 4 节从 HF 取得固定快照。完成 B3/B2 后若后续会再用且有时间，执行 `inkling_drive put B "$S" 1800`，M3/M2 类似。权重一次按块写入，无需经过 Mac。按有效写入 25 MB/s 估算，单份仅写入约 13 分钟，另有回读和云同步。若余量不足，先收好小文件，允许下次重下权重。
- **已有通过校验的版本**。在本次 G0 之后、该模型首格之前执行下方片段。B、M 可以由不同的首存跑次提供。若不打算使用 M 的 Drive 副本，跳过后两行。复制完成并显示 `RESTORED`，核对原清单摘要后再开格。评分进程再按固定 LFS 和 Git 摘要独立验证。已有本地工作副本时避免重复恢复。

```bash
read -r -p 'B 的首存跑次 ' B_SOURCE
inkling_drive get B "$B_SOURCE" 1800
read -r -p 'M 的首存跑次 ' M_SOURCE
inkling_drive get M "$M_SOURCE" 1800
```

**存档失败或 Drive 不可用时**，保留已验收的 Mac 包，记 `DRIVE_PENDING`。若同一 VM 还在，单独补 `inkling_drive put B3 "$S"` 等，不能重新执行 B3。复制和校验在唯一的 `.partial-<编号>` 临时目录完成。临时目录不作有效结果，验证后才改名。只在同一写入者下工作，不假设 Drive 远端原子同步。若看到正式目录不完整，先用独立视图核实；保留原件，不覆盖。模型恢复在发布前比对固定 Hub 摘要，失败可在本地盘余量允许时走 HF 原路径。可将 Mac 上的原包、哈希和失败说明经 Drive 网页另存到 `runs/inkling2/<run_id>/recovery/`，与正式目录隔开，核验后再纳入分析。Drive 受限且 Mac 下载也失败时优先回收已有最小结果，停止后续计算，不影响 29。

若已经在 Drive 保存了旧结果，另一台 VM 可以用 `inkling_drive get B3 "$OLD_RUN"` 复制至 `/content/$S/restored/$OLD_RUN/B3/`。先从原索引抄取正确的 `OLD_RUN`。使用 `colab download` 取回小包和摘要至原 Mac 跑次目录，再由该跑次的 `verify.py` 核验。只需恢复结果时优先使用 Drive 网页下载到 Mac，避免新申请 GPU。恢复的结果保留原 run_id，不计入新 VM 的格。

<a id="run"></a>
## 4. 按格执行，先回收再开下一格

确认已经保存 G0，并按需恢复了模型。后续每格要先看到 `VERIFIED`，再看到 `ARCHIVE`。Drive 出错时 Mac 小回执仍在，停止下一格，单独修复保存。

下列命令**逐行**执行，每次检查 `VERIFIED`、日志、费用与剩余时间。若没有恢复 Drive 副本，第一次进入每个模型会下载约 19.5 GB，其余格复用本地文件，仍重新核对文件哈希。G1 的一格等于一个模型、一个遍数和全部 8 条样本。B/M 与主方案一致，分别为 [Base](https://huggingface.co/thinkingmachines/Inkling-2-Mini-Base/tree/b733a3f3232b24bf3f8015d80ca16705d972d40a) 和 [Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini/tree/5703cc202c340ac1bfcaa761345d5fd4cfc1d21c)。B3 和 M3 走原生遍数。B2 和 M2 改为完整两遍。

```bash
inkling_cell B3 1800
inkling_cell B2 600
inkling_cell M3 1800
inkling_cell M2 600
python3 -IB "$RUN/verify.py" summary | tee "$RUN/summary.txt"
```

**第一份有用反馈**在 B3、B2 结束后就可以给。能否正确载入，输入是否相同，层访问是否分别为 48、36，目标 NLL 是否有限，实际下载和单格总耗时、显存、还剩多少 CU。四格完成后看 `G(B)`、`G(M)` 和 `G(M)−G(B)`。G 为每个样本目标 token 平均 NLL 的 R2 减 R3，再对样本等权平均。G 正说明这批目标上第三遍降低了损失。八条只做接线和异常值检查，**即使八条全改善也不能做质量结论**。

下面是可选重放 `r` 和 R1 负控。只在前四格完整且余量足够时做。R1 应有 24 次层访问且没有消息门调用。重放应给出同前缀的最坏 NLL 差和预测翻转数。若噪声与跨遍差同量级，优先核对确定性、路由、dtype、版本和输入，停止微小效果解读。

```bash
inkling_cell B3r 600
inkling_cell B2r 600
inkling_cell M3r 600
inkling_cell M2r 600
inkling_cell B1 600
inkling_cell M1 600
python3 -IB "$RUN/verify.py" summary | tee "$RUN/summary-replay.txt"
```

<a id="finish"></a>
## 5. 结束、断线与恢复

**先回收、再刷盘、最后停机。** G0/G1 已逐格完成两份存档。选择本次实际成功的汇总文件，确认末行是 `PILOT_ONLY` 后再发布。若没有凑齐四格，跳过 report，保留已验小包和失败记录。该命令只存一次最终摘要，若要保留多份，以每格原始数据为准。

```bash
REPORT="$RUN/summary.txt"
if test -s "$RUN/summary-replay.txt"; then REPORT="$RUN/summary-replay.txt"; fi
grep -q "^PILOT_ONLY $S " "$REPORT" &&
gzip -c "$REPORT" > "$RUN/summary.txt.gz" &&
colab upload -s "$S" "$RUN/summary.txt.gz" "$REMOTE/$S/summary.txt.gz" &&
inkling_drive put report "$S"
```

确认所有写入进程已结束，再在挂载它的同一个会话执行 [Colab 官方 drive.flush_and_unmount](https://github.com/googlecolab/colabtools/blob/main/google/colab/drive.py#L64-L87)。本机 0.8.1 没有配套的 `driveunmount` 命令。下面的超时用于小包，写入大模型前另算足够余量。

```bash
colab exec -s "$S" --timeout 390 <<'PY'
import os
from google.colab import drive
assert os.path.ismount("/content/drive")
drive.flush_and_unmount(timeout_ms=300000)
assert not os.path.ismount("/content/drive")
print("DRIVE_UNMOUNTED")
PY
```

在 Drive 网页确认匹配的跑次目录、清单和完成标记可见。至少重新下载一个小包，在 Mac 核对 `shasum -a 256` 与原回执相同。训练最终检查点逐个查验。大权重的远端完整性以**下次独立复制和固定来源全量校验**为准。未得到独立验证标记 `REMOTE_UNVERIFIED`。若同步超时，保留 Mac 副本并标明待补，不为等待大权重耗尽 CU。未挂载、已失联或紧急停止时直接进入下方释放流程。

**正常结束或失败退出均处理这里**。对照 `$RUN/assigned.txt` 和当前 `sessions`，确认名字、endpoint 与本次一致。已完成的格先下载，核对本地 `.json.gz` 和 `.sha256`，失败保留日志。若已接近余额上限，优先结束计费。只停当前明确归属的实例。

```bash
colab sessions
colab status -s "$S"
date -u +%FT%TZ | tee -a "$RUN/stop-attempt.utc"
colab stop -s "$S"
colab sessions | tee "$RUN/after-sessions.txt"
colab usage | tee "$RUN/after-usage.txt"
```

单独确认原 endpoint 已从后端清单消失，再执行 `date -u +%FT%TZ | tee "$RUN/released.utc"` 记录核实时间，复核活动数和费率。仍在时核实归属后按名再试，失败时用下面的 endpoint 方法。余额延迟则记录待结算。不要用 `stop --all`。若本地映射丢失，只能在 `assigned.txt` 确定为本次且后端仍列出时用 `colab stop -s "$ENDPOINT"`，其中 `ENDPOINT` 取当初记录的准确值。IDLE、合上电脑、命令失败、进程结束均不代表释放。

| 故障 | 当场处理 | 下次从哪里开始 |
|---|---|---|
| 终端关闭，后端仍在 | 按下方命令重连，恢复变量，重新定义第 3.2、3.3 节的函数，不重跑 G0。先 `ls` 查 `.sha256` | 只有完整的一对文件才取回，执行 `inkling_fetch B3` 等 |
| 超时、网络异常、CLI 本地状态不明 | 查 `sessions`、`status`、对应目录和 `.running`。忙碌内核可能排队。核对进程和最后输出后再决定等待或释放 | 不盲目重复同一格。`.running` 只是开始标记，缺少摘要不计完成。新尝试用新 ID 或已定义的独立重放格 |
| 个别下载损坏 | 保留 `.part` 和日志。确认 VM 上已写完，再单独取一次 | 两次不一致就标失败。不要强行重算校验值 |
| VM 被回收、CUDA OOM、依赖失败 | 先查是否还在计费。记录已验回执、失败前最后样本、峰值和错误类别 | 新分配用新 ID、重跑 G0、重验权重和一个已完成锚点。每台机器独立汇总，禁止混成一次正式配对 |
| 正式训练中断 | 只有已下载且验哈希的 checkpoint 可恢复，详见第 6 节 | 未保存的更新重做。`nohup` 不能跨虚机回收 |

恢复时在新 Bash 里把路径指向之前的目录。只做下面的读操作确认归属。不要再次执行第 2 节生成新会话的代码。

```bash
set -o pipefail
read -r -p '本次已有 RUN 目录的绝对路径 ' RUN
S=$(cat "$RUN/session.txt")
KIT_SHA=$(cat "$RUN/kit.sha")
REMOTE=content
colab sessions
colab status -s "$S"
colab ls -s "$S" "$REMOTE/$S"
```


<a id="research"></a>
## 6. G1 正式数据、G2 消融、G3 训练怎样安排

以下是**下一批的开发和验收规格**。附录只做短样本 G0/G1，未提供正式判题器、训练器、KV 干预或引擎适配器。它们在 Mac 先完成，使用同一套单实例、分格、回收机制。只有已得到的证据能改变下一步时才花剩余额度。

### 6.1 先冻结题源和目标

| 数据 | 建议首批规模 | 如何取得与使用 |
|---|---:|---|
| 附录 8 条 | 4 类各 2 条 | 手写原文、确定续写。验证分词、因果位移、实际遍数和文件通路。不得选层、调阈值或验收 |
| 开发 | 32 个独立来源组 | 4 类各 8 组。先复验 2 组，再跑齐。每组至少原例与一条事实改变的反例 |
| 训练 | 另取 64 个互异训练前缀 | 只作一次可行性小试，与开发、确认题源去重。教师在同一前缀位置产出硬标签 |
| 确认 | 另留 32 个独立来源组 | 4 类各 8 组。冻结候选、主指标、失败处理和种子之后开一次。只够观察方向，正式确认根据配对分歧率再估样本 |

四类分别是中文状态更新、短代码语义、结构化约束、多跳检索。每组只变一个决定答案的事实，给出两个独立可判定的目标。代码题采用合成、安全的算术与列表变换，保留参考断言。结构化题同时检查解析、字段值和禁用多余字段。检索题要求值和证据 ID。按题源、模板、仓库和近重复成组划分。原 LPW07 封存集不进入任何一组。

1. Mac 生成 `cases.jsonl`，逐行保留 `group_id, case_id, split, task, prefix, target, scorer_id, max_tokens`。明确前缀最后一字节、空白、换行和分隔符。预先写出打分器正常、错误、截断和格式破坏的测试。每条只属一个 split，哈希清单分开保存，留出答案开盲前不上机。
2. 使用固定 `tokenizer.json`，不加模板和自动特殊符号。附录采用前缀与续写分别编码后拼接，约定边界明确。正式题检查完整串编码能否得到完全相同的 ID，若存在跨界合并就在冻结前换分隔或以固定 ID 序列为准，记录差异。分位置保存前缀、标签、掩码和 SHA-256。
3. 两模型同精度、同一加载器。正式结论前用短向量与独立实现对照 logits、top-1 和 softcap 后概率，核对 packed 反量化及数值噪声。可先只对一层选中的专家做参考解码。未完成整模独立对齐时，结论只限此加载器内部。
4. 用前 2 组测每格下载、加载、前向 p75、峰值及分片压缩量。按 `floor((剩余秒数 − 回收 − 未缓存下载 − 所有换模加载) / 每个完整来源组的保守秒数)` 估规模。分母包含 2 模型 × 2 深度 × 原反例以及计划的重放。先用 512 token 内输入，余量足再另开 2K、8K。对少数样本 p75 不稳定时用最大值。若只有一臂可完成，先缩短所有臂的相同输入清单。
5. 分两批交替 B3→B2→M3→M2 和 M2→M3→B2→B3，保留每组顺序。`L` 为每题续写 NLL，`G=L2−L3`，再按来源等权求均值。先在同深重放中测波动。用配对来源 bootstrap 10,000 次，固定种子 4090，报告 2.5% 和 97.5% 分位。原反例一起重采样，不把 token 当独立题。三遍同样可能破坏正确答案，列出每题修复、破坏及对应前缀。
6. 同前缀另测全词表 `KL(P3||P2)`，先为一小批保存 R3 的 FP32 log-prob 到 VM，R2 重算后同位置按块归约。记录每个后端实际 logits 宽度。配置有 201,024 个槽，统一先裁掉 padding，再在 200,058 个有效词上做 softcap 后的 log_softmax。200,058 个输出 × 4 B × 64 个位置约 48.84 MiB，长文本只取预先选定的位置并记覆盖率。保留 top-1、margin、排名与聚合量，整块 logits 不通过 CLI 传。teacher-forcing 只说明分布变化。真实任务通过率还要固定生成预算、统一判题、单独记录 EOS、超时、空答和拒绝。

**反馈决策**。G 在多来源明显高于重放误差时，选择对目标任务损失最大的那一版深入。若两者接近，优先实际会部署的 M。若 B/M 都无法降深，可另开 [V 参照](https://huggingface.co/thinkingmachines/TML-d24-varloop-research/tree/91a57fe2b779bbd12c0f74d1f518cbd5b84e8d0d)，独立分配约 19.5 GB 盘和下载预算。若收益仅在单一模板、噪声太大或输入对不上，先停。V 训练覆盖多个深度，可供方向比较，不能当同一权重的唯一变量对照。

### 6.2 G2 只拆对下一步有用的变量

用 [Transformers 5.24.1 建模源码](https://github.com/huggingface/transformers/blob/v5.24.1/src/transformers/models/inkling2_loop/modeling_inkling2_loop.py) 对照运行时的 `named_modules()`。`model.model.layers[6].k_message_gate.forget_gate_proj` 是最小定位例。层号按 0 起算。每层四个门为 `q/k/v/mlp_message_gate`，每个门中 `down_proj` 同时读当前输入与上一遍消息，`forget_gate_proj` 和 `message_gate_proj` 分别控制遗忘与注入。不要误挂在注意力输出门、MoE gate 或专家 MLP 的同名投影。

| 顺序 | 同一批输入上要做的动作 | 最小记录与停线 |
|---|---|---|
| G2a | R1、R2、R3 分别统计无 hook 与恒等 hook。完整层访问 24/36/48，四路门各层分别 0/1/2 次 | 分支计数、第一处偏离、最大 logits 差和 pick。恒等影响超过同深噪声就停 |
| G2b | 取入门前 x、m 与两个投影的 FP32 输出。按层、端口、遍、位置统计 tanh 后的分位、有符号均值、饱和率和消息贡献。同步观察专家集合交集和第 8/9 名差距 | 逐层只存摘要、异常 case_id 和小切片。按第三遍修复、破坏和无变化分组。评价预测时只能用第二遍已取得的量 |
| G2c | 在开发集先做一层 K 的 forget，然后同层 K 的 gain 和 V 对照。按原门输出重新组合，单项系数分别乘 1、0.9、1.1，其他项保持。每次卸载 hook | 参数为 1 必须复原，R1 不得有变化。报告同前缀 NLL 和对错变化。若只影响有误的模板，不开启训练 |
| G2d | 只有单点效果可重复才比较 6–11 与 12–17 或 B/M 双向整门替换。使用原输入，整体替换 down/forget/gain，保持其余权重不动 | 因子尺度可能抵消，比较组合输出和任务。仅静态 L2 大就停止扩展 |

观测、反向、计时分进程。激活检查点可能在反向再次调用模块。训练不用诊断 hook 计访问次数。不要用本手册的全前向估算早退、降深 prefill 或草稿吞吐。具体状态约束见[主方案第 5.4 节](README.md)。

### 6.3 G3 最小的 R3 → R2 蒸馏试验

**只在 G2 有可复现的信号且预算能做完一对时进入。** [LPW07 训练实现](../inkling-4090-lab-v3.0/tools/t52/lpw07_train.py) 的数据编排、冻结校验、掩码 CE 和重载验证值得复用。它训练 R1 的 Q/O LoRA，不能直接验证 R2 消息门。不要把旧聊天轨迹的收尾 token 或 `ASTRAL_LORA` 的 Q/O 导出格式套给 Base 门参数。

| 步骤 | 具体规格 |
|---|---|
| 固定一个候选 | 由 G2 开发集选定一个模型、一个层和一个分支，记录模块全名与选择规则。K forget 示例为 2304 × 64，共 147,456 个 FP32 增量参数，约 0.56 MiB。只训练零初始 ΔW，底座冻结。先复验无增量 B0=R2、F3=R3 |
| 生成成对目标 | 同一候选底座先 R2 再 R3，分别对 64 个相同前缀的最后一个位置取 softcap 后 argmax，存标签、margin 和输入哈希。教师分进程，下机前回收小表。全部相同则此批没有深度监督差，停止。记录分歧比例，不只挑 R3 答对的题 |
| C22 与 C32 | 两个 R2 学生都从同一基线和相同初值开始，唯一变化是 R2 或 R3 的硬标签。只对目标位置做 CE。建议 seed 4090、长度 ≤256、microbatch 1、累积 8、64 前缀共 8 次更新。AdamW，lr 5e-5，betas (0.9, 0.95)，wd 0，梯度范数裁剪 1。两臂等 token 及等更新。参数是首试假设 |
| 梯度门 | 零增量输出与原模型一致。R1 首遍无消息路径，允许 loss 不连图或该参数 grad=None，不能强制 backward。R2 选中参数有有限非零梯度，其他冻结张量、注册外 packed 权重与尺度摘要不变。先在小切片以普通 torch 参考核验方向导数，再做一次更新 |
| 恢复门 | 保存增量、优化器、更新号、累积边界、已处理样本 ID、顺序、CPU/CUDA RNG、输入和代码哈希。先在第 1 次更新后恢复，比连续跑 2 次的输出，再每 2 次更新回收一个小包。导出与重载对齐。训练状态和供推理用的增量分开保存 |
| 评估 | 同时保留 B0、F3、C22、C32，主比较为真实 R2 的 C32−B0 与 C32−C22。另看 R3 保留能力、最差题型、长度、失败、生成总时间。开发胜出后再决定开盲。小样本单种子只能报可行性，后续换题源并补至少 3 个种子 |

[历史 T52 步时](../inkling-4090-lab-v3.0/tools/t52/README.md) 在 29 的 A4 上给出 R2 256/1024 token 微步约 6.46/7.36 秒，1024 峰值 21,056 MiB。那是另一个模型、参数目标和运行环境，历史记录还列出了重复装载 OOM、梯度对照和累积验证缺口。**G4 先跑 2 次预热和 8 个计时微步，再估 `2 × 64 × p75 微步秒数 + 两套标签 + 两次装载 + 评估与回收`**。按实测不足就只交梯度验证，不让一臂多训练。

**Drive 续训流程**。后续训练器应在 `/content/$S` 先写完并关闭 `C32-u000002.tar.gz`，同名 `C32-u000002.sha256` 只含前者的 64 位十六进制 SHA-256。两臂分目录、按已完成更新编号、每个版本只写一次。包内用 JSON 记录模块、底座、代码、输入、标签、种子、优化器超参、下一数据游标、累计 token、父跑次和更新编号。权重、优化器张量、RNG 张量用 safetensors 等可验证格式，禁止只放训练 loss 或保存底座副本。正式数据和标签另做内容摘要包，检查点记录其哈希。下列命令只负责**搬运已有包**。

```bash
inkling_drive put C32-u000002 "$S"
```

新会话完成 G0 和挂载后，按原清单先取得同版模型和数据，按保存的原跑次恢复最近验证通过的一份。下面以更新 2 为例。

```bash
read -r -p '检查点原跑次 ' OLD_RUN
inkling_drive get C32-u000002 "$OLD_RUN"
```

检查 `RESTORED` 的清单摘要与原 `drive.log`，复核包和输入指纹。先在本地盘解包至新目录，逐项验版本、底座、模块和分组，恢复优化器与 RNG。重算固定验证前缀与上次对齐后从更新 3 继续，不能把已消费的两个批次再算一遍。若最后一份中断或摘要不符，向前回退到最近一份独立验证通过的版本；缺失数据或代码版本就停止恢复。保存过程可以把训练分成若干个进程，每完成一段在 Mac 调用 `put`。同一 Jupyter 内核正阻塞运行训练时，额外 `exec` 可能只能排队，不能指望它在后台按时存档。

若用完整教师轨迹，要另做对称生成、终止符、有效交集、拒绝表和按有效目标 token 归一的掩码 CE。纯 R2→同初值 R2 软 KL 在起点可能没有梯度，应另设监督 CE 和 CE-only 参照。单门没有增量就停，或单列同预算 S22/W32 的 Q/O 对照。此处没有把训练产物写入 29 的步骤。

<a id="report"></a>
## 7. 反馈给主线的固定格式

每个反馈都要能让接收者决定“继续、停止、补哪一项对照”。第一份在 G0 或 B3/B2 结束后，第二份在四格配齐后，最后一份在释放后。若中间失败，先反馈失败而非等待重跑。下列模板复制到本机 `$RUN/feedback.md`，只分享脱敏摘要、指标小表和必要的输入 ID。保留原始文件，缺项写明未运行。

```text
跑次 / UTC 区间 / 已释放与否 / 本轮 CU、小时 / 累计余额与预留
GPU / 可见显存、RAM、磁盘 / driver / Python、torch、CUDA、Transformers
kit SHA / 权重 revision、SHA / tokenizer SHA / 数据版本、来源组数、失败分母
完整格 / 缺失格 / 首个失败步骤、最小错误 / 下载、加载、单格用时与显存峰值
B 的 G / M 的 G / 两者差 / 同深最大误差与翻转 / 最差三个 case_id
正式题才填：修复和破坏、配对区间、KL、R2 通过率、跨域变化
训练才填：模块、种子、参数量、标签分歧、更新数、C32 相对两基线、恢复结论
此次可得结论 / 仍不能推断 / 下一个完整对照、预计费用 / 是否请求 4090 复验
回执、SHA-256、Mac 路径 / Drive 来源跑次、阶段、清单摘要、独立验收状态 / 可分享的候选材料
```

**交接条件**。只有一项独立题源可复现、双对照有增量且有实际加载方案的候选，才请求 4090 空档。带上原始 ID、底座和增量摘要、加载方式、数值公差与失败样本。若只有小试信号，只能请求机制复核。29 另行检查映射与数值、缓存和回滚、最优原配置同任务时延和每正确任务成本。未通过就保留原配置。G4 的秒数、显存、编译行为不能代替 SM89 结论。


<a id="pilot"></a>
## 附录 · G0/G1 最小试跑代码

以下四段由第 2 节的离线命令按 `# file:` 行提取，无需逐段另存。评分只使用下述短样本、模型和遍数。Drive 归档还支持已生成的训练小包。运行时保留 Python 断言，不能启用 `-O`。代码示范如何让一次试跑可核对。**尚未在 Colab 实机执行**。

### A. 会话入口

在持久内核内仅检查包和启动子进程。每一格单独保留 `.running` 或 `.failed`，成功时先写压缩回执，最后原子发布摘要。已有记录就拒绝覆盖。G0 使用系统 torch，若镜像缺依赖、venv 无法创建或 CUDA 架构不支持，停止并在 Mac 记录故障。不能把自动升级全套 CUDA 作为回退。

```python
# file: entry.py
def inkling_entry():
    import gzip, hashlib, json, os, re, subprocess, sys, time, zipfile
    from pathlib import Path
    assert __debug__
    run, sha, cell = (os.environ[k] for k in ("IB_RUN","IB_SHA","IB_CELL"))
    assert re.fullmatch(r"ib-[0-9]{14}-[0-9a-f]{6}", run)
    assert re.fullmatch(r"G0|[BM](1|[23]r?)", cell)
    seconds = int(os.environ["IB_LIMIT"])
    assert 1 <= seconds <= 3600
    started = time.monotonic()
    folder = Path("/content")/run
    archive = folder.with_suffix(".zip")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == sha
    if cell == "G0":
        folder.mkdir()
        with zipfile.ZipFile(archive) as z:
            assert sorted(z.namelist()) == ["lpw_model.py","pins.json","score.py"]
            z.extractall(folder)
    else:
        assert (folder/"G0.sha256").is_file()
        with zipfile.ZipFile(archive) as z:
            for name in ("lpw_model.py","pins.json","score.py"):
                assert (folder/name).read_bytes() == z.read(name)
    assert not list(folder.glob(cell+".*"))
    lock = folder/(cell+".running")
    lock.touch(exist_ok=False)
    env = dict(os.environ, HF_HOME=str(folder/"hf"), HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
               PYTHONNOUSERSITE="1", LPW_CHUNK="8", PYTHONUNBUFFERED="1")
    for k in ("PYTHONPATH","PYTHONOPTIMIZE","HF_TOKEN","HUGGING_FACE_HUB_TOKEN"):
        env.pop(k, None)
    py = str(folder/"venv/bin/python")
    def execute(args):
        left = seconds - (time.monotonic()-started)
        if left <= 0:
            raise TimeoutError(cell)
        subprocess.run(args, cwd=folder, env=env, timeout=left, check=True)
    try:
        if cell == "G0":
            execute([sys.executable,"-m","venv","--system-site-packages","venv"])
            execute([py,"-m","pip","install","--no-input","--disable-pip-version-check",
                     "transformers==5.24.1","tokenizers==0.23.1","safetensors","psutil"])
        execute([py,"-B","score.py",cell])
        data = json.loads((folder/(cell+".raw")).read_text())
        data.update(run=run, cell=cell, kit=sha, elapsed_s=time.monotonic()-started)
        payload = gzip.compress(json.dumps(data,allow_nan=False,sort_keys=True).encode())
        digest = hashlib.sha256(payload).hexdigest()
        tmp = folder/(cell+".tmp")
        tmp.write_bytes(payload)
        tmp.replace(folder/(cell+".json.gz"))
        tmp.write_text(digest+"\n")
        tmp.replace(folder/(cell+".sha256"))
        lock.unlink()
        print("VM_DONE", cell, digest, flush=True)
    except BaseException:
        lock.rename(folder/(cell+".failed"))
        raise

inkling_entry()
```

### B. 评分进程

G0 导入加载器和 CUDA，执行版本校验。其他格用固定 revision 获取且仅加载三个必要文件。小配置按 Git blob OID 检查，大文件按 LFS SHA-256 逐块读取。每个样本记录实际访问序列的核验结果、四路门各自核对后合计的调用数和整段答案各 token 的 NLL。模型下载、哈希、加载与评分计时分开。这里是 eager、packed、无缓存、有 hook 的前向，不能当作部署速度。

**已在 Mac 实测分词**。固定 Base 的 `tokenizer.json` 整文件摘要与两版清单一致。用 `tokenizers==0.23.1` 对 8 条样本分别编码前缀和目标，8/8 与整串编码相同，共 136 个前缀 token、9 个目标 token。英文末例的空格属于目标 `" C"`。把它移到前缀会改变 ID。逐条 ID、来源与摘要见[核验清单](manifest.json)。正式换题另建版本，不能改完输入继续套用试跑的固定摘要。

```python
# file: kit/score.py
import collections, hashlib, json, os, platform, shutil, sys, time
from pathlib import Path
import psutil, torch, transformers, tokenizers, huggingface_hub, safetensors
import lpw_model as L

cell = sys.argv[1]
assert __debug__ and transformers.__version__ == "5.24.1"
assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()
torch.manual_seed(4090)
src = Path(L.M.__file__)
src_sha = hashlib.sha256(src.read_bytes()).hexdigest()
assert src_sha == "1c8e65b45a11c13ecad86c088105acd5e4567123ef6599844a95912d242e9f28"
env = dict(python=platform.python_version(),path=str(src),source=src_sha,
           torch=torch.__version__,cuda=torch.version.cuda,transformers=transformers.__version__,
           hub=huggingface_hub.__version__,tokenizers=tokenizers.__version__,
           safetensors=safetensors.__version__,gpu=torch.cuda.get_device_name(),
           capability=torch.cuda.get_device_capability(),chunk=L.CHUNK)
out = dict(env=env,free_disk=shutil.disk_usage(".").free,ram=psutil.virtual_memory().available,
           gpu_free=torch.cuda.mem_get_info()[0])
print("START",cell,out,flush=True)
cases = [
    ("盒中有3个球，又放入2个。现在有几个？答：","5"),
    ("初始颜色为红，改为蓝，再改为绿。最终颜色是","绿"),
    ("Python: len([7, 8, 9]) == ","3"),
    ("Python: (17 % 5) == ","2"),
    ('只补右方括号完成数组 [1,2',']'),
    ('补全 JSON，键 a 对应数字 7：{"a":','7}'),
    ("甲的代号是乙，乙的编号是42。甲的代号对应的编号是","42"),
    ("A maps to B. B maps to C. Starting at A, after two steps:"," C"),
]

def load_and_check(pin):
    start = time.monotonic()
    shard = "model-00001-of-00001.safetensors"
    names = ["config.json","tokenizer.json",shard]
    root = Path("models")/cell[0]
    if not all((root/n).is_file() for n in names):
        assert not (root/".from-drive").exists()
        huggingface_hub.snapshot_download(
            repo_id=pin["repo"],revision=pin["revision"],allow_patterns=names,
            local_dir=str(root.resolve()),token=False,max_workers=2)
        out["origin"] = "hub"
    else:
        flag = root/".from-drive"
        out["origin"] = "drive/"+flag.read_text().strip() if flag.exists() else "vm-cache"
    assert [p.name for p in root.glob("model-*.safetensors")] == [shard]
    out["fetch_s"] = time.monotonic()-start
    start = time.monotonic()
    hashes = {}
    for name in names:
        path, meta = root/name, pin["files"][name]
        assert path.stat().st_size == meta["bytes"]
        if meta["lfs_sha256"]:
            h = hashlib.sha256()
            with path.open("rb") as f:
                for block in iter(lambda:f.read(8*1024**2), b""):
                    h.update(block)
            assert h.hexdigest() == meta["lfs_sha256"]
        else:
            h = hashlib.sha1(f"blob {meta['bytes']}\0".encode()+path.read_bytes())
            assert h.hexdigest() == meta["oid"]
        hashes[name] = h.hexdigest()
    out.update(check_s=time.monotonic()-start,hashes=hashes,revision=pin["revision"])
    return root

def score(root,r):
    tok = tokenizers.Tokenizer.from_file(str(root/"tokenizer.json"))
    enc = lambda s: tok.encode(s,add_special_tokens=False).ids
    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    m = L.load_text_model(str(root),passes=r).eval()
    torch.cuda.synchronize()
    out["load_s"] = time.monotonic()-start
    assert not any(p.requires_grad for p in m.parameters())
    layers = m.model.layers
    assert len(layers) == 24 and m.config.loop_num_passes == r
    order, gates, handles = [], collections.Counter(), []
    expected = list(range(6))+list(range(6,18))*r+list(range(18,24))
    def track(name):
        def visit(module,args):
            gates[name] += 1
        return visit
    for i,layer in enumerate(layers):
        handles.append(layer.register_forward_pre_hook(lambda m,x,i=i:order.append(i)))
    for i in range(6,18):
        for port in ("q","k","v","mlp"):
            gate = getattr(layers[i],port+"_message_gate")
            handles.append(gate.register_forward_pre_hook(track(f"{i}.{port}")))
    start = time.monotonic()
    rows = []
    try:
        with torch.no_grad():
            for j,(prefix,target) in enumerate(cases):
                order.clear()
                gates.clear()
                a,b = enc(prefix),enc(target)
                assert a and b and len(a+b) <= 128 and a+b == enc(prefix+target)
                x = torch.tensor([a+b],device="cuda",dtype=torch.long)
                h = L.forward_hidden(m,x)
                logits = m.logit_softcap(m.lm_head(h[0,len(a)-1:-1]).float())
                assert logits.shape == (len(b),200058) and torch.isfinite(logits).all().item()
                assert order == expected
                assert all(gates[f"{i}.{p}"] == r-1 for i in range(6,18)
                           for p in ("q","k","v","mlp"))
                loss = torch.nn.functional.cross_entropy(logits,x[0,len(a):],reduction="none")
                rows.append(dict(id=j,prefix=a,target=b,top=logits.argmax(-1).tolist(),
                                 nll=loss.tolist(),visits=len(order),gate_calls=sum(gates.values())))
                print(cell,j,rows[-1]["nll"],flush=True)
    finally:
        for hook in handles:
            hook.remove()
    torch.cuda.synchronize()
    out.update(rows=rows,depth=r,score_s=time.monotonic()-start,
               peak_allocated=torch.cuda.max_memory_allocated(),
               peak_reserved=torch.cuda.max_memory_reserved())

cases_bytes = json.dumps(cases,ensure_ascii=False,separators=(",",":")).encode()
out["cases_sha256"] = hashlib.sha256(cases_bytes).hexdigest()
if cell == "G0":
    Path("cases.json").write_bytes(cases_bytes)
    Path("cases.sha256").write_text(out["cases_sha256"]+"\n")
else:
    pin = json.loads(Path("pins.json").read_text())[cell[0]]
    score(load_and_check(pin),int(cell[1]))
Path(cell+".raw").write_text(json.dumps(out,allow_nan=False))
```


### C. Mac 下载验收和配对

单格检查通过才将 `.part` 移为正式文件。完整汇总必须包含同一次 G0、B3、B2、M3、M2，拒绝缺失、同名错格、摘要错误、模型或输入漂移、深度不符和非有限数。重放另报误差。CLI 打印的 `VM_DONE` 摘要也应与本机 `VERIFIED` 一致。下面的摘要校验用于识别传输问题，不能替代独立的模型数值验证。

```python
# file: verify.py
from pathlib import Path
from statistics import mean
import gzip, hashlib, json, math, re, sys

assert __debug__
root = Path(__file__).resolve().parent
session = (root/"session.txt").read_text().strip()
kit = (root/"kit.sha").read_text().strip()
assert root.name == session and hashlib.sha256((root/"kit.zip").read_bytes()).hexdigest() == kit
pins = json.loads((root/"kit/pins.json").read_text())
arg = sys.argv[1]

def read(cell, incoming=False):
    assert re.fullmatch(r"G0|[BM](1|[23]r?)",cell)
    dst = root/(cell+".json.gz")
    src = root/(dst.name+".part") if incoming else dst
    data = src.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    assert sha == (root/(cell+".sha256")).read_text().strip(), (cell,"sha")
    d = json.loads(gzip.decompress(data))
    assert (d["run"],d["kit"],d["cell"]) == (session,kit,cell)
    assert d["env"]["source"] == "1c8e65b45a11c13ecad86c088105acd5e4567123ef6599844a95912d242e9f28"
    assert d["env"]["transformers"] == "5.24.1" and d["env"]["chunk"] == 8
    assert d["cases_sha256"] == "dbf188a16a4c5fc4748541dd4011e5c58a7af22da14cdaf8591e6a6512f89abf"
    assert math.isfinite(d["elapsed_s"]) and d["elapsed_s"] > 0
    if cell != "G0":
        g0 = read("G0")
        assert d["env"] == g0["env"] and d["cases_sha256"] == g0["cases_sha256"]
        pin, r = pins[cell[0]],int(cell[1])
        assert (d["revision"],d["depth"]) == (pin["revision"],r)
        required = ("tokenizer.json","config.json","model-00001-of-00001.safetensors")
        assert d["hashes"] == {n:pin["files"][n]["lfs_sha256"] or pin["files"][n]["oid"]
                               for n in required}
        assert [v["id"] for v in d["rows"]] == list(range(8))
        for v in d["rows"]:
            assert v["visits"] == 12+12*r and v["gate_calls"] == 48*(r-1)
            assert v["prefix"] and 0 < len(v["target"]) == len(v["nll"]) == len(v["top"])
            assert all(type(t) is int and 0 <= t < 200058
                       for t in v["prefix"]+v["target"]+v["top"])
            assert all(math.isfinite(t) and t >= 0 for t in v["nll"])
        ids = [[row["prefix"],row["target"]] for row in d["rows"]]
        raw = json.dumps(ids,separators=(",",":")).encode()
        assert hashlib.sha256(raw).hexdigest() == "e7763c9232e5655272507017336adf805587ec5cdab49d9011c002342ee64181"
    if incoming:
        if dst.exists():
            assert dst.read_bytes() == data, "refuse replacement"
        src.replace(dst)
        print("VERIFIED",cell,sha,{k:v for k,v in d.items() if k!="rows"})
    return d

def identity(rows):
    return [(v["id"],v["prefix"],v["target"]) for v in rows]

def summarize():
    first = read("B3")["rows"]
    deltas = {}
    for model in "BM":
        pair = {}
        for depth in "32":
            cell = model+depth
            rows = read(cell)["rows"]
            assert identity(rows) == identity(first), cell
            pair[depth] = [mean(row["nll"]) for row in rows]
            if (root/(cell+"r.json.gz")).exists():
                repeat = read(cell+"r")["rows"]
                assert identity(repeat) == identity(first)
                errors = [abs(x-y) for a,b in zip(rows,repeat) for x,y in zip(a["nll"],b["nll"])]
                flips = sum(x!=y for a,b in zip(rows,repeat) for x,y in zip(a["top"],b["top"]))
                print(cell,"max_abs_nll",max(errors),"changed_token_picks",flips)
        deltas[model] = [x-y for x,y in zip(pair["2"],pair["3"])]
    for j in range(8):
        print("sample",j,"G(B)",deltas["B"][j],"G(M)",deltas["M"][j])
    b,m = mean(deltas["B"]),mean(deltas["M"])
    print("PILOT_ONLY",session,"G(B)",b,"G(M)",m,"M-B",m-b)

if arg == "summary":
    summarize()
else:
    read(arg,True)
```

### D. Drive 分阶段保存和恢复

本段通过 `exec -f` 运行，支持小回执、两份公开模型、合成输入、配对汇总以及后续训练器生成的检查点包。写入前检查真实挂载和用户已建根目录，工作文件先在虚机本地关闭。复制时计算摘要，目标回读一致后才登记清单。DriveFS 可能有缓存，**同一挂载回读只能证明当前视图一致**。最后执行第 5 节的 flush 和独立复核。下次读入时先验清单、内容和来源。把恢复文件当作数据，不从 Drive 导入任意 Python 或执行反序列化对象。

```python
# file: drive_io.py
def inkling_storage():
    import hashlib, json, os, re, shutil, time
    from pathlib import Path
    assert __debug__
    run, old, op, item = (os.environ[k] for k in ("IB_RUN","IB_FROM","IB_ACTION","IB_ITEM"))
    rid = r"ib-[0-9]{14}-[0-9a-f]{6}"
    assert all(re.fullmatch(rid,i) for i in (run,old))
    mount = Path("/content/drive")
    assert os.path.ismount(mount), "Drive is not mounted"
    my = next((mount/n for n in ("MyDrive","My Drive") if (mount/n).is_dir()),None)
    assert my is not None
    base = my/"colab-lab/qwen4"
    assert base.is_dir(), "existing colab-lab/qwen4 missing, check account"
    assert base.resolve().is_relative_to(my.resolve())
    work = Path("/content")/run
    assert (work/"G0.sha256").is_file()
    if op == "probe":
        print("MOUNT_OK",base)
        return
    assert op in ("put","get","list") and (op!="put" or old==run)
    pins = json.loads((work/"pins.json").read_text())
    runs = base/"runs/inkling2"
    started = last = time.monotonic()
    budget = int(os.environ.get("IB_TRANSFER_LIMIT","600"))
    assert 1 <= budget <= 3600

    def digest(p, target=None):
        nonlocal last
        h = hashlib.sha256()
        with p.open("rb") as f:
            while block := f.read(8*1024**2):
                now = time.monotonic()
                if now-started > budget:
                    raise TimeoutError(item)
                if now-last >= 30:
                    print("TRANSFER",item,p.name,f.tell(),round(now-started),flush=True)
                    last = now
                h.update(block)
                if target is not None:
                    target.write(block)
        return h.hexdigest()

    def replicate(src,dst):
        assert src.is_file() and not dst.exists()
        with dst.open("xb") as f:
            expected = digest(src,f)
        assert src.stat().st_size == dst.stat().st_size and digest(dst) == expected
        return {"bytes":dst.stat().st_size,"sha256":expected}

    def checked(folder, label, names):
        raw = (folder/"manifest.json").read_bytes()
        key = hashlib.sha256(raw).hexdigest()
        assert key == (folder/"READY.sha256").read_text().strip()
        m = json.loads(raw)
        assert m["item"] == label and sorted(m["files"]) == sorted(names)
        if label != "cases":
            assert m["run"] == old
        return m["files"],key

    def publish(folder,label,local,names):
        assert folder.resolve().is_relative_to(base.resolve())
        if folder.exists():
            existing,key = checked(folder,label,names)
            for n in names:
                assert digest(local/n) == existing[n]["sha256"] == digest(folder/n)
        else:
            stage = folder.with_name(folder.name+".partial-"+str(time.time_ns()))
            stage.mkdir(parents=True,exist_ok=False)
            files = {n:replicate(local/n,stage/n) for n in names}
            raw = json.dumps(dict(item=label,run=run,kit=os.environ["IB_SHA"],files=files),
                             sort_keys=True).encode()
            key = hashlib.sha256(raw).hexdigest()
            (stage/"manifest.json").write_bytes(raw)
            assert digest(stage/"manifest.json") == key
            (stage/"READY.sha256").write_text(key+"\n")
            assert checked(stage,label,names)[1] == key and not folder.exists()
            stage.rename(folder)
            assert checked(folder,label,names)[1] == key
        print("ARCHIVE",folder.relative_to(base),key,flush=True)

    def check_hub(path, meta):
        assert path.stat().st_size == meta["bytes"]
        if meta["lfs_sha256"]:
            assert digest(path) == meta["lfs_sha256"]
        else:
            assert hashlib.sha1(f"blob {meta['bytes']}\0".encode()+
                                path.read_bytes()).hexdigest() == meta["oid"]

    model = item in ("B","M")
    if model:
        pin = pins[item]
        assert pin["repo"] == "thinkingmachines/Inkling-2-Mini"+("-Base" if item=="B" else "")
        assert re.fullmatch("[a-f0-9]{40}",pin["revision"])
        parent = base/"models"/pin["repo"]/pin["revision"]
        if op == "list":
            rows = [p.name for p in parent.iterdir() if re.fullmatch(rid,p.name)
                    and (p/"READY.sha256").is_file()] if parent.is_dir() else []
            print("MODEL_SOURCES",item,sorted(rows))
            return
        remote = parent/old
        local = work/"models"/item
        names = ["config.json","tokenizer.json","model-00001-of-00001.safetensors"]
        if op == "put":
            assert (work/(item+"3.sha256")).is_file()
            for n in names:
                check_hub(local/n,pin["files"][n])
    else:
        assert op != "list"
        remote = runs/old/item
        local = work
        if item=="report":
            names = ["summary.txt.gz"]
        elif re.fullmatch(r"C(22|32)-u[0-9]{6}",item):
            names = [item+".tar.gz",item+".sha256"]
        else:
            assert re.fullmatch(r"G0|[BM](1|[23]r?)",item)
            names = [item+".json.gz",item+".sha256"]
            if item=="G0":
                names += ["pins.json","cases.sha256"]
                if op=="put":
                    key = digest(work/"cases.json")
                    assert key == (work/"cases.sha256").read_text().strip()
                    publish(base/"datasets/inkling2"/key,"cases",work,["cases.json"])
        if op=="put" and item!="report":
            assert digest(local/names[0]) == (local/names[1]).read_text().strip()
    assert remote.resolve().is_relative_to(base.resolve())
    if op=="put":
        publish(remote,item,local,names)
    else:
        files,key = checked(remote,item,names)
        dest = local if model else work/"restored"/old/item
        tmp = dest.with_name(dest.name+".partial-"+str(time.time_ns()))
        assert not dest.exists()
        assert shutil.disk_usage(work).free > sum(v["bytes"] for v in files.values())+2**30
        tmp.mkdir(parents=True,exist_ok=False)
        for n in names:
            assert replicate(remote/n,tmp/n) == files[n]
        if model:
            for n in names:
                check_hub(tmp/n,pin["files"][n])
            (tmp/".from-drive").write_text(old+"\n")
        elif item=="G0":
            case_key = (tmp/"cases.sha256").read_text().strip()
            assert re.fullmatch("[0-9a-f]{64}",case_key)
            src = base/"datasets/inkling2"/case_key
            checked(src,"cases",["cases.json"])
            assert replicate(src/"cases.json",tmp/"cases.json")["sha256"] == case_key
        tmp.rename(dest)
        print("RESTORED",item,old,key,dest)
    print("TRANSFER_SECONDS",round(time.monotonic()-started,2))

inkling_storage()
```
