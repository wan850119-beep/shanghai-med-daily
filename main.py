import base64
import copy
import datetime
import hashlib
import json
import os
import random
import re
import shutil
import urllib.parse
import feedparser
import requests
from bs4 import BeautifulSoup
from openai import OpenAI
from playwright.sync_api import sync_playwright

WEBHOOK_URL = os.environ["WECOM_WEBHOOK_URL"]
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/").strip()
RAW_LLM_MODEL = os.environ.get("LLM_MODEL", "gemini-3.5-flash-lite").strip()
PAGES_URL = os.environ.get("PAGES_URL", "").strip()

# 防呆纠错：如果 LLM_MODEL 误填了网址或密钥，或仍是已下线的旧模型，自动切换到最新可用模型
DEPRECATED_MODELS = {"gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-flash", "gemini-1.5-pro"}
if (
    not RAW_LLM_MODEL
    or RAW_LLM_MODEL in DEPRECATED_MODELS
    or RAW_LLM_MODEL.startswith(("http", "AQ.", "AIza", "sk-"))
    or " " in RAW_LLM_MODEL
):
    LLM_MODEL = "gemini-3.5-flash-lite"
else:
    LLM_MODEL = RAW_LLM_MODEL

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 版块一（民生健康）：温暖中式茶饮 / 上海风景 / 养生生活美图
CN_SCENERY_KEYWORDS = [
    "中式 养生 茶饮 温暖 摄影",
    "上海 梧桐 阳光 风景 摄影",
    "江南 园林 晨光 摄影",
    "热茶 红枣 养生 生活 摄影",
    "上海 外滩 清晨 风景",
]

# 二十四节气（公历近似日期）与专属中医养生要点
SOLAR_TERMS = [
    ((1, 5), "小寒", "温肾助阳，宜食羊肉汤、核桃、黑芝麻，护好头颈与足底。"),
    ((1, 20), "大寒", "由大补转平补，可饮陈皮生姜红枣茶，早睡晚起避风寒。"),
    ((2, 4), "立春", "疏肝理气，宜食韭菜、春芽，少酸增甘，多去户外舒展筋骨。"),
    ((2, 19), "雨水", "健脾祛湿，宜食山药、薏米、红豆粥，注意春捂防倒春寒。"),
    ((3, 5), "惊蛰", "润肺清肝，宜食雪梨、百合、菠菜，规律作息忌熬夜动怒。"),
    ((3, 20), "春分", "调和阴阳，饮食忌大热大寒，宜食春笋、荠菜，心情舒畅。"),
    ((4, 4), "清明", "柔肝护肺，过敏体质外出注意防护，可饮菊花枸杞茶。"),
    ((4, 20), "谷雨", "祛湿健脾，宜食冬瓜、芡实、香椿，晚间热水泡脚助眠。"),
    ((5, 5), "立夏", "清心降火，宜食莲子、红豆、苦瓜，午间小憩20分钟养心神。"),
    ((5, 21), "小满", "防湿热困脾，宜食丝瓜、绿豆、赤小豆，忌贪食生冷冰饮。"),
    ((6, 5), "芒种", "生津解暑，宜食酸梅汤、冬瓜薏米汤，勤补水忌大汗吹风。"),
    ((6, 21), "夏至", "护阳防暑，空调不低于26℃，宜食荷叶粥、西红柿。"),
    ((7, 7), "小暑", "谨防中暑，宜食黄鳝、莲藕、绿豆汤，傍晚适度散步微汗。"),
    ((7, 22), "大暑", "清热益气，可饮西洋参麦冬茶，慢病人群高温时段少外出。"),
    ((8, 7), "立秋", "平补润燥，多食银耳、梨、蜂蜜，贴秋膘忌过于油腻。"),
    ((8, 23), "处暑", "滋阴润肺防秋乏，早睡早起，多食百合、莲藕。"),
    ((9, 7), "白露", "早晚添衣护肚脐脚踝，宜食白萝卜、山药、银耳羹。"),
    ((9, 23), "秋分", "润肺生津，宜食秋梨、芝麻、核桃、柚子，保持室内湿度。"),
    ((10, 8), "寒露", "防心脑血管受冷收缩，睡前温水泡脚，多食南瓜、板栗。"),
    ((10, 23), "霜降", "健脾养胃护膝，宜食白萝卜炖牛肉、山药、柿子。"),
    ((11, 7), "立冬", "温补肾阳，宜食黑豆、羊肉、栗子，晨练待日出后出门。"),
    ((11, 22), "小雪", "多晒背补阳气，宜食黑木耳、菠菜、萝卜汤，多饮温水。"),
    ((12, 7), "大雪", "护好心脑血管，宜食红枣桂圆粥、莲藕排骨汤，监测血压。"),
    ((12, 21), "冬至", "冬至一阳生，进补防寒并重，宜食当归生姜羊肉汤，早睡藏阳。"),
]

