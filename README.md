# Signifer - Dockerized SUMO

這個專案提供可在 Windows / macOS 啟動 SUMO（含 `sumo-gui`）的 Docker 環境。

## 需求

- Docker Desktop（含 Docker Compose）
- Windows: [VcXsrv](https://sourceforge.net/projects/vcxsrv/)
- macOS: [XQuartz](https://www.xquartz.org/)

## 快速安裝

```powershell
docker compose build
```

## 快速啟動

### Windows（VcXsrv）

1. 啟動 VcXsrv（XLaunch）
2. 選擇 `Multiple windows`
3. Display number 設為 `0`
4. 勾選 `Disable access control`

啟動 SUMO GUI：

```powershell
docker compose run --rm sumo sumo-gui -c /workspace/examples/hello/hello.sumocfg
```

### macOS（XQuartz）

```bash
xhost + 127.0.0.1
DISPLAY=host.docker.internal:0.0 docker compose run --rm sumo sumo-gui -c /workspace/examples/hello/hello.sumocfg
```

## TraCI Hello World

```powershell
docker compose run --rm sumo python3 /workspace/scripts/traci_hello.py
docker compose run --rm sumo python3 /workspace/scripts/traci_hello.py --gui
```

輸出檔位於：

- `shared_output/traci_hello_output.txt`

## 單一路口建模

`build_intersection` 相關程式與詳細文件已整理到：

- `scripts/1_build_intersection/README.md`

範例執行指令：

```powershell
docker compose run --rm sumo python3 /workspace/scripts/1_build_intersection/build_intersection.py --input /workspace/input/intersection_data.sample.json --output-dir /workspace/shared_output/sample_intersection
```