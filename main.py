import base64
import copy
import datetime
import glob
import hashlib
import json
import mimetypes
import os
import random
import shutil
import urllib.parse
import feedparser
import requests
from bs4 import BeautifulSoup
from openai import OpenAI
from playwright.sync_api import sync_playwright

WEBHOOK_URL = os.environ["WECOM_WEBHOOK_URL"]
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com").strip()
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat").strip()
PAGES_URL = os.environ.get("PAGES_URL", "").strip()

# 三个版块对应的 Openverse 正版摄影搜索词与画幅比例（免注册、免 Key）
PHOTO_THEMES = {
    "sec1": ("tall", ["tea cup wellness", "morning sunlight nature", "healthy tea", "park morning"]),
    "sec2": ("wide", ["hospital doctor", "medical clinic", "stethoscope", "surgery hospital"]),
    "sec3": ("tall", ["laboratory microscope", "medical research", "science laboratory", "medicine"]),
}


def load_config():
    with open("config.json", "r", encoding="utf-8") as f:
        return json.load(f)


def fetch_news(queries, limit=18):
    items, seen = [], set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    for q in queries:
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
        try:
            resp = requests.get(rss_url, headers=headers, timeout=15)
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:8]:
                raw_title = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                if " - " in raw_title:
                    title, source = raw_title.rsplit(" - ", 1)
                else:
                    title = raw_title
                    source = entry.get("source", {}).get("title", "上海医疗资讯")
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                if title and title not in seen:
                    seen.add(title)
                    items.append({"title": title.strip(), "summary": summary[:180], "source": source.strip()})
        except Exception as e:
            print(f"Google News 抓取失败 ({q}): {e}")

    print(f"✅ 本次共抓取到 {len(items)} 条真实上海医疗资讯")
    return items[:limit]


def fetch_openverse_image(slot_key):
    """免 Key 抓取 Openverse 正版高清摄影图"""
    aspect, keywords = PHOTO_THEMES[slot_key]
    query = random.choice(keywords)
    url = (
        f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(query)}"
        f"&category=photograph&aspect_ratio={aspect}&page_size=15"
    )
    headers = {"User-Agent": "ShanghaiMedDaily/1.0"}
    try:
        resp = requests.get(url, headers=headers, timeout=15).json()
        results = resp.get("results", [])
        random.shuffle(results)
        for item in results[:5]:
            img_url = item.get("thumbnail") or item.get("url")
            if not img_url:
                continue
            r = requests.get(img_url, headers=headers, timeout=15)
            if r.status_code == 200 and len(r.content) > 8000:
                print(f"🖼️ {slot_key} 已从 Openverse 获取美图 ({query})")
                return r.content
    except Exception as e:
        print(f"Openverse 获取 {slot_key} 失败: {e}")
    return None


def fetch_bing_wallpaper():
    """保底：免 Key 抓取必应近 8 天精选高清摄影"""
    try:
        url = "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8&mkt=zh-CN"
        data = requests.get(url, timeout=12).json()
        imgs = data.get("images", [])
        if imgs:
            chosen = random.choice(imgs)
            img_url = "https://www.bing.com" + chosen["url"]
            r = requests.get(img_url, timeout=15)
            if r.status_code == 200:
                return r.content
    except Exception as e:
        print(f"Bing 壁纸保底失败: {e}")
    return None


