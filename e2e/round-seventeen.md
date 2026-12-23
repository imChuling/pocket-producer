# 第十七轮 · 提高召回和学习个人选择

这是一项本地实验。[评测协议及变更](recall-protocol.md)和[完整汇总](recall-results.json)分别记录实验设计及实测值。沿用第十六轮的跨录音入口、音乐人确认和 Projects 工作流。已提交报告、论文、Fusion 权重、DAW 行为与默认分组方式保持不变。没有上传音频、部署服务或请求付费推理。

## 实际如何使用

已有本地实验环境可在启动后端前从仓库根目录设置下面的变量。变量仅控制实验路径，本轮测试另使用专门的本地隔离夹具。

```sh
export POCKET_GROUPING_MODE=model_first POCKET_ENABLE_CLAP=1
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-17-library.json"
```

1. 从 Capture 录制或导入，在 Library 选择 Find what fits。服务器从所属用户最近至多 100 个已分析的候选开始，根据用户指定的声部筛选。筛选后 2 至 8 个候选使用新节奏模型。单候选和多于 8 个候选沿用上一轮。系统最多返回三条通过门槛的建议。没有明确搭档时，音乐人仍可主动选择 Explore without a cutoff 运行第十五轮相关检索。
2. 个人学习默认关闭。勾选 Learn my taste on this device 后，Play together 的音频时钟实际走过 1.5 秒才显示投票。Works for me 记录认可，Not a fit 收起这一对。Undo choice 和 Undo rejection 撤回判断。关闭学习暂停使用并保留记录。Clear choices → Erase all and turn off 清除当前账号在此浏览器的记录并关闭学习。
3. [个人模型](../frontend/src/lib/fit-preferences.ts)按账号将最多 128 对素材的标识、14 个配对特征和明确选择保存在浏览器 localStorage。相同配对交换左右顺序也只保留一个标签。记录不会通过投票接口上传，其他设备不会同步。浏览器资料不是加密保险箱，共享设备可通过清除功能删除本机记录。缺少正例或负例时只使用用户对具体配对的判断。正负都有后，在本地按当前记录标准化并拟合类别平衡、L2 正则的逻辑回归。根据音色相似度、音高分布关系、节奏关系和乐器类别调整已返回结果的顺序。学习后依然不会自动扩大候选集、改变音乐门槛或写入共享权重。
4. 中断、试听次数、未作答、创建项目、DAW 插入或撤销都不自动生成偏好。确认建组时仍在服务端重查原检索模式和候选资格。双素材工程保留混音、撤销保护和本地短 WAV 导出。取消新权重配置可以回退，若要完全回到上一轮可将 POCKET_SKETCH_WEIGHTS 指向 sketch-v1-routed.json 并关闭浏览器个人学习。

## 训练和模型选择

[训练](train_recall.py)沿用上一轮有效训练集的 456 条录音、138 条开发录音和冻结的音高模型、鼓组分类及人声保护。训练比较了两种方法。

* 以 60,790 个有明确节奏关系的跨来源片段对训练 16 维周期性关系网络。类别平衡抽样，1,250 步。8,801 对符合速度参考条件。
* 以训练录音的标注速度作为监督，将半速和倍速折叠到 96 格对数速度轴。在 40 维起音及能量的周期、频谱和倍频证据上训练共享 12 单元隐藏层，440 步。保留整条速度分布，再按相近速度的概率质量比较两段录音。推理不使用人工 BPM、文件名、录音长度反推的节数或测试标签。

开发集为每条查询重复抽取 48 组八候选。五个混合比例分别在全冲突池最高分的第 92 百分位附近校准，优化正确首位数减错误首位数。8% 是开发目标，实际误荐率可能更高。胜出的是纯速度分布比较，服务路径跳过未选中的周期关系网络。保留音高判据，有调性声部同时比较音高关系。训练导出检查 NumPy 与 PyTorch 输出，重新训练比对权重文件。

## 成对评测

每个有搭档的候选组包含一个符合第十六轮速度及调性判据的参考正例，其他为冲突项。无搭档组全部为冲突项。召回按返回的至多三个结果中包含参考正例计算，未给建议仍进分母。误荐按全冲突查询是否返回了任何素材计算。真实音乐人可能喜欢参考冲突的组合，也可能拒绝符合参考的组合。

[新来源](recall_data.py)从本地有研究授权的 4/4 Freesound 预览中排除所有前轮训练、开发、测试的上传者、素材包和相同解码哈希。151 条 2 至不足 6 秒的短循环来自 65 个其他上传者。其中 149 条满足特征条件，148 条能构造有正例的查询。离线按原速度重复至 10 秒，未改变产品对过短输入的处理。此处测试周期稳定素材的迁移能力。精确哈希无法穷尽同源变体。历史回放为上一轮测试来源，先前研究和预训练可能接触过相同素材。

| 最终服务策略，八候选 | 前三召回，第十六轮 → 第十七轮 | 正确首位 | 全冲突仍推荐 |
| --- | --- | --- | --- |
| 新来源短循环 | 74/148 → 98/148 | 74 → 98 | 7/149 → 5/149 |
| 历史混合库 | 155/321 → 180/321 | 154 → 178 | 30/322 → 27/322 |
| 跨歌曲人声找鼓组 | 10/36 → 10/36 | 10 → 10 | 6/37 → 1/37 |

