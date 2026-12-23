# 第二十四轮 · 保留演奏与校准入口

[验证约定](round24-protocol.md) · [完整计数、列定义和配对区间](phrase-results.json) · [第二十三轮](round-twenty-three.md)

**使用建议**　保留 R23 作为日常对照。R24 可以拿来比较已经怀疑错位的片段。它找回了更多人为移动的入口，也更容易动到原本同步的演奏。尚未达到无人确认即可纠错的水平。

## 在本机试听

沿用本地实验环境，从项目根目录设置后端。权重保存在本机，Git 忽略它们。

```sh
export HF_HUB_OFFLINE=1 POCKET_GROUPING_MODE=model_first POCKET_ENABLE_CLAP=1
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-24-phrase.json"
```

在 Library 对人声或哼唱点 **Find what fits → Try harmony and timing**。四种版本使用同一对素材。

* **As recorded** 是 R24 第一次合听的默认选项。弱起、自由速度或已有合奏时先听这一版。
* **Timing only** 固定原调，沿用原有演奏速度，只允许整体移动伴奏。保留和拒判都不移入口。拒判表示没有可信的校时方案，不能推断两段音乐不搭。
* **Model suggestion** 联合考虑调性、和声与时间。局部漂移仍由有界单调路径单独复核。遇到自由演奏时可取消 Follow phrase timing。
* **Explore more edits** 保留早期探索方案。听过才可投票或存工程。换版本需重听。相同的实际参数共用一票。服务端重算允许保存的版本，Projects 可复位或导出 WAV，原录音不变。Audiotool 继续作为可选出口。

## 训练与决策

仅用 MUSDB fit 艺人训练，dev 艺人校准。基于 R23，除新增的两个模块及移调代价外，逐字段核对旧权重一致。自动推荐、Fusion、分组与线上版本未变。Gemini 不参与这一判断。没有使用真人盲听或将合成选择当作用户偏好。

* 人声与伴奏分别用三层一维卷积编码起音、能量和音级变化。在 436 个片段上学习与真实时间对角线的相对距离，随机遮住部分时间区域。所有 101 个偏移比较同一段内部音频。开发集 30 段选择第 50 步。至少四段中的三段支持，并通过最低增益检验，细时钟才单独决定入口。初次校准的 120 个偏移仅修对 5 个，所以保留联合判断。开发集给细时钟直接加到联合分数上的权重为零。
* 钢琴等伴奏在 24 个大小调、每调七个音级和三和弦或七和弦之间分配概率。考虑下属或二级到属、属到主的连接。以伴奏的软分布为监督，学习从人声上下文到 7 类和弦各 12 个根音的相对支持。评分使用分布投影。低音影响和弦候选，转位是诊断读数。新录音仅在 R24 下附加约 39–196 Hz 的低音峰值证据，旧记录或低音证据损坏时不推测转位。低音峰可能来自贝斯，不能把混音直接当钢琴谱。
* 210 个开发样例选择功能和声系数 2，联合对数损失从 3.739 降至 3.680。入口按一格容差的命中收益和远距离错移惩罚做决定。要求修正命中保留无门槛版本的至少 70%，开发集确定时间门槛 0.30，移调门槛 0.1475。校时证据不足则不推荐移动，时间判断不限制音乐人主动探索。联合排名使用粗入口，最后的时间复核与实际播放可能改变它。
* 个人审美仍只在启用后的本设备、本账号学习。相同录音相反选择形成对比，排除当前素材和重复录音，按乐器隔离。新增对小幅调整的偏好。最佳版本对每个不同备选都需要至少三组有效比较，且至少四分之三同向，否则不提示。提示不切换播放版本。

## 连续录音的主要对照

按艺人隔离的测试歌曲中，第 4 个 20 秒高能窗后半段有 45 首可比较。以原曲真实前后文制造 470、−580、810、−720 ms 的错位。模拟弱起仅去掉伴奏前 850 ms，保持人声和后续事件位置。统计前四个局部锚点的平均绝对误差，错位恢复要求不超过 232 ms。同步保留要求零偏移且不变速。测试窗口和歌曲并非新的外部数据集。

