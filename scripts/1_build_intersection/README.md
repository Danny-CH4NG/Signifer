# Build Intersection

這個資料夾現在採用單一路徑：

`map.osm -> netconvert plain/net -> 依 intersection_data.sample.json patch -> 輸出最終 SUMO net.xml`

目標是不打開 NetEdit，也能把人工調查的車道數、禁制轉向、號誌秒數直接落到 SUMO 路網。

## 檔案

- `build_intersection.py`
  - 唯一 CLI 入口，串接 OSM 匯出、patch、route/sumocfg 生成與驗證
- `intersection_schema.py`
  - JSON schema 與一致性檢查
- `intersection_to_xml.py`
  - route / sumocfg 與 phase state 輔助函式
- `osm_patch_pipeline.py`
  - OSM base net 匯出、edge patch、最終 net.xml 的 connection / tlLogic / projection 驗證

## 目前 sample 的定位

目前範例對齊的是：

- `input/map.osm`
- 目標座標：`25.048028, 121.577782`
- 目標 SUMO junction / tlLogic：`660877857`

目前 `intersection_data.sample.json` 已改為 **`collapsed_single_intersection`** 模式：

- `map.osm` 只負責提供真實地理錨點與投影
- 最終輸出的 SUMO 路網會收斂成單一四向十字路口
- 適合「先把模擬跑起來」的需求

## Workflow

1. 準備 `map.osm`
2. 準備路口調查 JSON
3. 執行 `build_intersection.py`
4. 腳本會：
   - 用 `netconvert` 從 `map.osm` 產生 base net 與 plain XML
   - 若 `metadata.network_model = "collapsed_single_intersection"`，則會在 OSM 錨點上生成簡化單一路口
   - 否則會用 JSON patch OSM 衍生的 lane 數、signalized connections、`tlLogic`
   - 生成 `rou.xml` 與 `sumocfg`
   - 驗證 `projParameter`、`tlLogic`、connection 數與 WGS84 中心誤差

## JSON 規格

主結構：

```json
{
  "intersection": {},
  "approaches": [],
  "connections": [],
  "signal_plan": {},
  "traffic_demand": {},
  "metadata": {}
}
```

### `intersection`

必要欄位：

- `id`
- `name`
- `center.x`
- `center.y`
- `center.lat`
- `center.lon`
- `osm.traffic_signal_node_id`
- `osm.junction_id`
- `projection_check.center_lat`
- `projection_check.center_lon`

重要欄位：

- `projection_check.expected_proj_contains`
  - 例如 `["+proj=utm", "+zone=51", "+datum=WGS84"]`
- `projection_check.max_center_error_m`
  - 允許 target junction 與調查中心的最大誤差
- `program_id`
- `offset`

### `approaches`

每個 approach 現在代表一個可被 JSON 命名的 arm，可以是：

- `incoming-only`
- `outgoing-only`
- 或同時有進出

必要欄位：

- `id`
- `point.x`
- `point.y`
- `entry_lanes`
- `exit_lanes`
- `osm_refs.incoming_edge_ids`
- `osm_refs.outgoing_edge_ids`

規則：

- 至少要有一邊存在，不能同時沒有 `entry_lanes` 與 `exit_lanes`
- 若有 `entry_lanes`，就必須提供 `incoming_edge_ids`
- 若有 `exit_lanes`，就必須提供 `outgoing_edge_ids`

`entry_lanes[]` 支援：

- `movements`
- `lane_role`
- `disallow_movements`

### `connections`

每筆 connection 描述一條 lane-to-lane movement。

必要欄位：

- `from`
- `from_lane`
- `to`
- `to_lane`
- `movement`
- `signal_group`

建議欄位：

- `enabled`
  - `false` 代表既有 OSM 轉向要在最終 net 內移除
- `from_edge_id`
- `to_edge_id`

### `signal_plan`

規則：

- `cycle_length` 若提供，會檢查是否等於 phase duration 總和
- phase state 由 `signal_group` 展開
- 未列出的 group 自動補 `r`

### `traffic_demand`

規則：

- `flow` 必須對應到一條 `enabled=true` 的 connection
- route 會使用 source approach 的 primary incoming edge 與 destination approach 的 primary outgoing edge

## 執行方式

範例輸入：

- `input/intersection_data.sample.json`
- `input/map.osm`

目前 sample 使用：

- `metadata.network_model = "collapsed_single_intersection"`

執行：

```powershell
docker compose run --rm sumo python3 /workspace/scripts/1_build_intersection/build_intersection.py `
  --input-json /workspace/input/intersection_data.sample.json `
  --osm-file /workspace/input/map.osm `
  --output-dir /workspace/shared_output/sample_intersection_simple
```

會產生：

- `songshan_songlong_simple.base_from_osm.net.xml`
- `songshan_songlong_simple.edg.xml`
- `songshan_songlong_simple.con.xml`
- `songshan_songlong_simple.tll.xml`
- `songshan_songlong_simple.rou.xml`
- `songshan_songlong_simple.sumocfg`
- `songshan_songlong_simple.net.xml`
- `plain_osm_patch/source.*`

## 驗證

腳本完成後會直接輸出：

- `projParameter` 檢查結果
- 受控 signalized connection 數
- `(0,0)` 對應的 WGS84 經緯度
- target junction 對應的 WGS84 經緯度
- target junction 與 JSON 中心座標的誤差

目前簡化版 sample 實測結果：

- `projParameter` 包含 `+proj=utm +zone=51 +datum=WGS84`
- `tlLogic songshan_songlong_simple` 驗證到 16 條 signalized connections
- junction WGS84 約為 `121.5777409, 25.0480681`
- 與 JSON 中心 `25.048028, 121.577782` 的誤差約 `6.09m`

Headless 驗證：

```powershell
docker compose run --rm sumo sumo -c /workspace/shared_output/sample_intersection_simple/songshan_songlong_simple.sumocfg
```

GUI 驗證：

```powershell
docker compose run --rm sumo sumo-gui -c /workspace/shared_output/sample_intersection_simple/songshan_songlong_simple.sumocfg
```

## 仍需要的外部資料

若要把 sample 升級成正式調查版，建議再補：

- 目標路口 cluster 中其餘 junction 的關聯說明
- 現場車道配置或街景佐證
- 真實號誌時相表
- 分向轉向量調查資料

## 常見錯誤

### `Connection movement ... is not allowed by lane`

`connections[].movement` 與 `entry_lanes[].movements` 不一致。

### `Flow ... does not match any defined connection`

flow 指到 disabled connection，或 lane-to-lane 組合不存在。

### `signal_plan.cycle_length ... does not match phase total`

phase duration 總和與 `cycle_length` 不一致。

### `Expected projParameter to contain ...`

表示最終 net 沒有保留 OSM 投影資訊，無法做 WGS84 對齊驗證。
