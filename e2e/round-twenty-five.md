# 第二十五轮 · 哪些时间差值得修

[验证约定](round25-protocol.md) · [配对计数与区间](intent-results.json) · [上一轮](round-twenty-four.md)

**建议将 R25 用于需要保护演奏的本地合听。** 同步、模拟弱起和共同变速更常得到保留。普通连续错位的主测试修对数持平，误改减少。已知错调、错位同时存在时，R24 在部分受控任务上仍然更好。两版都需要音乐人确认。

## 怎么用

从仓库根目录为已有离线实验后端设置环境变量。权重只在本机保存。切换回 R24 时把最后一行文件名换成 sketch-24-phrase.json 并重启本地后端。

```sh
export HF_HUB_OFFLINE=1 POCKET_GROUPING_MODE=model_first POCKET_ENABLE_CLAP=1
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-25-intent.json"
```

在 Library 对已识别的人声选择 **Find what fits → Try harmony and timing**。先听 As recorded。保留歌手的弱起和钢琴的自由速度时，选 **Pitch only**。只怀疑录音入口错位时，选 **Timing only**。Model suggestion 对移动入口要求更高的证据。三者都保留音符之间的时长。Explore more edits 仍可试听旧版局部时间跟随。没有可靠时间解时，拒绝校时与认可当前入口会显示不同提示。拒绝校时不表示两件素材不适合。

在 Projects 播放一次合听，展开 **Line up two cues**。在两条原始波形上分别点同一节拍或乐句位置，可以跳过弱起。按 ±10 ms 微调，键盘方向键为 1 ms。点 Align cues 后仅改变整体入口，关闭局部跟随，保留音高。允许的偏移范围是 ±1,250 ms，超过时不会截断到边界。再听一次，按 Save mix 保存。Reset timing 可恢复共同入口。波形从本机已有的前十秒试听缓存生成，不额外上传，标记本身不保存。

## 决策与训练

* R24 的联合网格仍用于排序，新增的时间复核只对最终候选执行。对 101 个入口，在共同有效的片段内计算 24 项证据，包括校正音高后的音级同步、起音、响度、音级变化和四个局部区域的最弱及中位支持。边缘不循环拼接。权重来自 437 段人声的 874 个样例，包括同步、连续错位、模拟弱起和共同变速。30 段开发样例生成 270 个条件。单独使用细时钟的开发集错位命中仅 8.9%。
* 联合判断把和声网格按选中的音高切片，与细时钟合并。同一局部容差内的概率合计后，峰值太弱、存在同样可信的另一个拍点、相对原入口收益不足或有效重叠不足时拒绝校时。零附近有明确证据才标记保留。用开发集选择偏移代价，联合版为 0.30，Timing only 为 0.16。两种代价以锁调和联合移调两个条件的合并开发集选出。主版本不再自动拟合局部速度曲线，因此更少破坏自由速度，也不能自动校正真实的非线性漂移。
* 用 FSLD 训练区 179 个带调性标签的样例学习 24 类主音与调式。特征包含全局、稳定音、开头、收尾和功能和声分布。55 个开发样例选择将关系调预测和旧模型等权对数融合。以此为伴奏功能和声的先验。直接把两个声部的调号相似度加到移调分数中会增加开发集损失，最终该项权重是零。移调代价为 0.19。所有新增权重都在 intent 字段中，删除该字段后检查点内容与 R24 相同。
* 开启设备内偏好后，仅从同一对录音的相反选择中估算纠错尺度。只学习一个控制量发生变化的比较，排除方向反转、当前素材、重复录音和乐器不一致。至少三组有效支持且占比达到四分之三时，按接受与拒绝之间的中点中位数估计尺度，并约束在已接受的最大值和已拒绝的最小值之间。矛盾区间不提示。超过范围仍可试听，不自动换版本。撤回、暂停与清除继续有效。工程的手动调整和 DAW 操作不作为个人训练标签。

## 连续音频主测试

MUSDB 按艺人隔离。第六个 20 秒高能窗后十秒，41 首可比较歌曲。用前后真实音乐替换偏移后的边缘。错位为 470、−580、810 或 −720 ms，恢复指前四个局部锚点平均绝对误差不超过 232 ms。同步保留指时间参数全部为零。模拟弱起通过静音最初 850 ms 伴奏产生，不等价于人工标注弱起。

