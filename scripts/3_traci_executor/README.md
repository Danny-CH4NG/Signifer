# SUMO TraCI Scenario Executor

此工具會讀取 `commands.json`，挑選一個 strategy，透過 TraCI 啟動 SUMO，套用 lane closure、號誌調整與分級 reroute，最後輸出 `fcd-output.xml`。

這一版的 MVP 支援：

- 讀取 `commands.json`
- 選擇單一 strategy 執行
- 套用 `lane_closures`
- 套用 `signal_adjustments`
- 套用分級 `reroute_actions`
- 匯出依 strategy id 命名的 FCD 軌跡檔

這一版暫不支援：

- 一次命令自動批次跑完全部 strategies

## 基本用法

```powershell
python scripts/3_traci_executor/run_strategy.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --strategy-id strategy_1_balanced_diversion
```

若本機 Python 沒有 `traci`，腳本會自動改用 `docker compose run --rm sumo ...` 在容器內執行。

## GUI 動畫

```powershell
python scripts/3_traci_executor/run_strategy.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --strategy-id strategy_3_signal_buffer `
  --gui
```

## 三個 strategy 分別執行

```powershell
python scripts/3_traci_executor/run_strategy.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --strategy-id strategy_1_balanced_diversion

python scripts/3_traci_executor/run_strategy.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --strategy-id strategy_2_aggressive_diversion

python scripts/3_traci_executor/run_strategy.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --strategy-id strategy_3_signal_buffer
```

預設會輸出：

- `shared_output/sample_intersection_simple/fcd-strategy_1_balanced_diversion.xml`
- `shared_output/sample_intersection_simple/fcd-strategy_2_aggressive_diversion.xml`
- `shared_output/sample_intersection_simple/fcd-strategy_3_signal_buffer.xml`

## 主要參數

- `--commands-json`
  - `commands.json` 路徑
- `--strategy-id`
  - 要執行的 strategy id；若未提供，會使用 `simulation_check.selected_strategy_id`
- `--gui`
  - 使用 `sumo-gui`
- `--output-dir`
  - 自訂 FCD 輸出目錄
- `--fcd-output`
  - 自訂單一 FCD 輸出檔名
- `--begin`
  - 覆蓋模擬開始時間
- `--end`
  - 覆蓋模擬結束時間

## FCD 轉 deck.gl TripsLayer（`trips.json`）

將 `commands.json` 內列出的所有 strategy 對應之 FCD（預設檔名 `fcd-<strategy_id>.xml`）合併為一份 JSON，供 [TripsLayer](https://deck.gl/docs/api-reference/geo-layers/trips-layer) 使用：每筆含 `strategyId`、`vehicleId`、`path`（`[lng, lat]` 折線）、`timestamps`（秒，與模擬 `timestep` 一致）。

座標轉換使用 `net.xml` 的 `<location>`（`netOffset` / `projParameter`），經 `pyproj` 轉成 WGS84（`EPSG:4326`）。模組位於 [`scripts/common/sumo_projection.py`](../common/sumo_projection.py)。

```powershell
python scripts/3_traci_executor/export_trips_json.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --output shared_output/sample_intersection_simple/trips.json
```

- 若某 strategy 的 FCD 路徑非預設，可重複使用 `--strategy-fcd <STRATEGY_ID> <PATH>` 覆寫。
- 預設會抽樣最多 5000 個 FCD 點，計算車輛 `(x,y)` 與 `net.xml` 中該 `lane` 中心線折線的平面距離（公尺）；`validation.maxOffsetMeters` 應遠小於 `--max-lane-offset-m`（預設 2.5）。若超過門檻，程式以 exit code `2` 結束，並在 JSON 的 `validation.violations` 列出前 50 筆。
- 僅需轉檔、略過抽檢時：`--no-validation`。

### `trips.json` 結構摘要

| 欄位 | 說明 |
|------|------|
| `meta.crs` | 固定為 `EPSG:4326` |
| `meta.timeUnit` | `seconds` |
| `meta.netFile` / `meta.fcdSources` | 使用的網路與各 strategy 的 FCD 路徑 |
| `trips[].path` | `[[lng, lat], ...]` |
| `trips[].timestamps` | 與 `path` 等長的模擬時間（秒） |
| `validation` | （除非 `--no-validation`）抽樣車道中心線誤差檢查結果 |

**依賴**：需安裝 `pyproj`（見專案根目錄 [`requirements.txt`](../../requirements.txt)）。

## Lane Closure 實作方式

目前 `full_lane` 會採用「保留 lane 供 SUMO 載入，但在執行期硬擋」的做法：

- 先把封閉 lane 的最高速度降到 `0.1 m/s`
- 每個 simulation step 持續監控封閉 lane
- 車若仍停留在封閉 lane 且接近路口，會被強制 `setSpeed(0)` 卡在停止線前

這樣可以避免 `departLane` 直接失效造成 SUMO 報錯，同時讓封閉 lane 在接近路口前真正不可穿越。

## Signal 與 Reroute 實作方式

- `extend_green`
  - 直接拉長對應 through / left phase
- `rebalance_split`
  - 縮短事故方向 through phase，並拉長垂直方向 through phase
- `hold_red`
  - 增加 `all_red`，同時壓縮事故方向放行
- `detour_hint`
  - 對較少比例的受影響車輛做強制換道與替代出口導引
- `reroute_flow`
  - 對高比例的受影響車輛做強制換道、替代出口導流與失敗 fallback
- `warn_only`
  - 不做 route 修改，只保留 lane closure 與號誌差異

## 注意事項

- `commands.json` 若帶有 `target_lane_index`、`selection_share`、`force_change`、`fallback_mode`，執行器會直接使用這些控制參數
- 簡化路口的 reroute 仍屬「可見差異優先」策略，但現在會優先只處理受影響 lane 上的車，不再把整條 edge 的所有車一起誤導