# 中国节日为主 + 国际通用/健康节日为辅
FESTIVALS = {
    (1, 1): ("元旦跨年", "岁首开年，宜迎新祈福、清淡饮食；忌熬夜暴饮"),
    (12, 31): ("跨年迎新", "岁末辞旧，宜保暖早歇、清润护胃；忌熬夜贪凉"),
    (3, 8): ("妇女节", "关爱女性健康，宜定期筛查、补铁养血；忌过度劳累"),
    (3, 21): ("世界睡眠日", "优质睡眠是最好的补药，宜早睡静心；忌睡前刷屏"),
    (4, 7): ("世界卫生日", "健康第一责任人，宜控盐控油、定期体检；忌久坐不动"),
    (5, 1): ("五一劳动节", "假期劳逸结合，宜防晒补水、舒展颈肩；忌暴饮暴食"),
    (6, 1): ("儿童节", "守护儿童成长，宜户外运动、均衡营养；忌贪食冷饮"),
    (9, 29): ("世界心脏日", "护心从日常做起，宜有氧运动、监测血压；忌情绪激动"),
    (10, 1): ("国庆佳节", "欢度国庆，宜规律服药、清淡饮食；忌生冷混杂"),
    (11, 14): ("世界糖尿病日", "科学控糖，宜粗细搭配、餐后散步；忌高糖高脂"),
    (12, 25): ("圣诞冬日", "岁末聚会增多，宜防风保暖、温茶消食；忌贪杯受寒"),
}

LUNAR_FESTIVALS = {
    (2026, 2, 16): ("除夕守岁", "辞旧迎新，宜年夜饭七分饱、按时服药；忌通宵熬夜"),
    (2026, 2, 17): ("春节新春", "恭贺新春，宜防寒防流感、山楂陈皮解腻；忌暴饮暴食"),
    (2026, 3, 3): ("元宵佳节", "团圆佳节，宜汤圆浅尝、搭配温茶；忌睡前过饱"),
    (2026, 6, 19): ("端午安康", "挂艾辟秽，宜热食清淡小粽；忌粽子配冰饮"),
    (2026, 8, 19): ("七夕佳节", "夏末初秋，宜晚间防凉、清淡晚膳；忌贪凉受风"),
    (2026, 9, 25): ("中秋团圆", "千里共婵娟，宜月饼切块配绿茶；忌高糖过量"),
    (2026, 10, 18): ("重阳敬老", "登高赏秋，宜护膝量力、饮菊花茶；忌受寒着凉"),
    (2027, 1, 15): ("腊八迎春", "温补脾胃，宜热食杂粮腊八粥；忌额外多糖"),
    (2027, 2, 5): ("除夕守岁", "阖家团圆，宜饮食有节、温暖守岁；忌贪杯熬夜"),
    (2027, 2, 6): ("春节新春", "新春大吉，宜规律作息、防呼吸道感染；忌劳累受凉"),
    (2027, 2, 20): ("元宵佳节", "团圆佳节，宜汤圆浅尝、搭配温茶；忌睡前过饱"),
    (2027, 6, 9): ("端午安康", "挂艾辟秽，宜热食清淡小粽；忌粽子配冰饮"),
    (2027, 8, 8): ("七夕佳节", "夏末初秋，宜晚间防凉、清淡晚膳；忌贪凉受风"),
    (2027, 9, 15): ("中秋团圆", "千里共婵娟，宜月饼切块配绿茶；忌高糖过量"),
    (2027, 10, 8): ("重阳敬老", "登高赏秋，宜护膝量力、饮菊花茶；忌受寒着凉"),
}


