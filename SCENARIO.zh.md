# 准备一个场景

English: `SCENARIO.md`

这份文件给准备新场景的人看，人写或 Agent 写都可以。一个场景有两样：一个**场景目录**，里面是程序、公开评估器、隐藏检查和它们用的数据；一个**场景文件** `scenarios/<name>.json`，用来描述这个目录。仓库里有一套能直接用的例子：`examples/sample-scenario/` 和 `scenarios/sample.json`（用 40 个公开点拟合一条曲线，隐藏检查再给另外 200 个点打分）。复制这套再改。

按本文件的章节顺序来做：

1. 搭好场景目录（第 1 节）。
2. 放进程序，定好哪些文件可以改（第 2 节）。
3. 写公开评估器（第 3 节）和隐藏检查（第 4 节）。
4. 写场景文件（第 5 节）。
5. 跑一遍检查（第 6 节）。

## 1. 场景目录

```
<scenario dir>/
  program/               要改进的程序：一个目录，文件和语言不限（第 2 节）
  evaluator.py           公开评估器（第 3 节）
  <public data>          评估器要读的内容，例如 data/train.json
  <hidden check>         用隐藏数据给 baseline（通常是初始程序）和候选打分的脚本，例如 check_hidden.py（第 4 节）
  <hidden data>          例如 hidden/test.json
  <fresh check>          可选。第二批隐藏数据，只在最终冠军上跑一次（第 4 节）
```

名字可以自己起，场景文件会说明哪个是哪个。启动时，工具包把程序目录和公开文件（`public_files`）复制进运行目录 RUN，Agent 在那里干活；再把整个场景目录复制进隐藏目录 HIDDEN，那里只有验证方能进。场景目录本身不会被改动。

场景文件可以放在 `scenarios/` 里（git 会忽略这里除 `sample.json` 以外的文件），也可以放在别处。启动器接受一个路径。

## 2. 程序

### 2.1 程序是一个目录

每个候选都是程序目录的完整副本（`RUN/records/candidates/<id>/program/`）。提案方从父代目录的一份副本开始改（`kevo_db.py checkout`）。`tools/kevo_db.py` 是运行用的版本库工具，Agent 通过它读写运行里的记录，见 `README.zh.md` 的「`tools/` 里的工具」。

- 目录大小没有上限。打开哪些文件，由提案方自己决定。
- `__pycache__`、`.git`、`node_modules`、`.ipynb_checkpoints`、`.DS_Store` 和 `*.pyc` 会被忽略，不复制。
- 程序一经 `add` 登记就不能再改：版本库把摘要写在 `meta.json` 的 `program_sha` 里，清掉之后运行写进去的缓存。文件如果在登记后被改过，`show`、`score`、接受判定和 `promote` 都会被拒绝。
- 目录里不能出现 `forbidden`（第 5 节）列出的名字，因为它会整份复制进 RUN。

### 2.2 哪些文件可以改

可改的文件在场景文件里声明（`editable`，第 5 节）。候选登记时（`kevo_db.py add`），版本库对照初始程序检查，违反规则就拒绝登记：

| 规则 | 用途 |
|---|---|
| 不匹配 `editable` 任一模式的文件，必须逐字节相同，也不能删除 | 冻结文件：运行入口、配置、固定数据 |
| 可改文件里如果有 `EVOLVE-BLOCK-START` / `EVOLVE-BLOCK-END` 行，只能改两个标记之间的内容。标记以外的部分，包括标记行本身，必须逐字节相同，换行符和文件末尾有几个换行都算在内。这个文件不能删除。一行里只要出现标记字符串，这一行就是标记行 | 在一个文件内部再划出可改范围 |
| 没有标记的可改文件，可以整份修改 | |
| 新增文件只有匹配 `editable` 才允许 | |

带标记的文件长这样（样例的 `predict.py`）：

```python
import math                       # 标记以外：逐字节不变

# EVOLVE-BLOCK-START
def predict(x: float) -> float:   # 标记之间：可以改
    return 0.5 * x + 0.5
# EVOLVE-BLOCK-END

if __name__ == "__main__":        # 标记以外：逐字节不变
    print([round(predict(x / 2), 3) for x in range(-4, 5)])
```

每次被拒绝的 `add`，不论原因是上面这些规则、读取规则、`CHANGE.md` 超过 2,500 字符，还是参数写错，都会在 `RUN/records/events.jsonl` 里记成一条 `add_refused` 事件。工具包比较两条谱系有多接近时，比的也是 EVOLVE-BLOCK 划出的这些区域。

