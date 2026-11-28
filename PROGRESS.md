# 太陽の涙、虚脱の空 — 正式公開までの全工程と進捗

> 作成日：2026-11-22（日）夜
> 最終更新：2026-11-29（日）昼 — v74 はアップロード待ち。サンプリングは来週 12/6 から（11/29 は見送り）
> 現在の最新：`index.html` v143 / `fetch.py` v74 作成済み・未アップロード（稼働中は v72、11/25 01:02〜） / `update.yml` v74 作成済み・未アップロード（`logs/`＋`sample.json`＋`samples/` をコミットする版）
> このファイルの使い方：GitHub のリポジトリ直下に置き、進捗が進むたびにチェックを更新する。

---

## 1. アプリ概要

| 項目 | 内容 |
|---|---|
| タイトル | 今日のそらと、僕のこころ ／ 太陽の涙、虚脱の空 |
| コンセプト | 詩の一行がメインで、実用的な天気（ライブカメラ静止画）を添えた詩のアプリ |
| 詩人 | 虚脱（きょだつ）／ 太陽（たいよう） |
| 対象都市 | 札幌・仙台・東京・名古屋・大阪・神戸・広島・福岡・那覇（9都市） |
| カメラ元 | Weathernews ライブカメラ（静止画を 30分おきに取得） |
| 詩の生成 | Gemini（画像を見て、その空に合う詩を作る） |
| 公開方法 | GitHub Pages（Source：Deploy from a branch） |
| デザイン | 背景：暖かい墨色 `#1c1917`／ 詩フォント：Yuji Syuku（しゅく）／ タイトルは1行・詩より大きく |

### 詩の強さ（4段階）

| レベル | 呼び名 | 公開範囲 | 内容の目安 |
|---|---|---|---|
| 0 | からっと | 一般公開 | 軽く、明るい |
| 1 | ほどよく | 一般公開 | ほどよい深さ |
| 2 | こいめ | 一般公開 | 濃いめ |
| 3 | 仙人級 | **作成者のみ・オンデマンド** | 80〜120字、1段落、最も深い |

> 原則：ふだんの自動更新は 0〜2 だけ作る。仙人級は毎回作らない。作りたいときだけ `FORCE_SENJIN=1` で、選んだ都市・時間帯だけ作る。

---

## 2. リポジトリ構成（現在）

```
.
├── index.html                  # 本体 v143
├── fetch.py                    # v74 作成済み・未アップロード（土台は v72。v73＋v74 追加、§3.2）
├── update.yml                  # v74 作成済み・未アップロード（`logs/`＋`sample.json`＋`samples/` をコミット、§4.10）
├── logs/                       # 履歴ログ（v71〜）
├── sample.json                 # 週1回サンプリングの直近1件（v74〜、来週 12/6 から）
├── samples/                    # 週1回サンプリングの画像凍結（v74〜、来週 12/6 から）
├── manual_poem_update.yml
├── manual_poem_update.py
├── generate_emergency_prompt.yml
├── data.json
├── images/
├── sw_final.js
├── config_final_fixed.json
├── manifest.json
└── PROGRESS.md                 # このファイル
```

### デプロイの注意（重要）

- GitHub Pages の Source は **「Deploy from a branch」**
- **`pages.yml` は追加しないこと**

### `update.yml` の入力（workflow_dispatch）

| 入力 | 意味 |
|---|---|
| `force_poem=1` | 詩を強制再生成 |
| `force_slot` | `morning` / `noon` / `evening` |
| `force_city` | `kobe` だけ等 |
| `force_senjin=1` | 仙人級をオンデマンドで作る |
| `force_sample_city` | v74 サンプリングを強制（ふだんは空のまま。来週からは自動なので使わない） |

---

## 3. これまでの作業履歴

### 3.2 `fetch.py`

| バージョン | 内容 | 状態 |
|---|---|---|
| v49〜v71 | 基本〜履歴ログ（§4.8 参照） | 完了 |
| v72 | v71 の2つのバグを直す：(1) `poem_ok` 記録なし、(2) 途中で切れた JSON を `truncated` として区別、`maxOutputTokens` 900→1200 | ✅ 2026-11-25 01:02 から稼働中 |
| v73 | 同一 run 内1回リトライ＋部分サルベージ | ✅ 作成済み・v74 に統合済み |
| v74 | v72 土台＋v73＋週1回サンプリング。`sample.json`＋`samples/`。`FORCE_SAMPLE_CITY` で強制可 | ✅ 作成済み・未アップロード。サンプリングは来週 12/6 `noon / sendai` から。11/29 の強制テストは見送り（神戸の朝の詩を変えないため） |

### 3.4 トラブルと原因（抜粋）