def get_calendar_context(target_dt):
    y, m, d = target_dt.year, target_dt.month, target_dt.day
    current_term = SOLAR_TERMS[-1]
    exact_term = None
    for term_md, name, tip in SOLAR_TERMS:
        term_dt = datetime.date(y, term_md[0], term_md[1])
        diff = (target_dt.date() - term_dt).days
        if diff >= 0:
            current_term = (term_md, name, tip)
        if abs(diff) <= 1:
            exact_term = (name, tip)

    fest = LUNAR_FESTIVALS.get((y, m, d)) or FESTIVALS.get((m, d))
    if fest:
        theme_name, theme_yiji = fest
    elif exact_term:
        theme_name, theme_yiji = f"{exact_term[0]}节气", exact_term[1]
    else:
        theme_name, theme_yiji = f"{current_term[1]}养生", current_term[2]

    return {
        "term_name": current_term[1],
        "term_tip": current_term[2],
        "theme_name": theme_name,
        "theme_yiji": theme_yiji,
        "has_special": bool(fest or exact_term),
    }


def load_config():
    with open("config.json", "r", encoding="utf-8") as f:
        return json.load(f)


def fetch_news(queries, limit=18):
    items, seen = [], set()
    for q in queries:
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
        try:
            resp = requests.get(rss_url, headers=HEADERS, timeout=15)
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:8]:
                raw_title = BeautifulSoup(entry.get("title", ""), "html.parser").get_text().strip()
                if " - " in raw_title:
                    title, source = raw_title.rsplit(" - ", 1)
                else:
                    title = raw_title
                    source = entry.get("source", {}).get("title", "上海医疗资讯")
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text().strip()
                summary = summary.replace(title, "").replace(source, "").strip(" -·|")
                link = entry.get("link", "")
                if title and title not in seen:
                    seen.add(title)
                    items.append({
                        "title": title.strip(),
                        "summary": summary[:220],
                        "source": source.strip(),
                        "link": link,
                    })
        except Exception as e:
            print(f"Google News 抓取失败 ({q}): {e}")
    print(f"✅ 本次共抓取到 {len(items)} 条真实上海医疗资讯")
    return items[:limit]


def download_valid_image(url):
    if not url or not url.startswith("http"):
        return None
    if any(h in url for h in ("gstatic.com", "googleusercontent.com", "google.com")):
        return None
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        if r.status_code == 200 and "image" in r.headers.get("Content-Type", "").lower() and len(r.content) > 10000:
            return r.content
    except Exception:
        pass
    return None


def fetch_article_og_image(article_url):
    if not article_url:
        return None
    try:
        r = requests.get(article_url, headers=HEADERS, timeout=10, allow_redirects=True)
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        for attr in ({"property": "og:image"}, {"name": "twitter:image"}):
            tag = soup.find("meta", attrs=attr)
            if tag and tag.get("content"):
                img = download_valid_image(tag["content"].strip())
                if img:
                    return img
    except Exception:
        pass
    return None


def fetch_bing_cn_image(query, aspect=None):
    # 过滤掉纯文字海报/攻略图，优先抓实景摄影
    qft_parts = ["+filterui:photo-photo"]
    if aspect == "wide":
        qft_parts.append("+filterui:aspect-wide")
    elif aspect == "tall":
        qft_parts.append("+filterui:aspect-tall")
    qft = "&qft=" + urllib.parse.quote("".join(qft_parts))

    for host in ("https://cn.bing.com", "https://www.bing.com"):
        url = f"{host}/images/search?q={urllib.parse.quote(query)}{qft}&form=HDRSC2"
        try:
            r = requests.get(url, headers=HEADERS, timeout=12)
            murls = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', r.text) or re.findall(r'"murl":"(https?://[^"]+?)"', r.text)
            candidates = murls[:10]
            random.shuffle(candidates)
            for img_url in candidates[:4]:
                img = download_valid_image(img_url)
                if img:
                    return img
        except Exception:
            continue
    return None


def fetch_openverse_medical_fallback(query, aspect="wide"):
    """医疗版块专用保底图源（绝不降级成风景壁纸）"""
    url = (
        f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(query)}"
        f"&category=photograph&aspect_ratio={aspect}&page_size=12"
    )
    try:
        results = requests.get(url, headers={"User-Agent": "ShanghaiMedDaily/1.0"}, timeout=12).json().get("results", [])
        random.shuffle(results)
        for item in results[:4]:
            img = download_valid_image(item.get("thumbnail") or item.get("url"))
            if img:
                return img
    except Exception:
        pass
    return None


