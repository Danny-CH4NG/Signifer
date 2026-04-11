# Signifer

![Signifer demo](web/public/demo-1.png)

Signifer 是一套為城市交通應變設計的智慧決策支援系統。它的核心精神在於：突發事件發生時，快速匯集專家經驗與歷史資訊，進行多套交通策略生成協助決策。

**線上 Demo：** [signifer.vercel.app](https://signifer.vercel.app)

## 核心功能

- 從 OSM 與路口調查資料建立可模擬的 SUMO 路口情境
- 把自然語言事故描述轉成可執行的 `commands.json`
- 以 SUMO / TraCI 跑出多組策略模擬結果
- 在 3D Web 儀表板回放策略模擬結果

## 最小流程

`路口建模 -> 事故描述 -> Agent 決策 -> SUMO 模擬 -> JSON 轉檔 -> 3D 視覺化`

## 快速啟動

### 1. 啟動前端 Demo

需求：

- Node.js / npm
- Mapbox public token

```powershell
cd web
copy .env.example .env.local
npm install
npm run dev
```

在 `web/.env.local` 填入：

```env
NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN=pk.***
```

瀏覽 `http://localhost:3000`。

### 2. 跑完整 MVP 流程

需求：

- Docker Desktop
- Python
- OpenAI API Key
- Windows 使用 `sumo-gui` 時建議搭配 [VcXsrv](https://sourceforge.net/projects/vcxsrv/)
- macOS 使用 `sumo-gui` 時建議搭配 [XQuartz](https://www.xquartz.org/)

先建置 SUMO 容器：

```powershell
docker compose build
pip install -r requirements.txt
$env:OPENAI_API_KEY="your-api-key"
```

1. 建立 SUMO 路口情境：

```powershell
docker compose run --rm sumo python3 /workspace/scripts/1_build_intersection/build_intersection.py `
  --input-json /workspace/input/intersection_data.sample.json `
  --osm-file /workspace/input/map.osm `
  --output-dir /workspace/shared_output/sample_intersection_simple
```

這一步會從 `map.osm` 與路口調查 JSON 產生 `net.xml`、`rou.xml`、`sumocfg` 等模擬檔案。

2. 由事故描述產生策略：

```powershell
python scripts/2_agent_council/run_agent.py `
  --input "北側直行車道發生事故，該車道完全封閉無法通行" `
  --strategy 3 `
  --scenario-dir shared_output/sample_intersection_simple `
  --simulator docker
```

3. 執行模擬並輸出前端 JSON：

```powershell
python scripts/3_traci_executor/generate_visualization_json.py `
  --commands-json shared_output/sample_intersection_simple/commands.json `
  --json-dir shared_output/sample_intersection_simple/json
```

4. 將產生的 `json/` 檔案複製到 `web/public/`，再啟動前端：

```powershell
Copy-Item shared_output/sample_intersection_simple/json/* web/public/
cd web
npm run dev
```

## 主要目錄

- `scripts/1_build_intersection`：由 OSM 與調查資料產生 SUMO 路口情境
- `scripts/2_agent_council`：事故解析與多策略生成
- `scripts/3_traci_executor`：TraCI 執行器與 JSON 匯出
- `shared_output/sample_intersection_simple`：範例情境與輸出
- `web`：3D 視覺化前端

## 補充

- `scripts/1_build_intersection` 是整個流程的前置步驟，負責把真實地理錨點收斂成可執行的單一路口情境
- Agent 目前會輸出多組策略候選，供後續模擬對比
- 前端以靜態 JSON 載入資料，聚焦在 MVP 展示與可視化驗證
- 詳細操作可分別參考 `scripts/1_build_intersection/README.md`、`scripts/2_agent_council/README.md` 與 `scripts/3_traci_executor/README.md`