def prepare_images(day_index):
    """优先 Openverse 主题美图 -> 其次必应精选壁纸 -> 最后本地 assets/ 图库"""
    web_imgs, data_uri_imgs = {}, {}
    os.makedirs("docs/assets", exist_ok=True)

    for key in ["sec1", "sec2", "sec3"]:
        img_bytes = fetch_openverse_image(key) or fetch_bing_wallpaper()
        if img_bytes:
            out_path = os.path.join("docs/assets", f"{key}_daily.jpg")
            with open(out_path, "wb") as f:
                f.write(img_bytes)
            web_imgs[key] = f"./assets/{key}_daily.jpg?d={day_index}"
            b64 = base64.b64encode(img_bytes).decode("utf-8")
            data_uri_imgs[key] = f"data:image/jpeg;base64,{b64}"
            continue

        matches = sorted(
            f for f in glob.glob(f"assets/{key}*")
            if os.path.splitext(f)[1].lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
        if matches:
            chosen = matches[day_index % len(matches)]
            filename = os.path.basename(chosen)
            shutil.copyfile(chosen, os.path.join("docs/assets", filename))
            web_imgs[key] = f"./assets/{filename}"
            mime = mimetypes.guess_type(chosen)[0] or "image/jpeg"
            with open(chosen, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            data_uri_imgs[key] = f"data:{mime};base64,{b64}"
        else:
            web_imgs[key] = ""
            data_uri_imgs[key] = ""

    return web_imgs, data_uri_imgs


def build_fallback(cfg, raw_items, date_info):
    def get_item(idx, default_title):
        if idx < len(raw_items):
            r = raw_items[idx]
            body = r["summary"] if len(r["summary"]) > 20 else f"关注{r['source']}最新发布的上海医疗健康与临床进展详情。"
            return {"title": r["title"][:28], "body": body[:75], "source": r["source"], "tags": ["沪医动态"]}
        return {"title": default_title, "body": "详见上海各大三甲医院及卫健委官方最新通知。", "source": "上海卫健", "tags": ["健康资讯"]}

    return {
        "masthead": cfg["masthead"],
        "edition": cfg["edition"],
        "almanac_title": "【每日历 · 养生】",
        "date_line": date_info["date_line"],
        "lunar_date": date_info["lunar_hint"],
        "yiji": "宜：规律作息 清淡饮食\n忌：熬夜劳累 贪凉受风",
        "ribbon": f"{date_info['cn_date']} · {cfg['subtitle']}",
        "sec1": {
            "title": get_item(0, "沪上三甲医院发布近期健康防病提示")["title"],
            "body": get_item(0, "")["body"],
            "source": get_item(0, "")["source"],
            "tips_title": "【养生小贴士 · 今日健康指南】",
            "tips": [
                "① 起居有常：早睡早起，注意颈部与足部保暖；",
                "② 膳食均衡：多食温热蔬果，减少高油高盐摄入；",
                "③ 适度运动：午后阳光充足时散步 20-30 分钟；",
                "④ 定期监测：慢病人群按时服药，留意血压血糖波动。"
            ],
            "tags": ["防病提醒", "科学养生", "健康上海"],
            "sidebar": {
                "title": "市疾控中心近期家庭防护要点",
                "points": [
                    "重点人群按建议及时接种季节性疫苗；",
                    "室内每日开窗通风 2-3 次，每次 20 分钟；",
                    "勤洗手、注意饮食卫生，出现不适及时就医。"
                ],
                "source": "上海市疾控中心"
            }
        },
        "sec2": [get_item(1, "三甲医院微创新技术动态"), get_item(2, "智慧医疗与便民服务升级"), get_item(3, "重点专科诊疗新进展")],
        "sec3": {
            "lead": get_item(4, "上海临床研究最新成果发布"),
            "cols": [get_item(5, "前沿突破一"), get_item(6, "前沿突破二"), get_item(7, "前沿突破三")]
        },
        "footer_note": cfg["footer_note"]
    }


def curate_with_llm(cfg, raw_items, date_info):
    fallback = build_fallback(cfg, raw_items, date_info)
    if not LLM_API_KEY or not raw_items:
        return fallback

    prompt = f"""你是《{cfg['masthead']}·{cfg['edition']}》主编。今天是 {date_info['date_line']}。
核心采编风格：{cfg['editorial_style']}
请从以下原始资讯中去重精选，严格按下方 JSON 结构输出（不要输出 Markdown 代码块，字数务必精炼防止撑破版面）：
{{
  "almanac_title": "【当季主题 · 万年历】",
  "lunar_date": "根据公历写当季农历或节气",
  "yiji": "宜：6-10字\\n忌：6-10字",
  "sec1": {{
    "title": "16-24字市民健康主标题（通俗易懂）",
    "body": "60-80字正文（讲清重点人群与实用动作）",
    "source": "精简来源",
    "tips_title": "【养生小贴士 · 当季指南】",
    "tips": ["① ...", "② ...", "③ ...", "④ ..."],
    "tags": ["4字标签1", "4字标签2", "4字标签3"],
    "sidebar": {{
      "title": "14-20字疾控/家庭防护标题",
      "points": ["要点1（18字内）", "要点2（18字内）", "要点3（18字内）"],
      "source": "上海市疾控中心"
    }}
  }},
  "sec2": [
    {{"title": "16-22字临床技术头条", "body": "55-75字（专业术式+患者实际获益）", "source": "医院/媒体名", "tags": ["专业标签", "大众标签"]}},
    {{"title": "14-20字医院动态次条", "body": "50-68字（专业亮点+就医便利）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}},
    {{"title": "18-26字重磅通栏标题", "body": "60-85字（兼顾临床价值与通俗解读）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}}
  ],
  "sec3": {{
    "lead": {{"title": "18-26字前沿研究头条", "body": "60-85字（保留核心数据/团队+临床意义）", "source": "医院/媒体名"}},
    "cols": [
      {{"title": "12-16字短题1", "body": "40-55字（专业干货+意义）", "source": "来源1"}},
      {{"title": "12-16字短题2", "body": "40-55字（专业干货+意义）", "source": "来源2"}},
      {{"title": "12-16字短题3", "body": "40-55字（专业干货+意义）", "source": "来源3"}}
    ]
  }}
}}

原始资讯：
{json.dumps(raw_items, ensure_ascii=False)}"""

    try:
        client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.35,
        )
        text = resp.choices[0].message.content.strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        fallback.update(parsed)
        return fallback
    except Exception as e:
        print(f"LLM 填版失败，使用保底排版: {e}")
        return fallback


def render_newspaper(data, day_index, out_png="daily_card.png"):
    os.makedirs("docs", exist_ok=True)
    web_imgs, data_uri_imgs = prepare_images(day_index)

    web_data = copy.deepcopy(data)
    web_data["images"] = web_imgs
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(web_data, f, ensure_ascii=False, indent=2)
    shutil.copyfile("template.html", "docs/index.html")

    render_data = copy.deepcopy(data)
    render_data["images"] = data_uri_imgs
    with open("template.html", "r", encoding="utf-8") as f:
        html = f.read()
    inject = f"<script>window.__RENDER_MODE__ = true; window.__DAILY_DATA__ = {json.dumps(render_data, ensure_ascii=False)};</script>"
    html = html.replace("</head>", inject + "</head>")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 780, "height": 1150}, device_scale_factor=2)
        page.set_content(html, wait_until="load")
        page.locator("#newspaper").screenshot(path=out_png)
        if os.path.getsize(out_png) > 1_900_000:
            out_jpg = out_png.replace(".png", ".jpg")
            page.locator("#newspaper").screenshot(path=out_jpg, type="jpeg", quality=88)
            browser.close()
            return out_jpg
        browser.close()
    return out_png


