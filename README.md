# 印程（inkrun）

假脱机作业队列 · 机头独占开打 · 卡纸/取消/重排队命运控制台。

- 前端 http://127.0.0.1:9000
- API http://127.0.0.1:14000

```bash
docker compose up -d --build
```

## 剔除收口（排队笔的两档）

排队笔可在「假脱机列」旁按两档之一剔除，两档互斥、绝不串档：

- **消失档** `queue_erase_drop/`：作业行整行删除。开打手取不到、暂存过滤为空。
- **暂存档** `queue_erase_park/`：作业行搬进暂存匣。可同号召回，召回后仍回
  可开打集合并保留原号；召回前不占机头。

两档不能同时当真；改口时对调（drop ⇄ park 互换）。永远只消失不算交付。
剔除未确认（事务未提交）时杀会话，列上退回剔除前，游离档在下次启动回收。

两档目录默认落在仓库根，可用 `INKRUN_ERASE_DROP` / `INKRUN_ERASE_PARK` 覆盖。

```bash
# 夹具（需把已装 fastapi/httpx 的路径放进 PYTHONPATH）
PYTHONPATH=/path/to/deps ./fixtures/run_all.sh
```

