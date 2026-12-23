# Round 15 · 从录音中找搭档，在 Projects 里完成小样

本轮为本地教育研究实验。默认产品、已提交技术报告、ISMIR 稿件、原 Fusion 权重和论文评测口径保持不变。[实验协议](part-protocol.md)在训练前确定。[汇总记录](part-results.json)含开发集、两套测试、对照组与权重指纹。

## 使用路径

1. 在实验模式里保存录音，等音频特征就绪。在 Library 的音乐匹配面板选全部、主唱或伴奏。模型使用录音开头约 10 秒的特征，少于 6 秒或有效声音不足时不输出学习分。筛选依赖声部提示，手动更正优先。实际使用新模型时显示 Part Match v1。
2. 试听两段，确认后才创建双素材 Project。确认时服务端按同一筛选重新检索并核对所有权和成员状态。候选变化时要求刷新。排名只表达相对顺序，模型没有经过校准的“无合适搭档”阈值。
3. 双素材工程支持合听、独听、循环、平衡和相对偏移。手动调时范围 ±1.25 秒，步长 10 毫秒。保存后可重新打开，冲突版本收到 HTTP 409，原始录音不变。浏览器可直接导出单遍、最长 10 秒的立体声 PCM16 WAV。适合做短小样，尚无多轨长编曲。
4. Audiotool 仍可选。DAW 的默认 Rules 与手选 cross-role-v1 沿用已有会话节拍网格逻辑。Part Match v1 的学习分作用于 Library 选搭档和建组确认。Projects 保留音乐人选择及混音设置，DAW 撤销只影响对应插入。

已有本地实验后端可在启动前设置以下环境变量。重启后端以加载新文件。环境变量只控制模型路径，离线隔离由下文测试夹具单独提供。

```sh
# 从仓库根目录运行
export POCKET_GROUPING_MODE=model_first
export POCKET_ENABLE_CLAP=1
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
```