| 現象 | 原因 | 対応 |
|---|---|---|
| 11/26 夕・東京が未回収 | 途中で切れた JSON（`raw_len=24`）→ 503 | v73 のリトライ＋サルベージで対応済み・未検証 |
| 11/28 東京で `Extra data` | `json.loads` は1つの JSON しか読めない | v73 のサルベージで対応済み・未検証 |
| `update.yml` が `sample.json` / `logs/` を残さない | `git add data.json images/` だけだった | v74 の `update.yml` で `git add data.json images/ logs/ sample.json samples/` に修正 |

---

## 4. スケジュール・履歴ログ・サンプリング

### 4.4 v68 のスケジュール（現在）

```python
POEM_SCHEDULE = {
    6:  {"slot": "morning", "targets": ["kobe", "osaka"]},
    7:  {"slot": "morning", "targets": ["tokyo", "nagoya"]},
    8:  {"slot": "morning", "targets": ["fukuoka"]},
    9:  {"slot": "morning", "targets": ["kobe", "osaka", "tokyo", "nagoya", "fukuoka"]},
    10: {"slot": "morning", "targets": ["kobe", "osaka", "tokyo", "nagoya", "fukuoka"]},
    12: {"slot": "noon",    "targets": ["sapporo"]},
    13: {"slot": "noon",    "targets": ["sendai", "hiroshima"]},
    14: {"slot": "noon",    "targets": ["naha"]},
    17: {"slot": "noon",    "targets": ["sapporo", "sendai", "hiroshima", "naha"]},
    18: {"slot": "evening", "targets": ["kobe"]},
    19: {"slot": "evening", "targets": ["osaka"]},
    20: {"slot": "evening", "targets": ["tokyo"]},
    21: {"slot": "evening", "targets": ["kobe", "osaka", "tokyo"]},
}
```

### 4.8 履歴ログの仕組み（v71〜）

- `logs/YYYY-MM-DD.jsonl` に 1行ずつ追記、`logs/latest.json` に直近1回分
- 見る方法：`grep poem_fail logs/2026-11-24.jsonl`、`grep truncated logs/2026-11-24.jsonl`

### 4.9 v72 の稼働（11/25〜11/26）

- 詩の生成 26回中 `poem_ok` 20回、`poem_fail` 6回（503 が 3回、途中で切れた JSON が 3回）。失敗 6回のうち 5回は同日再試行で回収、未回収 1枠（11/26 夕・東京）
- 途中で切れた JSON は `raw_len=24〜72` で `finishReason=STOP`。トークン不足ではない

### 4.10 v73 / v74 の設計と今回の決定（2026-11-29）

**変えていない（v72 のまま）**
- `load_locations`、`fetch_weathernews`、`POEM_SCHEDULE`（9時あり）、`BUSY_HOURS=[15,16]`、`SELF-HEAL`、`cached-keep`、履歴ログ

**v73**
- `_salvage_partial()` で切れた JSON でも `"0":"..."` を拾い、4/6 以上で `poem_ok`
- 同一モデルで1回だけ即リトライ

**v74（週1回サンプリング）**
- `_maybe_sample` を `poem_ok` の直後に呼ぶ
- 日曜かつ今週の対象スロット・対象都市のときだけ `sample.json`＋`samples/` を残す
- 対象は `week_no % 9` で都市、`week_no % 3` でスロット。9週で9都市を一巡する

**今回の決定：サンプリングは来週 12/6 から**
- 11/29 は対象が `morning / tokyo` で、朝のスロットが過ぎていたため見送り
- 11/29 に `FORCE_SAMPLE_CITY=kobe` で強制テストをすると、神戸の朝の詩が書き変わるため、やらない
- 「日曜の最初の `poem_ok` を自動サンプルする」案は採用しない。もとのローテーションのままにする
- 来週日曜 12/6 は `noon / sendai` が対象。12:00 の自動実行でそのままサンプルが残る。手動は不要
- `update.yml` は v74 版に置き換えておくこと。`git add` に `sample.json` と `samples/` が入っていないと、サンプルが消える

**v74 のアップロード手順（残り）**
1. `fetch.py` を `fetch_v74_from_v72.py` で置き換える
2. `.github/workflows/update.yml` を `update_v74.yml` で置き換える
3. 次の自動実行で `logs/latest.json` が `version=v74` になっているか確認する
4. 来週日曜 12/6 に `sample.json` と `samples/` ができているか確認する

---

## 5. 現在の進捗状況（2026-11-29 昼時点）

### 5.1 完了していること

- [x] 9都市のライブカメラ静止画の取得（30分おき）
- [x] 詩の自動生成（0〜2、朝・昼・夕の3スロット）
- [x] 仙人級の分離（オンデマンドのみ）
- [x] 画面（v143）
- [x] スケジュール分散（v68）
- [x] 履歴ログの自動化（v71）
- [x] v72 の稼働確認（11/25 01:02〜）
- [x] **v73 / v74 の作成**：v72 土台＋リトライ・サルベージ＋週1回サンプリング
- [x] **v74 の `update.yml` の作成**：`logs/`＋`sample.json`＋`samples/` をコミットする版