### 2.3 程序接口

评估器得知道怎么运行程序，这个由场景作者来定：评估器调用的入口是什么（一个函数、一个脚本或一条命令），输入和输出是什么，程序怎么运行（直接导入、子进程、stdin 和 stdout）。这些要写进 `task` 给提案方看，也写进 `eval_desc`。

能做到的话，把入口放在提案方改不到的地方：放进冻结文件（delivery-eta 由冻结的 `main.py` 调用 `parse_record` 和 `estimate`），或者放在 EVOLVE-BLOCK 外面。样例把 `predict` 放在标记里面，靠 `task` 里的 "keep the function name predict" 约束；函数被改名后得 0 分。

## 3. 公开评估器

### 3.1 它用来做什么

评估方给每个候选跑一次评估器（`run_eval.sh <program dir>`，里面执行的是 `eval_cmd`），记下 `score_key` 里的分数。提案方看这个分数和评估方写的报告（`EVAL.md`），决定下一步怎么改。候选留不留不看这个分数，看隐藏检查（第 4 节）。评估方可以发布改进过的评估器副本（`e1`、`e2`……，思路来自 `evaluator_hint`），每个分数都记着出自哪一版。

### 3.2 一次评估做哪几步

以样例的 `evaluator.py` 为例，括号里是行号：

1. 读公开数据。数据按评估器自己所在的位置去找（第 44 行）。
2. 按场景定好的方式运行程序（2.3 节），只把输入交给它。样例把所有 x 经 stdin 交给一个子进程，子进程逐个调用 `predict(x)`（第 15-21 行、第 26-31 行）。答案一直留在评估器里。
3. 检查输出：程序崩溃、超时、返回的个数不对或出现非有限值，都给 0 分（第 32-36 行）。
4. 拿输出和答案比，或按任务里的约束检查，把结果换算成一个分数（第 37-38 行：`1 / (1 + RMSE)`）。
5. 打印一个 JSON 对象，里面有分数和诊断信息（第 45-47 行）。

### 3.3 必须满足的要求

| 要求 | 原因 |
|---|---|
| 接收的是程序**目录**。在 stdout 打印一个 JSON 对象，`score_key` 里是数字分数，越高越好 | 评估方记录的就是这个数 |
| 通过 `EVALDIR` 或自己文件所在的位置找数据，不依赖当前工作目录 | 每个评估器版本是单独目录里的一份副本，实际运行时工作目录在别处 |
| 评估器和它的数据要能自己跑起来，只用 `public_files` 列出的文件 | 复制进 RUN 的只有这些文件 |
| 只把输入交给程序，不把答案交给它 | 分数必须来自程序自己算出的结果 |
| 运行程序要有时间上限（样例：子进程，10 秒）。程序崩溃、超时或输出无效时给低分（例如 0），评估器自己不能因此退出 | 评估方必须能给每个候选打出分，包括卡住不动的候选 |
| 同一个程序评估多次，分数相同；或者事先知道分数会差多少 | 上升幅度小于这个差值，不算进展。要设 `rise_margin`，并在 `evaluator_hint` 里写明差值 |

### 3.4 建议这样做

- 把打分写成一个函数（样例里的 `score(program_dir, items)`），让隐藏检查直接导入它。这样两边运行程序、计算分数的方式完全一样，只有数据不同（`check_hidden.py` 第 12 行）。
- 除了分数，再打印一些诊断信息（样例里是 `rmse`、`validity`）；程序失败时在 stderr 打印一行原因。评估方根据这些写报告。
- 分数要能体现改对了一部分，例如误差大小、答对的比例，不要只有通过和不通过两档。报告里的 `normalised_gain` 假定分数不超过 1。
- 评估器写得简短、直白。评估方要读它，还会改它的副本。
- 评估器要调用模型（LLM 评审或决策模型）的，打印每次的花费。判定怎么事先核对、调用失败时怎么处理、怎么避免候选去迎合判定，见 `MANUAL.zh.md` 第 3.1 节。

## 4. 隐藏检查

### 4.1 它用来做什么

候选留不留由隐藏检查决定：隐藏分不低于本谱系冠军，就接受。验证方在 HIDDEN 里那份完整的场景目录副本中运行它，只有这个角色能看到隐藏数据。一次运行中，隐藏检查始终不变。

### 4.2 要求

