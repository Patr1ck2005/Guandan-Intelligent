# 掼蛋 AI 陪练与教学设计（TEACHING_DESIGN）

> 目标：把本仓库从「最强决策器」推进到「最聪明、最有陪练与教学意义」的掼蛋算法。
> 本文只描述**可落地到本仓库真实文件**的设计；所有外部论断在 §1 证据表标注
> 阅读强度（**读全文 / 读摘要 / 仅见引用**），无证据处显式标 `【推理】`。

---

## 0. 结论先行

- **先接受一个坏消息：解释的价值没有被证明，而它的风险被证明了。** CHI 2021
  在 1626 名被试、三项数据集上把 AI 准确率刻意调到与人类相当后得到：解释
  "**increased the chance that humans will accept the AI's recommendation,
  regardless of its correctness**"，且相对"只显示置信度"，团队成绩**没有**显著
  提升——在 AI 出错时解释反而降低成绩（E38）。所以本设计**不宣称**"加了解释就
  教得更好"，而是把解释做成**可被检验的机制自述**，并把"解释是否有效"列为
  尚未完成的实验（§9）。
- **教学价值的第一瓶颈不是棋力，而是解释的完整性与诚实性。** 当前
  `guandan/ai/unified_scorer.py` 只用**一个加权总分**对外输出，没有任何一项
  可分解；`BlindScorer.analyze` 的 `reasoning` 是模板串
  `f"tempo+炸弹纪律+团队+控制={s:.1f}"`（`blind_scorer.py:89`）——它**列出了
  项名却没给出各项数值**。加一个 `score_terms()` 让分数可分解，是性价比最高
  的一步；这也符合"把可解释特征放进决策本身，而不是事后解释黑箱"的唯一被
  证据支持的方向（E40、E43），而不是再叠一层叙述。
- **本仓库已有一处必须修的诚实性缺陷**：`endgame_solver.py:91-97` 把精确解的
  深度折扣序数值同时写进了 `score` 和 `win_rate`，而 `arena.js::renderResT`
  会把 `win_rate` 直接渲染成百分比条。于是"精确解值"被当成"胜率"展示，且
  该值可为负（输棋 `-10+depth`）。对照面板与复盘流都建立在这个字段上，不先修
  就会把错误传播到教学输出。
- **对照解释在本仓库几乎免费，而且可以直接用上已发表的分级阈值**：
  `tools/bench_decision_regret.py` 已实现 `EndgameExactSolver.detail["exact_value"]`
  的精确 regret 与 `_paired_bootstrap()` 配对区间；而 MC 的 `win_rate` 本身就是
  期望得分（赢=1/输=0），因此 Chess.com 的 Expected-Points 分档（0.02 / 0.05 /
  0.10 / 0.20，E28）与 PioSolver 的 1% 无差别带（E29）**可以按数值直接搬用**，
  不必自创阈值。真正要新写的只是候选间**配对差分计数**和 **6 权重逐一消融**。
- **弱化引擎必须"有规则地弱"，本仓库可直接照搬 Stockfish 的机制骨架**：
  Stockfish 的 `Skill::pick_best` 不做随机合法着，而是**先以全局强度搜出
  top-4 MultiPV 着法，再用"与 EV 差成正比 + 与被选集合分数跨度成正比的随机项"
  从中挑一个次优着**（源码已读）。这条规则天然满足"只在接近的选项里出错、
  局面越尖锐越容易出错"，并且是**唯一**同时被"有限候选集"（KataGo `allowMoves`,
  E18）与"不消失的小失误概率"（`humanSLCpuctPermanent`, E18）两种独立实践支持
  的做法。但必须同时说明：**降预算/降深度并不会让引擎像人**（Maia 的实证反过
  来，E15），所以档位只能宣称"更弱"，不能宣称"更像人类会犯的错"。
- **诚实性要求写成硬约束而非文案**：「区间含 0 时说失误」「把启发式分数说成
  概率」「跨 `phase`/`information_class` 直接比胜率」「给未校准的档位贴 Elo」
  四类输出必须由 schema 与代码禁止。且"省略不确定性不是中性的"——用户会自行
  脑补，且只有 26–29% 的人能察觉置信度失准（E33、E34）。复盘还必须补一项
  **分布级**视角：逐点 EV 中性但方向一致的选择会累积成真实系统性漏洞
  （Galfond，已读全文），而商业工具自己的措辞是"**One mistake does not mean
  you have a structural leak**"、优先级 = **程度 × 频率**（E44）。

---

## 1. 证据表

阅读强度：**读全文** = 我（或本会话子代理，已注明）抓取并通读了正文；
**读摘要** = 只读到 arXiv abstract/官方页面摘要；**读部分** = 只读到部分章节；
**仅见引用** = 只在检索结果或二手文献中被提及，未验证原文；
**未找到** = 检索后确认不存在（区别于"没搜到"）。凡标 `（子代理）` 的条目由本会话
的调研子代理抓取并阅读，原文引文由其摘录，我未逐字复核。

