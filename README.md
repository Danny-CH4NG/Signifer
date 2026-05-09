# Signifer

![Signifer demo](web/public/demo-1.png)

**Signifer** 是一套為城市交通應變設計的智慧決策支援系統。當突發事件發生時，它能快速整合路口地理資料與歷史調查資訊，透過 LLM Agent 自動生成多套交通策略，並在 SUMO 模擬器中驗證後，以互動式 3D 儀表板呈現結果。

**線上 Demo：** [signifer.vercel.app](https://signifer.vercel.app)

---

## 目錄

- [架構概覽](#架構概覽)
- [技術棧](#技術棧)
- [環境需求](#環境需求)
- [快速啟動](#快速啟動)
- [完整 Pipeline](#完整-pipeline)
- [目錄結構](#目錄結構)
- [設定與環境變數](#設定與環境變數)
- [貢獻指南](#貢獻指南)

---

## 架構概覽

```
OSM 地圖資料                路口調查 JSON
      │                          │
      └────────────┬─────────────┘
                   ▼
        ┌─────────────────────┐
        │  1. Build Intersection │  netconvert + patch → SUMO net.xml
        └──────────┬──────────┘
                   │
                   ▼
        ┌─────────────────────┐
        │  2. Agent Council    │  自然語言事故描述 → commands.json
        │  (LangGraph + LLM)   │  Incident Analyst → Route Optimizer
        └──────────┬──────────┘  → Simulated Execution
                   │
                   ▼
        ┌─────────────────────┐
        │  3. TraCI Executor   │  SUMO 模擬 × N 策略 → FCD 軌跡
        └──────────┬──────────┘
                   │
                   ▼
        ┌─────────────────────┐
        │  4. Web Dashboard    │  Mapbox 3D + deck.gl TripsLayer
        └─────────────────────┘
```

最小流程：`路口建模 → 事故描述 → Agent 決策 → SUMO 模擬 → JSON 轉檔 → 3D 視覺化`

---

## 技術棧

| 層次 | 技術 |
|------|------|
| 路網建模 | [SUMO](https://eclipse.dev/sumo/) / netconvert、OpenStreetMap |
| AI 決策 | [LangGraph](https://github.com/langchain-ai/langgraph)、LangChain、OpenAI API |
| 模擬執行 | SUMO TraCI、Docker |
| 座標轉換 | [pyproj](https://pyproj4.github.io/pyproj/) |
| 前端 | [Next.js](https://nextjs.org/)、[Mapbox GL JS](https://docs.mapbox.com/mapbox-gl-js/)、[deck.gl](https://deck.gl/) |

---

## 環境需求

| 元件 | 版本需求 | 說明 |
|------|----------|------|
| Docker Desktop | 最新穩定版 | 執行 SUMO 容器 |
| Python | 3.9+ | 執行 Agent 與轉檔腳本 |
| Node.js / npm | 18+ | 前端開發 |
| OpenAI API Key | — | LLM 策略生成 |
| Mapbox Public Token | — | 前端地圖渲染 |

**GUI 模式補充（選用）：**
- Windows：建議搭配 [VcXsrv](https://sourceforge.net/projects/vcxsrv/) 作為 X Server
- macOS：建議搭配 [XQuartz](https://www.xquartz.org/)

---

## 快速啟動

### 僅啟動前端 Demo（無需 Python / Docker）

```bash
cd web
cp .env.example .env.local   # Windows: copy .env.example .env.local
npm install
npm run dev
```

在 `web/.env.local` 填入 Mapbox token：

```env
NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN=pk.***
```

瀏覽 `http://localhost:3000`，可直接使用 `web/public/` 內的範例資料。

---

## 完整 Pipeline

### 準備環境

```bash
docker compose build
pip install -r requirements.txt

# 設定 API Key
export OPENAI_API_KEY="your-api-key"          # macOS / Linux
# $env:OPENAI_API_KEY="your-api-key"          # PowerShell
```

### 步驟 1 — 建立 SUMO 路口情境

從 `map.osm` 與路口調查 JSON 產生 `net.xml`、`rou.xml`、`sumocfg` 等模擬檔案：

```bash
docker compose run --rm sumo python3 /workspace/scripts/1_build_intersection/build_intersection.py \
  --input-json /workspace/input/intersection_data.sample.json \
  --osm-file /workspace/input/map.osm \
  --output-dir /workspace/shared_output/sample_intersection_simple
```

### 步驟 2 — 由事故描述產生策略

輸入自然語言描述，Agent 會生成 N 套候選策略並寫入 `commands.json`：

```bash
python scripts/2_agent_council/run_agent.py \
  --input "北側直行車道發生事故，該車道完全封閉無法通行" \
  --strategy 3 \
  --scenario-dir shared_output/sample_intersection_simple \
  --simulator docker
```

### 步驟 3 — 執行模擬並匯出視覺化 JSON

一次跑完全部策略並輸出前端所需的三個 JSON：

```bash
python scripts/3_traci_executor/generate_visualization_json.py \
  --commands-json shared_output/sample_intersection_simple/commands.json \
  --json-dir shared_output/sample_intersection_simple/json
```

輸出：
- `json/trips.json` — 車輛軌跡（TripsLayer）
- `json/lanes.json` — 車道中心線
- `json/signals.json` — 號誌時相

### 步驟 4 — 啟動前端

將模擬結果複製到前端靜態目錄：

```bash
cp shared_output/sample_intersection_simple/json/* web/public/
cd web && npm run dev
```

瀏覽 `http://localhost:3000` 查看 3D 策略回放。

> **提示：** PowerShell 用戶請將反斜線 `\` 換成反引號 `` ` ``，`cp` 換成 `Copy-Item`。

---

## 目錄結構

```
Signifer/
├── input/
│   ├── map.osm                          # OSM 地圖資料
│   └── intersection_data.sample.json    # 路口調查 JSON（範例）
│
├── scripts/
│   ├── 1_build_intersection/            # OSM → SUMO 路網建模
│   ├── 2_agent_council/                 # LangGraph Agent 事故解析與策略生成
│   ├── 3_traci_executor/                # TraCI 模擬執行與 JSON 匯出
│   └── common/                          # 共用工具（座標轉換等）
│
├── shared_output/
│   └── sample_intersection_simple/      # 範例情境輸出（net.xml、commands.json 等）
│
├── web/                                 # Next.js 前端
│   ├── public/                          # 靜態資料（trips.json、lanes.json 等）
│   └── src/                             # 頁面元件與 HUD
│
├── Dockerfile                           # SUMO 容器映像
├── docker-compose.yml
└── requirements.txt                     # Python 依賴
```

詳細說明請參考各子目錄的 README：
- [`scripts/1_build_intersection/README.md`](scripts/1_build_intersection/README.md)
- [`scripts/2_agent_council/README.md`](scripts/2_agent_council/README.md)
- [`scripts/3_traci_executor/README.md`](scripts/3_traci_executor/README.md)
- [`web/README.md`](web/README.md)

---

## 設定與環境變數

### Python 端

| 變數 | 說明 |
|------|------|
| `OPENAI_API_KEY` | OpenAI API 金鑰，Agent Council 必須 |

### 前端（`web/.env.local`）

| 變數 | 預設值 | 說明 |
|------|--------|------|
| `NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN` | — | Mapbox public token（必填） |
| `NEXT_PUBLIC_TRIPS_URL` | `/trips.json` | 軌跡資料路徑 |
| `NEXT_PUBLIC_TRIPS_MAX_VEHICLES` | — | 每策略最多顯示車輛數（建議 40–80） |
| `NEXT_PUBLIC_LANES_URL` | `/lanes.json` | 車道中心線資料路徑 |

範例設定見 [`web/.env.example`](web/.env.example)。

---

## 貢獻指南

歡迎提交 Issue 回報問題或 Pull Request 貢獻功能。

1. Fork 本專案並建立功能分支（`git checkout -b feature/your-feature`）
2. 提交變更並附上清楚的 commit message
3. 發起 Pull Request，說明更動目的與測試方式

若有重大架構變更，建議先開 Issue 討論再實作。