取消最后一个变量并重启可恢复第十四轮实验排序。权重缺失、格式无效或候选缺少学习分时沿用原有打分。原有候选资格仍要求已分析的音频与 Fusion 资源。权重在本机忽略目录内，克隆代码不会获得该文件。[MUSDB18-HQ 使用条件](https://zenodo.org/records/3338373)限制数据用途，本轮未发布音频、缓存或模型，商业使用需另核授权。

## 学到了什么

[Stem-JEPA](https://ismir2024program.ismir.net/poster_306.html)启发了给定上下文检索缺失声部的任务，[COCOLA](https://arxiv.org/abs/2404.16969)启发了节奏和和声关系的对比训练。这里从零训练的是对称的片段对打分器。没有复现两篇论文的编码器，没有使用其权重，也没有训练端到端波形模型。每段原有的 librosa 帧特征可以复用。

- [特征与推理](../backend/ranking/part_match.py)在全片、约 1 秒、约 0.23 秒三个尺度上各比较 7 个对称音程类，再加入起音和能量曲线的原始、平滑、调制谱相似度，共 27 维。网络为 27 → 16 → 1，tanh 隐层，464 个可训练参数。MS-CLAP 仍用于声部提示与原链路，Gemini 不提供监督或适配分。
- [数据拆分](part_data.py)以官方测试集 50 首歌的规范化艺人名排除训练侧 4 首同名艺人歌曲。按艺人哈希划出 15 首开发曲，余 81 首有 1 首无有效片段。80 首实际训练曲共 219 个互不重叠的 20 秒窗口。按人声能量选窗，切成两半，以人声和混音减人声为搭档。名称隔离不能排除别名、翻唱或预训练数据重叠。
- [训练](train_part_match.py)每批 24 首不同歌曲，每首取一对同步或相邻片段，其余歌曲作为负例。双向交叉熵，种子 1515，AdamW 学习率 0.008，权重衰减 0.02。仅用训练集估计标准化参数。400 步中每 25 步看开发集，开发损失从 3.0688 降至第 350 步的 1.1806。两种条件的平均开发 MRR 选出纯学习排序，保留原有声部优先策略。冻结后未按测试结果改权重。
- 同机二次训练的 JSON 逐字节一致，11,292 字节。导出 NumPy 与 PyTorch 分数对照通过，绝对容差 0.00002。

## 独立检索验证

每首歌取人声能量最高的一个窗口。以头 10 秒为查询，同步条件在头 10 秒里检索，相邻条件在后 10 秒里检索。每曲双向各查一次，从混合库移除同曲同声部后有 99 个初始候选。唯一标注正例是同首歌的另一声部。未进入候选的正例计为漏检。每格给出 100 次查询中的命中次数。

| 自动声部提示 | 第十四轮 Top 1 / Top 3 | 本轮 Top 1 / Top 3 | Top 3 增量及 95% 区间 |
| --- | --- | --- | --- |
| 同步 | 16 / 28 | 53 / 63 | +35 个百分点 [22, 48] |
| 相邻无重叠 | 13 / 23 | 29 / 41 | +18 个百分点 [6, 30] |

区间基于固定候选库、同曲双向一起重采样的 5,000 次配对 bootstrap。测试曲未参与此次拟合与选择，早期项目诊断曾使用该数据集。同步条件可能受共同起音、串音或混音残差影响。相邻条件仍共享歌曲、制作和速度。两者都无法判断未曾一起演奏的素材是否好听，也不代表自动分组准确率或用户接受率。

### 反例和对照

- 自动声部提示下，去掉两个跨声部优先位，学习分单独排序的 Top 3 为 56 和 29。提供正确声部后，原系统为 33 和 30，新系统为 67 和 49。角色识别仍有改进空间。
- 新旧等权的 Top 3 为 48 和 44。相邻条件比本轮多命中 3 个，提示不同步录音仍值得另做实验。事后以三个同音通道和六个节奏通道的固定均值为对照，得到 44 和 22。该对照同时改变了输入和打分方法，无法单独估计每个因素的贡献。
- [服务排序回放](part_replay.py)随机置换标识和候选顺序后仍为 63 和 41。对照批量计算的分数误差小于 0.001。1,000 次随机打乱正确搭档的平均命中数为 4.127 和 4.085。
- [特征扰动](part_controls.py)中，原始对比分别升一个半音的 chroma、延迟 43 帧并补零、时间反序的目标得分更高的次数为 89、73、79，各 100 次，无平局。这里直接改特征，未重新渲染音频。保留手动调时。
- [BabySlakh 跨数据集验证](part_transfer.py)用本地 20 首合成器乐曲，把钢琴与吉他合并、其余声部合并。冻结模型，无追加训练。40 次双向查询各有 39 个初始候选。同步 Top 3 从 22 提高到 40，相邻从 9 提高到 38。合成音频有稳定时钟且候选库更小，不能据此推断真实自由演奏表现。

## 本地复现

在仓库根目录使用已装好后端研究依赖和本地 MS-CLAP 缓存的环境。指定有权使用的 MUSDB18-HQ 压缩包和 BabySlakh 16 kHz 目录。每次使用空缓存和新输出文件。训练脚本拒绝覆盖已有权重。

```sh
export HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
py=backend/.venv/bin/python
work=$(mktemp -d)
weights="$work/part-match-v1.json"
"$py" e2e/part_data.py "$MUSDB_ZIP" "$work/data" fit dev
"$py" e2e/train_part_match.py train "$MUSDB_ZIP" "$work/data" "$weights"
shasum -a 256 "$weights"
"$py" e2e/part_data.py "$MUSDB_ZIP" "$work/data" test
"$py" e2e/train_part_match.py test "$MUSDB_ZIP" "$work/data" "$weights"
"$py" e2e/part_transfer.py "$BABYSLAKH_DIR" "$weights"
"$py" e2e/part_replay.py "$work/data/test" "$weights"
"$py" e2e/part_controls.py "$work/data/test" "$weights"
"$py" e2e/part_ablation.py "$work/data/test"
```

## 端到端与回归

需安装前端依赖、Chrome、Playwright、mongomock 及 ffmpeg。使用本机缓存和隔离测试服务。浏览器测试运行 Next.js 生产构建，限制浏览器网络到本机服务和 blob。移动测试使用 Chrome 的 390 × 844 触屏模拟。

```sh
export POCKET_PART_MATCH_WEIGHTS="$weights"
"$py" e2e/model_first_flow.py
"$py" e2e/model_first_flow.py --browser
"$py" e2e/model_first_flow.py --browser --mobile
"$py" e2e/musician_flow.py --lost-receipt
"$py" e2e/musician_flow.py --mobile --slow-read
```

- [录音与故障回归](musician_flow.py)通过模拟麦克风驱动真实 MediaRecorder，覆盖回执丢失、慢列表、试听、插入、复制、撤销和反馈。
- [学习模型工作流](model_first_flow.py)覆盖 WebM 和 WAV、真实本地 MS-CLAP 向量、重试与冲突、声部过滤、跨用户隔离、重复确认、错误成员顺序与过期版本。桌面和移动浏览器都通过未手改标签的素材合听、建组、独听、调时、循环、平衡、保存重开和下载验证。下载的 WAV 可解码、双声道且非静音。离线 Nexus 完成插入、会话跨声部重排、撤销并保留原混音。
- 后端 812 通过、2 跳过，另跑本地 MS-CLAP 适配器 6 通过。前端 169 通过，研究测试 128 通过，论文数字检查 151 通过。另检查前端类型、ESLint、Ruff 和差异空白。
- 本轮使用本地鉴权、存储及数据库替身，事务只运行回调。未测试 Atlas 隔离与重试、生产冷启动、真实手机、线上 Gemini 或 Audiotool 账号。没有发起付费云服务调用或部署，也未查询账户账单。

下一步最有价值的验证是冻结当前模型，采集音乐人分开录制的人声、吉他、钢琴和鼓，加入没有合适搭档的查询。让音乐人盲听并选择“愿意一起使用”或“都不合适”，分别统计首次找到可用搭档的耗时、接受率和误荐率。
