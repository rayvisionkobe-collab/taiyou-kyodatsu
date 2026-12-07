# ============================================================
 # fetch.py v79 - Weathernews版（YouTube版ではありません）
# v72 を土台に、そのまま維持 + v73 + v74 だけ足した版
# v79：詩の生成判定を「起動した時間に枠があるか」から「今日すでに到来した
#   最新の枠が未生成かどうか」に変えた（取りこぼし回収）。GitHub の定期実行は
#   数時間飛ぶことがあり（2026-12-07 は 11:21→20:57 の 9時間36分ゼロで、
#   18時 神戸・19時 大阪の夕方の枠が丸ごと欠けた）、時間一致だけに頼ると
#   その日の詩が二度と作られない。次にいつ起動しても、未生成の枠をその場で作る。
#   通常時に作る枠は v78 までと同一（ずらした時刻配分はそのまま生きる）。
#   BUSY_HOURS（15・16時）は従来どおり生成しない。
# v76：モデルの稼働探査を追加（3.5-flash-lite 以外のモデルを、ログにだけ記録して試す。
#   優先3モデルは時間帯を問わず1実行1モデルで先に確認し、全部の確認が済んだら
#   深夜帯に1夜1モデルのローテーションへ移る。結果は data.json に入れない）
# v77：神戸の詩と絵の蓄積を追加（詩の生成が成功した回だけ、archive/ に
#   絵変換した画像と note 書式のテキストを残す。変換は Pillow のみ、AI は使わない）
# v78：gemini-3.1-flash-lite を通常経路の避難先として組み込んだ（v76 の探査で
#   4/6 の成功を確認済み）。通常は 3.5-flash-lite が先、失敗したときだけ 3.1 に落とす
#   段階フォールバック。ローテーションはしない（全都市とも順序は固定）。
#   2.5-flash-lite（404）と 3-flash-preview（応答が途中で切れる）は使わない
# 実行したら最初に「Weathernews版 v79」と出ます。出なければ、古い fetch.py です
# - 画像は毎回取りに行く。詩は POEM_SCHEDULE の枠のうち、到来済みで未生成のものを作る
# - v71：履歴ログを自動で残す。毎回 logs/YYYY-MM-DD.jsonl に 1行ずつ追記して、
#   update.yml が logs/ もコミットする。Actions のログを手でコピーしなくてよくなる
#   1行 = 1イベント（image / skip / gemini_try / poem_ok / poem_fail / run_end）
#   logs/latest.json には直近の1回分だけ入る（ぱっと見用）
# - v72：v71 の2つのバグを直す
#   (1) poem_ok が記録されなかった（置き換えが効いていなかった）→ 20:23 東京・20:26 神戸・21:29 大阪が
#       gemini_try ok なのに poem_ok なしに見えた。生成自体は成功していた（次回で already evening -> keep になった）
#   (2) 大阪 19:03 の「no JSON」は、実は途中で切れた JSON（閉じ } なし）だった。MAX_TOKENS 疑い。
#       900 -> 1200 に増やして、切れた場合は truncated として finishReason と長めの raw を残す
# - v73：同一 run 内で1回だけ即リトライ + 部分サルベージ
#   (1) truncated / no JSON / json.loads 失敗のとき、同じ呼び出しを1回だけ即リトライする
#       （モデルを変えるのではなく、同じモデルでもう1回。11/28 東京の Extra data のような一過性を拾う）
#   (2) 切れた JSON でも "0":"..." "1":"..." を正規表現で拾ってサルベージする。
#       4/6 以上拾えたら poem_ok として保存する。salvage 数をログに残す
# - v74：週1回サンプリング検査（日曜の1スロット1都市、9週で9都市一巡）
#   sample.json + samples/YYYY-MM-DD-slot-city.jpg を残す。FORCE_SAMPLE_CITY で強制サンプル
# - 画像が取れなかった場所は、updated_at を古いままにする（新しいように見せない）
# - 東京は、元カメラ自体が 11/18 04:56 で止まっている（Weathernews側）
#   → その場合は、直接URLでも取れないので、赤いままが正しい
# - 那覇は、元は 11/19 05:29 で生きている。ページがJSでURLがHTMLにない場合、
#   直接URL（gvs.../1280/日時.jpg）を試すフォールバックを入れた
# ============================================================
import os, json, time, base64, datetime, requests, re, shutil
from pathlib import Path

print("Weathernews版 v79")

Path("images").mkdir(exist_ok=True)
Path("logs").mkdir(exist_ok=True)

# --- v71：履歴ログ ---
_HISTORY = []
_RUN_ID = ""
_RUN_TS = ""

def _hist(event, city="", city_ja="", slot="", model="", parsed="", error="", extra=None):
    rec = {
        "ts": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(),
        "run_id": _RUN_ID,
        "version": "v79",
        "event": event,
        "city": city,
        "city_ja": city_ja,
        "slot": slot,
        "model": model,
        "parsed": parsed,
        "error": (str(error)[:1000] if error else ""),
    }
    if extra:
        rec.update(extra)
    _HISTORY.append(rec)
    return rec

def _save_history(now_dt):
    if not _HISTORY:
        return
    try:
        Path("logs").mkdir(exist_ok=True)
        day = now_dt.strftime("%Y-%m-%d")
        p = Path(f"logs/{day}.jsonl")
        with p.open("a", encoding="utf-8") as f:
            for r in _HISTORY:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        summary = {
            "run_id": _RUN_ID,
            "ts": now_dt.isoformat(),
            "events": len(_HISTORY),
            "poem_ok": sum(1 for r in _HISTORY if r["event"] == "poem_ok"),
            "poem_fail": sum(1 for r in _HISTORY if r["event"] == "poem_fail"),
            "gemini_try": sum(1 for r in _HISTORY if r["event"] == "gemini_try"),
            "image_ok": sum(1 for r in _HISTORY if r["event"] == "image" and r.get("image_ok")),
            "image_fail": sum(1 for r in _HISTORY if r["event"] == "image" and not r.get("image_ok")),
            "records": _HISTORY,
        }
        Path("logs/latest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote logs/{day}.jsonl lines={len(_HISTORY)} + logs/latest.json")
    except Exception as e:
        print(f"history save fail: {e}")


