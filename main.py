import base64
import datetime
import hashlib
import json
import os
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


def load_config():
    with open("config.json", "r", encoding="utf-8") as f:
        return json.load(f)


def fetch_news(queries, limit=16):
    items, seen = [], set()
    headers = {"User-Agent": "Mozilla/5.0"}
    for q in queries:
        rss_url = f"https://www.bing.com/news/search?q={urllib.parse.quote(q)}&format=rss&mkt=zh-CN"
        try:
            resp = requests.get(rss_url, headers=headers, timeout=15)
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:8]:
                title = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                source = entry.get("source", {}).get("title", "上海医疗资讯")
                if title and title not in seen:
                    seen.add(title)
                    items.append({"title": title, "summary": summary[:200], "source": source})
        except Exception as e:
            print(f"抓取失败 ({q}): {e}")
    return items[:limit]


def build_fallback(cfg, raw_items, date_info):
    def get_item(idx, default_title):
        if idx < len(raw_items):
            r = raw_items[idx]
            return {"title": r["title"][:28], "body": r["summary"][:80], "source": r["source"], "tags": ["沪医动态"]}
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
风格要求：{cfg['editorial_style']}
请从以下原始资讯中去重精选，严格按下方 JSON 结构输出（不要输出 Markdown 代码块，字数务必精炼防止撑破版面）：
{{
  "almanac_title": "【当季主题 · 万年历】",
  "lunar_date": "根据公历推算或写当季农历/节气",
  "yiji": "宜：6-10字\\n忌：6-10字",
  "sec1": {{
    "title": "16-24字民生健康主标题",
    "body": "70-95字正文",
    "source": "精简来源",
    "tips_title": "【养生小贴士 · 当季指南】",
    "tips": ["① ...", "② ...", "③ ...", "④ ..."],
    "tags": ["4字标签1", "4字标签2", "4字标签3"],
    "sidebar": {{
      "title": "14-20字侧栏防病标题",
      "points": ["要点1（20字内）", "要点2（20字内）", "要点3（20字内）"],
      "source": "上海市疾控中心"
    }}
  }},
  "sec2": [
    {{"title": "16-22字重磅标题1", "body": "60-80字", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}},
    {{"title": "16-22字重磅标题2", "body": "55-75字", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}},
    {{"title": "18-26字重磅标题3", "body": "65-90字", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}}
  ],
  "sec3": {{
    "lead": {{"title": "18-26字前沿头条", "body": "65-90字", "source": "医院/媒体名"}},
    "cols": [
      {{"title": "12-18字短题1", "body": "45-60字", "source": "来源1"}},
      {{"title": "12-18字短题2", "body": "45-60字", "source": "来源2"}},
      {{"title": "12-18字短题3", "body": "45-60字", "source": "来源3"}}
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


def render_newspaper(data, out_png="daily_card.png"):
    # 同步到 docs/ 供 GitHub Pages（OPPO 手机微调页）读取
    os.makedirs("docs", exist_ok=True)
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    shutil.copyfile("template.html", "docs/index.html")

    with open("template.html", "r", encoding="utf-8") as f:
        html = f.read()

    inject = f"<script>window.__RENDER_MODE__ = true; window.__DAILY_DATA__ = {json.dumps(data, ensure_ascii=False)};</script>"
    html = html.replace("</head>", inject + "</head>")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 780, "height": 1100}, device_scale_factor=2)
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

    # 紧接着发送手机微调链接
    editor_url = PAGES_URL
    if not editor_url and os.environ.get("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
        editor_url = f"https://{owner}.github.io/{repo}/"

    if editor_url:
        md = (
            f"📰 **明日早报预览已送达（{date_str}）**\n"
            f"> 满意请直接点上方图片存进手机相册；如需临时改字微调，点击下方链接在手机上直接改完保存：\n"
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
    img_file = render_newspaper(data)
    push_to_wecom(img_file, cn_date)