- 场景文件里写一条 shell 命令，字段是 `verify_cmd`。`CAND` 会换成候选程序目录的绝对路径，`{PYTHON}` 换成场景用的 Python。命令在场景目录的副本里执行，相对路径可以用。
- 同一次调用里，给 baseline（通常就是初始程序）和候选都打分，打印两个数，并说明候选有没有正确跑完。越高越好。输出格式不限，`verify_desc` 告诉验证方怎么读。样例打印的是一个 JSON 对象。
- 用的数据要和公开评估器不同，免得程序只靠贴合公开数据把分数做高。
- 运行程序和计算分数的方式要和公开评估器一样，只换数据（样例直接从 `evaluator.py` 导入 `score()`）。
- 不读场景目录以外的文件，也不往场景目录里写任何东西。验证方运行时会设置 `PYTHONDONTWRITEBYTECODE=1`；检查如果自己再启动 Python 进程，要加上 `-B`，或设置 `sys.dont_write_bytecode`，避免在候选旁边写出文件。
- 检查要花钱时（例如调用模型），把花费打印出来，验证方会记上。调用模型的检查，见 `MANUAL.zh.md` 第 3.1 节。

### 4.3 fresh 检查（可选）

`final_cmd` 的形式和 `verify_cmd` 相同，用的是第三批数据，`CAND` 换成冠军的程序目录。它只在最终冠军上跑一次，所以这个分数没有参与过任何挑选。`final_desc` 说明怎么读它的输出。不配 fresh 检查，一次运行就只有隐藏分；隐藏分参与了接受判定，读数偏乐观。

## 5. 场景文件 `scenarios/<name>.json`

字符串里可以用 `{KIT}`（本仓库）、`{SCENARIOS}`（`params.json` 里的 `paths.scenarios_root`）和 `{PYTHON}`，启动器会把它们替换掉。其他 Agent 会读到的字段会进入 RUN，所以这些字段里不能有隐藏数据、隐藏答案，也不能有从隐藏数据里取出来的值。启动器在创建任何目录之前，先检查 5.1 节的字段。

### 5.1 东西在哪里

| 字段 | 必填 | 内容 |
|---|---|---|
| `scenario_dir` | 是 | 场景目录的路径 |
| `program_dir` | 否，默认 `program` | 初始程序目录，相对场景目录。不能写成场景目录本身 |
| `editable` | 是 | 允许修改的文件，glob 模式，路径相对 `program_dir`。例如 `["predict.py"]`、`["src/*.py", "prompts/*.txt"]`。`*` 也匹配 `/`。至少要匹配到一个已经存在的文件（2.2 节） |
| `public_files` | 是 | 用空格分开的路径（文件或目录），复制进 RUN 给评估器用：评估器本身和它的数据。程序目录会另外复制。只有评估器确实要用到程序目录里的文件时，才把那些文件也列在这里 |
| `forbidden` | 是 | 用空格分开的文件名或目录名，可以用 glob。这些名字绝不能出现在 RUN 里（隐藏检查、隐藏数据、造数据的脚本）。按名字匹配，不按文件内容。复制进 RUN 的公开文件（`work/evaluator`）或程序目录里如果出现其中一个，setup 会失败。之后不再扫描整个 RUN，所以运行结束后要再查一次（`MANUAL.zh.md` 第 6 节） |
| `eval_cmd` | 否，默认 `{PYTHON} EVALDIR/evaluator.py PROGRAM` | 公开评估命令。`EVALDIR` 是当前这份评估器所在的目录，`PROGRAM` 是候选的程序目录。命令里必须有 `PROGRAM` |
| `score_key` | 否，默认 `combined_score` | 评估器打印的 JSON 里，放分数的那个字段 |
| `scenario_python` | 否，默认 `params.json` 的 `paths.python` | 场景自己的解释器，给工具包 `.venv` 里没有的包用。本文件里的 `{PYTHON}` 和默认的 `eval_cmd` 用它，工具包自己的工具不用 |
| `verify_cmd` | 是 | 隐藏检查的命令，里面要有 `CAND`（4.2 节） |
| `final_cmd` | 否 | fresh 检查的命令（4.3 节） |
| `env_exports` / `verify_env` | 否 | 给公开评估器 / 隐藏检查的环境变量，写成 `export A=b && export C=d`（例如区域和模型 id） |

### 5.2 写给 Agent 看的说明

