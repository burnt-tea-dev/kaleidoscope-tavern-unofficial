# 0.6.130：展示維護、原生效果與舊物品升級

本批從已合併的 T129 `9752aaee5cb6f0d0460cb9f9c8ab3424f975c1e4` 繼續修復，
配對 World Liquor 0.1.107。三路代理分別處理效果 API、展示效能及語言路由，
再作交叉審查。原有雞尾酒配方、判定時鐘、HUD 插值與個人音量功能沿用。
這是測試候選；實際客戶端畫面、整體 FPS／耗電及私有 LIVE 仍未驗收。

## 一、畫面與遊玩效率

斜酒架與吧台酒櫃現在每次整櫃同步只搜尋一次附近展示實體，再按槽位分組。
相同 owner 在每批維護中只同步一次；實體種類、位置及朝向已正確時，不再
重複呼叫屬性、旋轉與傳送 setter。仍使用原來的四向位置、斜架 22.5 度
傾角、模型與數量。每批 128 個 handle 的上限與持續向前的游標保留。

第一個槽位失效時仍會同步其餘槽，避免漏修缺失展示；酒櫃 owner 尚未載入
時保留其 helper，不把未知狀態視為方塊已拆除。附近的缺失、重複、錯誤
類型及位置偏移仍可修復。超出 owner 兩格搜尋圈的遠距 helper 是既有
邊界，本批沒有宣稱任意距離的修復。