| 场景 | R23 | R24 联合试听 |
| --- | ---: | ---: |
| 原演奏保留时间 | 38/45 | 28/45 |
| 原演奏音高和时间都不动 | 29/45 | 23/45 |
| 只错位，校时命中 | 3/45 | 7/45 |
| 只错位，做了调整仍超出容差 | 11/45 | 15/45 |
| 只错位，平均误差 | 698 ms | 691 ms |
| 错位加错调，同时修对 | 5/45 | 6/45 |
| 模拟弱起，时间不动 | 35/45 | 22/45 |
| 模拟弱起叠加错位，校时命中 | 6/45 | 15/45 |

只错位时联合版的 45 次判断包括 7 次修对、15 次移后仍错、7 次保留与 16 次拒判。误差减少 7 ms 的歌曲配对 bootstrap 95% 区间约为 −101 至 108 ms。异曲对照 44 对中 20 次拒判，21 次仍建议移动，这些配对没有唯一正确入口。

看到第四窗的代价后追加 Timing only，不改权重。第五窗后半段另有 45 首。只错位命中为 R23、联合版、只校时版各 3、5、8 首，模拟弱起加错位各 3、11、13 首。原本同步时保留时间各 35、29、27 首。只校时保护音高和速度，仍可能移错入口。第三窗旧对照也显示出相同风险，仅错位时从 4 到 9 首命中，原演奏完全不改从 31 降至 20 首，分母为 48。

## 和声与跨库验证

* 第二窗旧协议中，48 首人声的受控错调和错位联合恢复从 13 到 19，模拟哼唱从 14 到 20。人声原样保留从 25 降到 19。每首各做 11 种移调，人声精确恢复从 240 到 261，错改从 228 到 237，不移调从 60 降到 30。528 次变换不是 528 首歌。
* 40 首共同变速波形中，时间不动从 31 降到 27，错调错位联合命中从 5 到 7。单边线性漂移误差从 279 增至 419 ms，反向漂移从 183 增至 299 ms。自由速度保护仍依靠原版和锁定速度的试听方式。BabySlakh 合成旋律代理与钢琴联合修对从 3/17 到 4/17，吉他维持 5/18。
* 独立生成的 24 条大小调终止式全都识别对调性。96 个显式属七和弦位置中 92 个同时认对功能与低音转位，4 个错误均在原位。合成材料的结构简单，真实演奏未获得转位标注。
* FSLD 真实预览中，44 条有效带标签钢琴录音按关系大小调合并，原有调性模型命中 30，新模块单独判断有低音时 15、无低音时 16。后者的完整主音加调式命中分别为 10 和 9。新模块只作为联合证据。追加诊断在旧模型预测的关系调对内按 2 倍优势区分调式，给出 27 次答案，15 次主音与调式都正确。用标签提供调号时为 23/27，后者只测上限条件，标签不进产品。
* 7 个有调号标签的人声查询与钢琴组成的 308 对中，编辑后处于同调或相邻五度的次数从 108 到 113，原本接近却被改远从 45 到 50。首位命中仍是 1/7。跨曲钢琴对隐藏原伴奏的一致度从 0.1998 到 0.2030，配对区间包含零。没有证据证明真人对结果更满意。
* 八组单项模拟偏好中，在给出提示的 1,074 次里命中 1,005 次。偏爱大幅移调的一组为 96/106，低于同一子集的模型建议 99/106。钢琴和吉他偏好相反的两轮合并后，钢琴提示命中 232/237，吉他 78/84。省略乐器的冲突历史被一致性规则全部拒绝，没有共同答题的直接对照。模拟规则直接使用特征，候选和歌曲重复，不代表真实审美的准确率。

## 工程核验与复现

