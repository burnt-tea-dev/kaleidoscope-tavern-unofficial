# 完整家族更新流程

`tools/family_update.py` 取代每輪複製、改版號與路徑的私人部署腳本。
版本仍由各自 canonical runtime 決定；本工具不凍結版本、不修改包內容，
不替代 `family_bundle.py`、`family_guard.py` 或 BSM 准入。

2026-10-11 使用者要求刪除繁瑣部署、多餘備份，以功能穩定可玩為優先。
一般正式發布路徑只做：**沿用來源 CI → 組裝與相依 → 停服備份一份 → 存檔副本載入／重啟 → 准入、更新與讀回**。
BDS 與保存驗證共用同一次演練；不另建新世界再跑相同循環。完整世界備份依下方每世界保留規則。

來源修改的必要測試與正常 PR 檢查依[目前擁有者規則](/root/AGENTS.md#owner-reset--2026-11-10)執行。本機 staging 入口依下節執行。一般正式部署的 CI／保存門檻保留，不能用 staging 入口繞過。

動畫、物品顯示及手持問題先依[家族共用修復流程](MAINTENANCE.md#動畫物品顯示與手持修復)完成官方來源／版本核對與可重現對照。僅更新這些流程文件不建立遊戲候選、不升包、不重啟 LIVE。

## 本機修復候選部署至 staging（2026-11-11）

擁有者已授權頻繁部署直接審閱、正常生成的本機完整候選，以便 Dot 做少量具體玩家體驗觀察。不必等遠端交付／CI；此部署入口不附加 CI、fixture、Native、模擬玩家或 saved-world 演練。流程依序正常停服、按下方規則處理備份、安裝、開服及精確讀回。來源修改的必要檢查仍依目前擁有者規則執行。正式服仍使用原本穩定發布路徑；此入口不產生正式准入，不新增 Dot 操作或批准流程。

使用 `staging-repair`，不使用一般 `prepare/deploy/update`，也不複製私有部署腳本：

```sh
/path/to/venv/bin/python tools/family_update.py --config /local/staging-repair.json staging-repair
/path/to/venv/bin/python tools/family_update.py --config /local/staging-repair.json staging-repair --execute
```

設定沿用 schema、server/world/BDS/quality/output 路徑、sources、可選 extension、API adapter／映射、Python、startup_markers、共用 lock/lease 及既有 memory_budget。執行仍在該設定的受限 maintenance cgroup 內；沿用 light deploy 上限，不進入 native 階段。不要複製一般流程的 migration、fresh_world、recovery、實驗改寫或驗證特例；本入口使用設定欄位白名單並拒絕這些選項。新增：

```json
"staging_repair": {
  "candidate_dir": "/local/generated/release-candidate",
  "source_batch": "/local/generated/source-batch.json",
  "review_file": "/local/staging-source-review.json",
  "retire_uuids": [],
  "skip_world_backup": false
}
```

正常批次組裝的權威入口是 [`assemble_batch.py`](../tools/family_update/assemble_batch.py)，由選定 Tavern 的同版工具執行：

```sh
/path/to/venv/bin/python /selected/tavern/tools/family_update/assemble_batch.py /local/batch-options.json
```

沿用 `run`、`parent`、可選 `installed_parent`、`sources`、`scope` 與 `memory_unit`。主機上的舊 `assemble-batch.py` 仍只載入選定 Tavern 的入口。

`run` 內的 `generated-inputs.json` 逐個 UUID 指定本輪要換的成品。`parent` 與可選的 `installed_parent` 提供舊來源記錄、staging 設定及差異比較。工具從當下世界讀取兩側選包和實裝檔案，依現場順序組成完整 `release-candidate`。候選仍有 `family-receipt.json`、兩側包目錄和世界選包清單。從舊收據發現的增減、重排與檔案或版本差異列在 `ASSEMBLY-RESULT.json`。未指定的包若在複製時變動，收據記錄實際複製的內容和差異，安裝時仍讀最新現場。需要退役時，在本輪批次選項及目標授權明列相同的 `retire_uuids`。

`source-batch.json` 保留原生成記錄的來源提交、包路徑及內容指紋。安裝以候選收據中的本輪 UUID 和經核對的生成成品為準。同 UUID 的版本或現場內容有差異時，會在最新實裝上重算並保留本輪指定替換。每次準備安裝時，現場新增、移除、重排或更新的其他包保留原狀。候選及部署結果都有 `dependency_check.mode=advisory`，列出一般包 UUID 相依與選中版本的差異；這個欄位只記錄提示。

`authorization_file` 在此入口是 Git 外明確目標 JSON，與一般 LIVE 文字授權分開：

```json
{
  "schema": 1,
  "scope": "staging-local-repair",
  "server_name": "example-staging",
  "bds_root": "/srv/bsm/servers/example-staging",
  "world_dir": "/srv/bsm/servers/example-staging/worlds/Existing world",
  "live_config": "/local/existing-live-update.json",
  "world_backup_state": "/local/shared-world-backup.json",
  "retire_uuids": []
}
```

server 名稱必須以 `-staging` 結尾，並與授權完全一致。LIVE reference 提供既有正式目標和共用 lock/lease；兩服路徑不能重疊。備份索引必須同時保護兩服，並與既有 policy 的宣告一致。執行時再用實際 BSM servers 路徑、活動 world、summary 及 properties bytes 核對檔案目標。staging 設定不能交給其他命令使用。

先執行不帶 `--execute` 的命令取得 `review_input`；root 完成直接來源及生成輸入審閱後，將該物件原樣存為 review_file。schema 2 綁定原生成 batch、完整候選、config、授權、LIVE reference、API adapter 及實際 staging 部署工具 bytes。取得審閱資料和安裝前都核對本輪指定生成輸入、候選檔案本身及其選包清單。安裝以審閱好的指定包套入停服後最近讀到的實裝與選包。來源 commit 與 tree 保留生成來歷，owned receipt 的 repository 與 commit 仍須符合該歷史提交。工作區 HEAD 前進、未提交差異及無關檔案不會改變已固定的生成包，因此不再使審閱失效；需要採用後續源修時，須正常生成並重新審閱新輸入。staging 不載入只供生成／正式准入使用的 private host catalog。不要求來源已合入遠端。快照本身不是審閱，本機部署工具修改仍須直接審閱，不能假裝遠端交付已完成。舊 schema 1 審閱不自動轉換；舊 run 保持原樣，新批次使用同版產生端與安裝工具重新取得審閱。

部署沿用同一把維護鎖與同一份維護紀錄，要求零玩家，並按實際所需的備份和包副本另留 2 GiB 餘量。正常停服後預設用 `world_backup.capture/adopt` 建立完整世界備份，再輪替同一世界的舊備份。測試服只替換包且 `retire_uuids` 為空時，可在 `staging_repair` 設定內填入 `"skip_world_backup": true`，保留既有的完整備份。正式服每次實際部署前都必須建立完整世界備份。

寫入前再次讀取現場，將被替換或退役的舊包及要改動的選包清單原件保留在 `package-rollback`。只寫入本輪指定的包及選包變更，開服前比對其餘世界檔案。正常啟動後核對完整選包、版本、順序、properties、引擎與 API 狀態。部署結果的 `exact_applied_files_and_refs` 記錄這次核對，`exact_candidate_files_and_refs` 記錄實裝是否也與原候選完全相等。跳過完整備份時，讀回成功後沿 `previous-maintenance.json` 找到同一世界上一次成功的 staging-repair，通過保護檢查後才清理該次的 `package-rollback`。

結果為 `staging-repair-result.json` 的 `state=staging_deployed_running`，固定保留 local=true、remote_delivery=false、ci=false、client=false、java_parity=false。這表示部署成功，不表示 Java 或 client 體驗已確認。錯誤或中斷時保留實際狀態、已有的備份、包回退位置及 active lease；不自動覆蓋世界、不再送 stop/start。尤其 start 已請求後，世界可能已有新資料，必須由協調者依現場明確恢復，不能用舊備份自動蓋回。

## 擁有者簡化規則（2026-11-04）

- 每個長期伺服器世界各保留最近一份已建立的完整備份，正式服與測試服的回退點分開。正式服每次實際部署都要備份，測試服可依上方 `staging-repair` 規則跳過。新備份驗證成功後，只刪同一世界的舊副本。原世界不是備份，已用完的臨時測試副本仍清理。
- 家族鎖是版本與來源清單，差異只提醒，不以歷史收據或固定包組合拒絕更新。部署仍確認要裝的內容就是本次測過的內容。
- 移除存檔相容鎖與逐 ID 退役登記。修改保存資料時，針對該功能驗證讀寫和重啟；不因鎖移除而刪除玩家資料。
- 真人驗收不是發布、部署或完成標準，不要求 dot 客戶端。以來源測試、引擎中的實際功能及保存重啟作簡單替代；沒有證據的畫面或聲音只如實記錄一次。
- 禁止補丁堆疊、版本分支、特定包組合或機器環境特化。修復負責該功能的原始來源，並移除被替代的路徑；私有整合只負責確有必要的跨包連接，通用自有能力放回公開 addon／已有共用依賴。
- 這些規則取代舊文件中的相反要求；歷史測試結果保持原樣。

部署完成以既有 `deployment-result.json` 的 `state=deployed_running` 與 `poststart-verification.json` 的 `ok=true` 判斷；這些維護狀態輸出不再附固定的 `production_ready=false`。`client=false` 表示這個流程沒有驗證客戶端畫面／聲音，不表示部署失敗，也不是等待真人的門檻。來源、組裝與原生收據仍保留各自的欄位與有限驗證範圍；它們不能代替正式安裝與啟服讀回。歷史結果不改寫。

本體資料修正可由 `baseline.host_sources` 下的 `addon-owned-data` 宣告提供，使用既有配對組裝流程。組裝器先完成宿主修復，再把已提交的資料寫入其所屬 BP／RP；逐檔核對輸入與輸出，保留包與模組 UUID，兩側版本及相依同步更新。新增檔案必須沒有既有佔用；退役重複檔案必須符合原內容，所有檔案通過核對後才寫入或刪除。被搬移的完整定義須從整合包刪除，不能留下兩個生效來源。這類宣告不新增執行時分派或機器設定；私人作者資料仍留在私有來源。

同一宣告可為 canonical owned pair 提供本機配對版本與精確相依。這時 `canonical_host` 固定來源 key、repository、commit，僅允許兩個 manifest；玩法與資源檔必須逐檔等於該原始來源，不能把玩法修補放進這一步。版本規劃使用 Core 共用 planner；候選保留 `owner=owned` 和原 commit，另外記錄已審閱的 metadata 來源與輸出版本。准入再核對兩側相同收據、完整原始內容及宣告差異。公開來源與本機組裝身份分開記錄，沒有新增修補包或組合玩法分支。

固定批次以選定的乾淨來源 `baseline.json` 為準；舊家族鎖的版本／來源樹差異只記在候選的 `source_advisories`。所選提交須已合入正確遠端的 main，並有對應來源 CI；不要求 checkout 的分支名稱或提交恰好等於正在前進的最新 main。精確相依、候選內容、身分與保存驗證仍照既有流程執行。

## 精簡工作規則（使用者 2026-10-08）

工作以玩家遇到的問題及原作行為為單位，不以增加測試數、收據數或版本數為進度。

1. **只有一個當前入口。** 本機維護固定的當前進度指標，指向現行 LIVE 收據、當前工作區、未完成差距及下一步。開始時讀這些內容和相關來源即可；不要遍歷歷史目錄、重新整理整份時間線，或逐輪複製上一輪報告。歷史原始證據保持不變，結束的舊副本交既有每小時清理。
2. **先確定要修的行為。** 每項工作寫清楚 Java 的觸發／結果、目前的具體差異、要改的模組和一個能分辨修正是否有效的場景。優先修玩法、數量、時序、互動和保存問題；不要以文件美化、更多 hash 或重複探測代替實作。
3. **本機診斷與 CI 分工。** 本機只跑受影響的既有檢查，或重現已發現的具體失敗；完整必要套件由該 PR 的 CI 執行一次。CI 已通過後，沒有新變更或新失敗就不在本機重跑。用設定中的 venv，避免因選錯解譯器缺依賴而重跑。可逆文件整理只審閱差異，不為它新增測試。
4. **新測試須回答問題。** 僅在既有檢查無法覆蓋重要行為／回歸時新增；不要照抄實作公式、測試記錄格式，或用大量排列製造通過數。BDS 用於腳本無法證明的引擎行為、保存與相容性；自動化無法觀察的畫面／聲音只記錄限制，同一未變候選不反覆啟動引擎等待不同結論。
5. **相關修補先整合再凍結。** 在一個明確玩法問題內，把相依修補、配方／效果／動畫資料及適配一起完成，再凍結版本、PR／CI／合併並組裝候選。不要每改一行就發版；也不要為湊批次拖延已完成候選的 LIVE 部署。
6. **按狀態邊界核對一次。** 同一 prepare 階段已核對的 candidate receipt 傳給 static 和既有 native 證據檢查，不再次掃描所有包。實際啟動新 BDS、停服備份、安裝、重啟與部署後讀回仍各自核對；不跨變更階段永久快取，不刪除准入要求。
7. **只報告新結果。** 完成後更新當前入口、相關差距和 Dot 場景，交代修了甚麼、LIVE 版本及真正未完成的部分。測試數及 hash 留在證據中，不作為還原度或工作量的宣傳。

工具／文件變更未改輸出 runtime 時，合併 canonical Git 即完成套用；不為此新建遊戲候選、升包版本或重啟 LIVE。若出現來源漂移、真實失敗或驗證不足，針對該原因處理，不把全套檢查當成預設排錯方式。

剛完成的部署直接回傳本次lease內已通過的部署後讀回報告與驗證時間；清理結束後不再對最新Git重做同一次部署核對，避免並行來源前進被誤報為已完成部署失敗。這不是永久快取：之後另一次resume／update仍按目前來源、live和政策檢查，來源已變須建立新候選。部署後報告只證明其記錄時間的狀態，持續漂移由既有巡檢負責。

工作區布局、退役條件與部署後清理順序見 [WORKSPACE-MAINTENANCE.md](WORKSPACE-MAINTENANCE.md)。

## 有界診斷與輸出

先用現行索引和檔案清單定位，再讀相關函式／範圍；同一未變輸入不重讀整份文件。
每個診斷回答一個可區分的假設，例如 HUD 壽命是否覆蓋 heartbeat，而非只列封包與貼圖存在。
完整工具輸出保存在既有診斷目錄，對話只回傳錯誤、關鍵證據與摘要；避免全庫 Git 統計和大量搜尋結果。
連續檢查沒有新增證據時改查事件／資料／客戶端來源，不繼續重掃相同檔案。這不省略必要 CI 或部署邊界。
評估效率以已解決且完成必要驗證的問題、返工及總成本為準；工具次數和測試數不單獨代表品質。

## 一次設定，一個入口

將 `family/update-config.example.json` 複製到 **Git 外**的本機設定檔，
填入三個乾淨 canonical main、實際 BDS／世界／quality 路徑、archive 目錄，
以及一個從未用過的候選輸出目錄。各 `pull_requests` 必須填入已合併的實際 PR；
範例的 `0` 是待填值，不能通過驗證。

`api_module` 是本機既有 BSM 認證介面，提供
`req(path, body=None, method='GET')`。密碼、token、原始 BSM 設定和私人套件
不應放在這個倉庫或候選設定檔。Docker 的 API 路徑可用
`api_path_mappings` 明確映射到主機；本工具會核對 BSM servers 根目錄、
active world、summary 名稱及 `server.properties` 原始 bytes，防止停 A 服卻改 B 存檔。

使用設定中的 Python 解譯器，需預先具備 `nbtlib==2.0.4` 與現有 Bedrock
LevelDB Python adapter；`gh` 需已有正常的唯讀 GitHub 認證。缺少依賴會在停服前拒絕。
不要解析 venv Python 的符號連結改用系統 Python，也不要使用 `-O`。

已有 live 開發持續授權時，以單一命令完成：

```sh
/path/to/venv/bin/python tools/family_update.py --config /local/update.json update --execute
```

已授權的正常更新可從 RUNNING 或 STOPPED 開始；開停服進行中仍先等待。原本停服時，不先啟動舊包、不重複送 stop；候選通過既有驗證後才啟動，失敗恢復原包後仍保持停服。

沒有 `--execute` 時只顯示計畫，不建立候選、不停服、不寫政策。`prepare` 不修改 live；
`prepare` 完成來源、組裝與 static；`deploy` 從本次停服備份完成一次 BDS／保存演練與 canonical／BSM admission。
來源必須是乾淨、與遠端相符的 main，執行中的工具 bytes 也必須與 canonical 相符。

### 啟用已審閱的完整本機配套

正常 `current-author-curated` 存檔更新可在 Git 外設定 `curated_owner_inputs`，以 UUID 對應完整本機 BP/RP 目錄。只接受已提交 profile 的 literal retained pair 或 whole-author replacement pair；必須兩側齊全，原 UUID／版本、module、完整檔案樹均符合 profile。既有純資料 companion BP 可用 `companion_of` 明列主 BP；它必須與主包完整 BP/RP 一起輸入，僅含 data modules，且只相依主 BP 的精確版本。目錄須在 LIVE 與 Git 來源之外。

已安裝的完整多資源包組合沿原清單順序由 captured retained inputs 保留，逐側版本與檔案樹須與 committed profile 相同；不把資源側拆開或用舊配對覆蓋。

這些是新候選來源，不冒充 LIVE capture。原已裝清單、政策漂移檢查與停服備份保持原狀；原有身份與順序保留，新配對加入兩側優先位置，仍由有效 player 與相依契約檢查。此選擇不執行 UUID 資料遷移，也不允許移除未列出的包；之後照常完成 fresh stopped-save、BDS、准入、安裝及讀回。來源設定／profile／候選失配會拒絕部署。

另一條已授權維護線若已安裝 committed profile 中的 literal 輸入，正常更新會以
觀測到的 UUID、側別、版本及完整檔案比對該選擇後繼續，不要求重寫上一批 policy
或新增 reconciliation 收據。原有順序及其餘差異檢查、候選與停服存檔驗證仍照常。

已在 committed profile 宣告且完整驗證的新配對可首次加入現有世界；安裝器將它們
列為新增包，不要求不存在的舊目錄，也不退休其他包。更新既有包仍使用原來的完整
來源比對與回滾路徑。

### 明確交付新世界

擁有者選擇放棄舊世界時，在新設定加入 `fresh_world`，並保留 `world_dir` 指向
原活動世界作回退來源。例如（名稱、seed 和生成設定須填實際選擇）：

```json
"fresh_world": {
  "level_name": "New world name",
  "seed": "12345",
  "properties": {"gamemode": "survival", "difficulty": "normal", "level-type": "DEFAULT"}
}
```

新集合只從 canonical 家族鎖／owned sources／extension 組裝；舊 capture 的 retained
包與順序只作回退證據，不自動加入新世界。不得帶舊世界 recovery／migration／observer
或 retained-input profiles；普通更新仍要求原有完整存檔遷移證據。

沿用 `current-author-curated` 集合建立新世界時，可在設定以
`fresh_world_excluded_groups` 列出不再加入的可選 addon 完整名稱。
僅允許已宣告的 literal 行為／資源配對整組移除；未知名稱、單邊包及
Saturation／Fishing 適配包會拒絕。其餘包仍按原來源驗證，缺少依賴仍由
完整家族組裝檢查拒絕。選擇及排除名單記入候選證據，不修改原作者選擇檔。

作者原包已有 PBR、但 RP 最低引擎宣告過舊時，來源鎖可選擇
`manifest_compatibility_release`。同一鎖的 `upstream_manifest_releases`
保存追加的配對版本、原始／輸出完整樹及兩份 manifest 雜湊。組裝器先核對
官方 archive 和原始 UUID／版本，再重新編譯並核對該記錄；只允許兩側版本、
自身配對相依和 RP 最低引擎改動，不改腳本、地形或資產，不標作官方原版。
已發布的記錄保持不變，改動須追加新的配對版本。

同一正常停服窗口保留一份完整舊世界 snapshot、原 properties／政策／current selector 設定及 displaced global
包。隔離引擎使用指定名稱／seed／生成設定，從沒有 DB 或 level.dat 的目錄生成，
同庫只做 first／restart；不複製舊 Spawn／Creative／實驗 metadata，也不加入任何 probe、
測試 overlay、actor repair 或 Fishing observer。成功後精確審計並經既有 guard 准入，
才搬移該乾淨新世界；跨檔案系統搬移前按實際新世界大小確認額外空間及 2 GiB 餘量。

receipt 的 `fresh_world_initialization`／`world_persistence` 通過，
`saved_world_migration` 保持 false。它證明真初始化及同庫正常保存重啟，
不證明舊世界資料遷移、真人畫面或負載效能；該候選／原生收據的 client／production_ready 保持 false。正式部署完成欄位見[擁有者簡化規則](#擁有者簡化規則2026-11-04)。
正常 `properties/set` 僅提交 properties，沿現有 API 預設不重啟，讀回原 response、
properties／本地 bytes／STOPPED 後才正常 start 並驗 active world。禁止使用 world/reset。
失敗保留 stopped／lease／新舊資料供恢復，不自行重啟未知舊組合。

已由擁有者正常停服的交接只在 fresh 模式接受：核對原 active world／properties、
STOPPED／零玩家／實際無該 BDS 程序、未變的 completed previous lease 與 current selector，
取得 lease 後再核同一交接，寫既有 `deployment-initial-state.json`；ERROR 或 failed owner 不放行。
若交接時仍 RUNNING，同樣必須明確為零玩家，才可進入正常停服流程。
retention 與 guard 共用 world gate，核真 first／restart 及新 active world 綁定後，
按[退役副本清理](#退役副本清理)處理舊 generated copies；不把初始化寫成遷移。

主機容量暫不足時，可在不可變設定指定 `native_capacity_wait_seconds`（整數
1–7200）。僅首次 `update --execute` 在 capture、候選與 lease 前有界等待；
按完整 native cap、2 GiB 餘量及既有 32 MiB accounting pad 保守投影，不抵扣
自身匿名記憶體。這不是准入，容量足夠後仍執行新鮮來源及實際 native 門檻；
超時、OOM、控制或來源變動即停止，保留單一狀態，不自動重試。

私有整合正在更新外部AMW相依而尚未完成完整驗證時，可以canonical家族鎖的
`extension_deployment_hold`和設定`extension_hold: true`明列保留目前已安裝的兩側。
`extension`路徑須使用固定私有Git提交的乾淨隔離checkout；最新main／候選保持原狀。
必須保留提交的reason_file、私有遠端身份與main祖先、version／source_trees、當前live
逐檔相等及全部准入／fresh保存門檻。不得沿用保留來安裝新private bytes或改寫收據。

## 哪些工作只做一次

| 階段 | 重用條件 | 不可省略的核對 |
| --- | --- | --- |
| live 清單快照 | 同一輸出目錄已有完整 capture | live 全檔、順序、政策、localization index、server properties、引擎仍相同 |
| 完整家族組裝 | 同候選已成功生成 | 三庫與 extension 的提交／tree／baseline、家族鎖、組裝器、設定、runner、候選全檔仍相同 |
| 功能檢查 | 已合併 PR 的真實 GitHub checks | 完整 PR Git tree 等於本機 main；必要 GitHub Actions checks 都 success；任何失敗／未完成的附加 check 也拒絕 |
| 存檔副本 BDS 首次＋重啟 | 同一部署的 BDS／保存欄位共用一份報告 | 本次停服備份、候選、引擎、原始 logs、零玩家／零錯誤、玩家與容器資料保留；不跨部署沿用舊存檔 |
| 已部署的同一候選 | 完整 live bytes、版號、顺序與政策仍匹配 | 再次呼叫不重啟；來源或 live 已改則拒絕將舊候選當目前版本 |

GitHub 檢查是實際執行的功能測試證據，不再為了填收據在本機重跑同一套。
需要本機診斷時仍可使用各倉庫的既有驗證命令；CI 與本機結果不得混稱。
Tavern 只改家族工具時 baseline lane 仍執行工具測試；runtime 改動才要求完整
runtime lanes。Grilling 與 World Liquor 保留各自必要 job 名称。

候選和 live 的完整包 bytes、版本及順序已相同時，記錄 `no_runtime_changes`，
不做無意義的新世界測試、停服、存檔複製或政策改寫。這不會把既有 pending client 改成通過。

cache 重用只適用於同一份不可變候選。不是只看版號、mtime、`ok=true` 或 README。
失敗、缺檔、hash 不符或執行工具改變時，保留現場並要求新的輸出目錄，
不清掉舊證據硬跑。來源只改文件但完整 commit/tree 已變，當前工具會保守拒絕重用
舊候選；CI 的變更分類負責避免不必要的功能套件執行。

## 每次部署仍需新的存檔證據

每次真正改 live 都取得 maintenance lock／lease，記錄原始 RUNNING／STOPPED 狀態；
過渡中的啟停操作完成後才繼續，運行中才正常停服。建立全檔一致備份，
從**本次**備份建立隔離世界，載入同一個候選並重啟。
`bds` 和 `saved_world_migration` 共同引用這次保存檔演練，不因有兩個欄位再多跑一次。
取消額外新世界首次＋重啟。新完整備份驗證成功後立即取代舊備份；小型歷史紀錄不阻擋舊備份 payload 退役。

實際安裝前重新比對來源、存檔未被包安裝改寫、完整收據與相依，執行 canonical 與 BSM 檢查；家族清單差異只提醒。原始組裝收據不改寫；
驗收結果寫入另一份 reviewed receipt。安裝及啟動後再次比對全檔與順序。

回退失敗或原始包／政策不完整時保持停服及 active `needs_operator_recovery`；
只有核對完成且原先正在運行的原始整套包才可重啟；原先停止則保持停止，
既有較嚴的失敗恢復規則仍優先。新資料庫不會被舊快照自動覆蓋。

若既有 managed drift review 的 committed proofs 宣告
`owner_accepted_current_exact_bytes`，本次 capture 與實際組裝收據都必須保留該記錄
中各包的 UUID、side、version 及完整 file-tree hash。建立候選及重用候選時都會核對；
只有相同版本號、部分檔案或重新命名來源不能代替全包一致。此檢查沿用原 review，
不增加另一份准入清單，也不把已接受的現存 bytes 宣告成官方作者或 canonical 來源。
例如已接受的 Essentials 連鎖挖掘內容若尚無可重現來源，作者原包重建會明確拒絕，
不能默默覆寫它。後續升級應更新同一份來源審查與 owner decision，並保留正常的配對、
完整家族及存檔驗證；沒有此種保留決策的歷史 review 維持原流程。

### 來源要求的實驗功能

擁有者允許 Beta APIs 與 creator experiments。必要旗標來自已審查、與 canonical
commit 及 metadata catalog 相符的 curated source selection `required_experiments`，
例如 `{"upcoming_creator_features": true}`；本機 update config 不能另行提供旗標或關閉
既有功能。QA metadata 也保留原有 experiments，不再因省略舊的
`preserve_captured_experiments` 選項而清空它們。

更新器在本次停服一致備份的 QA 副本上只開啟宣告旗標及原生 experiment history bits。
沿用 lossless Bedrock NBT codec，保留其餘全部 typed tags、opaque bytes、原 seed、玩家與
世界 DB；不改原備份。原始與轉換後的 level.dat hash 記入既有 `saved-world-report.json`，
首次載入與同副本重啟均核對必要旗標，重啟輸入 metadata 必須是首次正常保存的輸出。

完整家族 admission 通過後，仍在同一次停服窗口，從正式世界原始 metadata 重算完全相同
轉換才採用，並記入既有 `deployment-result.json`。不複製被 QA 引擎修改過的 level.dat。
若正式存檔在備份後改變、旗標或兩次驗證不符，拒絕採用。相同 pack bytes 但缺少必要
旗標仍需這些門檻，不能當作無變更跳過。

要求原生功能的候選開始採用後發生部署失敗，保留相容候選、最新資料與 maintenance lease 並停服；
即使必要旗標本來已開啟、metadata 不需改寫，候選仍可能在首次啟動遷移方塊／物品資料，
因此同樣記錄採用開始標記並保留相容 runtime。
不自動啟動舊 runtime 或回寫舊 metadata；完整原備份與回退包留供核對後恢復。
目前 `fresh_world` 無受審查的生成前旗標入口，來源要求 experiments 時會明確拒絕，
須先補完該生成路徑的正式驗證。既有世界使用上述同副本轉換，無須重建世界。

若已審查的 managed repair 必須保留目前的玩法裁減，而歷史 approved rollback
含不相容內容，設定 `managed_drift_failure_policy: "retain_stopped"`。
取得 lease 後任何失敗均正常停服、保留最新 DB、現有包和已移出的包，不自動還原或
啟動歷史 runtime；安裝中斷另保存精確移動清單及 active recovery lease。
這個較嚴格的失敗政策不批准原漂移、不替代完整回退，也不允許自動重試。

`memory_budget` 可用同一份 immutable config 加入
`phase_limits: {"light": 805306368, "native": 2684354560}`，其中 `limit_bytes`
等於 native 上限。所有階段都核對實際整個 systemd unit 的 memory/swap 上限，
並保留至少 2 GiB 主機餘量。組裝／來源檢查在 light 上限內運行；只有取得 lease
且正式服已正常停止後才提高至 native 上限。首次載入／重啟共用該上限；完成後
先有界回收測試留下的 file cache，再確認較低上限生效，才能啟動 LIVE。
缺餘量、無法安全收縮或任何身分／限制讀回不符都停止流程，不能調低餘量放行。
分階段預算只抵扣 `memory.stat anon` 中已由本 unit 佔用的 resident 記憶體，
最多抵扣 `memory.current`，並另扣除 32 MiB 計帳餘量；file cache、shmem 與
kernel 不抵扣。所需空間仍是剩餘受限預算加至少 2 GiB，不把同一匿名頁重複預留。

正常停服後，若原生記憶體准入失敗且尚未建立 snapshot、演練、安裝或遷移，
可用 `recover-preinstall --execute` 關閉這一次未改包／DB 的自有失敗交易。
恢復專用設定與原 immutable 設定只能差在 memory unit 及 `recovery_original_config`。
入口核對原始失敗、正常 stop、完整 inventory／policy／來源及缺席的後繼標記，
追加 `preinstall-abort.json` 後關閉本次 lease；不啟動或還原任何 runtime／DB。
新候選可用 `preinstall_recovery_output` 引用該交易，驗證精確 closed lease、
目前 STOPPED 狀態與未變的包／policy／停服 DB，接續正常整批流程。
原失敗與收據不改寫，原 idle-owner 的 hash 也不重設來掩蓋維護來源。

既有存檔 first-load／restart 均通過、但安裝前准入失敗時，也可關閉未改動交易。
入口額外核對正式世界與停服備份逐檔相同、兩次原生日誌和候選收據完整、
隔離引擎已退出，且不存在安裝標記。私有 canonical review 可提交
`preinstall_aborted_unchanged` 停服交接，引用精確中止證據及 closed lease；
下一個候選在初始准入再次核對未變的 DB，然後走正常整批流程。
這允許修正准入清單後建立新候選，不改寫原失敗收據，也不借用舊 idle-owner。
若交易起步時已正常休眠，復原時核對原私有提交內的休眠交接與原completed lease；不虛構新的stop指令或故障前驅。後續來源更新不取代原交接blob。
設定過容量等待的交易，可保留其 `native-capacity-wait-state.json`：復原器核對原設定雜湊、已完成的唯讀投影及無執行動作，並把原檔納入中止證據。未知檔案仍拒絕，不刪等待紀錄來繞過檢查。

乾淨新世界的原生載入失敗、但尚未安裝時，也使用同一個
`recover-preinstall --execute` 入口。它要求原生程序已正常退出且沒有玩家、
指令或測試 overlay；正式新世界目錄與安裝／准入標記均不存在。
工具核對舊世界及一致停服備份逐檔相同、正式包／policy／設定未變，
並重用原 fresh-world 交接的 API、程序及 current selector 檢查。
追加中止證據後，僅交回 capture 與交接記錄共同綁定的原 completed lease；
失敗候選不標成 completed，原失敗、QA 與備份保持原狀。
這項操作不批准原有漂移、不啟服，也不改包或世界。

一般更新要求 UUID 不變。已提交的 Cookery 1.0.8→1.6.0 作者身份遷移可用 `identity_migration` 指向 canonical `family/identity-migrations/cookery-108-to-160.json`；工具限制原／新作者 UUID、版本、archive 與原 manifest，先在本次停服副本逐筆搬移所有權並演練，再採用未受 QA 引擎修改的資料庫。其他身份遷移仍須另行設計與審查。

遷移使用 little-endian NBT 的無損字串編解碼，保留 actor `StorageKey` 等以 TAG_String 儲存的二進位資料。每個 root 在修改前須能逐 byte 往返；重複欄位、截斷資料或無法原樣編碼的值會拒絕，不以替代字元修補。這只保護後續遷移，不會自動恢復既已損壞的 actor 或索引。
私人 extension 如果有 runtime 變動，也須補它自己的功能證據，不能用三個公開 PR 代替。

## 保持驗收誠實

成功部署狀態是 `deployed`，驗證方式記為 `automated`；不建立等待客戶端驗收狀態。
沒有模擬玩家；沒有把原生載入、API accepted 次數或腳本 double 當成 Windows 渲染驗收。
完成的人工作業、版本及結果應另行記錄，不修改本次未經真人測試的原始報告。

## 完整保留輸入的現行入口

新的完整 literal 或 whole-author replacement 統一走[已審閱的完整本機配套](#啟用已審閱的完整本機配套)，
由 committed curated profile 核對原 UUID、側別、版號、完整內容與精確相依。
舊 `prospective_preserved_inputs` 平行選包與按版本／UUID組合的安裝分派已退役。
原始來源證據、仍有使用者的唯讀驗證及歷史引用保護保留；它們不再選包或核准漂移。

## 驗證與維護

`python -m unittest discover -s tools/family_update -p 'test_*.py'` 使用隔離暫存目錄
及替代的 BSM／程序介面，檢查恢復、hash 漂移、必要 CI、路徑綁定、no-op 和 resume。
測試不啟動 Minecraft，也不接觸 live。

組裝器在單次 build 中只索引每份 upstream archive 一次，使用時重新核對選中 bytes，
不永久相信檔名快取。复制後已驗證的檔案清單可在同一階段重用；停服、安裝、啟動等
狀態邊界的檔案檢查仍保留。

### 合併期間來源前進

當另一個已審查 PR 在合併前進入 base，PR head 的完整 tree 可能不等於最後的
canonical merge tree。此時僅接受「該 PR 的實際 merge commit 就是目前 canonical
commit」且完整 tree 相同的情況；檢查改查該 merge commit 的實際 GitHub CI。
必要 runtime jobs 必須對此完整來源成功，不能沿用舊 head 的綠燈。收據分別記錄
reviewed PR head、checked commit 與 tree。其他後續來源仍要求自己的目前 merged PR。

### 保留另一維護線的完整輸入

目前使用[已審閱的完整本機配套](#啟用已審閱的完整本機配套)：由 committed curated
profile 宣告完整 literal 輸入或 whole-author replacement，核對 UUID、側別、版本及
完整內容。已安裝的合法 literal 更新可沿相同選擇核對，不改寫舊收據或政策。
未宣告的漂移仍拒絕；相依、順序、新停服備份、保存演練與安裝讀回照常。

合法臨時輸入要由正式來源取代時，在同一 committed curated profile 的
`owner_installed_inputs` 以 UUID 明列原輸入的 `side`、`version`、完整 `tree` 及
`reason`。這只讓 capture 識別已審閱的實裝內容；候選仍取正常來源，原 policy
與收據不改寫，回滾保留本次實際輸入。未宣告或內容不同的輸入仍拒絕。

舊 AMW 配對及 private startup／translation 的固定版本 reconciliation 已退役，
不再作為准入入口。歷史 JSON 證據引用仍可供清理工具保護原始資料；它們不啟用
舊版本例外。其他現行保留 profile、未知漂移檢查與原世界恢復規則保持原職責。

# Reviewing an unrelated pack already added to live

`preserved_additions` may name a schema-1 JSON review with `source_provenance`,
`review_reason`, the exact `observed_inventory` and a `packs` map keyed by each
new UUID. Every entry records a review `reason` and the original single-pack
`artifact` (`path`, `sha256`). This is an explicit source review for assembly,
not approval of the old stack. The tool requires the observed pack to match
every original archive file, retains all previous identities and their relative
order, and still rejects existing gameplay drift. Managed UUIDs cannot use it.
Archives and review inputs are frozen at the build boundary. The new complete
candidate must pass normal static, native, fresh stopped-world and guard gates;
the original policy and live files remain unchanged until authorized deployment.

## 其他自有包的完成門檻

來源更新與部署可分開：`upstream.lock.json`的owned保留最新已審查來源，例如Grilling2.8.73；`deployment_holds`明列使用者完成門檻文件、已合併canonical commit、舊版／tree及candidate版。需要保留時，設定`held_sources: ["grilling"]`，該sources路徑使用指定commit的乾淨隔離Git checkout，不回退canonical main。此功能不能用來安裝歷史artifact、改玩法或自動降級。

source_state核對宣告／committed門檻文件、held版本／trees／commit、正確canonical remote及main ancestry。完整家族仍由family_bundle組裝，已保留BP/RP的版本及每個檔案必須等於本次live capture，任一側缺失、內容漂移、新UUID或版本不同都拒絕。CI驗證使用該已合併held來源的真實PR；static/BDS/fresh saved-world／准入／備份／回退／readback全部保留。候選收據明列held_revision，latest來源鎖不改成較舊來源。別包完成門檻不因本輪酒館／世界名酒修復而自動撤銷。

### Reuse unchanged Tavern gameplay CI after a family-only PR

An already stopped server is deployable only with an explicit
`normal_idle_update: "/absolute/path/to/review.json"` for the
`canonical-normal-idle-v1` owner contract. This is separate from managed drift
and preinstall recovery. The review pins the fixed canonical idle implementation,
its protected configuration, the last completed deployment/config/lease/receipt,
installed policy, stopped log and normalized successful sleep task. Fresh BSM
STOPPED/zero-player status, confirmed task success, no matching BDS process and
unchanged owner inputs are checked before and after acquiring the new lease.
Routine timer timestamps are excluded from immutable build inputs; the exact
sleep identity remains pinned. Manual, unknown, stale or failed stops reject.
The update takes its consistent stopped backup directly, then runs the same
saved-world first-load/restart, admission and candidate start. It does not start
the old runtime to satisfy a preflight condition. Any transaction failure keeps
the newest database, displaced files and active lease stopped for explicit
recovery, including partial installation; it never restarts the original stack.

When a new Tavern runtime has already passed its complete CI, a later family
lock/maintenance PR legitimately skips gameplay jobs. The current full source
still needs its own merged PR and successful `impact`/`baseline`; skipped jobs
are never relabelled as success. Local config may additionally declare
`runtime_ci_pull_requests` with the merged runtime PR for `tavern`, `grilling`
or `world-liquor`, alongside each source's current merged metadata PR.

The update entry records both actual GitHub check revisions separately. The
runtime merge must be an ancestor of current canonical source. Own runtime
Git trees, baseline and the impact classifier must be identical. Every later
path must be classified as family tooling/data or prose by the unchanged
classifier; runtime, fixture, general build or unknown inputs reject reuse.
All required gameplay checks must actually succeed on the retained runtime
revision. Current metadata checks cannot be satisfied by those older results.
The conservation proof is rechecked when cached evidence is used. Grilling and
World Liquor use their explicit current-status file allowlists and additionally
retain identical tools and workflows. Grilling may also change
`THIRD_PARTY_NOTICES.md` and `.github/release-request.json`; changing the latter
requires successful current `validate` and `Rebuild guards` checks, in addition
to its independent current baseline/bridge checks. An older successful check
cannot satisfy those publication metadata checks. Full family static/native,
fresh stopped backup/saved-world and admission/readback gates remain required.

Historical approved-runtime retention validates reused CI against the immutable
admitted rows already bound by checked receipt references, rather than the
next deployment's configuration. Conservation reads that retained source's
Git baseline. Current evidence separately records its configured runtime CI
references and refuses cached references from a different configuration.

### Ribbits 完整來源

已審啟動／FP解壓修復以完整輸入沿[現行 curated 審查](#啟用已審閱的完整本機配套)保留，
不再用獨立的 Ribbits prospective profile 選包或安裝。原始來源、recipe／報告與實測提交
保留各自範圍；來源序列相等不代表引擎減時，也不核准未知的內容或結構替換。

### 當前完整清單的准入政策

canonical 更新由 [`reviewed_family_policy`](../tools/family_update/deploy_live.py) 綁定本次
`reviewed-family-receipt.json`，移除前一個 W2 交易的 `delivery_profile`、`stable_lock`、
`stable_gate_b` 與 `stable_rollback_exercise` 路由欄位。歷史檔案保留原範圍，不拿舊包數
判斷新的完整候選。`family_lock_enforcement` 保持既有設定：當前內容真的不同仍提醒，
required 模式仍拒絕未驗收內容；清單、相依、順序、保存與漂移檢查沿原流程。
獨立 stable 工具產生的 lock／Gate B 驗證不變。

### 部署中的遠端合併

新部署開始與停服前仍要求 canonical main 等於遠端。取得本候選 maintenance lease
後，內部 saved-world／verify-live 入口核對已捕獲的精確 source、runner 與 config；
另一個遠端 PR 的合併不再使已安裝的健康候選回退。沒有本候選的 active lease、
本機來源／工具／設定變動仍拒絕；完整候選、保存、准入與實際啟動檢查保持不變。

### 歷史性能來源契約

舊 freezer／Saturation 性能准入及其 prospective 選包已退役；完整輸入使用上方的
current curated 入口。[性能來源 profiles](PERFORMANCE-SOURCE-PROFILES-20261015.md)
只保留當時的來源與 artifact 記錄。後續 HUD 配對仍核對原 P41 宿主資料，
P58 保存檢查仍核對原 helper 路徑；這些歷史錨點不代表 P137 執行舊准入。

### reviewed integration 穩定作者與飽和度相容宣告

`extension_stable_validation` 使用 `senluo-stable-author-20261017-p46`，綁定
私有 reviewed integration 完整來源樹、已合併來源 PR 及該 main 的原始八份功能 CI 檔案。
新的 Sat `1.6.10046` 配對由 `senluo-stable-saturation-20261017-p46` recipe
核對；除了既有 HUD／程式逐檔守恆，還須保留已准入 `1.5.6` RP 的 `pbr`
capability。乾淨作者 `1.6` 沒有此宣告，不能直接當成本機 stack 的相容輸出。
准入在實際新舊 manifest 邊界核對已提交的原始 manifest、capabilities 與
兩側版本／相依；缺少宣告的 reviewed integration 靜態失敗與原證據保留，不改政策或舊輸出。
reviewed integration 仍須通過完整家族靜態門檻及同次停服副本的首次／重啟，真人驗收另記。

### 共用完整世界備份

本機政策 `world_backup_state` 指向跨部署入口共用的備份索引。索引 `current` 是記錄陣列，每筆用來源世界的絕對路徑 `world` 辨識，持有自己的 `backup`、`receipt`、`aliases`、`verified_at` 和 `pending_retirement`。`tools/world_backup.py` 核對完整替代副本後，只退役同一世界的前一份；其他世界的目前備份及別名也受保護。沿用現有備份逐檔清單，不依賴舊部署證據鏈；來源世界與明列保護目錄不允許刪除。啟動前的重複全世界備份由主機設定停用。

### 退役副本清理

`cleanup-copies` 和 `cleanup-engine-inputs` 預設只預覽，加 `--execute` 才刪除。兩者只讀現役紀錄：清理設定、政策、維護租約、上游鎖、`current.json` 和共用備份索引。紀錄直接寫出的路徑，以及租約和 `current.json` 所指的整個 run，都受保護。

- 舊 run 內的歷史引用不再追讀。現役紀錄引用的路徑若已不存在，會列在 `missing_references`，不會中止清理。
- 讀不到 `current.json`，或備份索引所列的備份、收據不存在時，不會刪除任何項目。
- 已備妥但尚未安裝的發行沒有安裝紀錄。把它的 run 目錄寫入設定的 `retained_runs`，安裝或放棄後再移除。所列目錄不存在時，指令會中止。
- `retention_root` 可以是掛載點。其下的其他掛載點不會清理。

### 同 UUID 的正式服現選包修復

在正式 `family_update.py` 設定中，`live_selected_repair` 指向已合併的私有維護審查 JSON。
使用原有 `prepare --execute` 和 `deploy --execute`。停服時需通過現有
`normal_idle_update` 交接。從運行中接手時，部署者持鎖確認站點和現場零玩家，再使用正式停服操作。
同一維護鎖下備份現選和世界，保留現選次序，只移動審查指定的新發行配對。存檔資料轉換仍走各自的遷移程序。

審查文件使用 `schema: 1`、`kind: live_selected_repair`，`site` 包含
`server`、`bds_root` 和 `world_dir`。`approved_receipt_sha256` 指舊收據，
`refs` 是目前兩份世界選包清單，`removed` 列舊收據有而目前未選的 UUID。
用原操作記錄核對移除和次序。`observed_sources` 逐一列出與舊收據不同或新增的現選
UUID，`replacements` 只列更新目標。同一配對的兩側使用同份證據和新版號。
每一側填 `version`、`tree`（`sha256` 和 `files`）、從原件重現的 `artifact`
目錄與 `evidence`（私有維護相對路徑和 `sha256`）。

證據使用 `schema: 1`、`kind: selected_pack_source`，`origin` 為 `author_archive`
或 `owned_release`。`source` 記錄作者發行、檔案號及重現步驟，或自有發行的合併提交、
檢查及重現步驟。`original` 是可讀原件的絕對路徑與 `sha256`，`packs` 將各 UUID
綁到 `side`、`version` 和 `tree`。先核對原件和轉換，再合併審查。
來源目錄放在活動世界和本次候選之外。

正式流程檢查完整候選的相依、品質、GitHub 檢查、停服備份和隔離世界的首次啟動及重啟。
安裝階段的回復取用停服備份中的原始選包檔和移出的原包。採用休眠交接時沿用它的失敗保留約定。
候選一旦可能已啟動，保留停服和最新資料，供部署者查明並回復。