固定測試場景的 API 嘗試次數如下；每個場景包含一次同步及原定維護輪次。
這些數字不是 Minecraft FPS、TPS、CPU 或耗電量測。
原始前後場景、保留的 helper 數量及來源摘要見
[展示效率對照](https://github.com/burnt-tea-dev/kaleidoscope-tavern-unofficial/blob/1fc39a9aa16e31bdc7c0efe07ccb70c20a3e6f22/data/visual-efficiency-comparison-20261008.json)。

| 場景 | 附近實體搜尋，修前 → 修後 | 重複展示 setter，修前 → 修後 |
| --- | ---: | ---: |
| 10 個滿斜酒架 | 120 → 20 | 360 → 0 |
| 10 個滿酒櫃 | 60 → 20 | 180 → 0 |
| 100 個滿斜酒架，保留 128 handle 預算 | 684 → 143 | 2052 → 0 |
| 100 個滿酒櫃，保留 128 handle 預算 | 456 → 164 | 1368 → 0 |

雪克杯的八 tick 復原回調改為只在 `put_visual=1` 時啟用。閒置方塊保留
互動元件，投入動畫的作用中 permutation 才同時啟用計時與復原元件。
原有八 tick 動畫期限及失效 PUT 復原條件保留，沒有降低調酒判定頻率。

## 二、可用原生 API 補全

醇熱的快速處理現在按原作事件順序結算 Hunger、碰撞及飢餓／飽和度解除。
移除等到五 tick 維護輪次才解除的延遲，避免食物耗盡後再多破壞方塊；
站立時也會解除。較短、較強的狀態結束後，仍保留合法的較長、較弱狀態。
交叉審查另修正提前寫回造成感知／草叢潛行漏判一次，以及同時到期的
強弱醇熱重複給予 Hunger；相鄰效果已到的週期會先結算且不重發。

Bloody Mary 現在接受已支援生命狀態追蹤的非玩家 LivingEntity。來源明確
帶此效果的酒類經既有投射入口命中生物後，可在其原生擊殺事件按原作
`floor(victim.maxHealth / 3)` 回血。只有這個已實作效果開放此範圍，
不把尚未適配的感知、步高或其他效果一起放寬；有血量的載具不算活物。

真正的 BDS 1.26.52.3／Script API 2.7.0 場景中，狼取得效果後擊殺
10 HP 的牛，HP 由 2 增至 5。這是無玩家場景的原生傷害／死亡事件驗證，
不是玩家實際飲用或全效果驗收。來源、probe 與完整限制見
[效果 API 記錄](COCKTAIL-EFFECTS-API-20261008.md)。

同次能力檢查的 skeleton、zombie、pillager、piglin、wolf、armor_stand
均沒有可用 `minecraft:equippable`。因此摸金移除這些原生怪物裝備仍受
目前 API 限制；沒有用猜測掉落物或測試替身掩蓋這個差異。

## 三、語言載入與附件判定

包內原有日文、俄文檔先前未登錄於 `languages.json`，現在正式登錄，
各補上 283 個由既有翻譯精確推導的原生物品／方塊名稱別名。原譯文保留，
未翻譯內容使用經檢查的英文回退，並未宣稱提供完整日、俄文翻譯。
檢查器涵蓋所有已裝包語言表、原生引用、英文回退與 BP→RP 版本路由。

本次三張中文附件中的 `sunset_glow_q2`、`shaker`、`recipe_book` 精確
名稱鍵在 T129 的三個完整語言表已存在。附件未能證明當時載入的版本與
資源包堆疊，因此不能把本批日、俄文修正描述為已重現並修好的中文 bug。
真人需在本候選以繁中、簡中確認背包及合成介面 tooltip；具體步驟與
官方文件見 [原生語言路由審查](NATIVE-LOCALIZATION-REVIEW.md)。

## 四、舊雪克杯的可讀資料保留

早期 `shaker_active`／`shaker_pouring` 升級為現行雪克杯時，會在寫入
背包前複製並核對名稱、原生 RawMessage lore、冒險模式破壞／放置清單、
保留死亡／鎖定設定，以及當前 BP UUID 範圍內可讀寫的 dynamic properties。
只更新完整匹配的程式自有 lore。複製失敗或靜默資料丟失不寫原槽；寫回
失败會回滾並核對原物品。損壞的一格不阻止後續正常舊杯升級。

`ItemStack.typeId` 唯讀，`clone()` 無法變更 ID；因此本修補不是任意 NBT
或另一 BP UUID 私有資料的無損轉換。另一 namespace 的測試鍵仍屬目前
BP scope，不能作為跨包私有資料保留證據。出現目前兩個舊定義不應有的
inventory、durability、enchantable 或 dyeable 元件時，會保留原物品。
原生 API 定義見 [Microsoft ItemStack](https://learn.microsoft.com/en-us/minecraft/creator/scriptapi/minecraft/server/itemstack?view=minecraft-bedrock-stable)。

## 驗證與來源邊界

- 舊雪克杯與現行保存回歸涵蓋 31 個案例，包括複製拒絕、靜默 setter、
  寫入失敗、讀回不符及回滾；這些執行正式 callback 的 API fixtures 不是客戶端。
- 醇熱十三個定向案例、Bloody Mary 四個案例，以及展示維護與語言路由的
  定向檢查已各在所屬修復工作區執行，完整必需套件由正式 PR CI 驗證。
- `tools/native/shaker-migration-probe.js` 在隔離完整主包／附屬包中使用
  真正 ItemStack 與箱子，執行舊 ID 遷移、正常保存／重啟、原生 PUT 回調。
  [結果與精確來源雜湊](https://github.com/burnt-tea-dev/kaleidoscope-tavern-unofficial/blob/1fc39a9aa16e31bdc7c0efe07ccb70c20a3e6f22/data/native-visual-api-efficiency-20261008.json)
  綁定被測 T130/W107 完整來源，僅附加兩個明列 observer 檔案及 import；
  不使用 SimulatedPlayer。
- 新來源追溯以精確檔案前後雜湊和追加審查層保留，舊歷史證據不改寫。
  發布 runtime 不讀取或執行歷史回投影。

長臂的全局攻擊／挖掘距離、既有仇恨清除、原生步高、穿牆輪廓、經驗
拾取冷卻、純相機 roll、任意特調 RGB 陰影及全視角材質一致性仍分別追蹤。
本批沒有以編譯成功、原生載入或靜態資產檢查宣稱它們已一比一完成。