# v70：3.6-flash が 4/4 で落ちるので外す（07:40 東京・名古屋で確認）
# v69：06:38 神戸の JSON パース失敗対応（mime 修正＋生テキスト表示）
# v68：休日バイアスを直す ＋ 仙人級なしの分を反映
# 11/22 の統計は、日曜（＋前後 3日は休日）のもの。昼 12時の山は、休日型。
# 平日は、夕方 18〜20時が混む（帰宅後に使う人が多い）。v67 は「夕方は空いてる」と
# 日曜の統計だけで決めて、18時に 2つ置いてたので、平日だと直撃する。直す。
# 仙人級を毎回作るのをやめた分（v64〜）：
#   v63 まで：LONG 呼びで 2＋3（仙人級）を作ってた。出力 1200トークン、仙人級が約4割
#   v64〜：普段は 0〜2 だけ。仙人級は FORCE_SENJIN=1 のときだけ、選んだ都市だけ
#   v65〜：0〜2 を 1回の呼びに。出力 900トークン、入力も 2回→1回に
# → 11/22 の統計は、まだ v64（2回呼び）のときのもの。v65 の 1回呼びは、まだ反映されてない
# → これから先は、統計の 22回より、さらに半分くらいになるはず
# 対策：
#   朝：6時 2つ / 7時 2つ / 8時 1つ / 9・10時 再試行（朝は平日・休日とも空いてる）
#   昼：12時 1つ / 13時 2つ / 14時 1つ / 17時 再試行（休日 12時ピークを避ける）
#   夕：18時 1つ / 19時 1つ / 20時 1つ / 21時 再試行（平日 夕方ピークを避ける。21時はピーク過ぎ）
POEM_SCHEDULE = {
    5:  {"slot": "morning", "targets": ["kobe", "osaka"]},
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
BUSY_HOURS = [15, 16]
GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview"]

def load_locations():
    return [
        {"id": "kobe", "name": "神戸", "lat": 34.69, "lon": 135.19, "weathernews_id": "7CDDE9067E16", "page_url": "https://weathernews.jp/onebox/livecam/kinki/hyogo/7CDDE9067E16/"},
        {"id": "osaka", "name": "大阪", "lat": 34.69, "lon": 135.50, "weathernews_id": "7CDDE90683C1", "page_url": "https://weathernews.jp/onebox/livecam/kinki/osaka/7CDDE90683C1/"},
        {"id": "sapporo", "name": "札幌", "lat": 43.06, "lon": 141.35, "weathernews_id": "7CDDE9068F23", "page_url": "https://weathernews.jp/onebox/livecam/hokkaido/douou/7CDDE9068F23/"},
        {"id": "tokyo", "name": "東京", "lat": 35.68, "lon": 139.76, "weathernews_id": "7CDDE90689B1", "page_url": "https://weathernews.jp/onebox/livecam/kanto/tokyo/7CDDE90689B1/"},
        {"id": "sendai", "name": "仙台", "lat": 38.26, "lon": 140.87, "weathernews_id": "7CDDE905CDB1", "page_url": "https://weathernews.jp/onebox/livecam/tohoku/miyagi/7CDDE905CDB1/"},
        {"id": "nagoya", "name": "名古屋", "lat": 35.18, "lon": 136.90, "weathernews_id": "7CDDE906BBEF", "page_url": "https://weathernews.jp/onebox/livecam/chubu/aichi/7CDDE906BBEF/"},
        {"id": "hiroshima", "name": "広島", "lat": 34.39, "lon": 132.45, "weathernews_id": "7CDDE908C8DC", "page_url": "https://weathernews.jp/onebox/livecam/chugoku/hiroshima/7CDDE908C8DC/"},
        {"id": "fukuoka", "name": "福岡", "lat": 33.59, "lon": 130.40, "weathernews_id": "7CDDE906F156", "page_url": "https://weathernews.jp/onebox/livecam/kyushu/fukuoka/7CDDE906F156/"},
        {"id": "naha", "name": "那覇", "lat": 26.21, "lon": 127.68, "weathernews_id": "7CDDE9086CB8", "page_url": "https://weathernews.jp/onebox/livecam/okinawa/7CDDE9086CB8/"},
    ]


def _detect_mime(data: bytes) -> str:
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:4] == b"RIFF" and b"WEBP" in data[:16]:
        return "image/webp"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/jpeg"

def _is_image(data: bytes) -> bool:
    if not data or len(data) < 1000:
        return False
    if data[:2] == b"\xff\xd8":
        return True
    if data[:4] == b"RIFF" and b"WEBP" in data[:16]:
        return True
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    return False