def fetch_bing_wallpaper(idx_offset=0):
    """版块一（民生健康）专用风景保底"""
    try:
        url = "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8&mkt=zh-CN"
        imgs = requests.get(url, headers=HEADERS, timeout=12).json().get("images", [])
        if imgs:
            chosen = imgs[idx_offset % len(imgs)]
            return download_valid_image("https://www.bing.com" + chosen["url"])
    except Exception:
        pass
    return None


def prepare_images(data, raw_items, day_index):
    web_imgs, data_uri_imgs = {}, {}
    os.makedirs("docs/assets", exist_ok=True)

    # 版块一：中国风景/茶饮生活美图
    s1_bytes = (
        fetch_bing_cn_image(random.choice(CN_SCENERY_KEYWORDS), aspect="tall")
        or fetch_bing_cn_image("上海 风景 阳光 摄影")
        or fetch_bing_wallpaper(0)
    )

    # 版块二：优先抓原文配图 -> 必应搜新闻标题+实景 -> 必应搜中国医院临床 -> Openverse 医疗保底
    s2_title = (data.get("sec2") or [{}])[0].get("title", "上海三甲医院 微创手术")
    s2_link = raw_items[1]["link"] if len(raw_items) > 1 else ""
    s2_bytes = (
        fetch_article_og_image(s2_link)
        or fetch_bing_cn_image(f"{s2_title} 实景 摄影", aspect="wide")
        or fetch_bing_cn_image("中国 三甲医院 医生 临床 实景")
        or fetch_openverse_medical_fallback("hospital surgery clinic", aspect="wide")
    )

    # 版块三：优先抓原文配图 -> 必应搜前沿标题+科研实景 -> 必应搜医学科研 -> Openverse 科研保底
    s3_title = data.get("sec3", {}).get("lead", {}).get("title", "中国 医学科研 实验室")
    s3_link = raw_items[4]["link"] if len(raw_items) > 4 else ""
    s3_bytes = (
        fetch_article_og_image(s3_link)
        or fetch_bing_cn_image(f"{s3_title} 医学 实景 摄影", aspect="tall")
        or fetch_bing_cn_image("中国 医学科研 实验室 显微镜 摄影")
        or fetch_openverse_medical_fallback("medical laboratory microscope", aspect="tall")
    )

    for key, img_bytes in [("sec1", s1_bytes), ("sec2", s2_bytes), ("sec3", s3_bytes)]:
        if img_bytes:
            out_path = os.path.join("docs/assets", f"{key}_daily.jpg")
            with open(out_path, "wb") as f:
                f.write(img_bytes)
            web_imgs[key] = f"./assets/{key}_daily.jpg?d={day_index}"
            data_uri_imgs[key] = "data:image/jpeg;base64," + base64.b64encode(img_bytes).decode("utf-8")
        else:
            web_imgs[key] = ""
            data_uri_imgs[key] = ""
    return web_imgs, data_uri_imgs


def call_llm_raw(prompt):
    """兼容 OpenAI 格式接口与 Google Gemini 原生 REST 接口（强制 JSON 输出）"""
    models_to_try = [LLM_MODEL]
    if "generativelanguage" in LLM_BASE_URL or LLM_MODEL.startswith("gemini"):
        for m in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            if m not in models_to_try:
                models_to_try.append(m)

    # 1. 先尝试 OpenAI 兼容接口（开启 json_object 强制合法 JSON）
    for m in models_to_try:
        try:
            client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
            resp = client.chat.completions.create(
                model=m,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            print(f"✅ OpenAI 兼容接口调用成功 ({m})")
            return resp.choices[0].message.content.strip()
        except Exception as e1:
            print(f"OpenAI 兼容接口调用失败 ({m}): {e1}")

    # 2. 降级尝试 Gemini 原生 REST 接口（开启 application/json）
    if "generativelanguage" in LLM_BASE_URL or LLM_MODEL.startswith("gemini"):
        for m in models_to_try:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={LLM_API_KEY}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
                }
                r = requests.post(url, json=payload, timeout=45)
                if r.status_code == 200:
                    print(f"✅ Gemini 原生接口调用成功 ({m})")
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                print(f"Gemini 原生接口返回 {r.status_code} ({m}): {r.text[:260]}")
            except Exception as e2:
                print(f"Gemini 原生接口异常 ({m}): {e2}")
    return None