def push_to_wecom(img_path, date_str):
    with open(img_path, "rb") as f:
        img_bytes = f.read()
    resp = requests.post(WEBHOOK_URL, json={
        "msgtype": "image",
        "image": {
            "base64": base64.b64encode(img_bytes).decode("utf-8"),
            "md5": hashlib.md5(img_bytes).hexdigest(),
        }
    }, timeout=20).json()
    print("图片推送结果:", resp)
    if resp.get("errcode") != 0:
        raise RuntimeError(f"图片推送失败: {resp}")

    editor_url = PAGES_URL
    if not editor_url and os.environ.get("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
        editor_url = f"https://{owner}.github.io/{repo}/"

    if editor_url:
        md = (
            f"📰 **明日早报预览已送达（{date_str}）**\n"
            f"> 满意请直接保存上方图片；如需改字或替换相册照片，点下方链接在手机上直接微调：\n"
            f"👉 [点击进入 OPPO 手机在线微调页]({editor_url})"
        )
        requests.post(WEBHOOK_URL, json={"msgtype": "markdown", "markdown": {"content": md}}, timeout=15)


if __name__ == "__main__":
    tz_cn = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.now(tz_cn)
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    cn_date = f"{now.year}年{now.month}月{now.day}日"
    date_info = {
        "cn_date": cn_date,
        "date_line": f"{cn_date} {weekdays[now.weekday()]}",
        "lunar_hint": "上海健康养生历"
    }

    cfg = load_config()
    raw = fetch_news(cfg["search_queries"])
    data = curate_with_llm(cfg, raw, date_info)
    img_file = render_newspaper(data, now.timetuple().tm_yday)
    push_to_wecom(img_file, cn_date)