def _try_direct_guess(camera_id, out_path):
    """index.html と同じ直接URLを、10分刻みで直近1時間分試す"""
    now_jst = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    for back in (0, 10, 20, 30, 40, 50, 60):
        tt = now_jst - datetime.timedelta(minutes=back)
        tt = tt.replace(minute=(tt.minute // 10) * 10, second=0, microsecond=0)
        ts = tt.strftime("%Y%m%d%H%M00")
        for size in ("1280", "640"):
            for ext in ("jpg", "webp"):
                guess = f"https://gvs.weathernews.jp/livecam/{camera_id}/{size}/{ts}.{ext}"
                try:
                    rr = requests.get(guess, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
                    if rr.status_code == 200 and _is_image(rr.content):
                        Path(out_path).write_bytes(rr.content)
                        print(f"  direct guess ok {guess}")
                        return True
                except Exception:
                    pass
    return False

def fetch_weathernews(camera_id, out_path, page_url=None):
    """ウェザーニュース：ページから最新の画像URLを取る。なければ直接URLを試す"""
    try:
        if page_url:
            r = requests.get(page_url + ("&" if "?" in page_url else "?") + "v=" + str(int(datetime.datetime.now().timestamp())), timeout=12, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
            html = r.text
            urls = re.findall(r'https://gvs\.weathernews\.jp/livecam/[A-Za-z0-9_\-\./\?=&%]+', html)
            urls = [u for u in urls if camera_id in u]
            urls = [u for u in urls if ('.jpg' in u or '.jpeg' in u or 'image' in u or '1280' in u or '640' in u)]
            if urls:
                seen = []
                for u in urls:
                    if u not in seen:
                        seen.append(u)
                img_url = seen[-1]
                print(f"  livecam url: {img_url[:120]}")
                rr = requests.get(img_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
                if rr.status_code == 200 and _is_image(rr.content):
                    Path(out_path).write_bytes(rr.content)
                    return True, "ok"
                print(f"  image download fail {rr.status_code} len={len(rr.content)} ctype={rr.headers.get('Content-Type')} head={rr.content[:30]!r} -> 時刻をずらして再試行")
                m_ts = re.search(r'(20\d{12})', img_url)
                if m_ts:
                    base_ts = datetime.datetime.strptime(m_ts.group(1), "%Y%m%d%H%M%S")
                    for back in (10, 20, 30, 40, 50, 60):
                        tt2 = base_ts - datetime.timedelta(minutes=back)
                        ts2 = tt2.strftime("%Y%m%d%H%M00")
                        url2 = img_url[:m_ts.start()] + ts2 + img_url[m_ts.end():]
                        try:
                            rr2 = requests.get(url2, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
                            if rr2.status_code == 200 and _is_image(rr2.content):
                                Path(out_path).write_bytes(rr2.content)
                                print(f"  retry ok {url2}")
                                return True, "retry-ts"
                            print(f"  retry fail {ts2} len={len(rr2.content)} ctype={rr2.headers.get('Content-Type')} head={rr2.content[:30]!r}")
                        except Exception:
                            pass
            else:
                print("  no livecam url in page -> try direct guess")
            if _try_direct_guess(camera_id, out_path):
                return True, "direct-guess"
            return False, "no-url"
        if _try_direct_guess(camera_id, out_path):
            return True, "direct-guess"
        return False, "no-page"
    except Exception as e:
        print(f"  fetch_weathernews fail: {e} -> try direct guess")
        if _try_direct_guess(camera_id, out_path):
            return True, "direct-guess"
        return False, "error"

def fallback_poems(name, lat, lon):
    return {
        "kyodatsu": {
            "0": f"{name}の空は、今日も静かだ。",
            "1": f"{name}の空は、今日も静かだ。\n風が、遠くで何かを運んでくる。",
            "2": f"{name}の空は、今日も静かだ。\n風が、遠くで何かを運んでくる。\n曇りの午後、空だけが遠くへ行く。",
            "3": f"{name}の空は、今日も静かだ。風が、遠くで何かを運んでくる。曇りの午後、どこへも行けず、空だけが遠くへ行ってしまうような、虚脱の午後だった。",
        },
        "taiyou": {
            "0": f"{name}に、光が落ちている。",
            "1": f"{name}に、光が落ちている。\n海の向こうで、風が渡ろうとしている。",
            "2": f"{name}に、光が落ちている。\n海の向こうで、風が渡ろうとしている。\n晴れの光が、今日の空を包んでいる。",
            "3": f"{name}に、光が落ちている。海の向こうで、風が渡ろうとしている。晴れの光が、樹々を照らし、すべての存在を光に包むような、太陽の涙の午後だった。",
        },
    }

# --- v73：部分サルベージ ---
def _salvage_partial(text, levels):
    """切れた JSON / Extra data でも "0":"..." を拾う。返り値は {"kyodatsu": {...}, "taiyou": {...}}"""
    out = {"kyodatsu": {}, "taiyou": {}}
    for poet in ("kyodatsu", "taiyou"):
        m = re.search(r'"' + poet + r'"\s*:\s*\{', text)
        if not m:
            continue
        seg = text[m.start():m.start()+6000]
        for lv in levels:
            mm = re.search(r'"' + lv + r'"\s*:\s*"((?:[^"\\]|\\.)*)"', seg)
            if mm:
                try:
                    val = json.loads('"' + mm.group(1) + '"')
                except Exception:
                    val = mm.group(1)
                if val:
                    out[poet][lv] = val
    # senjin の 3 も拾う（levels に 3 があるとき）
    if "3" in levels:
        for poet in ("kyodatsu", "taiyou"):
            m = re.search(r'"' + poet + r'"\s*:\s*\{', text)
            if not m:
                continue
            seg = text[m.start():m.start()+6000]
            mm = re.search(r'"3"\s*:\s*"((?:[^"\\]|\\.)*)"', seg)
            if mm:
                try:
                    val = json.loads('"' + mm.group(1) + '"')
                except Exception:
                    val = mm.group(1)
                if val:
                    out[poet]["3"] = val
    return out

def _salvage_ok_count(salv, levels):
    ok = 0
    for poet in ("kyodatsu", "taiyou"):
        for lv in levels:
            if salv.get(poet, {}).get(lv):
                ok += 1
    return ok

def _call_gemini_for_levels(api_key, b64, place_name, slot_ja, slot_ban, levels, models, temp, max_tok, mime_type="image/jpeg"):
    lv_str = "、".join(levels)
    lv_desc = {"0": "0=からっと1行", "1": "1=ほどよく2行", "2": "2=こいめ3行", "3": "3=仙人級 長め1段落"}
    lv_line = " / ".join([lv_desc[lv] for lv in levels])
    prompt = "この画像は" + place_name + "のライブカメラの空と風景です。今は" + slot_ja + "です。" + slot_ban + "。画像をよく見て、中原中也風（kyodatsu）と宮沢賢治風（taiyou）の詩を、日本語で作ってください。\n"
    prompt += "条件：\n"
    prompt += "- 今回は濃淡 " + lv_line + " だけ作る\n"
    if set(levels) == {"0", "1", "2"}:
        prompt += "- 順序は、必ず 0 < 1 < 2 の長さにする。0 が一番短く、2 が一番長く、濃い。逆転は禁止\n"
        prompt += "- 0=からっと：1文だけ、約15文字、余白を残して、あっさり。詩人の特徴は一番薄く\n"
        prompt += "- 1=ほどよく：2文、約30文字、ほどよく\n"
        prompt += "- 2=こいめ：3文、約45文字、一番濃く、深く。詩人の特徴を一番強く\n"
        prompt += "- 3文とは、句点「。」が3つあること。1文の詩を 2 に入れない\n"
    if "3" in levels:
        prompt += "- 3=仙人級：長め1段落、約80文字、一番濃く\n"
    prompt += "- 1行目は空や雲や光の様子を具体的に\n"
    prompt += "- 2行目以降は風や音や気配を感じる言葉を\n"
    prompt += "- 酒・タバコ・ギャンブルなど、人間の嗜好品の話は入れない。空・雲・光・風・街の灯りを中心に\n"
    prompt += "- 天気の言葉（晴れ・曇り・雨・風など）を1つだけ入れる\n"
    prompt += "- 説明文・タイトル・謝罪・前置きは不要。```json の囲みも不要。JSONだけを返す\n"
    prompt += '- 返却形式は必ずこの形：{"kyodatsu": {"0": "...", "1": "..."}, "taiyou": {"0": "...", "1": "..."}} のように、今回の濃淡だけを入れる\n'
    for model in models:
        # v73：同一モデルで1回だけ即リトライ（attempt 0=初回、1=リトライ）
        for attempt in (0, 1):
            try:
                url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent?key=" + api_key
                payload = {"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": mime_type, "data": b64}}]}], "generationConfig": {"temperature": temp, "maxOutputTokens": max_tok}}
                r = requests.post(url, json=payload, timeout=60)
                if r.status_code == 404:
                    print("  gemini " + model + " 404 " + place_name + ": 次へ")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error="404 NotFound")
                    break
                if r.status_code == 429:
                    print("  gemini " + model + " 429 " + place_name + ": 20秒待って次へ")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error="429 TooManyRequests")
                    time.sleep(20)
                    break
                if r.status_code == 503:
                    print("  gemini " + model + " 503 " + place_name + ": 5秒待って次へ")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error="503 ServiceUnavailable")
                    time.sleep(5)
                    break
                if r.status_code != 200:
                    print("  gemini " + model + " status " + str(r.status_code) + ": " + r.text[:300])
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error=f"status {r.status_code}")
                    break
                try:
                    _rj = r.json()
                except Exception as e:
                    print(f"  gemini {model} {place_name}: response が JSON ではない {e} head={r.text[:300]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error=f"response not JSON: {e}")
                    break
                _cands = _rj.get("candidates", []) or []
                if not _cands:
                    print(f"  gemini {model} {place_name}: candidates が空（安全フィルター等） finish={_rj.get('promptFeedback')} raw={str(_rj)[:400]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error="candidates empty")
                    break
                _parts = _cands[0].get("content", {}).get("parts", []) or []
                if not _parts or not _parts[0].get("text"):
                    print(f"  gemini {model} {place_name}: text が空 finishReason={_cands[0].get('finishReason')} raw={str(_cands[0])[:400]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error="text empty")
                    break
                text = _parts[0]["text"].strip()
                if text.startswith("```"):
                    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
                    text = re.sub(r"\s*```\s*$", "", text)
                    text = text.strip()
                _finish = _cands[0].get("finishReason", "")
                m = re.search(r'\{.*\}', text, re.S)
                if m:
                    text = m.group(0)
                elif text.strip().startswith("{"):
                    # v73：閉じ } なしでもサルベージを試す。拾えれば poem_ok にする
                    salv = _salvage_partial(text, levels)
                    salv_ok = _salvage_ok_count(salv, levels)
                    print(f"  gemini {model} {place_name}: JSON が途中で切れた finishReason={_finish} len={len(text)} salvage={salv_ok} raw={text[:800]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=f"{salv_ok}/{len(levels)*2}", error=f"truncated JSON finishReason={_finish} len={len(text)} raw=" + text[:800], extra={"finishReason": _finish, "raw_len": len(text), "salvage": salv_ok, "attempt": attempt+1})
                    if salv_ok >= len(levels):
                        return salv, model
                    if attempt == 0:
                        print(f"  gemini {model} {place_name}: truncated のため同一モデルで1回リトライ")
                        continue
                    continue
                else:
                    print(f"  gemini {model} {place_name}: JSON なし（{{ がない） finishReason={_finish} raw={text[:500]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error=f"no JSON finishReason={_finish} raw=" + text[:800], extra={"finishReason": _finish, "raw_len": len(text), "salvage": 0, "attempt": attempt+1})
                    if attempt == 0:
                        print(f"  gemini {model} {place_name}: no JSON のため同一モデルで1回リトライ")
                        continue
                    continue
                try:
                    j = json.loads(text)
                except Exception as e:
                    # v73：json.loads 失敗でもサルベージ（Extra data 等）
                    salv = _salvage_partial(text, levels)
                    salv_ok = _salvage_ok_count(salv, levels)
                    print(f"  gemini {model} {place_name}: json.loads 失敗 {e} salvage={salv_ok} raw={text[:500]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=f"{salv_ok}/{len(levels)*2}", error=f"json.loads fail: {e} raw=" + text[:800], extra={"finishReason": _cands[0].get("finishReason",""), "raw_len": len(text), "salvage": salv_ok, "attempt": attempt+1})
                    if salv_ok >= len(levels):
                        return salv, model
                    if attempt == 0:
                        print(f"  gemini {model} {place_name}: json.loads 失敗のため同一モデルで1回リトライ")
                        continue
                    continue
                ok = 0
                for poet in ("kyodatsu", "taiyou"):
                    for lv in levels:
                        if j.get(poet, {}).get(lv):
                            ok += 1
                print("  gemini ok " + place_name + " model=" + model + " levels=" + lv_str + " parsed=" + str(ok) + "/" + str(len(levels)*2) + " temp=" + str(temp))
                _hist("gemini_try", city_ja=place_name, model=model, parsed=f"{ok}/{len(levels)*2}", error="" if ok >= len(levels) else "parsed insufficient", extra={"ok": True, "levels": lv_str, "finishReason": _finish, "raw_len": len(text), "salvage": 0, "attempt": attempt+1})
                if ok >= len(levels):
                    return j, model
                else:
                    print(f"  gemini {model} {place_name}: parsed が足りない {ok}/{len(levels)*2} raw={text[:500]!r}")
                    _hist("gemini_try", city_ja=place_name, model=model, parsed=f"{ok}/{len(levels)*2}", error="parsed insufficient")
                    if attempt == 0:
                        continue
                    break
            except Exception as e:
                print("  gemini fail " + place_name + " model=" + model + " levels=" + lv_str + ": " + str(e))
                _hist("gemini_try", city_ja=place_name, model=model, parsed=0, error=str(e))
                if attempt == 0:
                    continue
                break
            # このモデルで成功しなかったら次モデルへ。attempt ループはここで抜ける
            break
    return None, "fail"


def generate_senjin(image_path, place_name, lat, lon, slot="morning"):
    """仙人級（3）だけを、Gemini 3.8 優先で作る。私が作りたいときに、作りたい都市だけ。"""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None, "fallback-no-key"
    try:
        b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
    except Exception as e:
        print(f"  senjin image fail {e}")
        return None, "fallback-no-image"
    slot_ja = {"morning": "朝（6〜10時）", "noon": "昼（11〜15時）", "evening": "夕方（18〜20時）"}.get(slot, slot)
    slot_ban = {"morning": "夕暮れ・夕方・夕日・黄昏・宵・日暮れ・夕焼けなどの夕方の言葉は、絶対に使わない", "noon": "夕暮れ・夕方・夕日・黄昏・朝日・朝霧・夜明けなどの朝夕の言葉は、絶対に使わない", "evening": "朝日・朝霧・夜明け・朝の光などの朝の言葉は、絶対に使わない"}.get(slot, "")
    SENJIN_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview"]
    _mime = _detect_mime(Path(image_path).read_bytes() if Path(image_path).exists() else b"")
    j, m = _call_gemini_for_levels(api_key, b64, place_name, slot_ja, slot_ban, ["3"], SENJIN_MODELS, 0.95, 1200, mime_type=_mime)
    if j is None:
        return None, "fail"
    _rep = {"morning": {"夕暮れ": "夜明け", "夕方": "朝", "夕日": "朝日", "黄昏": "夜明け", "宵": "朝", "日暮れ": "夜明け", "夕焼け": "朝焼け"}, "noon": {"夕暮れ": "昼", "夕方": "昼", "夕日": "昼の光", "黄昏": "昼", "夜明け": "朝", "朝日": "昼の光"}, "evening": {"朝日": "夕日", "朝霧": "夕霧", "夜明け": "夕暮れ", "朝の光": "夕の光"}}.get(slot, {})
    for _poet in ("kyodatsu", "taiyou"):
        _txt = j.get(_poet, {}).get("3", "") or ""
        for _k, _v in _rep.items():
            if _k in _txt:
                _txt = _txt.replace(_k, _v)
        if _poet not in j:
            j[_poet] = {}
        j[_poet]["3"] = _txt
    return j, m

def generate_poems(image_path, place_name, lat, lon, loc_index=0, slot="morning"):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("  gemini: no API key -> fallback")
        return fallback_poems(place_name, lat, lon), "fallback-no-key"
    try:
        b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
    except Exception as e:
        print(f"  gemini: image read fail {e}")
        return fallback_poems(place_name, lat, lon), "fallback-no-image"
    # v78：段階フォールバック。通常は 3.5-flash-lite、失敗したときだけ 3.1-flash-lite。
    # ローテーションはしない（v68 で廃止した設計に戻さない）。全都市とも順序は固定
    ALL_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    _m = list(ALL_MODELS)
    slot_ja_tmp = {"morning": "朝（6〜10時）", "noon": "昼（11〜15時）", "evening": "夕方（18〜20時）"}.get(slot, slot)
    slot_ban_tmp = {"morning": "夕暮れ・夕方・夕日・黄昏・宵・日暮れ・夕焼けなどの夕方の言葉は、絶対に使わない", "noon": "夕暮れ・夕方・夕日・黄昏・朝日・朝霧・夜明けなどの朝夕の言葉は、絶対に使わない", "evening": "朝日・朝霧・夜明け・朝の光などの朝の言葉は、絶対に使わない"}.get(slot, "")
    _mime = _detect_mime(Path(image_path).read_bytes() if Path(image_path).exists() else b"")
    print(f"  gemini mime={_mime} {place_name} image={image_path}")
    _j, _model = _call_gemini_for_levels(api_key, b64, place_name, slot_ja_tmp, slot_ban_tmp, ["0", "1", "2"], _m, 0.7, 1200, mime_type=_mime)
    if _j is None:
        return fallback_poems(place_name, lat, lon), "fallback-all-fail"
    _merged = {"kyodatsu": {}, "taiyou": {}}
    for _poet in ("kyodatsu", "taiyou"):
        for _lv in ("0", "1", "2"):
            if _j and _j.get(_poet, {}).get(_lv):
                _merged[_poet][_lv] = _j[_poet][_lv]
    for _poet in ("kyodatsu", "taiyou"):
        _vals = [_merged[_poet].get(_lv, "") for _lv in ("0", "1", "2")]
        if all(_vals):
            _sorted = sorted(_vals, key=lambda x: len(x))
            if _vals != _sorted:
                print(f"  order fix {place_name} {_poet}: {[len(v) for v in _vals]} -> {[len(v) for v in _sorted]}")
                for _i, _lv in enumerate(("0", "1", "2")):
                    _merged[_poet][_lv] = _sorted[_i]
    for _poet in ("kyodatsu", "taiyou"):
        for _lv in ("0", "1", "2", "3"):
            if _lv not in _merged[_poet] or not _merged[_poet][_lv]:
                _fb = fallback_poems(place_name, lat, lon)
                _merged[_poet][_lv] = _fb[_poet][_lv]
    _rep = {"morning": {"夕暮れ": "夜明け", "夕方": "朝", "夕日": "朝日", "黄昏": "夜明け", "宵": "朝", "日暮れ": "夜明け", "夕焼け": "朝焼け"}, "noon": {"夕暮れ": "昼", "夕方": "昼", "夕日": "昼の光", "黄昏": "昼", "夜明け": "朝", "朝日": "昼の光"}, "evening": {"朝日": "夕日", "朝霧": "夕霧", "夜明け": "夕暮れ", "朝の光": "夕の光"}}.get(slot, {})
    for _poet in ("kyodatsu", "taiyou"):
        for _lv in ("0", "1", "2", "3"):
            _txt = _merged[_poet][_lv] or ""
            for _k, _v in _rep.items():
                if _k in _txt:
                    _txt = _txt.replace(_k, _v)
            _merged[_poet][_lv] = _txt
    return _merged, _model

# --- v76：モデルの稼働探査 ---
# 3.5-flash-lite 以外のモデルが本番の画像・プロンプトで動くかを、ログにだけ残して試す。
# 優先フェーズ：下の3モデルを、時間帯を問わず1実行に1モデルずつ先に確認する
#   （各モデル、成功が全ログで1回確認できるまで。失敗したモデルはその日は再試行しない）。
# 優先が終わったら：深夜帯（0〜4時）に1夜1モデル、全6モデルのローテーションに移る。
# FORCE_PROBE=1 のときは時間帯・当日済みチェックを無視して1モデル試す。
PROBE_PRIORITY_MODELS = ["gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-3-flash-preview"]
PROBE_ROTATION_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.1-flash-lite",
                         "gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
PROBE_IMAGE = "images/kobe.jpg"

def _probe_scan(now_dt):
    """全ログから probe 成功済みモデルを、今日のログから probe 済みモデルを集める"""
    ok_all, done_today = set(), set()
    today_name = f"{now_dt.strftime('%Y-%m-%d')}.jsonl"
    try:
        files = sorted(Path("logs").glob("*.jsonl"))
    except Exception:
        files = []
    for p in files:
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        for line in lines:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("event") != "probe" or not r.get("model"):
                continue
            if p.name == today_name:
                done_today.add(r["model"])
            if not r.get("error"):
                ok_all.add(r["model"])
    return ok_all, done_today

def _probe_models_once(now_dt):
    api_key = os.environ.get("GEMINI_API_KEY")
    img = Path(PROBE_IMAGE)
    if not api_key or not img.exists():
        return
    force = os.environ.get("FORCE_PROBE", "").lower() in ("1", "true", "yes")
    ok_all, done_today = _probe_scan(now_dt)
    target, phase = None, ""
    for m in PROBE_PRIORITY_MODELS:
        if m not in ok_all and (force or m not in done_today):
            target, phase = m, "priority"
            break
    if target is None:
        # 優先フェーズが終わっていない（今日の試行済み）なら、今夜はここまで
        if any(m not in ok_all for m in PROBE_PRIORITY_MODELS) and not force:
            return
        if not force:
            if not (0 <= now_dt.hour <= 4):
                return
            if done_today:
                return
        target = PROBE_ROTATION_MODELS[now_dt.toordinal() % len(PROBE_ROTATION_MODELS)]
        phase = "nightly"
    try:
        raw = img.read_bytes()
        b64 = base64.b64encode(raw).decode()
        _mime = _detect_mime(raw)
    except Exception as e:
        print(f"  probe: image read fail {e}")
        return
    slot_ja = "夜（0〜4時）"
    slot_ban = "朝日・朝霧・夜明け・夕日・夕焼けなどの朝夕の言葉は、絶対に使わない"
    _t0 = time.time()
    try:
        _j, _m = _call_gemini_for_levels(api_key, b64, "PROBE-神戸", slot_ja, slot_ban,
                                         ["0", "1", "2"], [target], 0.7, 1200, mime_type=_mime)
    except Exception as e:
        _j = None
        print(f"  probe {target}: exception {e}")
    _ms = int((time.time() - _t0) * 1000)
    filled = 0
    if _j:
        for _poet in ("kyodatsu", "taiyou"):
            for _lv in ("0", "1", "2"):
                if _j.get(_poet, {}).get(_lv):
                    filled += 1
    print(f"  probe {target} phase={phase}: filled={filled}/6 latency_ms={_ms}")
    _hist("probe", city="probe", city_ja="探査", slot="night", model=target,
          parsed=f"{filled}/6", error="" if _j else "probe fail",
          extra={"latency_ms": _ms, "phase": phase, "image": PROBE_IMAGE})


# --- v74：週1回サンプリング ---
def _maybe_sample(date_str, slot, key, name, poems, model, image_path):
    """日曜かつ今週の対象スロット・対象都市のときだけ sample.json + samples/ を残す"""
    today = datetime.date.today()
    week_no = today.isocalendar()[1]
    _slots = ["morning", "noon", "evening"]
    _cities = [l["id"] for l in load_locations()]
    target_slot = _slots[week_no % 3]
    target_city = _cities[week_no % 9]
    force_city = os.environ.get("FORCE_SAMPLE_CITY", "").strip()
    is_target = False
    if force_city and key == force_city:
        is_target = True
    elif today.weekday() == 6 and slot == target_slot and key == target_city:
        is_target = True
    if not is_target:
        return
    Path("samples").mkdir(exist_ok=True)
    sample_image = f"samples/{date_str}-{slot}-{key}.jpg"
    try:
        if Path(image_path).exists():
            shutil.copy(str(image_path), sample_image)
    except Exception:
        sample_image = image_path
    sample = {
        "date": date_str,
        "slot": slot,
        "city": key,
        "city_ja": name,
        "image": sample_image,
        "poems": poems,
        "model": model,
        "sampled_at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(),
        "version": "v79",
    }
    Path("sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
    _hist("sample", city=key, city_ja=name, slot=slot, model=model, extra={"sample_image": sample_image})

# --- v77：神戸の詩と絵の蓄積（詩の生成が成功した回だけ、archive/ へ残す） ---
_ARCHIVE_WMAP = {0: "晴", 1: "晴", 2: "曇", 3: "曇", 45: "霧", 48: "霧", 51: "雨", 53: "雨", 55: "雨", 56: "雨", 57: "雨", 61: "雨", 63: "雨", 65: "雨", 66: "雨", 67: "雨", 71: "雪", 73: "雪", 75: "雪", 77: "雪", 80: "雨", 81: "雨", 82: "雨", 85: "雪", 86: "雪", 95: "雨", 96: "雨", 99: "雨"}

def _kanji_num(n):
    K = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九"]
    if n < 10:
        return K[n]
    if n < 20:
        return "十" + K[n - 10]
    return K[n // 10] + "十" + K[n % 10]

def _feeling_from_poem(t):
    # 気持ちは気温ではなく、詩（中原のこいめ）のトーンから決める
    if not t:
        return "こころはゆらぐ"
    def has(*ws):
        return any(w in t for w in ws)
    if has("冷た", "寒", "凍", "冷え", "霜", "氷"):
        return "こころは凍える"
    if has("光", "輝", "晴", "明る"):
        return "こころはほどける"
    if has("雨", "涙", "濡", "しずく"):
        return "こころはしずむ"
    if has("曇", "にご", "薄汚", "どんより", "霧"):
        return "こころはにごる"
    if has("静か", "しずか", "静けさ"):
        return "こころは静まる"
    if has("温", "暖", "あたた"):
        return "こころはあたたまる"
    return "こころはゆらぐ"

def _weather_word_kobe():
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast?latitude=34.69&longitude=135.19&current=weather_code&timezone=Asia%2FTokyo", timeout=15)
        code = r.json().get("current", {}).get("weather_code")
        return _ARCHIVE_WMAP.get(code, "曇")
    except Exception as e:
        print(f"archive: weather fail: {e}")
        return ""

def _to_painting(src_path, dst_path):
    # AI は使わない。Pillow の色調整＋縮小拡大（柔らかく）＋階調圧縮＋下部の温かい色
    from PIL import Image, ImageEnhance, ImageOps
    im = Image.open(src_path).convert("RGB")
    if im.width > 1080:
        im = im.resize((1080, round(im.height * 1080 / im.width)), Image.LANCZOS)
    im = ImageEnhance.Color(im).enhance(1.25)
    im = ImageEnhance.Contrast(im).enhance(1.08)
    im = ImageEnhance.Brightness(im).enhance(1.02)
    small = im.resize((max(2, round(im.width * 0.55)), max(2, round(im.height * 0.55))), Image.LANCZOS)
    im = small.resize(im.size, Image.BICUBIC)
    im = ImageOps.posterize(im, 3)
    W, H = im.size
    grad = Image.linear_gradient("L").resize((W, H))
    alpha = grad.point(lambda v: int(max(0.0, (v / 255.0 - 0.4) / 0.6) * 31))
    orange = Image.new("RGB", (W, H), (255, 120, 40))
    im = Image.composite(orange, im, alpha)
    im.save(dst_path, "JPEG", quality=85)

def archive_kobe(image_path, poems, slot, now_dt):
    try:
        poem = ((poems or {}).get("kyodatsu") or {}).get("2") or ""
        if not poem:
            print("archive: 中原のこいめが無いので蓄積しません")
            return
        base = Path("archive") / f"{now_dt.strftime('%Y-%m-%d')}_kobe_{slot}"
        jpg, txt = str(base) + ".jpg", str(base) + ".txt"
        if Path(jpg).exists():
            print(f"archive: {jpg} は既にあるので飛ばします")
            return
        Path("archive").mkdir(exist_ok=True)
        _to_painting(image_path, jpg)
        cond = _weather_word_kobe()
        feel = _feeling_from_poem(poem)
        head = " ".join(x for x in [f"{_kanji_num(now_dt.month)}月{_kanji_num(now_dt.day)}日", "神戸", cond, feel] if x)
        Path(txt).write_text(head + "\n" + poem + "\n", encoding="utf-8")
        print(f"archive: saved {jpg} / {txt} head={head}")
        _hist("archive", city="kobe", city_ja="神戸", slot=slot or "", extra={"archive_jpg": jpg, "archive_txt": txt, "head": head})
    except Exception as e:
        print(f"archive fail（続行します）: {e}")
        try:
            _hist("archive_fail", city="kobe", slot=slot or "", error=str(e)[:300])
        except Exception:
            pass

def main():
    global _RUN_ID, _RUN_TS
    now_dt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    _RUN_ID = now_dt.strftime("%Y%m%d-%H%M%S")
    _RUN_TS = now_dt.isoformat()
    now = now_dt.isoformat()
    hour = now_dt.hour
    print(f"now JST {now} hour={hour} FORCE_POEM={os.environ.get('FORCE_POEM')}")
    _hist("run_start", slot="", extra={"hour": hour, "force_poem": os.environ.get("FORCE_POEM",""), "force_slot": os.environ.get("FORCE_SLOT",""), "force_city": os.environ.get("FORCE_CITY",""), "force_senjin": os.environ.get("FORCE_SENJIN","")})
    old = {}
    if Path("data.json").exists():
        try:
            old = json.loads(Path("data.json").read_text(encoding="utf-8"))
        except Exception as e:
            print(f"old data.json read fail: {e}")
            old = {}
    old_locs = old.get("locations", {}) if isinstance(old, dict) else {}
    data = {"updated_at": now, "locations": {}}
    _force = os.environ.get("FORCE_POEM", "").lower() in ("1", "true", "yes")
    _force_slot = os.environ.get("FORCE_SLOT", "").strip()
    _force_city = os.environ.get("FORCE_CITY", "").strip()
    sched = POEM_SCHEDULE.get(hour)
    if hour in BUSY_HOURS and not _force:
        print(f"BUSY_HOUR {hour}: 詩は作らない（画像だけ）")
        sched = None
    # v79：取りこぼし回収。今日すでに到来した枠のうち、各都市の最新の枠を
    # 「作るべき枠（due）」とする。起動が何時間飛んでも、次の実行が拾う。
    due = {}
    if not _force and hour not in BUSY_HOURS:
        for _h in sorted(POEM_SCHEDULE):
            if _h > hour:
                break
            for _c in POEM_SCHEDULE[_h]["targets"]:
                due[_c] = POEM_SCHEDULE[_h]["slot"]
        if due:
            print(f"v79 due (到来済みの最新枠): {due}")
    if _force:
        print(f"FORCE_POEM=1: スケジュールを無視して生成します slot={_force_slot or '(時間から決める)'} city={_force_city or '(全部)'}")
        if _force_slot in ("morning", "noon", "evening"):
            _slot = _force_slot
        elif 6 <= hour <= 10:
            _slot = "morning"
        elif 11 <= hour <= 17:
            _slot = "noon"
        elif 18 <= hour <= 20:
            _slot = "evening"
        else:
            _slot = "morning" if hour < 12 else ("noon" if hour < 18 else "evening")
        sched = {"slot": _slot, "targets": [l["id"] for l in load_locations()]}
    for loc_index, loc in enumerate(load_locations()):
        key = loc["id"]
        name = loc["name"]
        out = f"images/{key}.jpg"
        existing = old_locs.get(key, {})
        ok, status = fetch_weathernews(loc["weathernews_id"], out, loc["page_url"])
        _hist("image", city=key, city_ja=name, slot=(sched["slot"] if (_force and sched) else due.get(key, "")), extra={"image_ok": bool(ok), "status": status, "image_path": out})
        do_gen = False
        slot = None
        _skip_reason = ""
        if _force_city and key != _force_city:
            _skip_reason = f"FORCE_CITY={_force_city} のため、対象外"
        elif _force and sched and key in sched["targets"]:
            slot = sched["slot"]
            if existing.get("poem_date") == now[:10] and existing.get("poem_slot") == slot and existing.get("poems") and not _force:
                _skip_reason = f"poem already {now[:10]} {slot} -> keep（生成しません）"
                do_gen = False
            else:
                do_gen = True
        elif due.get(key):
            # v79：到来済みの最新枠が未生成なら、この実行で作る
            slot = due[key]
            if existing.get("poem_date") == now[:10] and existing.get("poem_slot") == slot and existing.get("poems"):
                _skip_reason = f"poem already {now[:10]} {slot} -> keep（生成しません）"
                do_gen = False
            else:
                do_gen = True
                print(f"{key}: CATCH-UP due slot={slot} を hour={hour} の実行で回収します")
        else:
            if hour in BUSY_HOURS and not _force:
                _skip_reason = f"BUSY_HOUR {hour}: 詩は作らない（画像だけ）"
            elif not due:
                _skip_reason = f"hour={hour} 時点で、今日の生成枠はまだ来ていない → 生成しません"
            else:
                _skip_reason = f"key={key} は今日の POEM_SCHEDULE の対象にない → 生成しません"
        if not do_gen:
            print(f"{key}: SKIP {_skip_reason}")
            _hist("skip", city=key, city_ja=name, slot=(sched["slot"] if (_force and sched) else due.get(key, "")), extra={"reason": _skip_reason})
        if not do_gen and existing.get("poems") and existing.get("poem_slot") in ("morning", "noon", "evening"):
            _ban2 = {"morning": ["夕暮れ","夕方","夕日","黄昏","夕焼け"], "noon": ["夕暮れ","夕方","夕日","黄昏"], "evening": ["朝日","夜明け"]}.get(existing.get("poem_slot"), [])
            _all = ""
            for _p in ("kyodatsu", "taiyou"):
                for _lv in ("0","1","2","3"):
                    _all += existing["poems"].get(_p, {}).get(_lv, "") or ""
            if any(w in _all for w in _ban2):
                print(f"{key}: SELF-HEAL 既存の詩に禁止ワードあり → 作り直します")
                do_gen = True
                slot = existing.get("poem_slot")
                _skip_reason = ""
        if do_gen:
            print(f"{key}: poem slot={slot} gen...")
            poems, model = generate_poems(out, name, loc.get("lat"), loc.get("lon"), loc_index=loc_index, slot=slot)
            if existing.get("poems"):
                for _p in ("kyodatsu", "taiyou"):
                    _old3 = existing["poems"].get(_p, {}).get("3")
                    if _old3:
                        poems[_p]["3"] = _old3
            if os.environ.get("FORCE_SENJIN", "").lower() in ("1", "true", "yes"):
                _fc = os.environ.get("FORCE_CITY", "").strip()
                if not _fc or _fc == key:
                    _ss = os.environ.get("FORCE_SLOT", "").strip() or slot
                    print(f"{key}: SENJIN on-demand slot={_ss} model=3.8優先")
                    _sj, _sm = generate_senjin(out, name, loc.get("lat"), loc.get("lon"), slot=_ss)
                    if _sj:
                        for _p in ("kyodatsu", "taiyou"):
                            if _sj.get(_p, {}).get("3"):
                                poems[_p]["3"] = _sj[_p]["3"]
                        model = model + "+" + _sm + "(senjin)"
                    else:
                        print(f"{key}: SENJIN fail -> 既存の 3 を残す")
            if model.startswith("fallback") and existing.get("poems"):
                poems, model = existing["poems"], "cached-keep"
                print(f"{key}: gemini fail -> cached-keep, poem_date は更新しない（次の時間に再試行）")
                _hist("poem_fail", city=key, city_ja=name, slot=slot or "", model=model, error="gemini fail -> cached-keep")
                poem_date = existing.get("poem_date", "")
                poem_slot = existing.get("poem_slot", "")
            else:
                poem_date = now[:10]
                poem_slot = slot
                if key == "kobe" and not str(model).startswith("fallback"):
                    archive_kobe(out, poems, slot, now_dt)
        else:
            if existing.get("poems"):
                poems, model = existing["poems"], "cached"
                poem_date = existing.get("poem_date", now[:10])
                poem_slot = existing.get("poem_slot", slot or "")
            else:
                poems, model = fallback_poems(name, loc.get("lat"), loc.get("lon")), "fallback-hourly"
                poem_date = now[:10]
                poem_slot = slot or ""
        _img_updated = now if ok else existing.get("updated_at", now)
        data["locations"][key] = {
            "image": out if (ok or existing.get("image")) else "",
            "poems": poems,
            "model": model,
            "updated_at": _img_updated,
            "status": status if ok else ("no-image" if not existing.get("image") else "keep-old"),
            "poem_date": poem_date,
            "poem_slot": poem_slot,
            "page_url": loc["page_url"],
        }
        print(f"{key}: image_ok={ok} status={data['locations'][key]['status']} poem slot={poem_slot} model={model}")
        if do_gen and not model.startswith("cached-keep") and not model.startswith("fallback"):
            _hist("poem_ok", city=key, city_ja=name, slot=poem_slot, model=model, extra={"image_ok": bool(ok), "status": data["locations"][key]["status"]})
            # v74：週1回サンプリングは poem_ok の直後に
            _maybe_sample(now[:10], poem_slot, key, name, poems, model, out)
        elif do_gen and model.startswith("fallback"):
            _hist("poem_fail", city=key, city_ja=name, slot=poem_slot, model=model, error="fallback (no existing poems)")
        if do_gen:
            time.sleep(10)
    # v76：モデルの稼働探査（ログにだけ残す。data.json には影響なし）
    _probe_models_once(now_dt)
    Path("data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote data.json updated_at={now} locations={len(data['locations'])}")
    _hist("run_end", extra={"locations": len(data["locations"])})
    _save_history(now_dt)

if __name__ == "__main__":
    main()