| # | 论断（可直接用于设计） | 来源 | 阅读强度 |
|---|---|---|---|
| E1 | XAI 应建立于人类解释的实证研究之上；人类解释以**对比式**（"为什么是 A 而不是 B"）为主 —— **本条已被 E26 取代（E26 为同文更深阅读），保留仅为记录最初只读到摘要** | [Miller 2017, arXiv:1706.07269](https://arxiv.org/abs/1706.07269) | 读摘要（→ 见 E26） |
| E2 | faithfulness 应被当作**分级**标准而非二元标准 —— **本条已被 E39 取代（E39 为 ACL 2020 全文），保留仅为记录** | [Jacovi & Goldberg, ACL 2020, arXiv:2004.03685](https://arxiv.org/abs/2004.03685) | 读摘要（→ 见 E39） |
| E3 | Stockfish 的 Skill Level 不是单纯限深限时：①在等级相关深度停止加深（`time_to_pick(depth) == depth == 1 + int(level)`，level 为 double 故可插值）；②**强制 MultiPV ≥ 4**（"behind-the-scenes to retrieve a set of possible moves"）；③用统计规则从根着法中挑次优着：`push = (weakness*(topScore-score_i) + delta*rng(0..weakness)) / 128`，`weakness = 120 − 2*level`，`delta = min(topScore − minScore, PawnValue)`，随后把选中着与 PV[0] 交换。确定性项 ∝ EV 差，随机项 ∝ 候选池分数跨度 | [Stockfish `master/src/search.cpp`](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp)（官方 master，经子代理读全文）；[旧版 fork 同函数](https://raw.githubusercontent.com/pb00068/Stockfish/e9c031b095902b11ff894b0f921f25af548280bd/src/search.cpp)（我读全文） | **读全文（两版）** |
| E4 | Stockfish 的 skill→Elo 是**经验拟合且随版本变动**：官方 master 用三次式 `level = clamp((((37.2473e−40.8525)e+22.2943)e−0.311438), 0, 19)`，`e = (elo−1320)/(3190−1320)`，注释写明 "Skill 0..19 now covers CCRL Blitz Elo from 1320 to 3190, approximately"，且是**对 Stockfish 各 skill 等级与 Stash 引擎对局结果的拟合**；我读到的旧版则是幂函数 `level = clamp(pow((elo−1346.6)/143.4, 1/0.806), 0, 20)`。两次映射本身都不一致 → 未做过此类校准的主体不应宣称 Elo | [official `src/search.h`](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.h)（子代理读全文）；[旧版 fork `src/search.cpp`](https://raw.githubusercontent.com/pb00068/Stockfish/e9c031b095902b11ff894b0f921f25af548280bd/src/search.cpp)（我读全文） | **读全文（两版）** |
| E5 | Maia-3 的强度接口是 `Elo`/`SelfElo`/`OppoElo` + `Temperature`（0=argmax）+ `TopP`（nucleus 采样阈值）+ `MultiPV`；文档明确声明其 WDL 是**人类对局结果预测**，centipawn 字段是"为 GUI 兼容、由 WDL 头导出的分数，不是搜索估值" | [Maia-3 README](https://raw.githubusercontent.com/CSSLab/maia3/main/README.md) | **读全文** |
| E6 | 人类感知的"精彩着"不等于引擎最优着：在其他条件相同时，若**较弱的引擎**把某着评为较低质量，该着更可能被判为 brilliant（79% 准确率 / 83% PPV） | [Zaidi & Guerzhoy, ICCC 2024, arXiv:2406.11895](https://arxiv.org/abs/2406.11895) | 读摘要 |
| E7 | Lichess 的 accuracy 是 `Win% = 50 + 50*(2/(1+exp(-0.00368208*cp)) - 1)`，着法 accuracy `= 103.1668*exp(-0.04354*ΔWin%) - 3.1669`；整局 accuracy = **波动率加权均值与调和均值的平均**（用于抑制"一方碾压"与"一着崩盘"对均值的扭曲） | [Lichess Accuracy metric](https://lichess.org/page/accuracy) | **读全文** |
| E8 | Lichess 明确写出 centipawn 的缺陷："在均势中丢 300cp 是重大失误，但在已胜/已败的局面里几乎无意义"，故需转成与局面无关的 Win%；并承认"Stockfish 能评估着法好坏，但**无法告诉我们找到它有多难**" | 同 E7 | **读全文** |
| E9 | 逐点 EV 中性（solver 判 0 EV）的偏离，若方向一致地累积，会变成真实的系统性漏洞；作者明确说现有研究工具"还没有被设计成盯着你的 range"，而对手在盯 | [Galfond, "A Pile of Non-Mistakes"](https://www.philgalfond.com/articles/a-pile-of-non-mistakes) | **读全文** |
| E10 | 桥牌作弊调查中的 DD 指标定义：逐张打牌与 double dummy 比对，"不给出一墩=good，给出一墩=bad"，`weighted error rate = bad / 最大可能出牌数`；开叫首攻准确率 DDOLAR，"专家面对面平均略低于 81%"；**样本下限**："我希望至少看到 100 个首攻"，否则"样本量不足以做统计分析"；Woolsey 的误差分类协议强调对称性——"任何单手、甚至若干特定手牌本身都不是有罪或无罪的证据……必须检查该对在时间范围内的**每一**手"，并用"anti-cheating"类作为对照组（168 副中 39 suspicious vs 18 anti-cheating） | [巴西桥协（FBB）第三阶段调查报告](http://www.bridge.esp.br/docs/processo/006_relatorio_investigacao_FBB_fase_3.pdf)（由本会话子代理全文阅读并摘录原文） | 读全文（经子代理） |
| E11 | KataGo v1.15.0 发布了 "Human-like Play and Analysis"，说明主流围棋引擎也走"人类风格模型"而非单纯弱化搜索的路线 —— **本条已由 E17/E18/E19 取代（那三条读到了 release 正文与配置文件）** | [KataGo v1.15.0 release](https://github.com/lightvector/KataGo/releases/tag/v1.15.0) | 仅见引用（→ 见 E17–E19） |
| E12 | 配对二项比例的区间估计有成熟方法（Newcombe 等），不应把两个独立 Wilson 区间是否重叠当作配对检验 | [ratesci (CRAN)](http://cran.imr.no/web/packages/ratesci/)；[biostatUZH `confIntPairedProportion`](https://rdrr.io/github/felix-hof/biostatUZH/man/confIntPairedProportion.html) | 仅见引用 |
| E13 | 在一族假设上扫描时需控制错误率（Bonferroni / Benjamini–Hochberg FDR）；"garden of forking paths" 指分析路径的选择本身就会制造显著结果 —— **本条已由 E46（Gelman & Loken 全文）与 E53（BH/BY 细节）取代** | Benjamini & Hochberg (1995)；Gelman & Loken (2013) | 仅见引用（→ 见 E46、E53） |
| E14 | 本仓库既有方法论：配对种子 + 决策级 regret（而非对局级胜率）+ Wilson 区间 + **CRN 是假设不是公理**（附反例 arXiv 2605.04732 命题 1，要求用 `tools/probe_crn_variance.py` 报本项目方差比）+ 结果入库 | 本仓库 `docs/ARCHITECTURE.md` §7 | 读全文（本地） |
| E15 | **降深度/降预算的引擎并不因此像人。** Maia 直接检验了这个假设：若目标是预测弱人类的着法，"你要选你能拿到的最强版本 Stockfish"；"Depth-limiting classic chess engines thus does not pass our test of accurately modeling granular human behavior"。同时，Leela（早停的 AlphaZero 式）预测人类着法的准确率"在玩家水平区间上大致恒定" | [Maia, KDD 2020（ar5iv 全文）](https://ar5iv.labs.arxiv.org/html/2006.01855) | **读全文**（子代理） |
| E16 | **独立的分级模型"不连贯"（fail to cohere）。** Maia-2 的动机即此：分级模型"可能预测某一级玩家正确接近局面，下一级却犯下可怕错误，再下一级又变好"；量化指标为同一批随机点位上"随水平单调"的比例从 Maia 的 **1% 提升到 Maia-2 的 27%** | [Maia-2, NeurIPS 2024（arXiv HTML）](https://arxiv.org/html/2409.20553v1) | **读全文**（子代理） |
| E17 | **KataGo 人类-SL 模型的诚实性警告（原文）**："typically you can expect that KataGo will **NOT** match the strength of a player of the given humanSLProfile, but will still be stronger because the search will probably solve a lot of tactics that players of a weaker rank would not solve."；"The human SL model is trained such that using only one visit, and full temperature …, will give the closest match to how players of the given rank might play." 该模型"在报告的胜率与分数上有显著更多的病理与偏差" | [KataGo `docs/Analysis_Engine.md`](https://raw.githubusercontent.com/lightvector/KataGo/master/docs/Analysis_Engine.md) | **读全文**（子代理） |
| E18 | **限制候选集是成熟做法**：KataGo `allowMoves` —— "Same as `avoidMoves` except prohibits all moves EXCEPT the moves specified"；`avoidMoves` 配 `untilDepth`；`focusMoves`/`focusProb`（默认 0.5，内部上限 0.99）。另有"永不消失的小失误概率"旋钮 `humanSLCpuctPermanent = 0.2`："could be used to model an opponent that will always have some chance to make small mistakes no matter how deep they search" | 同上；[`gtp_human5k_example.cfg`](https://raw.githubusercontent.com/lightvector/KataGo/master/cpp/configs/gtp_human5k_example.cfg) | **读全文**（子代理） |
| E19 | **KataGo 明确把"对局时的偏差"与"分析时的无偏"分开**：`playoutDoublingAdvantage`（−3..3，"Negative makes KataGo behave as if it is much weaker than the opponent"）与动态版"deliberately does not affect analysis" | [KataGo `gtp_example.cfg`](https://raw.githubusercontent.com/lightvector/KataGo/master/cpp/configs/gtp_example.cfg) | **读全文**（子代理） |
| E20 | **85% 规则**：在二选一任务中，"If you have an error rate of 15% or accuracy of 85%, you are always maximizing your rate of learning"，并把"最近发展区/zone of proximal difficulty"放到数学基础上；但作者明确限定适用范围（简单二选一任务，对人类"most likely apply to perceptual learning"），并拒绝推广到全部教育 | [Wilson et al., *The Eighty Five Percent Rule for Optimal Learning*, Nat. Commun.](https://www.eurekalert.org/news-releases/808209)，DOI 10.1038/s41467-019-12552-4 | 读全文（为新闻稿，论文页需登录） |
| E21 | Bjork 的 desirable difficulty："To be desirable, a difficulty must be something learner can overcome through increased effort"；"若学习者没有背景知识或技能来成功回应，它们就变成 undesirable difficulties"。刻意练习被引为"focuses on tasks beyond your current level of competence and comfort" | [CIRL 对 Bjork & Bjork 的转述](https://cirl.etoncollege.com/desirable-difficulties/) | 读全文（转述；原文章节为 PDF，仅见引用） |
| E22 | **Elo 只在池内有效**："Elo ratings are comparative only and are valid only within the rating pool in which they were calculated, rather than being an absolute measure"；且正态假设受质疑。Glicko-2 体系显式带不确定度：新号"1500 ± 1000"，偏差 >110 显示暂定，排行榜要求 <75；官方指导："Saying 'I have X rating' means nothing unless there are other players to compare that rating to." | [Elo rating system](https://en.wikipedia.org/wiki/Elo_rating_system)；[Lichess FAQ](https://lichess.org/faq) | 读全文 |
| E23 | **锚定效应**：随机转盘停在 10 与 65 的被试估计值分别为 25% 与 45%；锚定"persists even when the anchor is implausible or clearly irrelevant"，且"despite being expressly aware of the anchoring effect, most participants were still unable to avoid it"，给钱也校正不好。唯一部分有效的去偏策略是 "consider-the-opposite" | [Anchoring effect](https://en.wikipedia.org/wiki/Anchoring_effect) | 读全文 |
| E24 | 课程学习的工程要素（难度判据 + 选择方法 + 调度器）；AlphaStar 联盟用"采样 Elo 相近的对手"形成自然课程，OpenAI Five 用"80% 对最新策略 / 20% 对旧策略"自举课程 | [Curriculum Learning: A Survey](https://ar5iv.labs.arxiv.org/html/2101.10382)；[AlphaStar league (GECCO)](https://ar5iv.labs.arxiv.org/html/1902.01724)；[OpenAI Five](https://ar5iv.labs.arxiv.org/html/1912.06680) | 读全文（子代理） |
| E25 | **桥牌/棋类的"强度声明"必须附条件**：AlphaStar 首次胜职业选手因"能用 API 做外科手术级点击、拥有全局视野、可不均匀分配操作配额"而受质疑，在更真实约束下重训后输掉重赛 | [AlphaStar](https://en.wikipedia.org/wiki/AlphaStar_(software)) | 读全文 |
| E26 | **对比式解释的原文依据**："people do not ask why event P happened, but rather why event P happened **instead of** some event Q"，被排除的对照事件称为 **foil**；人类解释"selecting **one or two** causes from a sometimes infinite number of causes"；且"Explanations are social… presented relative to the explainer's beliefs about the explainee's beliefs" | [Miller 2017 §1.2, §1.4（ar5iv）](https://ar5iv.labs.arxiv.org/html/1706.07269) | 读 §1–§2.1（子代理；§2.3 对比解释专章、§4.4/§4.5 未读到） |
| E27 | **⚠ 概率本身不是好解释**："Probabilities probably don't matter — … referring to probabilities or statistical relationships in explanation is **not as effective as** referring to causes… using statistical generalisations to explain why events occur is unsatisfying, **unless accompanied by an underlying causal explanation**" | 同上 | 读 §1.2（子代理） |
| E28 | **商业棋类工具的失误分级阈值（可复用）**：Chess.com Classification V2 用 **Expected Points**（按玩家评分与引擎评估导出）损失阈值：Best 0.00；Excellent 0.00–0.02；Good 0.02–0.05；**Inaccuracy 0.05–0.10**；**Mistake 0.10–0.20**；**Blunder 0.20–1.00**；且明确**按评分调节**："we are more generous in what we call a Great Move for new players compared to higher-rated players" | [Chess.com move classification](https://support.chess.com/article/2965-how-are-moves-classified-what-is-a-blunder-or-brilliant-and-etc) | 读全文（子代理） |
| E29 | **solver 自己给出的"无差别带"**：PioSolver 在混合时按 EV 差调整手牌混合，"The similarity is defined as **1% of the pot** EV difference（可调设置）"；并说明"the more precise the solution gets the smaller EV differences between mixed actions become. In a perfect equilibrium (and only then) all the EVs for mixed actions have the same EV"，且警告不要把混合手牌当纯策略处理（"that would open a huge opportunity for the opponent to exploit you"） | [PioSolver GTO concept FAQ](https://piosolver.com/docs/faq/gto_concept/)；[node locking](https://piosolver.com/docs/viewer/node_locking/) | 读全文（子代理） |
| E30 | **商业工具自己承认"原始输出不是教学"**：GTO Wizard 说默认 strategy grid "of limited utility in determining just how exploitable folding a specific hand would be"，并专门做了 **EV Comparison** 视图（Fold-vs-Best-Action / All-in-vs-Best-Action，深红=代价最大），其内置教学问题正是"如果我只是弃牌，理论上会让出多少？还有比弃牌更好的选择吗？"；同站另一篇的教学法为"understand **why** solutions look the way they do"、找纯策略、**"investigate the counterfactual"**，并纠正民间错误解释（"the common explanation is that these 'monster' hands 'protect' the medium hands… but that's a bit misleading"；"Solvers never sacrifice EV with one hand to increase the EV of another"） | [EV comparison tool](https://blog.gtowizard.com/how-to-leverage-gto-wizards-ev-comparison-tool/)；[overchoice](https://blog.gtowizard.com/overchoice-making-sense-of-multiple-sizings/) | 读全文（子代理） |
| E31 | **GIB（BBO）的纸牌打法没有因果解释，且官方明说**："It's difficult to describe precisely how GIB defends. It doesn't use rules and guidelines, like humans often do. It simulates hands… using double dummy analysis to determine the average result of each defensive play, and chooses the one with the best average." 而 GIB 的**叫牌**用可点击系统注释解释（含显式例外）。→ 同一系统里"可解释的部分"是**规则化的那部分** | [BBO GIB system notes](https://www.bridgebase.com/doc/gib_system_notes.php) | 读全文（子代理） |
| E32 | **Bridge Master 的教学设计**：每副牌"designed to illustrate an important declarer play technique; **if you take the correct line of play you will always make your contract**. On the other hand, **if you make any mistake, the program will always defend perfectly and defeat your contract**"，并有 Show solution 逐步讲解"the thinking process"。→ 关键是**构造**出"错误必然导致失败"的局面，而不是渲染求解器输出 | [Bridge Master Help](https://doc.bridgebase.com/Help/Bridge_Master_Help.html)；[BBO 介绍](https://news.bridgebase.com/bridge-master/) | 读全文（子代理） |
| E33 | **不确定性沟通的实证**：用户几乎无法识破 AI 置信度的校准状态——只有 **28.571%** 察觉"不够自信"、**26.190%** 察觉"过度自信"，多数人在 AI 过度自信/不够自信时都认为其校准"合适"，即**对 AI 置信度的过度信任**；且加了 trust-calibration 支持虽把识别率提到 76.19%/73.81%，却"failed to enhance the outcomes of human-AI collaboration"并"fosters distrust and causes disuse" | [Li et al., arXiv:2402.07632（ar5iv）](https://ar5iv.labs.arxiv.org/html/2402.07632) | 读全文（子代理） |
| E34 | **省略不确定性信息不是中性**："readers do not treat forecasts as perfectly certain when uncertainty information is omitted. Instead, they often infer additional uncertainty based on their own assumptions, which may vary widely and **fail to align with available evidence**"；摘要式展示"can lead to incorrect inferences of determinism"，且"summary displays are more trusted than charts that show several forecasts at once" | [Fygenson et al., arXiv:2608.05487（ar5iv）](https://ar5iv.labs.arxiv.org/html/2608.05487) | 读全文（子代理） |
| E35 | **XAI 不确定性综述**："explanations alone are often insufficient if they do not communicate how reliable a model's prediction or its explanation is"；"standard approaches often fail to differentiate, or at least to communicate clearly, the respective contributions of aleatoric… and epistemic uncertainty"；反事实回答的正是 **"Why not another?"** | [Löfström et al., UAXAI survey, arXiv:2603.26838（ar5iv）](https://ar5iv.labs.arxiv.org/html/2603.26838) | 读全文（子代理） |
| E36 | **解释必须跨状态泛化**：围棋解释工作中"mathematical supports are required to ensure that human players can learn accurate and verifiable knowledge, rather than specious intuitive analysis"；并明确拒绝过于复杂的形状——"Too complex shape patterns are usually considered as the specific shapes **memorized by the value network for a specific state**, instead of a common shape patterns shared by different states"（解释经职业棋手审核，含少数与直觉冲突的新洞见） | [arXiv:2310.09838（ar5iv）](https://ar5iv.labs.arxiv.org/html/2310.09838) | 读全文（子代理） |
| E37 | **Maia 对"为什么强引擎不适合教学"的表述**：强引擎"don't play in ways that humans can easily understand or learn from. Comparing one's own decisions with those of traditional engines, it is easy to see how near-perfect AI would have improved upon your play but **hard to see how you could realistically do the same**"；并指出人类着法预测的准确率上限远低于 100%（"even the same player won't always make the same decision when faced with the same position"） | [Maia-2, arXiv:2409.20553（ar5iv）](https://ar5iv.labs.arxiv.org/html/2409.20553)；[Maia-1, arXiv:2006.01855](https://arxiv.org/abs/2006.01855) | 读全文（子代理） |
| E38 | **⚠⚠ 最重要的反面证据：解释提升的是"接受度"而不是"正确率"。** CHI 2021 三项数据集、1626 名被试、把 AI 准确率刻意调到与人类相当后："While we observed complementary improvements from AI augmentation, **they were not increased by explanations**. Rather, **explanations increased the chance that humans will accept the AI's recommendation, regardless of its correctness**." 精确的空结果："we do not observe any significant increase in team performance by communicating explanations, compared to simply showing the AI's confidence. Explanations often increased accuracy when the AI system was correct but, **worryingly, decreased it when the AI erred**, resulting in a minimal net change — even for our adaptive explanations." 另有两个可直接抄的界面细节：①Adaptive Explanation——"explains the top-two classes only when the classifier confidence is below a task- and model-specific threshold"，动机是"divulges more information (confessing doubts and arguing for alternatives) only when it is unsure"；②"To discourage participants from blindly following the AI, **all AI information is displayed on the right**"（与用户自己的操作区分离）。用户困惑点："participants were confused when explanations **did not seem to correlate with model behavior**" | [Bansal et al., CHI 2021（ar5iv 全文）](https://ar5iv.labs.arxiv.org/html/2006.14779) | **读全文**（子代理） |
| E39 | **faithful vs plausible**：faithful = "accurately represents the reasoning process behind the model's prediction"；plausible = "how convincing the interpretation is to humans"；"it is possible to satisfy one of these properties without the other"，且"**a plausible but unfaithful interpretation may be the worst-case scenario**"（累犯预测的司法场景）。三条可执行准则：①"Faithfulness evaluation should **not** involve human-judgement on the quality of interpretation"（"humans cannot judge if an interpretation is faithful or not: if they understood the model, interpretation would be unnecessary"）；②不应以"用户任务表现"评估忠实性（那只是 plausible 与性能的相关）；③"Do not trust 'inherent interpretability' claims. **Inherent interpretability is a claim until proven otherwise.**" 结论：严格忠实是"unicorn"，应改用**分级（grayscale）**标准。并给出可自测的反证式：若两个预测完全相同的模型给出不同解释，则该方法不忠实 | [Jacovi & Goldberg, ACL 2020 全文](https://aclanthology.org/2020.acl-main.386.pdf) | **读全文**（子代理） |
| E40 | **"先做可解释的模型，而不是事后解释黑箱"**："trying to explain black box models, rather than creating models that are interpretable in the first place, is likely to perpetuate bad practices and **can potentially cause catastrophic harm**" | [Rudin, arXiv:1811.10154 / Nature MI 2019](https://arxiv.org/abs/1811.10154) | 读摘要 |
| E41 | **事后归因方法可以"既与模型无关、也与数据生成过程无关"**：部分 saliency 方法"are independent both of the model and of the data generating process"，"reliance, solely, on visual assessment can be misleading"，因此无法用于调试或解释输入-输出关系 | [Adebayo et al., "Sanity Checks for Saliency Maps", arXiv:1810.03292](https://arxiv.org/abs/1810.03292) | 读摘要 |
| E42 | **LLM 的思维链解释会系统性失真**："we find that **CoT explanations can systematically misrepresent the true reason** for a model's prediction"；加入偏置特征后模型"frequently generate CoT explanations rationalizing those answers"，准确率最多掉 36%；"Our findings indicate that CoT explanations can be **plausible yet misleading**" | [Turpin et al., NeurIPS 2023, arXiv:2305.04388](https://arxiv.org/abs/2305.04388) | 读摘要 |
| E43 | **把可解释特征放进决策本身，而不是事后归因**："employs interpretable features **directly in the decision-making process** and computes the contribution of each feature through a verification across the entire dataset. This approach **excludes approximations that compromise the faithfulness**"；对事后方法的批评："practitioners report unstable explanations with this approach, implying a lack of faithfulness"。忠实性度量（可照搬）：Sufficiency（只留 top-k 特征时预测置信度的下降）、Comprehensiveness（去掉 top-k 时）、Alignment（特征权重是否反映真实模型敏感度）；"Lower SUFF, higher COMP, and higher ALIGN values indicate greater faithfulness." 并明确把"与人类决策逻辑一致"当作**另一个独立轴**，绝不用它当忠实性度量 | [Lee et al., npj Artificial Intelligence 1:21 (2025) 全文](https://www.nature.com/articles/s44387-025-00023-9.pdf) | **读全文**（子代理） |
| E44 | **GTO Wizard 的泄漏度量是四联而不是单一标量**：Total EV Loss（累计 bb）、Avg. EV Loss per hand、Avg. EV Loss per mistake、Avg. Frequency Difference；并因为"you'll naturally lose more EV in bigger pots"而增加 **loss as a percentage of the pot**。核心判断："**One mistake does not mean you have a structural leak**"；"The 'most costly' mistakes are a combination of **the degree of the mistake and the frequency** of the mistake occurring"。其唯一的样本量护栏只是一个 UI 标记："Statistical confidence indicators highlight **low-sample areas (<200 hands)**"。**我未找到任何商业工具公开过决策级泄漏的显著性检验或置信区间** | [GTO Wizard: Measure performance](https://help.gtowizard.com/measure-performance/)；[Fixing a poker leak](https://blog.gtowizard.com/fixing-a-poker-leak-part-1-spotting-and-correcting-errors/)；[GTO Reports](https://blog.gtowizard.com/major-upgrade-gto-reports-have-arrived-plus-tons-of-new-features/) | 读全文（子代理） |
| E45 | **参考标准的有效性取决于对手信息假设**（直接支持 §6.2 的公平性规则）：泄漏工具"does not reflect any reads I may have had on my opponent. The blunders you can see may have been **well-executed exploits**"；桥牌的 Woolsey 协议更进一步："**The knowledge the player is considered to potentially have is very important for the analysis**"，并因此按不同共谋模型决定是否分析庄家play | GTO Wizard（同上）；[FBB 调查报告](http://www.bridge.esp.br/docs/processo/006_relatorio_investigacao_FBB_fase_3.pdf) | 读全文 |
| E46 | **扫描日志必须事前锁定分类与聚合方式，并做盲评**：Woolsey"believe there is always a possible **confirmation bias** if presented with only one name, therefore I asked for **at least five names**, at least one of which would be a player under suspicion"（分析者在不知道谁是嫌疑人的情况下工作）。Gelman & Loken 给出的形式化：多重性问题可来自"**data-contingent analysis**"（`T(y; φ(y))`）而非显式 fishing，"there can be a large number of potential comparisons when the details of data analysis are **highly contingent on data**"；补救是预注册，否则"the best strategy is to move toward an **analysis of all the data** rather than a focus on a single comparison" | [FBB 报告](http://www.bridge.esp.br/docs/processo/006_relatorio_investigacao_FBB_fase_3.pdf)；[Gelman & Loken 全文](https://sites.stat.columbia.edu/gelman/research/unpublished/forking.pdf) | 读全文 |
| E47 | **单一聚合标量会掩盖失误结构，且聚合方式本身会改变排名**：ACPL"of 50 for White could mean that White made inaccuracies on almost every move or that they played well for most of the game but made one big blunder"，且和棋时双方 ACPL 近似；因此建议看 **CPL 分布**而非单一均值。Lichess 的整局 accuracy 是"波动率加权均值与调和均值的平均"，调和均值**刻意让失误权重更大**；改聚合方式（广义均值 p）会**翻转谁更准**（p=0.8/1.0 时黑方更高，p=1.2 时反转）；删掉一段残局后同一局 accuracy 从 95.5→92.8、p=1 口径从 69.7→**21.7** | [CPL distribution](https://lichess.org/@/jk_182/blog/centipawn-loss-distribution/If1ed2rj)；[comparing accuracy](https://lichess.org/@/jk_182/blog/comparing-different-ways-to-calculate-accuracy/6aeYnbh8) | 读全文（子代理） |
| E48 | **引擎搜索噪声会让"最优着也像亏损"**："the evaluation can fluctuate from move to move… This means that a player could play the best move and the evaluation decreases, or a player could play a move that moves the evaluation more in their favour, **which, in theory, shouldn't be possible**" | [同上](https://lichess.org/@/jk_182/blog/comparing-different-ways-to-calculate-accuracy/6aeYnbh8) | 读全文（子代理） |
| E49 | **DD（完全信息）求解的"正确打法"对不知情的人类可能不可达，而且这是被文献承认的架构性伪影**：MC+DD 模型中"apart from the single card about to be chosen, every player plays (double-dummy) best. Frank et al. point out that this **can produce several types of erroneous play**"；紧随其后："**how often such mistakes actually show up in real play is not clear**"。原文举了 K109/AJ4 的例子：DD 知道 3 墩无论 Q 在哪都成立，但人类出牌后无法偷看对手手牌，故无法保证。→ 直接支持 §6.2 的"全知上界 vs 公开信息可达下界"必须分开 | [Uehara, "Computer Bridge", 人工知能学会誌 16(3), 2001（全文）](https://www.jstage.jst.go.jp/article/jjsai/16/3/16_385/_pdf/-char/ja) | **读全文**（子代理） |
| E50 | **未找到**支撑"完全信息求解器能给出不完全信息的误差界"的论文。桥牌方向只有上面那条定性结论（DD 最优可能对不知情者错误，出现频率未知）。本任务提示中提到的这条命题**检索后不存在**，不得引用 | 检索结论 | **未找到** |
| E51 | **技能必须相对其他玩家测量，且存在一个"技能压过运气"的重复次数阈值**：Critical Repetition Frequency = "the number of repetitions at which a player can expect (**with 95% confidence**) his outcome to be **dominated by his relative skill rather than chance events**"，且"the answer… is **different for every player**"；对 51,761 名扑克玩家的样本，中位玩家 CRF = **767 手**。"skill in games has to be measured **relatively**… relative to the skill of other players"（Dreef et al. 2003） | [Fiedler, Measuring Skill in Games（摘要全文）](https://www.uni-heidelberg.de/md/awi/forschung/abstract_fiedler__measuring_skill_in_games.pdf) | 读全文（子代理） |
| E52 | **Wilson 区间优于正态近似，且"0 次失误"不等于 0**：Wilson"is asymmetric, and it doesn't suffer from problems of overshoot and zero-width intervals"；正态近似的毛病是"zero-width intervals at p̂=0 or 1 (**falsely implying certainty**)"；"Of the approximations listed above, Wilson score interval methods… have been shown to be the most accurate and the most robust"。**Rule of three**：0 successes in n → 95% CI ≈ (0, 3/n)。→ 100 个决策 0 失误的 95% 上界是 3%，不是 0 | [Binomial proportion confidence interval](https://en.wikipedia.org/wiki/Binomial_proportion_confidence_interval) | 读全文 |
| E53 | **FDR/BH 的正确用法与限制**：BH step-up"find the largest k for which P(k) ≤ (k/m)α"然后拒绝 i≤k；"The BH procedure is valid when the m tests are **independent**, and also in various scenarios of dependence, but is **not universally valid**"；任意相关下需 BY（除以 `Σ1/i`）；FDR 比 FWER 宽松、功效更高 | [False discovery rate](https://en.wikipedia.org/wiki/False_discovery_rate) | 读全文 |
| E54 | **置信序列**：固定 n 的置信区间在"随时看随时报"的场景下无效；confidence sequence 是"uniformly valid over an unbounded time horizon"的区间序列（Cramér–Chernoff + LIL + SPRT），Ann. Statist. 49(2):1055–1080 | [Howard et al., arXiv:1810.08240](https://arxiv.org/abs/1810.08240) | 读摘要 |
| E55 | **Elo ≡ Rasch IRT，且可以"把一个玩家换成一道题"**：Elo"is a dynamic paired comparison model, which is mathematically closely related to the Rasch IRT model"；"replace one player in the Elo system by an item. Solving an item correctly is interpreted as winning the match against the item"——同时估计人的能力 θ 与题目的难度 β，K 随不确定度缩放；题目采样使**期望通过率 ≈ 0.75**。漂移警告："rating inflation and deflation… **Rating points cannot be accurately compared** following inflation or deflation. Therefore we present transformed ratings" | [Klinkenberg et al., Math Garden（全文）](https://pure.uva.nl/ws/files/2261536/139032_05.pdf) | **读全文**（子代理） |
| E56 | **自动化偏见的缓解措施（唯一接近设计规则的一组）**：over-reliance 的机制是"AI-generated outputs may begin to engage less deeply in independent problem-solving or critical diagnostic reasoning"；建议"**mandatory independent reasoning prior to AI exposure**, calibrated trust training, and performance monitoring during AI-assisted tasks"；并明确"Evidence suggests that clinician performance may **degrade** when incorrect AI outputs are accepted without independent verification"。该综述自陈局限："predominantly short-term, heterogeneous, and observational" | [GenAI in Healthcare: Automation Bias (J Healthc Leadersh 2025)](https://www.dovepress.com/generative-artificial-intelligence-in-healthcare-automation-bias-deski-peer-reviewed-fulltext-article-JHL) | 读全文（子代理） |
| E57 | **解释深度错觉（IOED）会被 AI 解释放大**：N=102 学生，接 ChatGPT 的组"showed the biggest difference between the initial prediction and subsequent self-evaluation"，且其产出的解释"**less accurate** than no-GPT group"。**注意：这是 PsyArXiv 预印本，非同行评审，N=102**，只能作提示 | [IOED + chatbot 预印本](https://europepmc.org/article/ppr/ppr1095661) | 读摘要 |
| E58 | **对比式解释的第二篇（形式化）**："explanations are contrastive: … they (sometimes implicitly) are asking for an explanation relative to some contrast case; that is, '**Why P rather than Q?**'"，并在结构因果模型上给出两种对比解释的定义 | [Miller, Contrastive Explanation, arXiv:1811.03163](https://arxiv.org/abs/1811.03163) | 读摘要 |
| E59 | **未取得**：DARPA XAI 回顾（Wiley/ACM/Authorea 全线 Cloudflare/403，只读到 Semantic Scholar 记录）；ACBL 的 "Later Defensive Lead Accuracy" 报告（403）；PokerTracker 一手文档（403）；"Explainable AI is not a good explanation" 一文**不存在** | 见各 URL | 仅见引用 / 未找到 |

**已确认不存在（不是"没搜到"）的证据**：本次 20+ 次检索与 30+ 次抓取中，
**没有任何实验**测量过"类人对手比随机/预算弱化更能提升人类水平"。Maia 系列、
KataGo、AlphaStar、OpenAI Five 都只在"预测人类着法准确率 / 自对弈强度 / 连贯性"
上评估，"陪练有效"是被论证的，不是被验证的（对照 §9 第 8 条）。扑克方向的
文档化路线是**利用对手弱点**（exploitation modeling）而非模仿弱人类；未找到
对应掼蛋/Maia 式的"按底注校准人类失误分布"的扑克系统。

**未取得证据的子领域**（见 §9）：桥牌教学软件的具体解释设计、扑克 GTO trainer 的
leak-finder 实现细节、HCI 关于游戏 AI 解释的实证研究。本次检索均未拿到可引原文。

---

## 2. 现状盘点：本仓库已有什么、缺什么

### 2.1 已有的解释素材（读代码确认）

| 素材 | 位置 | 现状 |
|---|---|---|
| 每候选胜率 + 样本数 + 胜场 | `mc_decider.py::analyze` → `detail={samples, wins, sim_agent, phase, crn}` | **已有**，但只在 `candidates[]` 上 |
| UCB 访问数/胜场 | `ismcts.py:202` → `detail={visits, wins, ucb_c}` | 已有 |
| 反制分析标签 | `informed_scorer.py::_score` → `detail={counter_who, counter_label, total_score}` | 已有 |
| 精确解值 | `endgame_solver.py:98` → `detail.exact_value` + 节点数/超时 | 已有，但被错误复制进 `win_rate` |
| 无信息/全信息视野 | `registry.py:83/90/96/103` 的 `needs_full_info` | 已有标记，**未进 API 输出** |
| Wilson 区间 | `guandan/eval/metrics.py::wilson_interval`；前端又有一份 `arena.js::wilsonCI` | 后端有，**前端重复实现**（漂移风险） |
| 配对 bootstrap CI | `tools/bench_decision_regret.py::_paired_bootstrap` | 已有，但埋在 tools 里 |
| 精确 regret 基准 | 同上（`regret = best_value - v`，含 `unmatched` 计数） | 已有，**只用于模型对比，未用于人类复盘** |
| 教学面板 | `arena.js::teachT`（一致/分歧、Wilson、样本不足提示、口径警告） | 已有，但依赖前端自己算 |

### 2.2 关键缺口

1. **分数不可分解**：`score_candidate`（`unified_scorer.py:186`）返回单个 float，
   四项贡献在同一表达式里被加掉。`BlindScorer`/`InformedScorer` 无法给出各项数值。
2. **`choice` 丢失 `detail`**：`arena_api.py::_serialize_analyze_result` 只在
   `candidates[]` 上挂 `detail`，`choice` 的 dict 只有 6 个字段 → 面板拿不到
   被选中的那一手的解释。
3. **`metrics` 丢字段**：同上函数只保留 `elapsed_ms/timed_out/iterations`，
   丢掉 `MCDecider` 写的 `crn` 与 `two_stage`。而 `two_stage` 决定候选是否可比。
4. **候选间没有配对差分**：`_eval` 逐候选循环，但只累计聚合 `wins`，没有保留
   "同一份确定性采样下 A 赢 B 输"的 discordant 计数 `b/c`，因此无法做配对检验。
5. **没有人类决策台账**：`app.py::api_play` 只把人类出牌应用到引擎，没有留下
   可复盘的决策点记录；AI 侧只有 `ai_log` 环形缓冲（10k，内存态）。
6. **没有权重敏感性输出**：6 个 `Weights` 旋钮从未被用于解释"这个决策有多依赖
   某个项"。

---

## 3. 决策解释 Schema（DecisionExplanation）

### 3.1 字段总表

分三层：`candidates[]`（每候选）、`implementation`（本次决策的机制元数据）、
`contrast`（§4 的对照块）。**加粗 = 需新增**。

| 字段路径 | 含义 | 现状 | 落地位置 |
|---|---|---|---|
| `candidates[].combo_type/cards/card_ids` | 牌型与牌 | 已有 | `arena_api.py::_serialize_candidate` |
| `candidates[].score` | 启发式分（无量纲） | 已有 | 同上 |
| `candidates[].win_rate` | 模拟胜率 | 已有 | 同上 |
| `candidates[].reasoning` | 一句话理由 | 已有（多为模板） | `blind_scorer.py` / `informed_scorer.py` |
| `candidates[].detail` | 计算痕迹 | 已有 | `mc_decider.py` / `ismcts.py` / `endgame_solver.py` |
| **`candidates[].ci95`** | Wilson 95% 区间 `[lo,hi]` | **新增** | `arena_api.py::_serialize_candidate`，调 `eval/metrics.wilson_interval(wins, samples)` |
| **`candidates[].value_kind`** | `"win_rate"` / `"exact_ordinal"` / `"heuristic_score"` | **新增** | 各 scorer 的 `detail`；用于禁止把序数当概率渲染 |
| **`candidates[].detail.terms`** | 分项贡献 `{tempo,bomb,team,control,usage,total}` | **新增** | `unified_scorer.py::score_terms` → `blind_scorer.py::analyze` / `informed_scorer.py::_score` |
| **`choice`（完整对象）** | 与 `candidates[]` 同构，含 `detail` 与 `ci95` | **修** | `_serialize_analyze_result`：`choice = _serialize_candidate(result.choice, level)` |
| **`implementation.information_class`** | `"blind"` / `"informed"` / `"exact"` | **新增** | 由 `registry.py` 的 `needs_full_info` 派生，写入 `AnalyzeResult.metrics` |
| **`implementation.decision_rule`** | `"heuristic_argmax"` / `"mc_argmax_winrate"` / `"ucb_visits"` / `"exact_argmax"` | **新增** | 各 decider 的 `analyze()` 写 `metrics` |
| **`implementation.sampler / crn / two_stage / phase`** | 采样与配对不对齐的元数据 | 部分已有（在候选 `detail` 里） | 同时提升到 `metrics`，供面板判定可比性 |
| `implementation.timed_out` | 是否截断 | 已有 | 同上 |
| **`reference`** | 参考标准块（§6.2） | **新增** | 新模块 `guandan/ai/explain.py` |
| **`contrast`** | 对照块（§4） | **新增** | 同上 |
| **`sensitivity.flip_weights`** | 哪些旋钮置零会翻转决策 | **新增** | 同上（调 `score_terms`） |
| **`honesty.warnings[]`** | 机器生成的诚实性警告（§7） | **新增** | 后端生成，禁止前端写死文案 |

### 3.2 后端改动点（具体到函数）

1. `guandan/ai/unified_scorer.py` — 新增并重构：

```python
def score_terms(candidate, *, pid, hand_before, hand_after, level, weights,
                perspective, table_combo=None, last_played_player=-1,
                context=None, who_can_beat=None,
                has_non_bomb_response=None, rounds_before=None) -> dict:
    """把 score_candidate 的每一项单独算出来，键为项名，值为已乘权重的贡献。"""
```
   然后 `score_candidate` **改为** `return sum(score_terms(...).values())`。
   这是解释忠实性的关键：分项与总分**由同一函数同一次计算产生**，不可能漂移
   （对比之下，前端重新推导必然漂移）。不改任何数值语义 → 既有金标准
   `tests/fixtures/golden_informed_scores.json` 仍然通过。

2. `guandan/ai/models/blind_scorer.py` / `informed_scorer.py` — 在构造
   `CandidateResult` 时把 `terms` 与 `value_kind` 放进 `detail`；`reasoning`
   改为由 `terms` 里绝对值最大的 1–2 项生成（对应 E1 的 "selected few causes"）。

3. `guandan/ai/models/endgame_solver.py` — **修 bug**：`analyze()` 里
   `CandidateResult(score=score, win_rate=score, ...)` 改为
   `score=outcome, win_rate=None, detail={..., "value_kind": "exact_ordinal",
   "exact_value": outcome, "depth": 10 - abs(outcome)}`。同时消掉
   `analyze()` 中**未定义变量 `c`** 的潜在问题（`elif` 分支使用 `c.combo_type`
   而 `c` 在 `PASS` 分支不存在），改为显式判定。

4. `guandan/ui/web/arena_api.py` — `_serialize_candidate` 增加 `ci95`
   与 `value_kind`；`_serialize_analyze_result` 的 `choice` 走同一序列化器，
   `metrics` 保留 `crn/two_stage/sampler/information_class/decision_rule`。

5. `guandan/ai/mc_decider.py` — `analyze()` 在 `metrics` 写入
   `sampler=type(self.sampler).__name__`、`crn`、`two_stage`、
   `information_class = getattr(self.inner, 'needs_full_info', ...)`。

6. `guandan/ai/registry.py` — 给 decider 分类补 `information_class` 元数据
   （schema 已有 `needs_full_info`，可为 decider 复用它），并同步
   `arena.js::MODEL_INFO` / `eval.js::MODEL_PARAMS`（ARCHITECTURE §8.4 要求）。

7. **解释忠实性自测（新增，照搬 E41/E43 的自证式）**。仅靠"看起来对"不能证明
   解释忠实——Adebayo 等人发现部分归因方法"既与模型无关、也与数据生成过程无关"，
   而 Jacovi & Goldberg 给出可直接执行的反证式：**若两个预测完全相同的模型给出
   不同解释，则该方法不忠实**。据此加两条测试（`tests/test_explanation.py`）：

   - **敏感性（必须有反应）**：改任一 `Weights` 旋钮 → `detail.terms` 必须变化；
     用 `sparring` 的弱化算子换一个候选 → `choice` 与 `choice.detail` 必须一起变。
   - **不变性（不应有反应）**：在**完全相同**的局面下跑两次（固定 seed），
     `terms` 必须逐位相同；仅改变与打分无关的字段（如 `reasoning` 文案、
     `elapsed_ms`）时 `terms` 必须不变。
   - 对 `mc`/`ismcts`：两个 `num_samples` 不同但 `choice` 相同的运行，
     `terms` 相同但 `ci95` 必须随 n 变窄——若 `ci95` 不随 n 变，说明它没有真的
     由样本算出。

   **这条测试同时是 §4.3 消融解释的合法性前提**：如果消融不能翻转决策，
   `flip_weights` 必须为空数组，而**不得**退化成"挑一个最大的项当原因"。

8. **LLM 解释必须隔离（新增）**。本仓库有 `guandan/ai/llm/`，其 `reasoning` 是
   生成式文本；Turpin 等人的结果是"CoT explanations can systematically
   misrepresent the true reason"（E42），即**生成式理由在构造上就是事后叙述**。
   因此：`llm` decider 的文本理由必须带
   `value_kind="posthoc_narrative"` 并**禁止**与 `terms` 同框显示、禁止用于
   复盘流的"原因"列。教学面板的"为什么"只能来自 `terms` / `contrast` / `reference`。

---

## 4. 「为什么不那样打」对照面板

对照对象：**被选中的那一手（choice）**与**次优手（runner-up）**。
`arena.js::teachT` 已有 runner-up 选取逻辑（`_playKey` 去重后取第一个不同手牌），
可沿用，但统计必须移到后端。

### 4.1 可解局面：精确值差（无需新统计）

条件：双方都带 `detail.value_kind == "exact_ordinal"` 且
`detail.timed_out == False`（`endgame_solver` 已提供 `timed_out`）。

```
exact_loss = best_value − value(choice)        # 整数，0–10 尺度
```
输出：`{"kind":"exact", "loss":2, "best_play":[...], "choice_value":6, "best_value":8,
        "note":"≤6 张/家穷举，未超时"}`。
不确定性已归零，但必须同时输出 `unmatched`：若人类/模型的手牌不在枚举集里，
`loss` 无定义，禁止当成失误（`bench_decision_regret.py` 已有 `unmatched` 的正确
先例，照搬其口径）。

### 4.2 不可解局面：配对区间

**先解决可比性**。`MCDecider._eval` 在 `two_stage=True` 时对入选候选走
`phase="refine"`（全量池），其余走 `phase="screen"`（1/4 池）——两组样本池不同，
**不可配对**。面板规则：`phase` 不一致 → 只报两个独立 Wilson 区间并明示
"两候选评估预算不同，不可直接比较"，不做配对检验。

**后做配对差分。** CRN 已让所有候选共享同一份确定性采样池
（`_build_determinization_pool`），逐样本可配对。在 `_eval` 内新增累计：

```
b = #(choice 赢 且 runner 输)      c = #(choice 输 且 runner 赢)      n = 共同样本数
d = (b − c) / n                    # 配对胜率差
```
CI 用配对 bootstrap（E12 指出不能用两个独立 Wilson 是否重叠充数）：

- `guandan/eval/metrics.py` 新增 `paired_bootstrap_ci(a, b, reps=4000, seed=7)`，
  **直接搬运** `tools/bench_decision_regret.py::_paired_bootstrap`，
  并让原工具 import 之（消除重复实现）。若已有逐样本布尔向量则用它；
  仅有 `b/c/n` 时按 2×2 表做 McNemar 精确检验补一个 p 值。

输出：
```
{"kind":"paired_mc", "b":71, "c":34, "n":128, "delta":0.289,
 "ci95":[0.13, 0.44], "verdict":"差异稳健（CI 不含 0）",
 "caveat":"区间只覆盖采样噪声；对手模型（RandomSampler）为真时成立"}
```

**前置门槛（本仓库既有规矩）**：`docs/ARCHITECTURE.md` §7.4 明确 "CRN 是假设
不是公理"，要求用 `tools/probe_crn_variance.py` 报**本项目自己的方差比**。
设计由此规定：配对 CI 只在 `probe_crn_variance` 记录到有利方差比后才展示
（结果落 `data/bench/`）；否则降级为独立 Wilson 并列，并写明"未验证配对收益"。

### 4.3 哪个分数项翻转了决策（6 权重逐一消融）

这是最便宜、也最贴近"概念级原因"（E26：人类解释只取 **one or two** causes）
的解释。**不需要任何模拟**：
`score_terms` 是纯 Python 函数，且 `rounds_before` / `context` / `finder` 都可在
一次决策内缓存复用（`blind_scorer.py:74` 已有 `rounds_before` 缓存先例）。

算法：
```
base_choice, base_runner = argmax / 次优 在 weights=W 下的分
for k in [tempo_weight, bomb_discipline, team_support,
          control_preservation, pass_threshold, sim_pass_prob]:
    W' = W with W'[k] = 0                 # sim_pass_prob 只在 blind 抽样用，单独标注
    if argmax(score_terms(..., W')) != base_choice:
        flip_weights.append(k)
    # 同时记录 chosen 与 runner 在该项上的贡献差
    report[k] = terms_W[chosen][k] − terms_W[runner][k]
```
输出：
```
{"flip_weights":["team_support"],
 "margin":2.0,
 "term_gap":{"tempo":-5.0,"bomb":0.0,"team":8.0,"control":-1.0},
 "reading":"决策由『队友能否接上』这一项决定：把 team_support 置零，首选就会翻转"}
```

**忠实性要求（必须写进 UI 文案）**：消融解释的是**启发式打分器的偏好**，
而 `mc`/`ismcts` 的决策规则是胜率不是分数——打分器只是它们的**内层策略**。
因此对 `mc` 面板必须写成"MC 的胜率判断接近时，其内层评分器偏向 X"，
**不得**写成"MC 因为团队项而选择 X"。`implementation.decision_rule` 字段就是
为了强制这个区分（§3.1）。

**因果句模板表（新增实现件，`guandan/ai/explain.py`）**。E36 要求解释必须
**跨状态泛化**，不能是"这个状态记下来的形状"；E30 又证明光有 EV 数字不算教学，
必须给**可迁移的原理句**（GTO Wizard 的例子："the bigger you bet, the more you
concentrate your opponent's range around their strongest hands"，并顺手纠正一个
民间错解）。因此 `flip_weights` → 模板句的映射表要作为**数据**放在
`explain.py` 里，逐条写清原理与例外：

| 翻转项 | 因果句模板 | 用户侧常见的错解（需要在同一面板里纠正） |
|---|---|---|
| `tempo_weight` | 「这一手的关键是**减少轮次**：它让你少打一轮才走完」 | "出得多就快" —— 一手的张数不等于轮次，`estimate_rounds` 算的是**轮** |
| `bomb_discipline` | 「这一手的关键是**炸弹纪律**：炸弹用在没人能压你的时候是浪费」 | "炸弹越早用越好" |
| `team_support` | 「这一手的关键是**队友接力**：队友能接上时，让他继续控牌比你自己抢更值」 | "能压就压" —— 抢过队友的牌面往往只是把控制权换个方向 |
| `control_preservation` | 「这一手的关键是**留住控制牌**：出掉 Joker/级牌会明显降低你后面控场的能力」 | "大牌迟早要出" |
| `pass_threshold` | 「这一手的关键是**过牌的收益**：这一手低于过牌基线，所以该过」 | "能出就出，过牌是示弱" |
| `sim_pass_prob` | **不是决策原因**（只影响 rollout 多样性），禁止出现在因果句里 | — |

模板句只允许由**代码**（后端）按 `flip_weights` 选取，**不允许**由 LLM 生成
（E42，详见 §3.2 第 8 条）。若 `flip_weights` 有多项，按 `|term_gap|` 取前
**1–2** 项（E26 的"one or two causes"），其余折叠为"以及另外 N 项"。

### 4.4 展示规范（顺序即教学顺序，且顺序有证据约束）

**关键约束**：Miller 的综述明确"**Probabilities probably don't matter** —
referring to probabilities or statistical relationships in explanation is not as
effective as referring to causes… **unless accompanied by an underlying causal
explanation**"（E27）。而人类解释是"selecting **one or two** causes"（E26）。
因此面板**不能**以胜率数字开头；必须**一句因果话在前，数字在后**，且只给
1–2 个原因。同时照搬 E38 的两个界面细节：**AI 信息放在独立面板**（与本人在
操作区分离，抑制盲从），以及**只在置信度低时才解释备选**（"adaptive
explanation"）。

展示顺序：

1. **因果句（1–2 条，来自 §4.3 的 `flip_weights` + 术语模板）**，例如
   `「这一手的关键是队友能接上：把『团队』项去掉，首选就会翻转」`。
   若 `flip_weights` 为空 → 必须写 `「这一手不是由某个单项决定的，是几项合起来
   的净结果」`，**不得**硬凑一个原因。
2. **对照句（点名 foil）**：`次优是 B`（E26 的 foil 必须有名字，不能留空）。
3. **量化行 + 无差别带**：
   `A 58.6%（95% CI 49.8–67.0，n=128） vs B 56.1%（n=128）；差 +2.5pp`
   → 判档（阈值见下）。
4. **项分解条形图**（仅在 `decision_rule == heuristic_argmax` 时给因果措辞；
   `mc`/`ismcts` 必须标"内层策略偏好，非 MC 的决策依据"）。
5. **敏感性**：`flip_weights` 与 `margin`。
6. **口径与不确定度**：由后端 `honesty.warnings[]` 下发（§7），前端只渲染不编写。

**无差别带与分档（直接采用已发表阈值，不自创）**。MC 的 `win_rate` 就是期望
得分（赢=1、输=0），因此 Chess.com Expected-Points 的档位（E28）可按数值直接
映射到 `Δwin_rate`：

| 档 | `Δwin_rate`（对次优手） | 措辞（强制） |
|---|---|---|
| 等价 | `< 0.01` | 「两手在**无差别带**内，怎样都行」——PioSolver 的混合容差是**锅的 1%**（E29），掼蛋这里对应 1pp |
| 优秀 | `0.01 – 0.02` | 「略优，属可接受范围」 |
| 良好 | `0.02 – 0.05` | 「有优势，但不大」 |
| 不精确 | `0.05 – 0.10` | 「偏差开始有意义」 |
| 失误 | `0.10 – 0.20` | 「这是失误」 |
| 严重失误 | `≥ 0.20` | 「这是严重失误」 |

三条使用限制：①若 CI 含 0，**不准**用"失误/严重失误"档（§7 第 1 条）；
②重采样噪声会让"最优候选"看起来输给次优（E48 的引擎版现象，MC 同样存在）
——这正是无差别带存在的理由，也是 CRN 配对的价值；③Chess.com 的阈值是
**按评分调节**的（"we are more generous … for new players"，E28），本设计对应
做法是把档位阈值与 §5.5 的估级绑定：新手档用更宽松的带（例如 0.02/0.08/0.15/
0.30），估级上移后收紧。阈值表要**进配置、随版本入库**，不能散在 JS 里。

**此外必须提供"反向对照"入口**：允许用户自己指定另一手 X（像 GTO Wizard 的
EV comparison 自定义 / PioSolver 的 node-locking 那样做**反事实测试**，E30）。
本仓库实现代价极低——`MonteCarloAgent.score_candidates(view, candidates, can_pass)`
已经支持对**任意给定候选集**打分（`agent.py:555`），把 `{choice, X}` 一起跑同一
CRN 池即可。这是"我本来想出 X，为什么不行？"这一最自然的教学问题的直接答案，
也是 E38 所说"只在用户不确定时才展开备选"的落地方式。

---

## 5. 陪练模式：四个档位

### 5.1 硬约束

`docs/ARCHITECTURE.md` §8.2 规定"智能参数**只能**加到 `Weights`（超过 6 个需要
强理由）"。因此**档位绝不能是 `Weights` 旋钮**——它是**决策器级机制参数**，
与 `num_samples` / `time_limit_ms` 同级，应以新 decider `sparring` 实现
（`guandan/ai/sparring.py` + `registry.py` 注册）。这样也符合 §8.4 的注册要求。

### 5.2 档位定义（全部可核验的机制，无随机合法着）

| 档 | decider id | 机制（精确参数） | UI 诚实标注 |
|---|---|---|---|
| 1 入门 | `sparring-1` | `BlindScorer`（无模拟）+ `TopNEnumerator(top_n=3, pre_scorer="blind")` | 「只看自己的牌，不做任何推演；候选也只保留 3 个」 |
| 2 进阶 | `sparring-2` | MC，`num_samples=16`、`inner=blind`、`enumerator=top_n(3)`、`two_stage=False`、`crn=True` | 「会推演，但推演 16 次、内层只用盲评，且假设对手随机」 |
| 3 熟练 | `sparring-3` | MC，`num_samples=64`、`inner=informed`、`enumerator=top_n(5)`、`crn=True`，再按 §5.3 规则从 top-2 抽样 | 「接近旗舰，但会在两个接近的选项之间偶尔选差的那个」 |
| 4 旗舰 | `sparring-4` | 现默认 MC（`num_samples=128`、`inner=informed`、`full` 枚举、CRN） | 「本仓库当前最强配置」 |

档 1 的 `TopNEnumerator._score` 已把 `informed`/`round` 预评分强制降级为 blind
（`candidate_enum.py:82-90`），**不得**为了"让弱档更聪明"而移除这个降级——
那会把完全信息泄漏给外层 MC。

### 5.3 弱化算子（照搬 Stockfish 规则骨架，E3）

候选按胜率降序 `wr_0 ≥ wr_1 ≥ …`，取前 `k`（档 3 用 `k=2`）：

```
spread   = wr_0 − wr_{k−1}               # 候选池的分数跨度（Stockfish 的 delta）
weakness = α · (1 − conf)                # conf = 该决策的置信度（见下）
push_i   = weakness · (wr_0 − wr_i) + spread · u_i / β        u_i ~ U[0,1)
选取 argmax_i (wr_i + push_i)
```

三点与 Stockfish 同构、也正是它"弱而不乱"的原因：

- **确定性项 ∝ EV 差**：差得越多的候选越难被选中 → 不会挑出明显坏棋；
- **随机项 ∝ 候选池跨度**：候选取胜率都差不多时 `spread≈0`，弱化几乎不起作用；
  局面尖锐时才会翻转 → 错误集中在"本来就接近"的地方；
- **永远只在 top-k 内选** → 不会出现看不懂的随机牌。

`conf` 的取法（可核验）：用 §4.2 的配对/独立区间宽度，
`conf = clamp(1 − (ci_hi − ci_lo), 0, 1)`；样本越多区间越窄 → 档 3 越少出错。
`α` 与 `β` 为档位常数，**写进 `config_schema` 并显示在 UI 上**（诚实标注的一部分）。

**档位连贯性验收（照 Maia-2 的教训，E16）。** Maia-2 的核心动机就是独立分级模型
"fail to cohere"——上一级打对、下一级犯大错、再下一级又打对，单调性只有 1%。
本设计的档位是同一条公式的**预算/视野/采样**缩放，理论上更连贯，但**必须验证**，
不能假定：

```
在冻结的决策点集（data/bench/decision_points.json，含精确值）上跑 4 个档位：
  q(level, point) = 该档所选着法的精确值
验收：对每个 point，q(sparring-4) ≥ q(sparring-3) ≥ q(sparring-2) ≥ q(sparring-1)
      （或至少在 ≥90% 的点位上单调，阈值需实测确定）
报告：单调比例 + 配对 bootstrap CI，与 Maia-2 的 1%→27% 同口径
```
不满足单调的点位要**逐个看**：若某档在某类局面上系统性优于更高档，说明该档的
机制参数选错了（例如内层 `blind` 在终局反而比 `informed` 更稳），档位定义要改，
**不是**文案要改。

### 5.4 诚实标注规则（关键）

- **禁止贴 Elo。** Stockfish 能贴 Elo 是因为做过实测拟合，且**该拟合本身随版本
  变动**（E4：官方 master 是三次式、锚定 CCRL Blitz 1320–3190，且是对
  "Stockfish 各 level 与 Stash 引擎对局"的拟合；我读到的旧版是另一条幂函数）；
  Maia 能贴评分是因为它在**人类对局数据上训练**出按评分条件化的策略（E5），
  而且它的模型是**按"要预测的评分区间"命名**，不是按实测棋力（E5）。
  本仓库两条都不具备：没有人类出牌数据集，也没做过档位↔Elo 的拟合。
  此外 Elo 本身"只在计算它的池内有效"（E22）。因此 UI 只能写机制：
  `「档位 2/4：推演 16 次 · 内层盲评 · 假设对手随机」`。
- **显示数字即锚定，且很难消除**（E23：连"明确告知锚定效应"与金钱激励都校正
  不好）。所以本设计的默认是**显示机制不显示编号强度**；若确实要显示任何强度
  数字，必须同时给出 **±不确定度** 与 **对手池/条件**（E22、E25），
  并把"考虑反面"（consider-the-opposite）作为唯一被证明部分有效的补救写进提示。
- 若确实想要一个强度数字，必须**先挣到**：用 `guandan/eval/selfplay.py` 做
  档位间 round-robin，经 `guandan/eval/elo.py` 估 Elo 并入库
  `data/eval_history.db`，界面上必须同时给出 **CI** 与**对手池**。
  这正是 AlphaStar 联盟"采样 Elo 相近对手"形成自然课程的做法（E24），
  也说明强度只在池内有意义。
- 档位说明必须包含一句反向承诺：`「本档位通过 <机制> 变弱，不是随机出错；
  它仍会避免明显的坏棋」`——这正是 E3 规则的性质，也是与"随机弱化"的分界。
  KataGo 的人类-SL 用 `humanSLCpuctPermanent = 0.2` 表达同一件事：
  让对手"no matter how deep they search"都保留一点小失误概率（E18）。
- **本设计的档位是"强度阶梯"，不是"人类拟真"（重要）。** Maia 的结果直接否定
  了"降深度/降预算就会更像人"（E15）：限定深度的 Stockfish 是人类着法的**最差**
  预测器，最强版本反而在几乎所有水平上最好。因此档位 1–3 只能宣称"更弱、
  更少推演"，**不得**宣称"更像人类会犯的错"。真正的类人陪练需要人类出牌数据，
  本仓库当前没有（E5/E6 只说明这条路存在且"人类欣赏的着法≠最优着法"）。
- **对局偏置与分析无偏必须分开（架构级规则，E19）。** KataGo 把
  `playoutDoublingAdvantage` 这类对局偏置明确设计成"不影响分析"。对应到本仓库：
  `sparring` 档位**绝不能**出现在 §6 复盘流的参考标准里，教学面板也不得运行在
  被弱化的配置下。参考标准只能来自 `mc`(高预算) / `exact` / `sparring-4`。
  这条要写成代码约束（参考标准的 decider id 白名单），而不是文档约定。

### 5.5 课程推进（难度校准）

用 §6 的决策级 regret 做推进信号（**不**用对局胜负——ARCHITECTURE §7 已说明
40 局在 p=0.5 时 95% CI 半宽约 ±15.5pp，对局级信号太弱）。
课程学习需要三个显式要素：难度判据、选择方法、调度器（E24），本设计对应为：

```
难度判据：与参考标准一致的比例（accuracy），在冻结决策点上算
调度器  ：滑动窗口 = 最近 20 个已评估决策（跨局累计）
          accuracy ≥ 0.85  → 升档        # 高于"最优学习难度"
          0.60 ≤ acc < 0.85 → 留档        # 瞄准 85% 附近
          accuracy < 0.60  → 降档        # 明显超出能力
```
**锚点是 85% 规则**（E20）：二选一任务中"准确率 85% / 错误率 15% 时学习速率
最大"。必须同时写出它的**适用范围警告**：该结论来自简单二选一任务，作者本人
明确说对人类的适用"most likely apply to perceptual learning"，并拒绝推广到
全部教育；掼蛋决策是多选且带信息不确定性的。因此 0.85/0.60 只是**起始标定**，
必须在原地测量后修正——这也是 E17（KataGo 明确说自己的等级模型强度**不匹配**
所标等级）与 E21（"desirable difficulty 必须是学习者用力就能克服的"）指向的
同一态度：难度靠实测，不靠标称。
样本不足 20 个点位时显示"样本不足，继续打"而不是给结论（对照 E10 的
">=100 首攻才分析"精神，掼蛋手数短，阈值按比例下调并在 UI 写明）。

**更严格的做法（可选升级）：把"难度"也当成一个可估参数。** Math Garden 的做法
来自 Elo ≡ Rasch IRT 的等价性——"**replace one player in the Elo system by an
item. Solving an item correctly is interpreted as winning the match against the
item**"，于是同一套更新同时估出**人的能力 θ** 与**题目的难度 β**，并让题目
采样使**期望通过率 ≈ 0.75**（E55）。对本仓库的好处是：`guandan/eval/elo.py`
已有 Elo 实现，只要把"对手"换成"决策点"，就能同时得到
①人类水平（相对某个点位池，满足 E51 的"必须相对测量"）；
②每个决策点自己的难度（用于给 `scenario_bank.grade_difficulty` 提供比
"模型答对比例"更稳的难度估计——后者只用少数模型的正确率分档，
见 `scenario_bank.py:111`）。
必须同时抄它的**漂移警告**："rating inflation and deflation… **Rating points
cannot be accurately compared** following inflation or deflation"，所以对外
只给变换后的分位/等级，不给裸分（与 §5.4 的禁贴 Elo 一致）。

---

## 6. 失误检测 / 复盘流

### 6.1 决策台账（必须新增）

目标：能对**人类**的每一个决策点重建一个 `PlayerView` 并跑参考标准。
最小落点：`guandan/ai/decision_ledger.py`，由 `app.py::api_play` / `api_pass`
在人类动作生效**前**追加一条：

```python
@dataclass(frozen=True, slots=True)
class DecisionRecord:
    round_number: int; trick_number: int; pid: int
    level: int
    hand_ids: tuple[int, ...]          # 该玩家当时手牌
    table_combo_key: str | None        # 公共信息
    last_played_player: int
    played_ids: tuple[int, ...]        # 公共已出牌
    finished_positions: tuple[int, ...]
    action_log_len: int                # 用于截断重建 action_log
    chosen_key: str                    # "PASS" 或排序后的 card id 串
    seed: int                          # 复现实现在案
```
重建走 `guandan/eval/common.py::_build_view` 的同一路线。持久化建议落
`data/`（JSONL，按局一个文件），**不要**写进 `data/eval_history.db`（那是评测
结果库，语义不同）。人类手牌与公共信息足够；复盘时引擎仍持有真实四家手牌，
但参考标准的计算必须区分视野（见下）。

### 6.2 参考标准与不确定性（三层，逐层降级）

| Tier | 条件 | 参考 | 误差语义 |
|---|---|---|---|
| A 精确 | 四家总牌数 ≤ 24（`EndgameExactSolver.MAX_CARDS*4`）、枚举 `len(values) ≥ 2`、**全部候选 `timed_out == False`** | `argmax(detail.exact_value)` | 无采样误差；loss 为 0–10 整数。**但必须报 `unmatched`**：人类所出不在枚举集 → 标"未评估" |
| B 高预算 MC | A 不成立 | `MCDecider(num_samples=512, inner=informed, enumerator=full, crn=True, two_stage=False)` | 配对差 + CI（§4.2）；**CI 含 0 → 无结论** |
| C 无参考 | B 也 CI 过宽 / 超时 | 无 | 标"未评估"，不计入统计 |

**关键公平性规则**：人类的信息集是公开信息。Tier A 的 `EndgameExactSolver`
是**完全信息**求解器，它的值 `V*` 是"如果你知道所有牌会怎样"——这**不能**直接
当作"你本可以做到"。因此面板必须同时给出两个参照：

- `V*(omniscient)` = 精确解值（上界，标注"需要看到对手手牌"）；
- `V(blind high-budget)` = 只用公开信息的高预算盲评决策（**可达下界**）。

损失标注必须绑定到后者才算"你的失误"；前者只作"局面本身的难度"展示。
混淆这两者会把"信息劣势"误判成"水平问题"，这是本设计里最容易犯的错。

**这条规则有两处独立证据支持，不是设计洁癖**：

1. 桥牌文献直接记录了 DD（完全信息）求解的架构性伪影：MC+DD 模型里"apart
   from the single card about to be chosen, every player plays (double-dummy)
   best"，Frank 等人指出这"**can produce several types of erroneous play**"；
   论文紧接着承认"**how often such mistakes actually show up in real play is
   not clear**"（E49）。原文的 K109/AJ4 例子正是"DD 知道 3 墩成立，但出牌后
   不能偷看对手手牌的人无法保证"。
2. 桥牌作弊调查的专家协议把这一点写成了方法论前提："**The knowledge the player
   is considered to potentially have is very important for the analysis**"，
   并据此按不同的共谋模型决定"庄家play不予分析"（E45）；扑克侧的同一句话是
   工具"does not reflect any reads I may have had on my opponent. The blunders
   you can see may be **well-executed exploits**"（E45）。

**推论（必须实现）**：`/api/review/hand` 的每个决策点都要带一个
`reference_information_set` 字段（`"omniscient"` 或 `"public"`），并且
**只有** `"public"` 参照可以产出"失误"标签。同时提供一个 `exploit_candidate`
标记：若人类的选择在 `"omniscient"` 下是劣着、但在**对手实际打法**下更优
（可用 §6.1 记录的真实续局做一次离线核对），该点必须标为"可能是有效的针对性
打法，而非失误"——这就是把 E45 的 caveat 变成字段而不是免责声明。

**关于"不完全信息的误差界"：不存在。** 本次检索确认**没有**论文给出"完全信息
求解器 → 不完全信息误差界"这类结果（E50）。因此本设计**不得**用任何形式的
"最多损失 X"话术包装精确解差距；只能说"在完全信息下这一手差 N 分"。

### 6.3 排序与聚合：四点聚合 + 分布（缺一不可）

**先说结论：不要只出一个标量。** ACPL 的已知缺陷是"of 50 for White could mean
that White made inaccuracies on almost every move **or** that they played well for
most of the game but made one big blunder"，和棋时双方 ACPL 还近似（E47）。
GTO Wizard 因此给出**四个**聚合量：Total EV Loss、Avg. EV Loss per hand、
Avg. EV Loss per mistake、Avg. Frequency Difference（E44）。对应到本仓库：

| 聚合量 | 定义 | 本仓库对应 |
|---|---|---|
| `total_loss` | 本局累计损失（胜率·决策数 或 精确分值） | Σ `loss` |
| `loss_per_decision` | 每个**已评估**决策的平均损失 | Σloss / n_evaluated |
| `loss_per_mistake` | 每个**被判定为失误**的决策的平均损失 | Σloss / n_mistake |
| `deviation_freq` | 与参考不一致的**频率**（不管损失大小） | n_deviate / n_evaluated |
| **`loss_distribution`** | 损失的直方图（新增，对抗 E47） | 分桶计数 |

`loss_per_decision` 与 `loss_per_mistake` 的**差值本身是诊断信号**：两个都是
"每决策 0.05"的玩家，一个是"处处随手"、一个是"大部分很好偶尔崩一手"，靠这四个
数就能分开。**必须同时给出分布**，否则这两种打法长得一样。

**单点排序按损失的置信下界，不按点估计。** 一局有 60–100 个决策点，按点估计
取 top-5 就是在噪声上做选择（E46 的 `T(y; φ(y))`：不需要刻意 fishing，只要
"看数据决定怎么分析"就会产生多重性）。具体：

```
loss_lo = Tier A ? loss : ci_low(loss)
仅列出 loss_lo > 0 的决策（Tier B 即 CI 下界 > 0）
对本局全部已评估决策做 Benjamini–Hochberg FDR 控制（q=0.05）
```
输出措辞：`「本局已评估 73 个决策；在 5% 假发现率下，有 4 个与参考标准的差距
不能由噪声解释」`——而不是一个不加限定的失误列表。
**两条限制必须写在 UI 上**（E53）：①BH 在检验**独立**时有效，在若干相关结构下
有效，但"**not universally valid**"；本局的决策显然相关（同一手牌、同一局面
演化），因此结论必须标"相关场景下用 BH 近似；任意相关下需 BY"。②FDR 比 FWER
宽松是**故意的**取舍（功效更高、代价是更多假发现），所以"4 个"是"预期 5% 是
假发现"，不是"4 个都确凿"。

**"0 失误"不是 0**（E52）：Wilson 区间在小样本与 p̂=0/1 时不退化，而正态近似会
给出"zero-width intervals at p̂=0 or 1（**falsely implying certainty**）"。
100 个决策 0 失误的 95% 上界按 rule of three 约为 **3%**。因此复盘界面
**禁止**出现"你没有任何失误"；只能说"95% 置信下，失误率低于 3%"。

**"什么时候才配谈你的水平"要有阈值（CRF 式护栏）**。Fiedler 的 Critical
Repetition Frequency 定义是"the number of repetitions at which a player can
expect (**with 95% confidence**) his outcome to be **dominated by his relative
skill rather than chance events**"，对 51,761 名扑克玩家的样本中位值是 **767 手**，
且"the answer… is **different for every player**"；同时"skill in games has to be
measured **relatively**… relative to the skill of other players"（E51）。掼蛋的
CRF 必须自己估，做法与门槛：

```
参照 `guandan/eval/elo.py` 的思路，用本仓库的 selfplay 生成"同水平 vs 差一档"
的对局胜率分布，估出"要让 95% 置信下技术压过运气，需要多少个已评估决策"（N_CRF）
在 n_evaluated < N_CRF 时：只显示"本局/近 N 局的观察"，不显示任何水平陈述
```
在 `N_CRF` 估出来之前，UI 一律用占位与明确说明，**不得**用"大约 100 局"之类的
拍脑袋数字。注意 E51 还说明水平**只能相对某个对手池**测量——所以任何水平
结论都必须写清池子（对应 §5.4 的对手池要求）。

**分布级聚合（对应 E9、E44，不可省）。** 逐点 EV 中性的偏离若方向一致会累积成
真实系统性漏洞（Galfond），而商业工具自己的措辞是"**One mistake does not mean
you have a structural leak**"、"The 'most costly' mistakes are a combination of
**the degree of the mistake and the frequency** of the mistake occurring"（E44）。
桥牌作弊调查也正是用"比率 + 分母 + 样本下限"而非"最差的几手"（E10）。因此复盘
必须再出一张**按概念聚合**的表，且**优先级 = 程度 × 频率**（不是单纯按损失排序）：

```
概念标签（从 score_terms / 牌型 / 局面特征派生）：
  拆对子 · 用炸弹 / 留炸弹 · 队友要得起时是否过牌 · 首出高分牌
  · 手上剩 1–2 张时的出牌方式 · 是否被对手单张溜走
每概念：deviation_freq（偏离频率）、mean_loss（程度）、两者之积（优先级）、
        Wilson 95% CI
```
**样本下限为硬约束**：E10 中桥牌要求"至少 100 个首攻"才做统计；GTO Wizard 的
护栏更松（`<200 hands` 只做 UI 标记，E44），且**没有任何读到的商业工具公布过
决策级显著性检验**——所以本设计在这点上**超出了现有工具的做法**，更需谨慎。
本设计取 **每概念 ≥ 30 个已评估决策**才显示比率，否则显示
`「样本不足（n=11/30）」`。理由必须写进 UI：短样本上的比率不是水平指标。

**聚合方式本身要公开**：Lichess 的整局 accuracy 是"波动率加权均值与调和均值的
平均"，调和均值**刻意给失误更高权重**；而改聚合方式会**翻转谁更准**（广义均值
p=0.8/1.0 与 p=1.2 得到相反排序），删掉一段残局后同一局从 95.5 变成 92.8、
另一口径从 69.7 变成 **21.7**（E47）。因此本仓库若给出任何"综合分"：
①必须在返回体里写明用了哪种均值；②必须说明它的偏差方向（是否刻意放大失误）；
③**必须同时给原始分布**，让用户能自己重算；④**禁止**跨版本比较综合分
（对比 E8/E47 的"centipawn 在不同 Stockfish 版本间漂移"）。**首选方案是不给
综合分，只给四个聚合量 + 分布。**

**扫描日志的正确姿势（E46）**：Woolsey 在做桥牌误差分类时"believe there is
always a possible **confirmation bias** if presented with only one name, therefore
I asked for **at least five names**, at least one of which would be a player under
suspicion"——分析者在**不知道谁是对象**的情况下工作。对应到本设计：
**概念分类法与阈值必须在看日志之前固定**（写进配置并入库版本号），复盘
**先扫全部决策、再排序**，禁止"先挑看起来不对的几手、再给它们编概念标签"。
Gelman & Loken 的补救也是同一条："the best strategy is to move toward an
**analysis of all the data** rather than a focus on a single comparison"。

**如果允许"随时看随时下结论"，固定 n 的区间就失效了**（E54）：confidence
sequence 是"uniformly valid over an unbounded time horizon"的区间序列。
本仓库的复盘是**事后再看**（不是在线序贯决策），所以固定 n 区间够用；但若将来
做"边打边看实时水平条"，必须换成置信序列，否则会系统性高估显著性。这条写进
`docs/ARCHITECTURE.md` 的测量方法论备注里。

### 6.4 对称性护栏与"先自己做"

**对称性护栏（Woolsey 协议，E10/E46）**

- 单局结论与跨局累计**分开显示**；只有跨局累计视图允许出现"你的<概念>偏弱"
  这类水平陈述。单局视图一律写"本局观察"。
- 同时报**正向偏离**（人类与参考不同，且 CI 显示不劣于参考）：E10 中
  "anti-cheating" 类正是用来抵抗选择性偏差的对照组（该项调查里 39 个
  "suspicious" 对 18 个 "anti-cheating"）。没有正向列的复盘会系统性把"有意的、
  正确的非常规打法"渲染成失误。
- Woolsey 的**"必须一眼可辨"标准化**也值得抄：如果分析者不能一眼判断某手是否
  正确，就记为 **neutral**——"Both pass and 4S are neutral actions, even if
  turns out on close analysis that one of the actions is clearly percentage.
  **It has to be quickly obvious.**" 对应实现：`|loss|` 落在无差别带（§4.4）
  的决策一律记 `neutral`，**不进任何统计**（既不计失误也不计正确），
  这样比率的分母才不会被噪声灌水。

**"先自己做，再看参考"（新增机制，三条独立证据同向）**

这是本设计里唯一一条直接针对 E38 风险（解释提升盲从而不是水平）的结构性对策：

1. 自动化偏见综述提出的缓解措施就是"**mandatory independent reasoning prior to
   AI exposure**, calibrated trust training, and performance monitoring during
   AI-assisted tasks"，并明确指出"clinician performance may **degrade** when
   incorrect AI outputs are accepted without independent verification"（E56）。
2. Bjork 的 desirable difficulties 把 "**generation**"（在被教方法之前先尝试
   解题）列为经典手段（E21）。
3. Bridge Master 的教学设计正是"**if you make any mistake, the program will
   always defend perfectly and defeat your contract**"——错误有确定性后果，
   然后才有 Show solution 的逐步讲解（E32）。

实现（复用本仓库现有件，成本极低）：

```
练习/复盘流程：先给出局面 → 人类出牌（记录 DecisionRecord，§6.1）
            → 再解锁参考标准与对照面板
题库来源：`guandan/eval/scenario_bank.py::generate_synthetic_scenarios`
          （已用 EndgameExactSolver 精确标注，天然对应 Bridge Master 的
           "构造出错误必然失败的局面"）
```
注意**不要**照搬 Bridge Master 的"永远完美防守"：本仓库的对手是采样出来的，
不是完美的，所以只能说"在既定对手模型下"——这正是 §7 第 5 条要限制的口径。

**这套机制是否真的教得更好，本设计不宣称。** E38 的结果是解释对团队成绩
**没有显著改善**；E57（预印本，N=102）还提示"解释深度错觉"可能被放大。要
说"教学有效"，只能做前后测实验：

```
设计：同水平人类玩家随机分组（有解释 / 只看置信度 / 无 AI）
因变量：跨局累计的决策级 regret（Tier A 点位）与 deviation_freq
必须报告：分组前的基线等价性、样本量、以及"AI 出错时"的子集表现
          （E38 的净效应为 0 正是因为 AI 正确时涨、出错时跌）
```
这是本设计**尚未包含**的一步，也是"最有教学意义"这个目标唯一诚实的验证路径。

---

## 7. 诚实性要求：UI **禁止**做的宣称

以下每条都是可在代码层强制的（`honesty.warnings[]` 由后端生成）。

1. **禁止**在差异区间含 0 时说"失误 / 错牌 / 这是坏棋"。必须写
   "两者在采样噪声内等价"。触发条件：Tier B 的 CI 含 0，或 Tier A 的 `loss == 0`。
2. **禁止**把启发式 `score` 呈现为概率。`blind`/`informed` 的 score 是
   `Weights` 缩放的无量纲加权和（`tempo_weight` 默认 5.0/8.0），换一套权重
   分数整体平移。`arena.js::teachT` 已有"没有概率含义"的提示——把它升级为
   schema 强制字段 `value_kind`，不再依赖文案自觉。
3. **禁止**把 `endgame_solver` 的 `win_rate` 当胜率。它是 `(10 − depth)` 的
   深度折扣序数值，**可为负**（输棋 `-10 + depth`）。当前
   `renderResT` 会把它渲染成百分条——这是现存缺陷，必须在 P0 修掉（§3.2 第 3 条）。
4. **禁止**跨不同 `phase`（`two_stage` 的 screen vs refine）、不同 `sampler`、
   或不同 `information_class`（blind vs informed）的胜率直接比较并给出"更强"
   的结论。前两者是预算/假设不同，后者是信息集不同——用完全信息的 `informed`
   赢过 `blind` 不构成"算法更好"的证据。`arena.js::teachT` 目前按选择分组但
   **未区分信息视野**，这是要补的口径。
5. **禁止**把 Wilson 区间当作"总不确定性"。它只覆盖**在既定对手模型下重复抽样
   的波动**，不含"对手真实手牌未知"与"对手模型本身错了"的不确定性。
   `teachT` 已有此提示（很好的先例），要求同样升级为强制字段与文案模板。
6. **禁止**给未校准的陪练档位贴 Elo（§5.4）。要贴就必须同时给 CI 与对手池。
   额外理由：**显示数字即锚定，而且几乎无法靠提示消除**（E23：即便明确告知锚定
   效应、甚至给金钱激励，被试仍校正不好；唯一部分有效的策略是"考虑反面"）。
   所以默认策略是**显示机制字符串而不是强度编号**。
7. **禁止**把 `unmatched`（人类所出不在参考枚举集内）计为失误。
8. **禁止**在 `timed_out == True` 的精确解上使用"精确"字样。
9. **禁止**把"最好的那一手"呈现为一个点。精确解只说明该局面下的排序；
   `docs/ARCHITECTURE.md` §7 与 E8 都指向同一个态度：引擎能判断好坏，
   但不知道"找到它有多难"。教学文案应区分"最优"与"可发现"。
10. **禁止**由前端硬编码统计口径。区间、p 值、FDR、样本下限一律后端算完下发；
    前端已有的 `wilsonCI` 与后端 `wilson_interval` 是同一公式的两份实现，
    应删除前端那份或明确标注"仅用于即时预览"。
11. **禁止**把弱化档位的行为当成"人类的典型失误"来讲。Maia 的实证是反过来的：
    限定深度/预算的引擎是人类着法的**最差**预测器（E15）。可以写"这一手比
    更高级的打法差"，**不得**写"这就是你这个水平的人会犯的错"。
12. **禁止**让复盘/教学路径运行在对局偏置配置上。KataGo 显式把
    `playoutDoublingAdvantage` 这类对局偏置设计成"不影响分析"（E19）；
    对应地，`sparring-1/2/3` 只能用于对局，参考标准必须是
    `exact` / 高预算 `mc` / `sparring-4`，且这条要在代码里用白名单强制。
13. **禁止**宣称"本解释能提升你的水平"。E38 的直接结论是解释
    "increased the chance that humans will accept the AI's recommendation,
    **regardless of its correctness**"，相对只显示置信度**没有**显著团队增益，
    且在 AI 出错时**降低**成绩。可以说"这是模型的实际计算依据与它的不确定度"，
    **不得**说"看懂它你就会变强"。要宣称教学效果，先做 §6.4 的前后测实验。
14. **禁止**把生成式文本理由当作模型的推理依据展示。Turpin 等人证明 CoT 解释
    "can systematically misrepresent the true reason"（E42）；本仓库的
    `guandan/ai/llm/` 产出的 `reasoning` 在构造上就是事后叙述，必须标
    `value_kind="posthoc_narrative"`、与 `terms` 分框、且禁止进入复盘的"原因"列。
15. **禁止**在忠实性上用"看起来合理"或"用户觉得有用"当验收。
    Jacovi & Goldberg 的准则 ①"Faithfulness evaluation should **not** involve
    human-judgement on the quality of interpretation"、②不应以用户任务表现评估
    忠实性（E39）。忠实性只能用 §3.2 第 7 条的敏感性/不变性测试，以及
    E43 的 erasure 式度量（SUFF/COMP/ALIGN）来验。
16. **禁止**省略不确定性。E34 表明省略不是中性的——读者会按**自己的假设**
    脑补不确定度，而且"may vary widely and fail to align with available
    evidence"，摘要式展示还会导致"incorrect inferences of determinism"；
    E33 则测出只有 **26–29%** 的人能察觉 AI 置信度失准。因此样本量、区间、
    对手模型假设、以及"这些数字成立的前提"必须**始终在场**，不能折叠进
    tooltip 或"详情"里。
17. **禁止**在 `n_evaluated < N_CRF` 时给出任何水平陈述；**禁止**在样本
    下限以下显示比率（显示"样本不足（n=11/30）"）；**禁止**出现"你没有任何
    失误"（0/100 的 95% 上界是 3%，E52）。
18. **禁止**在返回体里给综合分而不写清聚合方式。若要给，必须写明用了哪种均值、
    偏差方向（是否刻意放大失误，如 Lichess 的调和均值）、并同时给原始分布；
    禁止跨版本比较综合分（E47、E8）。**首选不给综合分。**

---

## 8. 优先级实现清单

顺序按"第一项单独就有用"排列。

| # | 任务 | 涉及文件 | 工作量 |
|---|---|---|---|
| **P0** | **诚实性修复 + 解释 schema 补字段 + 忠实性测试**：新增 `score_terms()` 并让 `score_candidate` 改为求和（数值不变，金标准仍过）；`blind_scorer`/`informed_scorer` 输出 `detail.terms`；修 `endgame_solver` 的 `win_rate` 误用（`value_kind="exact_ordinal"`）；`_serialize_candidate` 加 `ci95`/`value_kind`，`choice` 走同一序列化器，`metrics` 保留 `crn/two_stage/sampler/information_class/decision_rule`；`llm` 的 `reasoning` 标 `posthoc_narrative` 并与 `terms` 分框；**新增 `tests/test_explanation.py` 的敏感性/不变性测试**；`teachT` 改为"因果句在前、数字在后"+ 口径警告 | `guandan/ai/unified_scorer.py`、`guandan/ai/models/{blind_scorer,informed_scorer,endgame_solver}.py`、`guandan/ai/mc_decider.py`、`guandan/ui/web/arena_api.py`、`guandan/ui/web/static/arena.js`、**新** `tests/test_explanation.py` | **1 天** |
| **P1** | **对照面板「为什么不那样打」**：`metrics.py` 提升 `paired_bootstrap_ci`（`bench_decision_regret` 改为 import）；`mc_decider._eval` 累计配对 discordance `b/c` 并按 `phase` 拒绝配对；新 `guandan/ai/explain.py` 组装 exact-loss / paired-CI / 6 权重消融 / **因果句模板表**；无差别带与分档表进配置；新端点 + 面板（AI 信息独立面板）；**"我本来想出 X" 反向对照入口**（复用 `MonteCarloAgent.score_candidates`） | `guandan/eval/metrics.py`、`tools/bench_decision_regret.py`、`guandan/ai/mc_decider.py`、**新** `guandan/ai/explain.py`、`guandan/ui/web/arena_api.py`、`arena.js` | **1.5–2 天** |
| **P1** | **陪练档位 `sparring`**：§5.3 弱化算子 + 4 档 schema + 诚实标注 + **连贯性验收脚本**；注册与 UI 元数据同步 | **新** `guandan/ai/sparring.py`、`guandan/ai/registry.py`、`arena.js::MODEL_INFO`、`eval.js::MODEL_PARAMS`、`tools/bench_sparring_ladder.py`（新） | **1 天** |
| **P2** | **决策台账 + 复盘流 + "先自己做"**：`decision_ledger.py` + `api_play/api_pass` 钩子 + `/api/review/hand`（Tier A/B/C 参考、`reference_information_set` 字段、`exploit_candidate` 标记、置信下界排序、BH-FDR + BY 提示、四联聚合 + 损失分布、概念聚合（程度×频率）与样本下限、正向偏离列、neutral 归档、CRF 门槛）+ 复盘页（**先出牌再解锁参考**） | **新** `guandan/ai/decision_ledger.py`、`guandan/ui/web/app.py`、`guandan/ai/explain.py`、**新** `guandan/ui/web/templates/review.html` + `static/review.js` | **3 天** |
| **P2** | **校准与门槛入库**：跑 `tools/probe_crn_variance.py` 把关配对 CI（ARCHITECTURE §7.4）；估掼蛋自己的 **N_CRF**（§6.3）；档位间 round-robin 入 `data/eval_history.db`；把概念分类法与阈值表连同版本号入库（E46 的"事前锁定"） | `tools/probe_crn_variance.py`、`guandan/eval/{selfplay,elo,store}.py`、`guandan/eval/metrics.py` | **1 天** |
| **P3** | **教学有效性实验（若"教学意义"要作为结论）**：§6.4 的前后测设计；在有解释 / 只看置信度 / 无 AI 三组间比较跨局累计决策级 regret 与 `deviation_freq` | 新 `tools/teach_ablation.py` + 人工被试流程 | **≥3 天 + 被试** |

**验收方式**（沿用 ARCHITECTURE §7）：任何影响决策的改动都必须过
决策级 regret 配对基准（`tools/bench_decision_regret.py`）并入库；解释类改动
必须过 `tests/test_explanation.py` 的**敏感性 / 不变性**契约测试——即
①断言 `score_candidate(...) == sum(score_terms(...).values())`；
②改权重则 `terms` 必变、改无关字段则不变；
③断言 `endgame_solver` 不再写 `win_rate`；
④`flip_weights` 为空时返回空数组而非硬凑原因；
⑤`n_evaluated < N_CRF` 时水平字段仍为 null。

**为什么这个顺序**：P0 单独上线就已经有用——Arena 会第一次显示"是哪一项在起
作用"，并停止把一个可为负的序数值当胜率渲染；同时它修的是**最容易被学生当真**
的那部分输出。P1 的两项互相独立，可并行；P2 依赖 P1 的 `explain.py`；P3 依赖
P2 的台账，且**只有它才能支撑"最有教学意义"这一宣称**。

---

## 9. 明确**没有**证据支持的部分（标 `【推理】`）

1. `【推理】`**Stockfish 的 `push` 公式直接迁移到掼蛋仍然"弱得合理"**。
   该公式是为"根着法分数差以兵值(PawnValue)为尺度"设计的（E3）；掼蛋 MC 的
   `wr` 在 [0,1] 上，`spread` 的典型量级与 `α/β` 取值都需要实测标定，
   本次没有任何实验数据支持具体常数。
2. `【推理】`**四个档位的具体预算（16/64/128 样本、top-3/top-5）能形成单调
   强度阶梯**。这是设计意图，未做实验。E16 的 Maia-2 结果（分级模型"fail to
   cohere"，单调性仅 1%→27%）说明**不连贯是常态而非例外**，所以 P1 的
   `tools/bench_sparring_ladder.py` 连贯性验收是必需项，不是可选项。
3. `【有证据但受限】`**"瞄准 85% 准确率"的难度目标**。E20 是真实实验结论，但
   适用于简单二选一任务，作者明确说对人类的适用"most likely apply to
   perceptual learning"并拒绝推广到全部教育。掼蛋决策是多选、带信息不确定性，
   因此 0.85/0.60 只是起始标定，**必须原地测量后修正**。
   （此处由上一版的 `【推理】` 升级为"有证据但受限"。）
4. `【有证据但受限】`**失误分档阈值 0.01/0.02/0.05/0.10/0.20**。它们来自
   Chess.com Expected-Points 体系与 PioSolver 的"锅的 1%"容差（E28、E29），
   是**别的游戏、别的度量尺度**上标定的。本仓库的 `win_rate` 恰好也是期望得分
   （赢=1/输=0）所以量纲可比，但**"0.10 的期望得分差在掼蛋里等于失误"这一点
   没有验证**。必须先在一批已标注决策点上检查这些阈值分出的组是否真有系统性
   差异，才能写进 UI 文案。
5. `【推理】`**每概念 30 个已评估决策是足够的样本下限**。桥牌的先例是 100 个
   首攻（E10），但那是 13 墩、指标方差更小的场景；GTO Wizard 的护栏更松
   （<200 手仅 UI 标记，且无显著性检验，E44）。30 是就工程可用性做的折中，
   **未经功效计算**。
6. `【推理】`**6 权重逐一置零的消融能代表"决策原因"**。它只能说明"在该启发式
   打分器内部，去掉某项会改变偏好"；对 MC/ISMCTS，决策规则是胜率而非分数，
   因此它只解释内层策略。这是敏感性分析，**不是**因果归因（对照 E39：
   faithfulness 是分级概念，不是通过/不通过）。§4.3 的模板表把"项 → 原理句"
   做成映射，本身也是一个**未经教学效果验证**的设计选择。
7. `【推理】`**Tier B 高预算 MC 可作为"参考标准"**。它只是"预算高得多的同一个
   采样器"，与人类共享同一套对手假设（`RandomSampler`）。桥牌文献记录过同类
   架构的伪影，并明确承认"how often such mistakes actually show up in real
   play is **not clear**"（E49）；若该假设偏离真实对手行为，参考标准会系统性
   偏向某种打法，而复盘会把这种偏差记在人类头上。**未做任何验证。**
   缓解措施只能是 §6.2 的 `exploit_candidate` 标记，而它本身也依赖真实续局数据。
8. `【推理】`**概念标签的派生方式**（从 `score_terms` 与牌型特征自动标注
   "拆对子 / 留炸弹"等）在论文与工具中均未找到可复用方案。桥牌文献只有
   "bad card"这种原子级标注（E10），GTO Wizard 的概念粒度是位置/底池/街
   （E44），没有掼蛋式的概念分类法；这部分是纯自研。E36 只给出**约束**
   （解释必须跨状态泛化，不能是"某个状态记下来的形状"），没给方法。
9. `【推理】`**掼蛋的 N_CRF 数值**。E51 给出的是扑克（中位玩家 767 手）的测量，
   且明确"the answer is different for every player"、技能必须**相对**测量。
   掼蛋的 N_CRF 必须用本仓库自己的 selfplay 估，**在估出来之前不得使用任何
   具体数字**。
10. `【未取得证据】`**"人类风格弱化"优于"预算弱化"的直接实验对比**。
    这是本次调研**最确定的空缺**：20+ 次检索与 30+ 次抓取中，**没有任何实验**
    测量过"类人对手比随机/预算弱化更能提升人类水平"。Maia 系列、KataGo、
    AlphaStar、OpenFive 都只在"预测人类着法准确率 / 自对弈强度 / 连贯性"上
    评估。反过来，E15 用实证否定了"降深度就变像人"。因此本设计**不宣称**
    陪练档位有迁移学习效果，且明确把档位定位为"强度阶梯"而非"人类拟真"。
11. `【未取得证据】`**"解释能提升教学效果"**。非但没有正面证据，E38 反而给出
    了反向证据（解释提高接受度、与正确性无关；相对只显示置信度无显著团队增益；
    AI 出错时降低成绩），E57（预印本）提示解释深度错觉可能被放大。本设计的
    所有"教学"表述都限定为"这是模型的实际计算依据与不确定度"，
    **不含**"你会因此变强"。要宣称教学效果，必须做 §6.4 的前后测实验（P3）。
12. `【未取得证据】`**"完全信息求解器能给出不完全信息的误差界"**。本次检索
    确认**该结果不存在**（E50）——桥牌方向只有"DD 最优可能对不知情者错误、
    频率未知"这条定性结论（E49）。因此本设计**禁止**用"最多损失 X"包装精确解
    差距；§6.2 的双参照是工程折中，不是有界的近似。
13. `【未取得证据】`**HCI 关于游戏 AI 解释在掼蛋式不完全信息游戏上的用户实验**。
    本设计关于"用户会如何理解分项条形图、无差别带、置信区间"的所有判断均为
    设计直觉或**跨域**借用（E33/E34 是预测与可视化场景，E56 是医疗场景），
    无本域用户实验支撑。
14. `【未取得证据】`**DARPA XAI 计划的经验总结**。该回顾（Applied AI Letters
    2(4), 2021）的全文在所有可达路径（Wiley/ACM/Authorea）均被 Cloudflare/403
    拦截，只读到 Semantic Scholar 记录；检索片段中"several key takeaways were
    identified"与"a natural tension between learning performance and
    explainability"两句**未在页面上读到**，不得引用（E59）。同理未读到的还有
    ACBL 的 LDL 报告、PokerTracker 一手文档、以及 GTO+/Simple Postflop 的文档；
    而 "Explainable AI is not a good explanation" 一文**不存在**。
15. `【未取得证据】`**桥牌/扑克教学软件解释界面的完整设计**。本次拿到了
    Bridge Master 与 GIB 的官方说明（E31、E32）、GTO Wizard 与 PioSolver 的
    一手文档（E29、E30、E44），但 Bridge Baron / Jack 的解释约定、以及学术的
    桥牌打法解释文献均为 PDF 且抓取工具拒收，未读到。§4 的设计主要依据
    E26/E27（对比式与"概率不如因果"）、E30/E32（商业工具的实际做法）与
    E38（界面细节），**不是**从全部商业工具系统逆向得来的。