| 联合试听 | R24 | R25 |
| --- | ---: | ---: |
| 同步时保留时间 | 28/41 | 36/41 |
| 同步时音高和时间都保留 | 19/41 | 25/41 |
| 模拟弱起保留时间 | 20/41 | 34/41 |
| 仅错位时修对时间 | 9/41 | 9/41 |
| 仅错位时做了调整仍超出容差 | 15/41 | 7/41 |
| 仅错位时未调整 | 17/41 | 25/41 |
| 仅错位时平均绝对误差 | 697 ms | 649 ms |
| 弱起叠加错位时修对时间 | 12/41 | 9/41 |
| 错调和错位同时修对 | 3/41 | 5/41 |
| 异曲对照中仍建议移动 | 19/40 | 11/40 |

仅错位条件下，R25 调整的 16 首中 9 首命中，未调整的 25 首中 17 首为证据不足，其余 8 首判断保留。相对 R24 新增 4 个命中也丢失 4 个命中。平均误差减少 49 ms 的歌曲配对 bootstrap 95% 区间约为 −55 至 158 ms。模拟弱起保留新增 14 首、丢失 0 首，误差减少约 222 ms，区间为 103 至 352 ms。Timing only 在弱起叠加错位时两版均命中 14/41，调整后仍错从 17 降到 13。

追加探索性检查在第七窗原曲中查找相对安静 200 ms 后的人声入口，接下来 180 至 800 ms 内有明显伴奏能量上升。44 首可取窗，8 首满足条件，7 首可对照。原时间保留从 4 到 5 首。再人为移开伴奏后两版均为 0/7 命中，错误移动从 4 到 1 首。这里只观察音频事件，不能据此推断真实的音乐人意图。

## 回归与外部代理

| 测试 | R24 | R25 |
| --- | ---: | ---: |
| 第四窗，模拟弱起保留时间 | 22/45 | 33/45 |
| 第五窗，模拟弱起保留时间 | 18/45 | 30/45 |
| 第四窗，弱起叠加错位命中 | 15/45 | 9/45 |
| 第五窗，弱起叠加错位命中 | 11/45 | 6/45 |
| 第三窗，连续错位命中 | 9/48 | 6/48 |
| 共同变速，保留时间 | 27/40 | 33/40 |
| 共同变速加错调错位，同时修对 | 7/40 | 4/40 |
| 第二窗，补零错位加错调，人声联合命中 | 19/48 | 11/48 |
| 同上，模拟哼唱 | 20/48 | 7/48 |
| 单独移调，真实歌声精确恢复 | 261/528 | 250/528 |
| 单独移调，模拟哼唱精确恢复 | 272/528 | 268/528 |

第六窗与共同变速测试来自相同留出歌曲，其他窗口也是此前多轮使用的艺人。528 次是 48 首各移调 11 次。独立 BabySlakh 渲染旋律与钢琴同时修对从 4/17 到 3/17，吉他从 5/18 到 4/18。没有真实哼唱者或自由速度意图标注。没有在上述测试上重新选择训练参数。

44 条真实钢琴预览，关系大小调合并后的旧模型与新先验均为 30/44。新先验单独判断完整主音与调式为 26/44，带低音的功能和声后验从 10/44 到 16/44。独立合成终止式保持 24/24 调性命中，属七功能与转位同时正确 92/96。不能推算真实钢琴转位准确率。7 个带调号人声查询组成的 308 对人声与钢琴素材，编辑后同调或五度相邻从 113 到 115，错误移远仍为 50 对，首位仍为 1/7。人声对 45 个候选钢琴的隐藏伴奏一致度从 0.2030 到 0.1969，差值区间包含零。

## 个人偏好验证

八类模拟倾向在 1,434 次可比较试验中给出 781 次提示，其中 746 次符合预设选择。偏爱较多移调时，仅在 206 次中给出 69 次提示，命中 61 次，低于同一子集的基础建议 63 次。相反的钢琴与吉他倾向合计在 412 次中给出 222 次提示。这些提示都符合模拟规则，但缺少共同答题的无乐器对照，且候选之间共享原始录音。

单独测试纠错尺度时，每一维使用 20 个模拟账号各两种乐器，每组 8 次成对比较。原型把偏爱 1 个半音、拒绝 2 个半音的中点向上舍入到了 2。修正后使用接受与拒绝构成的区间。最终 40 组入口尺度的平均绝对误差约 55 ms，40 组移调尺度约 0.075 个半音。加入相同数量的反向选择后，两维均停止给出范围。此为开发场景回归，不是独立的真人研究，也不能代表真实偏好随情境变化时的表现。