Freesound 通过真实 find_fits 验证，使用缓存 MS-CLAP 向量和自动声部提示。按查询上传者重采样 5,000 次，固定候选库。新来源召回差的 95% 区间为 +9.68 到 +22.99 个百分点，历史回放为 +1.40 到 +14.06 个百分点。两组误荐差的区间都覆盖零，无法确认误荐率稳定下降。MUSDB18-HQ 复用上一轮不同歌曲片段和独立段落估计的速度参考，明确给出声部，单位向量只用来通过已有资格检查。该组比较使用服务端过滤，不能把结果混同上一轮仅打分实验。

### 没有推广到全部素材库的原因

在历史 32 候选压力测试中，旧版找回 95/321，新模型沿用旧版的规模惩罚仅找回 31/321。仅用开发集按规模重新校准后找回 84/321，误荐从旧版 23/322 升至 31/322。新来源 32 候选的校准实验从 56/148 升至 65/148，但误荐从 7/149 升至 9/149。大库结果不稳定。单候选的原有端到端合听用例也出现漏荐。最终实验包为这两种情形保留原策略。该选择发生于观察回归之后。最终 32 候选指标与旧版相同来自复用旧版策略。新节奏网络的八候选结果在评测前已冻结。

| 追加回放 | 前三召回，第十六轮 → 第十七轮 | 全冲突仍推荐 |
| --- | --- | --- |
| 新来源 2 候选 | 80/148 → 105/148 | 4/149 → 1/149 |
| 新来源 4 候选 | 78/148 → 99/148 | 4/149 → 5/149 |
| 历史库 2 候选 | 153/321 → 181/321 | 5/322 → 9/322 |
| 历史库 4 候选 | 155/321 → 177/321 | 18/322 → 18/322 |

## 个人化与完整工作流验证

未找到可用的真实跨录音盲听答卷，没有将无法核实来源的旧记录用作偏好标签。[功能诊断](recall_personal.py)用训练侧 64 组真实音频配对生成一正一负的模拟投票，分别模拟偏好相似音色和偏好反差音色，在新来源上调用实际前端模型。首次未标准化的测试中，两种方向均没有改变命中数。修正后用另一个种子抽取新配对，偏好相似的模拟任务从 82/149 升至 121/149，反差模拟从 67/149 升至 110/149。两个候选为随机抽取，基线为原始顺序，标签由输入特征中的音色相似度直接构造。这里只验证程序能够学习相反方向，与泛化到音乐人审美无关。没有把模拟投票写入用户资料。

* 后端 826 项通过，2 个可选模块跳过。另跑本地 MS-CLAP 6 项通过，MERT 未运行。前端 175 项通过，类型、ESLint、生产构建和 Ruff 通过。研究与 E2E 辅助测试合跑 134 项通过，论文数字检查 151 项通过。
* 桌面 1280 和移动视口 390 的 Chrome 通过 WebM/WAV 上传、分析、暂不推荐、主动扩大检索、播放后投票、收起与恢复、改变选择、暂停与清除、建组、保存并重开、调时平衡、循环、导出可解码双声道 WAV、离线 Nexus 推荐与插入撤销。单候选使用旧门槛。四类真实音频另走隔离 API，包含多候选自动检索与确认人声和原声吉他建组。前期回执丢失与慢列表回归通过。
* 自动浏览器使用独立配置与测试麦克风。音频处理、MS-CLAP 及混音实际执行。数据库、事务、存储、鉴权和外部推理使用替身。未实测真实手机、Atlas、Cloud Run、Gemini 或线上 Audiotool。未部署或查询账单。

## 复现

从仓库根目录，使用已安装的后端环境、Node 24、Chrome、Playwright、mongomock、ffmpeg、前端依赖与本地 MS-CLAP 缓存。先按[第十六轮](round-sixteen.md)生成私有 WORK16 目录中的 fs 与 songs.json，并准备旧版权重、盲听页和有权使用的本地音频包。不要发布音频、个人数据和模型。

```sh
export HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
py=backend/.venv/bin/python
work=$(mktemp -d)
prev="$WORK16/fs"
old="$PWD/.local-models/sketch-v1-routed.json"
"$py" e2e/recall_data.py "$prev" "$work/extra"
"$py" e2e/train_recall.py "$prev" "$work/extra" "$old" "$work/net.json"
"$py" e2e/recall_size.py "$prev" "$work/extra" "$work/net.json" "$work/size-study.json"
"$py" e2e/recall_package.py "$old" "$work/net.json" "$work/library.json"
for model in net size-study library
do
  "$py" e2e/recall_eval.py "$prev" "$work/extra" "$old" "$work/$model.json"
done
"$py" e2e/recall_small.py "$prev" "$work/extra" "$old" "$work/library.json"
"$py" e2e/recall_personal.py "$prev" "$work/extra"
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$work/library.json"
"$py" e2e/model_first_flow.py
"$py" e2e/model_first_flow.py --browser
"$py" e2e/model_first_flow.py --browser --mobile
"$py" e2e/sketch_flow.py .local-models/round16-listen "$MUSDB_ZIP"
"$py" e2e/musician_flow.py --lost-receipt
"$py" e2e/musician_flow.py --mobile --slow-read
```