### 5.2 作業中・未確認

- [ ] **v74 のアップロード**：`fetch.py`＋`update.yml` とも作成済み・未アップロード。置き換えたら `version=v74` で動くか確認する
- [ ] **v73 の検証**：11/26 夕・東京の `raw_len=24` 型と 11/28 東京の `Extra data` 型が拾えるか。アップロード後の `logs/` で `salvage` を見る
- [ ] **週1回サンプリングの検証**：来週日曜 12/6 `noon / sendai` で `sample.json`＋`samples/` ができるか。11/29 は見送り済み
- [ ] **部分パース（4/6・5/6）で `poem_ok` になった枠の表示確認**：11/26 福岡・朝（4/6）、那覇・昼（5/6）、神戸・夕（5/6）
- [ ] 仙人級オンデマンドの1回実行確認
- [ ] 検品パネル `?inspect=1` は未作成（次の作業）

**進捗の目安**

```
画面：██████████ 95%
詩の生成：██████████ 95%（v72 は稼働確認済み。v73 / v74 は作成済み・未アップロード）
安定稼働：████████░░ 80%（11/23〜11/26 の4日分は確認済み。v74 検証と来週のサンプリング確認が残り）
公開準備：███░░░░░░░ 30%
```

---

## 6. 正式公開までの全工程（抜粋）

### Phase 1 — 安定稼働（最優先）

- [ ] 1週間の連続稼働テスト
- [ ] エラー率の確認
  - [x] 途中で切れた JSON の早期 STOP 対策の設計 → v73 で作成済み。アップロード後の検証が残り
  - [ ] v74 の検証：`version=v74` で動くか
  - [ ] 来週 12/6 のサンプリング確認：`sample.json`＋`samples/` ができるか
  - [ ] 部分パース（4/6・5/6）の `data.json` 確認
- [ ] 仙人級の確認（`FORCE_SENJIN=1` で1回）

### Phase 2 — 画面・操作の最終確認

- [ ] 実機確認（PC＋スマホ）
- [ ] シェアの最終確認
- [ ] カメラの最終確認
- [ ] 検品パネル `?inspect=1`（v74 連携、未作成）

### Phase 3〜6

- [ ] PWA・OGP・SEO
- [ ] 法務・表示（出典・規約・プライバシー）
- [ ] 公開の準備（URL 固定・リポジトリ整理・README）
- [ ] 正式公開・公開後1週間の見守り

---

## 8. チェックリスト（公開直前に全部チェック）

```markdown
- [ ] index.html v143 が公開ブランチに入っている
- [ ] fetch.py v74 が公開ブランチに入っている（作成済み・未アップロード）
- [ ] update.yml v74 が公開ブランチに入っている（logs/＋sample.json＋samples/ をコミットする版）
- [ ] pages.yml を追加していない
- [ ] data.json が最新（9都市分、詩が欠けていない）
- [ ] 9都市の画像が更新されている
- [ ] スマホでタイトルが1行
- [ ] シェア（X / LINE / Instagram）が正しく開く
- [ ] Weathernews の出典が表示されている
- [ ] 利用規約・プライバシーが表示されている
- [ ] OGP・タイトル・説明文が入っている
- [ ] PWA アイコン（192 / 512）が表示される
- [ ] 公開 URL が固定されている
```

---

## 10. 参考

### ログを見る

- `grep poem_fail logs/2026-11-24.jsonl`
- `grep truncated logs/2026-11-24.jsonl`
- `grep salvage logs/2026-11-29.jsonl`

### サンプリングを見る（v74〜、来週 12/6 から）

- `sample.json`：直近の週1回サンプルの詩6編・モデル・画像パス
- `samples/`：凍結した画像（`samples/YYYY-MM-DD-slot-city.jpg`）
- ふだんは手動不要。来週日曜 12:00 の自動実行でできる

---

## 更新履歴（このファイル）

| 日付 | 内容 |
|---|---|
| 2026-11-22 | 初版作成 |
| 2026-11-23 夜 | 11/23 の1日分ログを反映。v69・v70 を追加 |
| 2026-11-24 夜 | v71・v72 を追加。履歴ログの自動化を記録 |
| 2026-11-28 朝 | v72 稼働中の実態に合わせ修正 |
| 2026-11-29 朝 | v73 / v74 を追加。同一 run 内リトライ＋部分サルベージ＋週1回サンプリング |
| 2026-11-29 昼 | v74 の `update.yml`（`logs/`＋`sample.json`＋`samples/` をコミット）を追加。サンプリングは来週 12/6 `noon / sendai` からに決定。11/29 の強制テストは神戸の朝の詩を変えるため見送り。「日曜の最初の poem_ok」案は採用せず、もとのローテーションのままにする |
