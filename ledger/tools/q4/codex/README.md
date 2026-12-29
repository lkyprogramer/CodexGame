# 从自己的 Codex 会话里取一个项目并打码

[`cx_mask.py`](cx_mask.py) 只在会话所有者的机器上运行：取出一个项目的会话，去掉密钥和个人信息，写成一个本地文件。它只打印计数，不联网，不上传。

## 准备

```bash
brew install betterleaks                       # 按 2.0.3 的报告格式编写
python3 -m venv ~/cxmask-env
~/cxmask-env/bin/pip install onnxruntime 'tokenizers<1' numpy huggingface_hub
~/cxmask-env/bin/hf download openai/privacy-filter config.json tokenizer.json onnx/model_q4.onnx onnx/model_q4.onnx_data \
  --revision 7ffa9a043d54d1be65afb281eddf0ffbe629385b --local-dir ~/privacy-filter   # 约 950 MB，脚本会核对哈希
```

再写一个名单文件，每行一个值：公司名和产品名（含包名里的写法）、客户名、同事的中文名、内部域名、用过的密码。

## 运行

```bash
~/cxmask-env/bin/python cx_mask.py --project <项目目录名> --known ~/cxmask-known.txt --model ~/privacy-filter --out ~/cxmask-out
```

输出 `sessions.jsonl`（打码结果）和 `review.txt`（最多 80 段随机抽样，一半是替换过的，一半是没发现内容的）。先看完 `review.txt`；有漏掉的值就补进名单、删掉输出目录里的两个文件再跑一次。

## 保证什么，不保证什么

- 查到的值在全部文本里替换；含中、高置信度密钥的工具输出整段删除；最后对结果重新扫描，仍有残留的文本删除。
- **不隐藏业务代码本身**，类名、表名、业务逻辑都会保留。
- 模型漏掉多数句子里的中文人名，所以同事姓名要靠 git 作者记录和名单。没有标记、也不像密钥的弱密码同样可能漏。
- 降低风险，不等于匿名。结果只用于自己的机器，不进本仓库。

## 测过什么（2026-12-29，只用编造的数据和公开源码）

- 植入 11 个值（GitHub 令牌、带符号的密码、内网 IP 和域名、手机、座机、邮箱、客户名、中英文人名）：全部去除；目录名相近的另一个项目没有混入；`password: string` 这类代码不变。
- 公开 Java 项目 420 个文件、261 万字符：4 个 CPU 核约 7 分钟。植入的 4 个人名里有 1 个（中文）在 29 处全部漏掉。
- 12 个中文名放进 4 种句式：在“由某某确认”里只找到 2–3 个，在“某某 昨天提交”里找到 9 个。
