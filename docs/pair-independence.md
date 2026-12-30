# OpenDD 环岛候选样本独立性审计（AI 辅助学习项目）

在已有 rdb5 同一地点的 30 段录像上，从已有冻结阈值和原 SQLite 重新生成 88 个候选配对。这里仅比较五折划分的独立性，不训练模型、不计算模型准确率，也不能据此证明跨地点泛化。7 个原规则待复核样本并不是事故真值。

| 划分方式 | 各折配对数 | 验证对中至少一辆车也在其他折 | 跨折车辆身份数 | 跨折录像段数 |
|---|---|---:|---:|---:|
| 固定种子随机逐对划分 | 18/18/18/17/17 | 34/88 | 23 | 15 |
| 按录像内共享车辆建立连通分组 | 18/18/18/17/17 | 0/88 | 0 | 16 |
| 按整段录像分组 | 18/18/18/17/17 | 0/88 | 0 | 0 |

车辆连通分组共 65 组，最大 5 对。随机种子 0–19 的暴露配对数为 28–36；该范围不是统计置信区间。若 A–B、B–C、C–D 三个配对共享车辆，首尾虽然没有共同车辆，也必须划入同一连通分组。同录像内车辆身份不能跨录像等同。分组按大小负载均衡，不读取待复核标签。保留独立 SQL 校验和故障注入；Python 3.12 与 3.13 不同读取顺序的本机复算一致。

## 复现

从仓库根目录使用 Python 3.10+，标准库即可：

```powershell
python -IB -X utf8 tools/audit_pairs.py --test
```

该测试使用完全合成的三段连续连接反例、不同录像身份、排列变化、故障注入、重复键与自配对，不需要数据集。若已经从官方途径取得有权使用的 OpenDD v3 数据，按原项目规则将 rdb5 SQLite 放在 `data/holdout/rdb5/trajectories_rdb5_v3.sqlite`，保留本仓库的 `mine.py`、`zones.json` 与 `speed_evaluation.json`，可本机重跑：

```powershell
python -IB -X utf8 tools/audit_pairs.py --repo .
python -IB -X utf8 tools/audit_pairs.py --repo . --reverse
```

脚本的逐行审计输出只供授权环境本地复核，不在此分发。没有发布原 SQLite、航拍图、轨迹、车辆逐条身份或时间记录。

数据来源：Breuer, A., Termöhlen, J.-A., Homoceanu, S. & Fingscheidt, T. (2020), *openDD: A Large-Scale Roundabout Drone Dataset*, IEEE ITSC。使用数据应遵守数据提供方对应许可。
