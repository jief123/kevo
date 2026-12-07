# Kiro Evolve 使用手册

English version: `MANUAL.en.md`

Kiro Evolve 在 Kiro Crew 上用多个 Agent 迭代改进一个程序：提案方改程序，评估方用公开评估器打分，验证方用隐藏检查判定是否接受，谱系管理方决定方向。流程参照 OpenEvolve，一次运行就是一个 Kiro Crew Workflow。本手册讲怎么用；项目概览见 `README.zh.md`；规则细节见 `KIRO_CREW.md`（给跑这个工具包的 Kiro Crew 会话看的说明）、`SCENARIO.zh.md`（场景规范）和 `CONTRACT.md`（流程契约）。

## 适用范围

Kiro Evolve 适合结果可以预先算出来的场景：给定一个候选程序，评估器在离线数据上就能算出它的效果。进化器会尽力把这个分数推高，所以分数能不能代表你要的结果，由场景作者判断，并把依据写进场景文件的 `_note`。依据可以是逻辑推导，也可以是历史数据：离线分数和实际结果的排序一致。

适合的场景：

- 评估器能自动打分，分数能分出部分正确（不是只有对错两档）；
- 一次评估在分钟级以内，费用可以接受；分数有波动时，用 `rise_margin` 和 `eval_budget` 控制；
- 有一批隐藏数据，和公开数据分开。

例子：

- 样例场景（曲线拟合）；
- sensor-anomaly（传感器异常点检测）：隐藏分 0.4402 → 0.9936；
- delivery-eta（配送用时估计，程序目录里有两个可改文件）：六次运行，隐藏分都从 0.3848 升到 0.9701-0.9842。

不适合的场景：

- 结果只能靠人判断，或者只有上线后才能看到；
- 一次评估要几小时，或者很贵；
- 第一个候选就能拿满分（例如 A + B），没有可进化的空间。

结果要上线才能确定的问题，可以只把其中能离线算出结果的部分交给工具包，例如排序系统里的召回加速：召回率不降，延迟下降。

## 1. 使用前提

| 项目 | 要求 |
|---|---|
| Kiro Crew | 能用 `workflow_run` 启动 Workflow；Workflow 的 Agent 只能在 `~/workspace(s)` 或 `~/workplace(s)` 下的目录里运行，所以三个运行目录默认放在 `~/workspace` 下 |
| 模型 | 6 个角色 Agent 都用 `claude-opus-5.5`（`agents/*.json` 的 `model` 字段） |
| Python | 3.12，用 uv 建虚拟环境：`uv venv .venv --python 3.12 && uv pip install -r requirements.txt` |
| 校验器 | `tools/kevo_validate.py` 调用 Kiro Crew 自带的 Python（`~/.kiro/crew-venv-current`） |

## 2. 整体流程

1. 准备场景：一个场景目录加一个场景文件 `scenarios/<名称>.json`，按 `SCENARIO.zh.md` 的要求写。
2. 决定给 Agent 的场景说明和运行规模：写在场景文件和启动选项里（第 4 节）。模板和工具一律不改。
3. 启动：启动器建好运行目录和角色 Agent，再用 `workflow_run` 提交模板的打包文件 `template/kiro_evolve_v7.packed.py`，所有场景用同一个文件。
4. 运行中查看进度，结束后看结果和报告。
5. 在 Workflow 之外复评冠军，确认结果有效。

第 2-5 步可以交给一个 Kiro Crew 会话去做。在新会话里发：

```
读 KIRO_CREW.md，照着做，场景用 scenarios/<名称>.json，规模 M=<数>。
```

场景也可以让 Agent 准备：让它读 `SCENARIO.zh.md`，说明任务、数据从哪里来、分数怎么定义。

### 2.1 一个候选是怎么产生的

每条谱系同一时间只有一个候选在做。每次提案前，Workflow 先定这一次的**模式**，再由 `kevo_db.py brief` 生成发给提案方的任务说明（brief）。brief 里有：谱系方向、场景的 `task`、模式说明、一份必读清单，以及登记命令。

