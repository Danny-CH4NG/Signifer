# CLI Agent Council

此工具會把自然語言事故描述轉成可驗證的 `commands.json`，供下一階段 TraCI 即時執行器使用。

目前流程包含 3 個 LangGraph node：

- `Incident Analyst`
  - 解析事故位置、方向、車道、嚴重度與封閉條件
- `Route Optimizer`
  - 依 `--strategy N` 產生 Top-N 策略候選
- `Simulated Execution`
  - 對候選策略做 lane/net 驗證，並跑一次 headless SUMO 健康檢查

## 依賴

先安裝 Python 套件：

```powershell
pip install -r requirements.txt
```

設定 OpenAI API Key：

```powershell
$env:OPENAI_API_KEY="your-api-key"
```
## CLI

範例：

```powershell
python scripts/2_agent_council/run_agent.py `
  --input "西側西往東中間直行車道發生事故，該車道完全無法通行" `
  --strategy 3 `
  --scenario-dir shared_output/sample_intersection_simple `
  --simulator docker
```

主要參數：

- `--input`
  - 自然語言事故描述
- `--strategy`
  - 要生成幾組候選策略
- `--scenario-dir`
  - 已建好的 SUMO 情境目錄，內含 `.sumocfg` 與 `.net.xml`
- `--output-json`
  - 輸出的 `commands.json` 路徑，預設寫到 `<scenario-dir>/commands.json`
- `--model`
  - OpenAI model 名稱，預設 `gpt-5.4-mini`
- `--sumocfg`
  - 若目錄內有多個 `.sumocfg`，可明確指定檔名
- `--junction-id`
  - 若 `net.xml` 內有多組 `tlLogic`，可明確指定目標 junction / `tlLogic` id
- `--simulator`
  - `auto`、`local`、`docker`、`skip`

## 輸出

`commands.json` 主要包含：

- `meta`
- `incident`
- `affected_lanes`
- `strategies`
- `simulation_check`
- `validation`

其中 `affected_lanes` 會帶出：

- `approach_id`
- `edge_id`
- `lane_index`
- `lane_id`
- `lane_position`
- `movement`

補充規則：

- 若事故描述被解析為 `middle` 車道，系統會固定輸出單一中線車道，不再把 `lane_count > 1` 展開成多條 lane
- `strategies[].reroute_actions` 會盡量補齊 `target_edge_id`、`target_lane_index`、`selection_share`、`force_change`、`fallback_mode`
- `strategies[].signal_adjustments` 可帶 `secondary_phase_name` 與 `secondary_delta_seconds`，讓下游更容易做成有明顯差異的策略組合

## AC-1 驗證

工具會解析 `scenario-dir` 中實際使用的 `*.net.xml`，驗證：

- `lane_id` 是否存在
- `edge_id` / `lane_index` 是否與 `lane_id` 一致

若驗證或模擬失敗，流程會嘗試切換下一組策略；若全部策略都失敗，仍會輸出最後一次結果，並在 `simulation_check` 與 `validation` 中標示失敗原因。

## 備註

- 第一版的 `Route Optimizer` 先輸出 reroute 建議與號誌調整建議，不直接改寫 `rou.xml`
- 後續可接 TraCI 腳本，讀取 `commands.json` 後即時對 SUMO 生效