def parse_llm_json(text):
    """强容错 JSON 解析：自动剥离 Markdown 包裹与尾随逗号"""
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    # 清理常见的 JSON 尾随逗号错误，如 ,} 或 ,]
    text = re.sub(r",\s*([}\]])", r"\1", text)
    return json.loads(text)


def build_fallback(cfg, raw_items, date_info, cal_ctx):
    def get_item(idx, default_title, desc):
        if idx < len(raw_items):
            r = raw_items[idx]
            body = r["summary"] if len(r["summary"]) > 26 else desc
            return {"title": r["title"][:28], "body": body[:82], "source": r["source"], "tags": ["沪医动态"]}
        return {"title": default_title, "body": desc, "source": "上海卫健", "tags": ["健康资讯"]}

    theme = cal_ctx["theme_name"]
    term = cal_ctx["term_name"]
    banner_suffix = f" · {theme}特辑" if cal_ctx["has_special"] else f" · {term}养生"

    return {
        "masthead": cfg["masthead"],
        "edition": cfg["edition"],
        "solar_badge": f"{term}时令",
        "almanac_title": f"【{theme} · 万年历】",
        "date_line": date_info["date_line"],
        "lunar_date": f"当前节气：{term}",
        "yiji": cal_ctx["theme_yiji"].replace("；", "\n"),
        "ribbon": f"{date_info['cn_date']} · {cfg['subtitle']}",
        "sec1_banner": f"【民生健康 · 01 今日健康与防病提示{banner_suffix}】",
        "sec1": {
            "title": get_item(0, "沪上各大三甲医院发布近期健康防病暖心提示", "")["title"],
            "body": get_item(0, "", f"正值{theme}之际，沪上各大三甲医院提醒市民留意气温变化，慢病及老年群体做好保暖与规律服药，出现不适及时就医。")["body"],
            "source": get_item(0, "", "")["source"],
            "tips_title": f"【养生小贴士 · {theme}指南】",
            "tips": [
                f"① 时令调养：{cal_ctx['term_tip']}",
                "② 食疗茶饮：可饮陈皮红枣山药汤或温热姜枣茶，健脾温中；",
                "③ 起居作息：早睡晚起护好头颈足底，睡前温水泡脚助眠；",
                "④ 情志运动：午后阳光充足时散步20分钟，保持心情舒畅。"
            ],
            "tags": ["防寒保暖", f"{term}养生", "起居调摄"],
            "sidebar": {
                "title": "市疾控中心近期家庭防护指南",
                "points": [
                    "重点人群及时接种季节性疫苗；",
                    "室内每日开窗通风2-3次，每次20分钟；",
                    "饭前便后流动水洗手，饮食彻底煮熟。"
                ],
                "source": "上海市疾控中心"
            }
        },
        "sec2": [
            get_item(1, "三甲医院微创新技术临床落地", "临床团队依托微创与智能化技术，显著缩小手术切口，帮助患者术后更快平稳恢复。"),
            get_item(2, "智慧医疗与便民服务升级", "多院区联动推进同质化诊疗与线上便民服务，让市民在家门口享受优质三甲医疗资源。"),
            get_item(3, "重点专科诊疗新进展", "沪上重点专科持续深化精准诊疗与多学科协作，进一步提升疑难重症救治效率与患者就医体验。")
        ],
        "sec3": {
            "lead": get_item(4, "上海临床研究最新多中心成果发布", "上海临床科研团队在权威医学期刊发表最新成果，为提升高危患者诊疗成功率提供重要循证方案。"),
            "cols": [
                get_item(5, "临床创新突破一", "聚焦临床痛点优化微创方案，为业内提供中国临床实践参考。"),
                get_item(6, "医疗服务模式创新", "探索智慧医疗与远程协同服务，兼顾专业质量与就医便利。"),
                get_item(7, "学科建设前沿进展", "依托多中心临床协作优势，推动前沿成果加速向一线转化。")
            ]
        },
        "footer_note": cfg["footer_note"]
    }