必读清单包括：父代的程序目录、`CHANGE.md` 和 `EVAL.md`；`digest` 的输出；本谱系最近最多 3 个被拒的尝试；最新一份谱系管理方的决策说明；评估方的 `notes.md`。模式是 recombine 时，另加重组对象。

`digest` 是版本库的汇总，由 `kevo_db.py digest` 打印，不含隐藏分。内容有：每个候选一行（谱系、父代、模式、接受还是拒绝、公开分和评估器版本、`CHANGE.md` 和 `EVAL.md` 的第一行），每条谱系的冠军、方向和开关记录，决策说明的文件列表，当前评估器版本。常规提案只看自己谱系的部分，综合阶段的提案看全部谱系。

模式由 Workflow 的固定代码按「停滞」次数选。停滞次数是本谱系自从隐藏分上一次上升超过 `rise_margin` 以来做完的候选数；打平会被接受，但不算上升。

| 模式 | 什么时候用 | 要求提案方做什么 |
|---|---|---|
| start | 谱系的第一个候选 | 以谱系方向为核心改动，不重复别的谱系的工作 |
| refine | 没有停滞 | 修父代在没见过的数据上最主要的弱点，保留让它胜出的部分 |
| bold | 停滞 2 次及以上，且上一次不是 bold | 在谱系方向内换一种明显不同的做法，可以从父代出发，也可以从初始程序出发；避开被拒过的方向 |
| recombine | 停滞 1 次及以上，且有重组对象 | 把重组对象里最有用的一个想法并入父代，只并这一部分 |
| explore | 停滞 1 次及以上，且没有重组对象 | 改一个本谱系最近几次没有动过的部分 |
| synthesis | 综合阶段 | 从全程最好的程序出发，读所有谱系，把站得住的部分组合起来，避开任何谱系里被拒的做法 |

重组对象是本谱系被拒的尝试里隐藏分最高的一个，不含冠军。Workflow 只把它的 id 告诉提案方，不给分数。同一个尝试最多当 2 次重组对象。

模式的选法和说明文字写在模板里，是测试过的固定值，场景不改。

## 3. 准备场景

场景目录的结构、评估器和隐藏检查的接口、场景文件每个字段的含义，都在 `SCENARIO.zh.md`。仓库带一个免费的小例子：`examples/sample-scenario` 和 `scenarios/sample.json`（曲线拟合，一次评估约 1 秒）。

场景目录放在 `params.json` 的 `paths.scenarios_root` 下（默认 `~/workspace/kiro-evolve-scenarios`），场景文件里用 `{SCENARIOS}/<目录名>` 引用；也可以用 `{KIT}`（本仓库）或绝对路径。

### 3.1 评估器调用模型

分数要靠语义判断时（例如问答的答案和参考答案是不是同一个意思），评估器和隐藏检查可以调用模型。工具包不关心分数怎么算，只读 `score_key` 字段，所以不需要改任何代码，下面这些都写在场景目录和场景文件里。

可选的判定方式：

| 方式 | 回答形式 | 花费 | 同一输入重复调用 |
|---|---|---|---|
| LLM 评审（例如 Bedrock 上的模型） | 生成文本，评估器自己解析 | 按 token 计费 | 结果可能不同 |
| 决策模型 Jev（托管） | 是/否概率、选项、分档 | 托管服务，计费待确认 | 待验证 |
| 决策模型 Strands Decider（开源，本地运行） | 同上，`POST /v1/systemone` | 免费，占本机内存 | 本机 5 次重复结果相同 |

