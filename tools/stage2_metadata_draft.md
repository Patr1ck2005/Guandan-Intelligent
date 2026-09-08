# Stage 2 前端元数据补丁草案（应用阶段 2 时合并）

> 说明：此文件是应用清单，不是运行代码。真正编辑在阶段 2 落地时进行。

## 1. `guandan/ui/web/static/arena.js` — MODEL_INFO

### mc 条目（第 162-185 行附近）

```js
  mc: {
    name: 'MC 蒙特卡洛',
    desc: 'CRN 公共随机数：所有候选用同一组确定性采样做配对胜率比较，支持两阶段评审。',
    flow: `1. 候选生成（由enumerator控制）
2. 构建一次确定性采样池（CRN）：num_samples 组对手手牌
3. 每个候选拿同一池逐组模拟，胜率 = wins / sims
   · two_stage=true：先用 1/4 池粗筛全部候选，top refine_top_k 进全池精评
4. 胜率排序 → 投票选最优（配对比较显著降低排序噪声）
5. 超时保护：time_limit_ms`,
    params: [
      {key:'num_samples', label:'采样次数', type:'int', dflt:128, step:16},
      {key:'time_limit_ms', label:'超时限制(ms)', type:'int', dflt:10000, step:1000},
      {key:'sampler', label:'采样器', type:'select', dflt:'random', opts:{random:'Random 纯随机',constrained:'Constrained 约束'}},
      {key:'inner', label:'内层模型', type:'ref', dflt:'informed', refs:['blind','informed','round','exact']},
      {key:'enumerator', label:'候选枚举', type:'ref', dflt:'full', refs:['full','top_n','memory']},
      {key:'crn_enabled', label:'公共随机数CRN', type:'select', dflt:true, opts:{true:'开',false:'关'}},
      {key:'two_stage', label:'两阶段评审', type:'select', dflt:false, opts:{true:'开',false:'关'}},
      {key:'refine_top_k', label:'精评候选数', type:'int', dflt:8, step:1},
    ]
  },
```

### ismcts 条目（第 186-204 行附近）

```js
  ismcts: {
    name: 'IS-MCTS 树搜索',
    desc: '标准 IS-MCTS：每次迭代一次确定性采样，多层 UCB 树；对手节点按对手视角选择。',
    flow: `1. 枚举根候选（branching_limit 截断宽度，保留过牌）
2. 循环 max_iterations 次（或超时）：
   a. 采样一次对手手牌（determinization，本迭代全程共用）
   b. 选择(Select): 按 UCB 下行；对手队伍节点取 (1-胜率) 最大化
      （即最大化对手自己的胜率），且只走当前确定性牌局中合法的动作
   c. 扩展(Expand): 在叶子惰性生成合法候选加入树（树随迭代加深）
   d. 模拟(Simulate): 内层模型 playout（rollout_depth>0 时截断+启发式估值）
   e. 回传(Backpropagate): 更新路径 wins/visits
3. 选访问次数最多的根候选（robust child）`,
    params: [
      {key:'max_iterations', label:'最大迭代', type:'int', dflt:500, step:50},
      {key:'time_limit_ms', label:'超时限制(ms)', type:'int', dflt:10000, step:1000},
      {key:'ucb_c', label:'UCB探索常数', type:'float', dflt:1.4, step:0.1},
      {key:'branching_limit', label:'节点宽度上限', type:'int', dflt:8, step:1},
      {key:'rollout_depth', label:'Rollout截断(0=到底)', type:'int', dflt:0, step:1},
      {key:'sampler', label:'采样器', type:'select', dflt:'random', opts:{random:'Random 纯随机',constrained:'Constrained 约束'}},
      {key:'inner', label:'内层模型', type:'ref', dflt:'informed', refs:['blind','informed','round','exact']},
      {key:'enumerator', label:'候选枚举', type:'ref', dflt:'full', refs:['full','top_n','memory']},
    ]
  },
```

## 2. `guandan/ui/web/static/eval.js` — MODEL_PARAMS

```js
  mc: [
    { key: 'num_samples', label: '样本', dflt: 8 },
    { key: 'time_limit_ms', label: '时限ms', dflt: 500 },
    { key: 'inner', label: '内层', dflt: 'blind', opts: ['blind', 'informed', 'round', 'exact'] },
    { key: 'enumerator', label: '枚举', dflt: 'top_n', opts: ['full', 'top_n', 'memory'] },
    { key: 'crn_enabled', label: 'CRN', dflt: true, opts: [true, false] },
    { key: 'two_stage', label: '两阶段', dflt: false, opts: [true, false] },
  ],
  ismcts: [
    { key: 'max_iterations', label: '迭代', dflt: 80 },
    { key: 'time_limit_ms', label: '时限ms', dflt: 300 },
    { key: 'inner', label: '内层', dflt: 'blind', opts: ['blind', 'informed', 'round', 'exact'] },
    { key: 'enumerator', label: '枚举', dflt: 'full', opts: ['full', 'top_n', 'memory'] },
    { key: 'branching_limit', label: '宽度', dflt: 8 },
    { key: 'rollout_depth', label: '截断', dflt: 0 },
  ],
```

## 3. `guandan/ai/registry.py`（后端 schema，加法）

```python
_builder.param(_mc, "crn_enabled", "select", True, label="公共随机数CRN",
               options={True: "开", False: "关"})
_builder.param(_mc, "two_stage", "select", False, label="两阶段评审",
               options={True: "开", False: "关"})
_builder.param(_mc, "refine_top_k", "int", 8, label="精评候选数")

_builder.param(_ism, "branching_limit", "int", 8, label="节点宽度上限")
_builder.param(_ism, "rollout_depth", "int", 0, label="Rollout截断(0=到底)")
```

并更新 `_ism` 的 description 为新算法描述；`create_agent_for_player` 的
ismcts 分支传 `branching_limit` / `rollout_depth`，mc 分支传
`crn_enabled` / `two_stage` / `refine_top_k`。