后端 868 项通过、2 项跳过，另开离线 MS-CLAP 6 项通过。前端 192 项，研究和端到端脚本单元测试 134 项，论文数字与来源一致性检查 151 项通过。新权重重新训练后逐字节一致。九组固定候选池的自动推荐命中和误荐计数不变。没有改动已提交的技术报告、论文或部署。

桌面与移动视口 Chrome 使用隔离身份、数据库、存储、离线模型和 DAW 测试适配器。覆盖 WAV 与 WebM 保存重放和冲突、丢回执恢复、分析、无合适搭档、全库检索、四种合听、版本选择与撤回、复位、保存与重载、非静音立体声 WAV 以及离线插入撤销。并发构建和数据验证时慢列表测试的服务端到达间隔断言失败了一次。增加前端时钟观测，保留原断言，单独复跑通过。浏览器重试间隔 1.802 秒，服务端 1.758 秒，绕过慢请求用时 2.22 秒。未验证高负载下的稳定性。

本地 1,064 条候选首次请求 3,744 ms，普通热请求中位 88 ms，声乐合听热请求中位 704 ms。10,000 条复制描述符单独检索中位 110 ms。上轮合听实测中位 354 ms。两次机器负载不同，新增计算也有成本，不能推断线上时延。

以下使用 R23 的同一组本机路径和已有离线依赖。训练和验证从仓库根目录运行。浏览器需要已装的 Chrome、Playwright 和本地隔离测试适配器。

```sh
PY=backend/.venv/bin/python
export HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
OUT=$(mktemp -d)
OLD="$PWD/.local-models/sketch-23-performance.json"
NEW="$OUT/phrase.json"
"$PY" e2e/train_phrase.py "$PARTS15" "$OLD" "$OUT/clock.json"
"$PY" e2e/train_functional.py "$PARTS15" "$OUT/clock.json" "$NEW"
"$PY" e2e/phrase_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 4
"$PY" e2e/phrase_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 5
"$PY" e2e/functional_audio.py
"$PY" e2e/phrase_keys.py "$FSLD16" "$EXTRA17" "$OLD"
"$PY" e2e/melody_data.py "$MUSDB_ZIP" "$OUT/fresh" 2 --second
"$PY" e2e/preserve_eval.py "$PARTS15" "$FSLD16" "$EXTRA17" "$OLD" "$NEW" "$OUT/fresh"
"$PY" e2e/preserve_isolated.py "$OUT/fresh" "$OLD" "$NEW"
"$PY" e2e/joint_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 3
"$PY" e2e/preserve_audio.py "$MUSDB_ZIP" "$OLD" "$NEW"
"$PY" e2e/preserve_transfer.py "$BABY" "$OLD" "$NEW"
"$PY" e2e/preserve_personal.py "$FSLD16" "$EXTRA17" "$NEW"
"$PY" e2e/context_eval.py "$FSLD16" "$EXTRA17" "$RESERVE18" "$OLD" "$NEW"
export POCKET_SKETCH_WEIGHTS="$NEW"
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
"$PY" e2e/library_flow.py "$FSLD16" "$EXTRA17"
"$PY" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" --piano --timing
"$PY" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" --piano
"$PY" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" --drift
"$PY" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" --drift --mobile
"$PY" e2e/model_first_flow.py
"$PY" e2e/sketch_flow.py "$PWD/.local-models/round16-listen" "$MUSDB_ZIP"
"$PY" e2e/model_first_flow.py --browser
"$PY" e2e/model_first_flow.py --browser --mobile
"$PY" e2e/context_browser.py "$FSLD16" "$EXTRA17"
"$PY" e2e/musician_flow.py --lost-receipt
"$PY" e2e/musician_flow.py --slow-read
```

归档的第四窗是增加只校时前的两列结果。复跑脚本会附加第三列。第五窗包含三列。脚本的 fs21、fs22 指命令行输入顺序，归档已改成 fs23、fs24。