Strands Decider 的安装和服务方式见 [strands-labs/strands-decider](https://github.com/strands-labs/strands-decider)。本仓库的 `examples/decider-judge` 是一个问答等价判定的助手：安装、启动服务、用人工标注校验判定，以及在评估器里调用。

场景文件里的配置：

- 模型 id、区域、服务地址写在 `env_exports`（公开评估器）和 `verify_env`（隐藏检查）里。
- 评估器和隐藏检查打印每次的花费（`SCENARIO.zh.md` 3.4 节和 4.2 节），`eval_budget` 写一句公开评估的花费上限和单次花费。
- 判定结果有波动时，`rise_margin` 至少取重复评估同一程序时分数的差值。
- 模型调用失败（服务没起、超时、限流）属于评估器的错误，评估器应报错退出，不要输出 0 分；0 分会被当成候选程序差。

先验证判定本身：找 50-100 条人工标注过的样本（参考答案、候选答案、是否等价），量出判定和人工标注的一致率，选定阈值，结果写进 `_note`。判定和人工标注不一致时，进化会把分数推向判定的偏差。

问答等价判定的推荐做法：先做规范化后的精确匹配（小写、去标点和冠词），匹配上直接算对；匹配不上的再问模型一个是/否问题，用概率或阈值计分。这样大部分样本不调用模型，花费和波动都小。只用 token F1 的问题：`NYC` 对 `New York City` 得 0，`George W. Bush` 对 `George H. W. Bush` 得 0.857。

防止候选程序钻判定的空子：

- 只把程序的最终答案交给判定，并限制长度。程序可能在输出里写给评审看的话，或者一次列出多个答案。
- 判定的问题和阈值固定在评估器文件里；在 `evaluator_hint` 里写明评估方改进公开评估器时哪些不能改（判定问题、阈值、模型）。
- 隐藏检查换一个模型或一种问法，再保留一个不依赖模型的指标（例如精确匹配率）一起报告。两者差距变大，说明候选在迎合公开判定。

参考测量（14 对手写的问答样例，不代表准确率）：Strands Decider 2B（`strands-decider-2B-qwen3.5-v1-2610`，下载 4.5 GB，服务进程占内存 8.2 GB），16 核 aarch64 CPU，一个是/否问题约 1.0 秒。阈值 0.5 时判对 12 对，token F1 ≥ 0.5 判对 6 对。判错的两对：`Apple Inc.` 对 `Apple Records`（0.80），`Marie Curie` 对 `Marie and Pierre Curie`（0.80，只答出一半，标注为不等价）。

## 4. 场景说明、规模与启动

builder 不改任何代码。模板 `template/kiro_evolve_v7.py` 对所有场景原样运行，模式说明、模式选择、重组对象的选择和综合重点都是测试过的固定值。场景之间的差别只有三处：场景文件、给 Agent 的场景说明（也写在场景文件里）、启动选项。

### 4.1 给 Agent 的场景说明（builder 自己决定传不传）

| 字段 | 谁收到 | 必填 |
|---|---|---|
| `evaluator_hint` | 评估方的 OPTIMIZE 调用（改进公开评估器时） | 是 |
| `proposer_guidance` | 每次提案方调用 | 否 |
| `manager_hint` | 谱系管理方的 PLAN（第一次规划）、DECISION（每次谱系决策）、SYNTHESIS（每批综合安排）三类调用；提案方不直接收到，只通过管理方写的谱系方向间接受影响 | 否，最多 1,500 字符 |

管理方自己能读任务说明、初始程序（`records/candidates/init/` 下）、公开评估器，以及运行中每个候选的判定、`CHANGE.md` 和 `EVAL.md`。谱系怎么分、方向怎么调，由它根据这些材料自己决定。所以 `manager_hint` 只在这种情况下传：有影响谱系划分或进展判断的事实，而这些事实从任务说明和公开文件里看不出来。

`manager_hint` 可以写：
- 评估噪声：同一个程序重复评估时分数相差多少（例如"两次之间相差 0.03-0.07"），管理方据此判断一个小幅上升算不算进展。
- 评估成本或耗时：单次评估的费用或时间，管理方据此决定开几条谱系。
- 程序里哪些部分可以独立修改，但只限于从代码结构看不出来的情况。
- 已知的失败方式，例如"运行时间接近上限会被判 0 分"。

`manager_hint` 不能写：
- 隐藏数据、隐藏检查的形式或任何隐藏分。
- 指定的谱系方向或分工，例如"L1 做布局"。谱系划分是管理方的工作。
- 任务说明里已经有的内容。重复写只会占用管理方的上下文。

`proposer_guidance` 写所有提案都应考虑的领域知识，例如已知有效的方向和常见的坑，同样不能含隐藏信息。注意：写得太具体（直接给出解法）会让各条谱系都走同一条路（推定，未做对照）。`evaluator_hint` 写公开评估器可以怎么改进，例如重复评估以降低噪声、补充报告的指标；隐藏检查任何时候都不改。

传了哪些说明、为什么传，以及用了哪些启动选项，记在场景文件的 `_note` 里。

### 4.2 启动

以下命令都在仓库根目录运行，`P=.venv/bin/python`。

```
$P tools/kevo_launch.py scenarios/<名称>.json <run_id> [选项]
```

启动器选项（不给则用 `params.json` 的 `defaults`）：

| 选项 | 含义 |
|---|---|
| `--preset 名称` | 用 `params.json` 里 `presets.名称` 的规模（仓库自带 `sample`） |
| `--preset-file F` | 同时在 JSON 文件 F 里查找 `--preset`（用于和场景一起放在仓库外的规模配置） |
| `--candidates M` | 常规候选总数，各谱系先到先得 |
| `--lineages N` / `--max-lineages N` | 建议的初始谱系数 / 上限（上限不超过 4：Workflow 同时最多跑 4 个 Agent 调用） |
| `--synthesis true\|false` / `--synthesis-max N` | 是否开综合阶段 / 综合候选上限（不计入 M）；`--synthesis` 只有写 `false` 才关闭 |
| `--eval-evidence N` | 每积累 N 个新判定，调用一次评估器优化（0 = 不优化） |

启动器把 args 作为一个 JSON 对象打印到 **stdout**（同时写到 `<HIDDEN>/setup/launch_args.json`）；它建好的角色 Agent 清单是另一个 JSON 对象，打印到 **stderr**。取 args 时不要把两路输出合并（`2>&1`），例如 `kevo_launch.py ... > args.json 2> agents.json`。在 Kiro Crew 里调用 `workflow_run`：`source` 是 `template/kiro_evolve_v7.packed.py` 的全文，`args` 是这个 JSON 对象（对象，不是字符串）。启动失败要换一个新的 `run_id`，或删掉这次建的三个目录。

`workflow_run` 只接受内联的脚本文本。打包文件约 4.5 万字符，超过某些 Agent 工具一次读文件的上限，要分段读完，再原样传入（包括一个空格的缩进和 `clean()` 里的两个非 ASCII 引号）；提交后用下面的命令核对。

提交后可以核对实际提交的脚本与打包文件一致（宿主会去掉末尾换行）；同一个文件里的 `args` 也可以这样和启动器的 stdout 比对：

```
python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['source'].rstrip()==open(sys.argv[2]).read().rstrip())" \
  ~/.kiro/crew/workflows/runs/<wf_id>.json template/kiro_evolve_v7.packed.py
python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['args']==json.load(open(sys.argv[2])))" \
  ~/.kiro/crew/workflows/runs/<wf_id>.json args.json   # args.json：启动器 stdout 存下的文件
```

修改模板本身属于工具包开发，不是 builder 的工作：改完要跑 `tools/kevo_validate.py`、`dev/repeat_mock.sh`、`dev/check_db.sh`，再用 `tools/kevo_pack.py` 重新生成 `template/kiro_evolve_v7.packed.py`，并在 `VERSION.md` 写版本说明。

## 5. 运行中

三个目录都在仓库外，位置由 `params.json` 的 `paths` 决定，也可以用环境变量 `KEVO_RUN_PARENT`、`KEVO_HIDDEN_PARENT`、`KEVO_REPORTS_PARENT` 改。

| 目录 | 默认位置 | 内容 | 谁能看 |
|---|---|---|---|
| RUN | `~/workspace/kiro-evolve-work/<run_id>` | 候选程序、公开评估器各版本、事件日志、谱系和决策记录 | 所有角色 |
| HIDDEN | `~/workspace/kiro-evolve-verify/<run_id>` | 完整场景（含隐藏数据）、隐藏分台账 | 只有验证方和报告方 |
| 报告 | `~/workspace/kiro-evolve-reports/<run_id>` | 进化图和运行报告，含隐藏分 | 给人看 |

看进度：Kiro Crew 的 `workflow_status(<wf_id>)`（可能滞后；运行文件 `~/.kiro/crew/workflows/runs/<wf_id>.json` 最后是一条 `run_finished` 事件，其 `data.result` 就是下面的结果，`data.duration_s` 是 Workflow 耗时），或读 `RUN/records/events.jsonl`（每个候选的认领、打分、判定）和 `RUN/records/lineages`。不要把 HIDDEN 或报告目录里的内容复制进 RUN，否则提案方能看到隐藏分。

## 6. 结果与有效性检查

Workflow 结束后，`workflow_result(<wf_id>)` 返回的主要字段：

| 字段 | 含义 |
|---|---|
| `final_champion` / `final_champion_hidden` | 最终冠军和它的隐藏分；隐藏分相同时保留较早谱系的冠军，只打平的综合候选不会替换它（`synthesis.champion` 是综合谱系自己的冠军） |
| `baseline_hidden` | 初始程序的隐藏分：第一次 baseline 读数，取自候选 `baseline_from` 的检查；`baseline_readings` 是全部读数的 [次数, 均值, 最小, 最大]；`champion_paired_baseline` 是冠军那次检查里的读数 |
| `normalised_gain` | (冠军 - baseline) / (1 - baseline) |
| `final_check` | 场景有 fresh 集时，冠军在 fresh 集上的分数（其中 `note` 截到 400 字符） |
| `per_lineage`、`candidates`、`timeline` | 每条谱系和每个候选的过程 |
| `stopped`、`warnings` | 为空表示正常结束 |
| `role_agents` | `unchanged: true` 表示角色 Agent 运行中没有被改 |

报告目录里有：`report.html`（中英文切换的运行报告，按 setup、每次 manage、optimize、综合分节）、`report.zh.md` 和 `report.en.md`、`evolution.html`（进化图）、`evolve-summary.md` 和 `synthesis-summary.md`（谱系管理方的阶段小结），以及 `evolution.json` 和 `report-outline.json`（进化图和报告所用的数据）。报告里的时间段是 `events.jsonl` 第一条到最后一条记录；fresh 检查、进化图和报告都在这之后，所以 Workflow 耗时以 `run_finished` 的 `data.duration_s` 为准。

确认结果有效，至少做以下检查：

1. 冠军的隐藏分高于 baseline，并且高出的量大于 `rise_margin`。
2. 在 Workflow 之外复评：进入场景源目录（不是 HIDDEN），用启动器打印的 args 里的 `verify_cmd`（其中 `{PYTHON}` 已经替换好；args 的 `python` 字段是实际用的解释器，`scenario_python` 字段保持场景文件里的原值），像验证方一样设置 `PYTHONDONTWRITEBYTECODE=1`，把 `CAND` 换成 `RUN/records/candidates/<冠军id>/program` 运行，打印的两个分数都应与 Workflow 报告的相同：baseline（第一个参数，即场景源目录里的初始程序）和候选。有 fresh 集时对 `final_cmd` 做同样的事。
3. RUN 里没有隐藏文件：在 RUN 里查找名称匹配 `forbidden` 各项的文件和目录（例如 `find RUN -name <项>`），应无结果（启动时的检查只覆盖 `work/evaluator` 和程序目录）。按名称查，不按内容查：`hidden` 这类词本来就会出现在 RUN 的文字里。场景的作者还可以用脚本在 RUN 里搜索隐藏数据的原文，只输出命中次数。
4. 程序规则：`RUN/records/events.jsonl` 里每次被拒的登记都是一条 `add_refused` 事件（id、谱系、原因），不论违反的是哪条规则：程序规则、读取规则、id 重复、参数写错、`CHANGE.md` 超过 2,500 字符（运行报告的总览也会列出）。这些事件由存储工具自己在拒绝时写入，不依赖提案方，`dev/check_db.sh` 逐类测试过。`RUN/records/candidates/<id>/journal.jsonl` 是每次调用自己写的小结，其中 `ran` 列出这次调用运行过的命令，但不含完整输出。每个候选（包括 init）的 `meta.json` 都有 `program_sha`，即已登记程序的摘要。`RUN/setup/tools/kevo_db.py check-program --program RUN/records/candidates/<id>/program` 可以复查一个已登记的候选（要用 `RUN/setup/tools` 里的副本，它读取本次运行的 `editable`；仓库里的副本会拒绝运行）。
5. 同一个分数打平的候选不算改进；冠军只比同一谱系的上一个冠军高出不到 `rise_margin` 时，不算进展（工具包判断停滞用的也是这条规则）。评估有噪声时，这种差距按噪声看待；评估是确定性的，就如实写出高了多少、不足 `rise_margin`。

## 7. 续跑

运行中断时，用同一个打包文件再启动一次 Workflow，`args` 用 `<HIDDEN>/setup/launch_args.json` 的内容再加 `"resume": true`。续跑从版本库重建状态；已认领但没有判定的候选记为无效，占用的名额不退。

## 8. 耗时和花费参考

供估算用，不代表平均值。两个场景的评估都免费、确定。

| 场景 | 规模 | Workflow 耗时 | 隐藏检查花费 |
|---|---|---|---|
| sensor-anomaly | M=8，2 条谱系，综合上限 2，1 次运行 | 28.6 分钟 | $0 |
| delivery-eta | M=8，2 条谱系，综合上限 2，6 次运行 | 32.1-45.7 分钟 | $0 |

这 7 次运行每次有 57-62 次 Agent 调用。6 个角色 Agent 默认用 `claude-opus-5.5`，模型费用按 Kiro Crew 的计费另算，本仓库没有统计。样例场景还没有用真实模型跑过完整一次。

每个候选至少有一次提案、一次公开评估和一次隐藏检查。评估要花钱的场景，在场景文件里写 `eval_budget`。

## 9. 已知限制

- 程序是一个目录；场景用 `editable` 声明哪些文件可改，可改文件里还可以用 EVOLVE-BLOCK 标记限定可改的部分（`SCENARIO.zh.md` 2.2 节）。评估命令、分数字段和场景用的 Python 是场景字段。分数必须越高越好，`normalised_gain` 假定分数不超过 1。
- 隐藏集参与了候选的接受判定，起的是验证集的作用，冠军的隐藏分偏乐观；只有 fresh 集（`final_cmd`）的分数不受选择影响。
- 谱系管理方改写方向后，这条谱系下一个已经发出的候选仍按旧方向做，新方向晚一个候选生效。
- 上表都是单次运行，没有重复测量，运行之间的差异未知。

## 10. 常见问题

| 现象 | 原因和处理 |
|---|---|
| 启动器报 `exists` | 这个 `run_id` 已用过，换一个新的 |
| 启动器报 `RUN setup failed` / `forbidden files` | `public_files` 里包含了 `forbidden` 列出的名称，或公开文件不存在 |
| `workflow_run` 报工作目录不允许 | 运行目录不在 `~/workspace(s)` 或 `~/workplace(s)` 下，改 `params.json` 的 `paths` |
| 启动器报 `program_dir`、`editable`、`score_key`、`eval_cmd` 或 `Python for the scenario` 的错误 | 场景格式字段不合规则：`program_dir` 必须是场景目录内、非空的子目录；`editable` 至少要匹配其中一个文件；`eval_cmd` 必须含 `PROGRAM`；`scenario_python` 必须是可执行文件（`SCENARIO.zh.md` 5.1 节） |
| `add` 报 `program rules broken: ...` | 候选改了冻结文件、改了 EVOLVE-BLOCK 之外的内容（包括换行符）、删了带标记的文件，或新增了 `editable` 之外的文件；由提案方修改草稿后重新登记，这次拒绝记为 `add_refused` 事件 |
| `show` / `score` 报 `the stored program of <id> changed after it was registered` | 已登记候选的文件在登记后被改过；记录不允许修改；各 `journal.jsonl` 的 `ran` 列表能看出哪次调用对它运行过命令 |
| `add` 报 `CHANGE.md has N characters; at most 2500` | 提案方缩短 `CHANGE.md` 后重新登记（brief 里给了检查长度的命令）；这次拒绝记为 `add_refused` |
| 启动器报 `manager_hint must be a string of at most 1500 characters` | `manager_hint` 太长或不是字符串，精简到 1,500 字符以内 |
| 场景目录里出现 `__pycache__` | 评估器或隐藏检查导入 Python 文件时写了字节码；子进程加 `-B`，或设 `sys.dont_write_bytecode = True` |