def curate_with_llm(cfg, raw_items, date_info, cal_ctx):
    fallback = build_fallback(cfg, raw_items, date_info, cal_ctx)
    if not LLM_API_KEY or not raw_items:
        return fallback

    theme = cal_ctx["theme_name"]
    term = cal_ctx["term_name"]
    banner_suffix = f" · {theme}特辑" if cal_ctx["has_special"] else f" · {term}养生"

    prompt = f"""你是《{cfg['masthead']}·{cfg['edition']}》主编。本期早报发布日期是 {date_info['date_line']}，对应节点/节气：【{theme} / {term}】。
核心采编风格：{cfg['editorial_style']}
要求：文案必须精炼、有干货、绝不重复标题！版块一的4条【养生小贴士】必须包含“时令食疗/茶饮 + 起居护养 + 穴位/运动”，让普通人看了马上能用。
请严格输出合法的 JSON 对象（所有键名和字符串都用双引号，不要尾随逗号，不要 Markdown 代码块）：
{{
  "almanac_title": "【{theme} · 万年历】",
  "lunar_date": "写明 {date_info['cn_date']} 当天对应的农历日期（如 农历 丙午年冬月廿三）",
  "yiji": "宜：6-10字\\n忌：6-10字",
  "sec1_banner": "【民生健康 · 01 今日健康与防病提示{banner_suffix}】",
  "sec1": {{
    "title": "16-24字市民健康主标题（结合当季或节日）",
    "body": "65-85字充实正文（通俗实用，含重点人群提醒）",
    "source": "精简来源",
    "tips_title": "【养生小贴士 · {theme}指南】",
    "tips": ["① 起居：...", "② 食疗：...", "③ 护养：...", "④ 情志：..."],
    "tags": ["4字标签1", "4字标签2", "4字标签3"],
    "sidebar": {{
      "title": "14-20字疾控/家庭防护标题",
      "points": ["要点1（20字内）", "要点2（20字内）", "要点3（20字内）"],
      "source": "上海市疾控中心"
    }}
  }},
  "sec2": [
    {{"title": "16-22字临床技术头条", "body": "60-78字（专业术式 + 患者实际获益）", "source": "医院/媒体名", "tags": ["专业标签", "大众标签"]}},
    {{"title": "14-20字医院动态次条", "body": "55-72字（专业亮点 + 就医便利）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}},
    {{"title": "18-26字重磅通栏标题", "body": "65-85字（兼顾临床价值与通俗解读）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}}
  ],
  "sec3": {{
    "lead": {{"title": "18-26字前沿研究头条", "body": "65-85字（保留核心数据/团队 + 临床意义）", "source": "医院/媒体名"}},
    "cols": [
      {{"title": "12-16字短题1", "body": "45-60字（专业干货+意义）", "source": "来源1"}},
      {{"title": "12-16字短题2", "body": "45-60字（专业干货+意义）", "source": "来源2"}},
      {{"title": "12-16字短题3", "body": "45-60字（专业干货+意义）", "source": "来源3"}}
    ]
  }}
}}

原始资讯：
{json.dumps(raw_items, ensure_ascii=False)}"""

    text = call_llm_raw(prompt)
    if not text:
        return fallback
    try:
        parsed = parse_llm_json(text)
        fallback.update(parsed)
        print("✅ 大模型精炼排版成功！")
        return fallback
    except Exception as e:
        print(f"LLM JSON 解析失败: {e}")
        return fallback


def render_newspaper(data, raw_items, day_index, out_png="daily_card.png"):
    os.makedirs("docs", exist_ok=True)
    web_imgs, data_uri_imgs = prepare_images(data, raw_items, day_index)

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
    target_dt = datetime.datetime.now(tz_cn) + datetime.timedelta(days=1)
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    cn_date = f"{target_dt.year}年{target_dt.month}月{target_dt.day}日"
    date_info = {
        "cn_date": cn_date,
        "date_line": f"{cn_date} {weekdays[target_dt.weekday()]}",
        "day_of_year": target_dt.timetuple().tm_yday,
    }

    cal_ctx = get_calendar_context(target_dt)
    cfg = load_config()
    raw = fetch_news(cfg["search_queries"])
    data = curate_with_llm(cfg, raw, date_info, cal_ctx)
    img_file = render_newspaper(data, raw, date_info["day_of_year"])
    push_to_wecom(img_file, cn_date)