## 工程核验

* 后端 873 项通过、2 项跳过，另跑离线 MS-CLAP 6 项通过。前端 196 项、研究和端到端测试工具 134 项、ISMIR 数字与来源一致性 151 项均通过。论文检查只覆盖数字与来源。重新训练并校准后，最终权重与本机实验文件逐字节一致。9 组固定候选池的自动推荐计数与 R24 相同。
* 本机 Chrome 桌面和移动视口覆盖录音、上传重试、回执丢失、慢列表、无合适素材、128 条素材的完整检索、五种合听、选择与撤回、建工程、保存重载、立体声 WAV 和可选 DAW 插入撤销。超范围对齐被拦截，合法的 540 ms 偏移重载后仍保留且音高未变，重置通过。模型和应用接口在本机运行，外部数据库、身份、存储、Gemini 和 Audiotool 采用测试替身。无生产部署或付费服务调用。
* 同机顺序运行 R24、R25，1,064 个候选的首次检索为 5,160 与 5,199 ms，后五次中位数为 101 与 122 ms。人声和声查询热请求中位数为 952 与 864 ms。复制到一万条描述符后，纯检索中位数为 116 与 134 ms。普通检索此次略慢。每版只跑一组，其他测试并行时 R25 和声查询中位数曾达 1,995 ms，不能由此推断稳定提速或线上延迟。

## 本地复现

从仓库根目录执行，沿用 [R24](round-twenty-four.md) 中的音频、缓存、Chrome 和本地隔离适配器。训练中间文件不用于服务。开发集先选细时钟，再校准与联合和声网格的组合。浏览器跑在本机回环地址，测试数据库、身份、存储和 DAW 均隔离。

```sh
set -e
PY=backend/.venv/bin/python
export HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
OUT=$(mktemp -d)
OLD="$PWD/.local-models/sketch-24-phrase.json"
NEW="$OUT/intent.json"
"$PY" e2e/train_intent.py "$PARTS15" "$FSLD16" "$OLD" "$OUT/trial.json"
"$PY" e2e/calibrate_intent.py "$PARTS15" "$FSLD16" "$OUT/trial.json" "$NEW"
"$PY" e2e/phrase_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 6 > "$OUT/six.log"
"$PY" e2e/phrase_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 4 > "$OUT/four.log"
"$PY" e2e/phrase_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 5 > "$OUT/five.log"
"$PY" e2e/natural_entry.py "$MUSDB_ZIP" "$OLD" "$NEW" > "$OUT/natural.log"
"$PY" e2e/functional_audio.py "$NEW" > "$OUT/chords.log"
"$PY" e2e/phrase_keys.py "$FSLD16" "$EXTRA17" "$NEW" > "$OUT/keys.log"
"$PY" e2e/melody_data.py "$MUSDB_ZIP" "$OUT/fresh" 2 --second
"$PY" e2e/preserve_eval.py "$PARTS15" "$FSLD16" "$EXTRA17" "$OLD" "$NEW" "$OUT/fresh" > "$OUT/eval.log"
"$PY" e2e/preserve_isolated.py "$OUT/fresh" "$OLD" "$NEW" > "$OUT/isolated.log"
"$PY" e2e/joint_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" 3 > "$OUT/audio.log"
"$PY" e2e/preserve_audio.py "$MUSDB_ZIP" "$OLD" "$NEW" > "$OUT/shared.log"
"$PY" e2e/preserve_transfer.py "$BABY" "$OLD" "$NEW" > "$OUT/transfer.log"
"$PY" e2e/preserve_personal.py "$FSLD16" "$EXTRA17" "$NEW" > "$OUT/personal-final.log"
node --experimental-strip-types e2e/correction_scales.mjs > "$OUT/scales-final.log"
"$PY" e2e/context_eval.py "$FSLD16" "$EXTRA17" "$RESERVE18" "$OLD" "$NEW" > "$OUT/pools.log"
"$PY" e2e/archive_intent.py "$OUT" "$OLD" "$NEW" > "$OUT/intent-results.json"
export POCKET_SKETCH_WEIGHTS="$NEW"
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
"$PY" e2e/library_flow.py "$FSLD16" "$EXTRA17"
"$PY" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" --piano --pitch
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
