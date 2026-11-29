# 服务接口

`GET /api/plan?capacity=16` 返回默认快照下的完整方案。`POST /api/plan` 支持提交本地记录，`packet` 内仅含 `observations` 和 `outcomes` 列表。

`GET /api/summary` 返回简读版，含各线路 `return_windows` 的定窗半径、证实覆盖和验收结论。`GET /api/decisions/<case_id>` 回读对应测量与标准化特征。`GET /api/compare?capacity=16&against=0` 显示两档额度的逐单状态变更。

方案与登记证据中的 `return_windows` 给出逐线路窗口：校准段定出的半径（`own_radius` 为线路自有窗，缺省时沿用 `shared_radius`）、回放样本与已回空数、证实覆盖和验收原因；`accepted_lines` 以外的线路候选一律转人工。

以下模块证据可通过 `/api/modules/` 下的相同名称访问。

- `pallet_custody`
- `route_age`
- `return_survival`
- `censored_replay`
- `lane_population`
- `retrieval_slots`

`GET /api/decisions.csv` 导出本次候选。`POST /api/releases` 接受规划请求的原参数及 `expected_generation`、`run_id`。重试同一个运行标识返回原版本，试图用过期版本登记其他方案返回 409。