| 字段 | 必填 | 谁读 | 内容 |
|---|---|---|---|
| `task` | 是 | 提案方、评估方、谱系管理方 | 改什么；程序有哪些规则（允许用的模块、时间上限；可改文件和 EVOLVE-BLOCK 不必再写，每次提案的 brief 都会打印）；每个程序文件做什么；评估器怎么运行程序（2.3 节）；分数怎么定义；初始分数。还要写明评估由评估方来跑，提案方不跑评估 |
| `eval_desc` | 是 | 评估方、谱系管理方 | 评估器会打印什么，以及每个公开文件是什么 |
| `evaluator_hint` | 是 | 评估方 | 改进公开评估器的思路。公开评估器可以改，隐藏检查任何时候都不改 |
| `verify_desc` | 是 | 验证方 | 怎么读隐藏检查的输出：哪个数是 `baseline_hidden`，哪个是 `cand_hidden`，什么情况下 `cand_ok` 为 false，要跑多久 |
| `final_desc` | 配了 `final_cmd` 时 | 验证方 | 怎么读 fresh 检查的输出 |
| `proposer_guidance` | 否 | 提案方 | 场景知识：已知有效的方向、主要的风险 |
| `manager_hint` | 否 | 谱系管理方 | 场景知识，最多 1,500 字符。只加在它的 PLAN、DECISION、SYNTHESIS 三类调用上（见 `MANUAL.zh.md` 第 4 节） |

### 5.3 运行控制

| 字段 | 必填 | 内容 |
|---|---|---|
| `rise_margin` | 否，默认 0 | 隐藏分上升多少才算有进展（例如一道测试题的分值） |
| `eval_budget` | 否 | 一句话：公开评估的花费上限，以及一次评估要多少钱 |
| `free_check` | 否 | 提案方可以自己跑的免费、结果确定的预检。`EVAL0` 是第一版评估器的 `run_eval.sh`，`CAND` 是提案方的草稿。只在「崩溃的程序绝不能送到评估器」时才需要 |
| `kit_tools` | 否 | 一套改过的工具包工具，用来代替 `paths.kit_tools`。只给开发工具包的人用 |

### 5.4 `_note`（写给人看）

`_note` 是可选的自由文本，给读场景文件的人看；启动器忽略它，任何 Agent 都看不到。里面写：分数为什么能代表你要的结果（逻辑推导，或者离线分数和实际结果排序一致的历史数据）；用模型判定时，判定和人工标注的一致率以及选定的阈值（`MANUAL.zh.md` 第 3.1 节）；给 Agent 传了哪些可选说明、为什么传，用了哪些启动选项（`MANUAL.zh.md` 第 4.1 节）。

运行规模（`candidates`、`lineages` 等）不写在场景文件里。它们来自 `params.json` 的 `defaults`、一个 preset（`--preset`），或启动器的选项。

## 6. 交出去之前先检查

在仓库根目录运行下面这些命令（把名字换成你的）。全部都要成功。

```
K=$(pwd); P=$K/.venv/bin/python; S=$K/examples/sample-scenario
$P $S/evaluator.py $S/program                   # 一行 JSON，里面有 combined_score
(cd /tmp && $P $S/evaluator.py $S/program)      # 换到别的目录运行，结果相同
(cd $S && $P check_hidden.py program program)   # baseline 和候选相等
# 会崩溃的程序，两边都应得到 0 分，评估器自己不能打出 traceback
# 启动一次测试（只做 setup，不提交 Workflow），并检查 editable 规则：
$P tools/kevo_launch.py scenarios/<name>.json <test_run_id> > /dev/null   # setup 成功
DB="$P ~/workspace/kiro-evolve-work/<test_run_id>/setup/tools/kevo_db.py"; D=$K/.tmp/rule-test/program
$DB checkout --id init --to $D && $DB check-program --program $D               # 没改过的副本：ok true
# 在 $D 里改一个冻结文件，或改 EVOLVE-BLOCK 以外的代码：check-program 必须打印 ok false
# 然后删掉 $D，以及这次测试建出来的三个 <test_run_id> 目录
```

另外用手核对三件事：`public_files` 里没有 `forbidden` 列出的名字；`task` 和 `eval_desc` 里没有隐藏文件的名字，也没有隐藏数据里的值；`task` 里写的初始分数和评估器实际打印的一致。上面的命令按默认格式写。如果你自己写了 `eval_cmd`，用同样的方式跑一遍，把 `EVALDIR` 和 `PROGRAM` 填上。
