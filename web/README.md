# SIGNIFER Web (Next.js)

數位分身 HUD 前端：Mapbox **Standard** 深色 3D 底圖 + `@deck.gl/mapbox` 的 **MapboxOverlay**，疊加 **TripsLayer**（車流動畫、尾跡光暈）、**PathLayer**（完整軌跡，可關閉），以及選用的車道中心線（虛線，`@deck.gl/extensions` 的 **PathStyleExtension**）。

## 需求

- Node.js 與 npm（與專案 lockfile 一致建議使用 npm）

## 環境變數

1. 複製範例檔：

   ```bash
   cp .env.example .env.local
   ```

2. 在 [Mapbox Access Tokens](https://account.mapbox.com/access-tokens/) 建立 **public token**，寫入 `.env.local`：

   ```bash
   NEXT_PUBLIC_MAPBOX_ACCESS_TOKEN=pk.***
   ```

3. （選用）軌跡資料與顯示數量，見 `.env.example`：

   - `NEXT_PUBLIC_TRIPS_URL`：預設 `/trips.json`（`public/` 下）。
   - `NEXT_PUBLIC_TRIPS_MAX_VEHICLES`：每策略最多顯示幾台車；大檔建議設 `40`～`80` 以降低 GPU／記憶體壓力。
   - `NEXT_PUBLIC_LANES_URL`：車道中心線 JSON（預設 `/lanes.json`）；檔案不存在時僅不顯示車道線，不影響軌跡。

未設定 token 時，首頁地圖區會顯示提示文字（其餘 HUD 仍會顯示）。

## 本機開發

```bash
npm install
npm run dev
```

瀏覽 [http://localhost:3000](http://localhost:3000)。

## 指令

| 指令 | 說明 |
|------|------|
| `npm run dev` | 開發伺服器 |
| `npm run build` | 正式建置 |
| `npm run start` | 啟動正式建置結果 |
| `npm run lint` | ESLint |

## 技術備註

- 地圖與 Deck.gl 僅在瀏覽器端載入：`HomeView` 以 `next/dynamic`（`ssr: false`）載入 `MapScene`。
- 軌跡資料：`public/trips.json`（由 `scripts/3_traci_executor/export_trips_json.py` 產生），欄位含 `path`（lng/lat）與 `timestamps`（秒）。
- 車道「間格線」：**非**前端自動產生；由 Python 從 `net.xml` 匯出 `lanes.json`（與 `trips.json` 同一投影）。可單獨執行 `export_lanes_json.py`，或在合併 FCD 時加上 `export_trips_json.py --lanes-output web/public/lanes.json` 一次產出軌跡與車道檔。
- 底圖樣式：`mapbox://styles/mapbox/standard`，並在 `onLoad` 將 `basemap.lightPreset` 設為 `night`（不支援時會略過）。
- 設計稿參考：上層目錄 `design/DESIGN.md`、`design/code.html`。

## Learn More

- [Next.js Documentation](https://nextjs.org/docs)
- [Mapbox GL JS](https://docs.mapbox.com/mapbox-gl-js/)
- [deck.gl MapboxOverlay](https://deck.gl/docs/api-reference/mapbox/mapbox-overlay)
