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

# 1900-2050 精确农历压缩表（纯 Python 计算，0 误差）
LUNAR_INFO = [
    0x04bd8, 0x04ae0, 0x0a570, 0x054d5, 0x0d260, 0x0d950, 0x16554, 0x056a0, 0x09ad0, 0x055d2,
    0x04ae0, 0x0a5b6, 0x0a4d0, 0x0d250, 0x1d255, 0x0b540, 0x0d6a0, 0x0ada2, 0x095b0, 0x14977,
    0x04970, 0x0a4b0, 0x0b4b5, 0x06a50, 0x06d40, 0x1ab54, 0x02b60, 0x09570, 0x052f2, 0x04970,
    0x06566, 0x0d4a0, 0x0ea50, 0x06e95, 0x05ad0, 0x02b60, 0x186e3, 0x092e0, 0x1c8d7, 0x0c950,
    0x0d4a0, 0x1d8a6, 0x0b550, 0x056a0, 0x1a5b4, 0x025d0, 0x092d0, 0x0d2b2, 0x0a950, 0x0b557,
    0x06ca0, 0x0b550, 0x15355, 0x04da0, 0x0a5b0, 0x14573, 0x052b0, 0x0a9a8, 0x0e950, 0x06aa0,
    0x0aea6, 0x0ab50, 0x04b60, 0x0aae4, 0x0a570, 0x05260, 0x0f263, 0x0d950, 0x05b57, 0x056a0,
    0x096d0, 0x04dd5, 0x04ad0, 0x0a4d0, 0x0d4d4, 0x0d250, 0x0d558, 0x0b540, 0x0b6a0, 0x195a6,
    0x095b0, 0x049b0, 0x0a974, 0x0a4b0, 0x0b27a, 0x06a50, 0x06d40, 0x0af46, 0x0ab60, 0x09570,
    0x04af5, 0x04970, 0x064b0, 0x074a3, 0x0ea50, 0x06b58, 0x05ac0, 0x0ab60, 0x096d5, 0x092e0,
    0x0c960, 0x0d954, 0x0d4a0, 0x0da50, 0x07552, 0x056a0, 0x0abb7, 0x025d0, 0x092d0, 0x0cab5,
    0x0a950, 0x0b4a0, 0x0baa4, 0x0ad50, 0x055d9, 0x04ba0, 0x0a5b0, 0x15176, 0x052b0, 0x0a930,
    0x07954, 0x06aa0, 0x0ad50, 0x05b52, 0x04b60, 0x0a6e6, 0x0a4e0, 0x0d260, 0x0ea65, 0x0d530,
    0x05aa0, 0x076a3, 0x096d0, 0x04afb, 0x04ad0, 0x0a4d0, 0x1d0b6, 0x0d250, 0x0d520, 0x0dd45,
    0x0b5a0, 0x056d0, 0x055b2, 0x049b0, 0x0a577, 0x0a4b0, 0x0aa50, 0x1b255, 0x06d20, 0x0ada0,
    0x14b63,
]


def solar_to_lunar(year, month, day):
    """公历转精确农历（如：农历 丙午年冬月廿四）"""
    base = datetime.date(1900, 1, 31)
    offset = (datetime.date(year, month, day) - base).days

    def leap_month(y):
        return LUNAR_INFO[y - 1900] & 0xF

    def leap_days(y):
        if leap_month(y):
            return 30 if (LUNAR_INFO[y - 1900] & 0x10000) else 29
        return 0

    def month_days(y, m):
        return 30 if (LUNAR_INFO[y - 1900] & (0x10000 >> m)) else 29

    def year_days(y):
        s = 348
        info = LUNAR_INFO[y - 1900]
        i = 0x8000
        while i > 0x8:
            if info & i:
                s += 1
            i >>= 1
        return s + leap_days(y)

    i_year = 1900
    while i_year < 2051 and offset > 0:
        d_y = year_days(i_year)
        if offset < d_y:
            break
        offset -= d_y
        i_year += 1

    leap = leap_month(i_year)
    is_leap = False
    i_month = 1
    while i_month < 13 and offset > 0:
        if leap > 0 and i_month == (leap + 1) and not is_leap:
            i_month -= 1
            is_leap = True
            d_m = leap_days(i_year)
        else:
            d_m = month_days(i_year, i_month)
        if offset < d_m:
            break
        offset -= d_m
        if is_leap and i_month == leap:
            is_leap = False
        i_month += 1

    i_day = offset + 1
    gan = "甲乙丙丁戊己庚辛壬癸"
    zhi = "子丑寅卯辰巳午未申酉戌亥"
    gz = gan[(i_year - 4) % 10] + zhi[(i_year - 4) % 12]
    m_names = ["", "正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊"]
    d_ten = ["初", "十", "廿", "三"]
    d_num = ["十", "一", "二", "三", "四", "五", "六", "七", "八", "九"]
    if i_day == 10:
        d_str = "初十"
    elif i_day == 20:
        d_str = "二十"
    elif i_day == 30:
        d_str = "三十"
    else:
        d_str = d_ten[i_day // 10] + d_num[i_day % 10]
    m_str = ("闰" if is_leap else "") + m_names[i_month] + "月"
    return f"农历 {gz}年{m_str}{d_str}"


# 版块一（民生健康）：中式养生茶饮 / 上海本土晨光风景
CN_SCENERY_KEYWORDS = [
    "中式 养生 热茶 红枣 温暖 摄影",
    "上海 外滩 陆家嘴 晨光 摄影",
    "上海 梧桐 阳光 街景 摄影",
    "江南 园林 晨雾 阳光 摄影",
]

# 上海知名三甲医院列表（用于精准提取配图搜索词）
SH_HOSPITALS = [
    "瑞金医院", "华山医院", "中山医院", "仁济医院", "新华医院", "九院", "第六人民医院",
    "六院", "龙华医院", "岳阳医院", "曙光医院", "长海医院", "长征医院", "胸科医院",
    "肺科医院", "肿瘤医院", "儿童医学中心", "儿童医院", "红房子", "一妇婴", "市一医院",
]

# 屏蔽带大水印或乱七八糟图库的域名
BAD_IMG_DOMAINS = (
    "gstatic.com", "googleusercontent.com", "google.com",
    "nipic.com", "58pic.com", "ibaotu.com", "699pic.com", "vcg.com", "veer.com",
    "quanjing.com", "tuchong.com", "ooopic.com", "16pic.com",
)

# Openverse 严格过滤军医/迷彩/胶片/卡通等违和元素
BAD_OPENVERSE_WORDS = (
    "navy", "army", "military", "marine", "soldier", "air force", "camouflage", "combat",
    "veteran", "war", "film", "cinema", "reel", "strip", "cartoon", "vector", "illustration",
    "big ben", "london", "uk", "christmas",
)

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

FESTIVALS = {
    (1, 1): ("元旦跨年", "宜：迎新祈福 清淡饮食\n忌：熬夜过劳 贪杯受凉"),
    (12, 31): ("跨年迎新", "宜：保暖早歇 清润护胃\n忌：熬夜贪凉 暴饮暴食"),
    (3, 8): ("妇女节", "宜：定期筛查 补铁养血\n忌：过度劳累 情绪郁结"),
    (3, 21): ("世界睡眠日", "宜：早睡静心 温水泡脚\n忌：睡前刷屏 浓茶咖啡"),
    (4, 7): ("世界卫生日", "宜：控盐控油 定期体检\n忌：久坐不动 烟酒无度"),
    (5, 1): ("五一劳动节", "宜：防晒补水 舒展颈肩\n忌：暴饮暴食 过度疲惫"),
    (6, 1): ("儿童节", "宜：户外运动 均衡营养\n忌：贪食冷饮 久看屏幕"),
    (9, 29): ("世界心脏日", "宜：有氧运动 监测血压\n忌：情绪激动 高盐高脂"),
    (10, 1): ("国庆佳节", "宜：规律服药 清淡饮食\n忌：生冷混杂 久坐乘车"),
    (11, 14): ("世界糖尿病日", "宜：粗细搭配 餐后散步\n忌：高糖高脂 漏测血糖"),
    (12, 25): ("圣诞冬日", "宜：防风保暖 温茶消食\n忌：贪杯受寒 熬夜聚餐"),
}

LUNAR_FESTIVALS = {
    (2026, 2, 16): ("除夕守岁", "宜：七分饱餐 按时服药\n忌：通宵熬夜 油腻过量"),
    (2026, 2, 17): ("春节新春", "宜：防寒保暖 温茶解腻\n忌：暴饮暴食 贪杯受凉"),
    (2026, 3, 3): ("元宵佳节", "宜：汤圆浅尝 搭配温茶\n忌：睡前过饱 甜腻过量"),
    (2026, 6, 19): ("端午安康", "宜：热食小粽 挂艾辟秽\n忌：粽配冰饮 贪凉伤胃"),
    (2026, 8, 19): ("七夕佳节", "宜：晚间防凉 清淡晚膳\n忌：贪凉受风 熬夜劳神"),
    (2026, 9, 25): ("中秋团圆", "宜：月饼配茶 赏月添衣\n忌：高糖过量 露寒着凉"),
    (2026, 10, 18): ("重阳敬老", "宜：护膝登高 饮菊花茶\n忌：受寒着凉 剧烈运动"),
    (2027, 1, 15): ("腊八迎春", "宜：热食杂粮 温补脾胃\n忌：额外多糖 贪凉受风"),
    (2027, 2, 5): ("除夕守岁", "宜：饮食有节 温暖守岁\n忌：贪杯熬夜 漏服慢药"),
    (2027, 2, 6): ("春节新春", "宜：规律作息 防呼吸道\n忌：劳累受凉 暴饮暴食"),
    (2027, 2, 20): ("元宵佳节", "宜：汤圆浅尝 搭配温茶\n忌：睡前过饱 甜腻过量"),
    (2027, 6, 9): ("端午安康", "宜：热食小粽 挂艾辟秽\n忌：粽配冰饮 贪凉伤胃"),
    (2027, 8, 8): ("七夕佳节", "宜：晚间防凉 清淡晚膳\n忌：贪凉受风 熬夜劳神"),
    (2027, 9, 15): ("中秋团圆", "宜：月饼配茶 赏月添衣\n忌：高糖过量 露寒着凉"),
    (2027, 10, 8): ("重阳敬老", "宜：护膝登高 饮菊花茶\n忌：受寒着凉 剧烈运动"),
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
        theme_name, theme_yiji = f"{exact_term[0]}节气", "宜：顺时调养 规律作息\n忌：熬夜劳累 贪凉受风"
    else:
        theme_name, theme_yiji = f"{current_term[1]}养生", "宜：顺时调养 规律作息\n忌：熬夜劳累 贪凉受风"

    return {
        "term_name": current_term[1],
        "term_tip": current_term[2],
        "theme_name": theme_name,
        "theme_yiji": theme_yiji,
        "lunar_str": solar_to_lunar(y, m, d),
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


def download_valid_image(url, referer=None):
    if not url or not url.startswith("http"):
        return None
    if any(h in url.lower() for h in BAD_IMG_DOMAINS):
        return None
    hdrs = dict(HEADERS)
    if referer:
        hdrs["Referer"] = referer
    try:
        r = requests.get(url, headers=hdrs, timeout=12)
        if r.status_code == 200 and "image" in r.headers.get("Content-Type", "").lower() and len(r.content) > 12000:
            return r.content
    except Exception:
        pass
    return None


def extract_hospital_query(title, default_q):
    """从新闻标题中精准提取上海医院名，避免整句搜索抓出无关图"""
    for h in SH_HOSPITALS:
        if h in (title or ""):
            return f"上海 {h} 大楼 实景"
    return default_q


def fetch_baidu_image(query):
    """主图源：百度图片搜索（本土中文实景最准，优先横图）"""
    url = (
        f"https://image.baidu.com/search/acjson?tn=resultjson_com&ipn=rj&ct=201326592"
        f"&fp=result&queryWord={urllib.parse.quote(query)}&word={urllib.parse.quote(query)}"
        f"&pn=0&rn=15&ic=0&s=0"
    )
    try:
        hdrs = dict(HEADERS)
        hdrs["Referer"] = "https://image.baidu.com/"
        r = requests.get(url, headers=hdrs, timeout=12)
        data = r.json().get("data", [])
        candidates = []
        for item in data:
            if not isinstance(item, dict):
                continue
            w, h = item.get("width", 0), item.get("height", 0)
            img_url = item.get("middleURL") or item.get("thumbURL") or ""
            # 优先横版宽图，过滤过小的缩略图
            if img_url and (w == 0 or (w >= 450 and w >= h)):
                candidates.append(img_url)
        random.shuffle(candidates[:8])
        for img_url in candidates[:5]:
            img = download_valid_image(img_url, referer="https://image.baidu.com/")
            if img:
                print(f"🖼️ 百度实景抓图成功 ({query})")
                return img
    except Exception as e:
        print(f"百度抓图跳过 ({query}): {e}")
    return None


def fetch_bing_cn_image(query):
    """备选图源：必应实景摄影"""
    qft = "&qft=" + urllib.parse.quote("+filterui:photo-photo+filterui:aspect-wide")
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
                    print(f"🖼️ 必应实景抓图成功 ({query})")
                    return img
        except Exception:
            continue
    return None


def fetch_clean_openverse_image(query):
    """净化版 Openverse 保底：严格过滤军医/迷彩/胶片/卡通等违和图"""
    url = (
        f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(query)}"
        f"&category=photograph&aspect_ratio=wide&page_size=20"
    )
    try:
        results = requests.get(url, headers={"User-Agent": "ShanghaiMedDaily/2.0"}, timeout=12).json().get("results", [])
        random.shuffle(results)
        for item in results:
            meta_text = (
                (item.get("title") or "") + " " +
                " ".join(t.get("name", "") for t in (item.get("tags") or []))
            ).lower()
            if any(bad in meta_text for bad in BAD_OPENVERSE_WORDS):
                continue
            img = download_valid_image(item.get("thumbnail") or item.get("url"))
            if img:
                print(f"🖼️ Openverse 净化抓图成功 ({query})")
                return img
    except Exception:
        pass
    return None


def prepare_images(data, raw_items, day_index):
    web_imgs, data_uri_imgs = {}, {}
    os.makedirs("docs/assets", exist_ok=True)

    # 版块一：上海晨光 / 中式养生茶饮（绝不掉进外国大本钟）
    s1_q = random.choice(CN_SCENERY_KEYWORDS)
    s1_bytes = (
        fetch_baidu_image(s1_q)
        or fetch_bing_cn_image(s1_q)
        or fetch_clean_openverse_image("shanghai skyline sunrise")
        or fetch_clean_openverse_image("chinese tea cup warm")
    )

    # 版块二：精准匹配上海医院建筑实景 / 现代医疗（绝不出现美军迷彩医生）
    s2_title = (data.get("sec2") or [{}])[0].get("title", "")
    s2_q = extract_hospital_query(s2_title, "上海 三甲医院 现代化 门诊大楼 实景")
    s2_bytes = (
        fetch_baidu_image(s2_q)
        or fetch_baidu_image("上海 现代化 医院 大楼 实景")
        or fetch_bing_cn_image(s2_q)
        or fetch_clean_openverse_image("modern hospital building architecture")
        or fetch_clean_openverse_image("stethoscope medical clinic desk")
    )

    # 版块三：精准匹配上海医院 / 现代医学科研实验室（绝不出现胶片插画）
    s3_title = data.get("sec3", {}).get("lead", {}).get("title", "")
    s3_q = extract_hospital_query(s3_title, "现代 医学 科研 实验室 显微镜 实景")
    s3_bytes = (
        fetch_baidu_image(s3_q)
        or fetch_baidu_image("医学 科研 实验室 显微镜 实景")
        or fetch_bing_cn_image(s3_q)
        or fetch_clean_openverse_image("laboratory microscope science research")
        or fetch_clean_openverse_image("medical research lab glassware")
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
    models_to_try = [LLM_MODEL]
    if "generativelanguage" in LLM_BASE_URL or LLM_MODEL.startswith("gemini"):
        for m in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            if m not in models_to_try:
                models_to_try.append(m)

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
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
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
        "almanac_title": f"【{theme} · 万年历】",
        "date_line": date_info["date_line"],
        "lunar_date": cal_ctx["lunar_str"],
        "yiji": cal_ctx["theme_yiji"],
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

    prompt = f"""你是《{cfg['masthead']}·{cfg['edition']}》主编。本期早报发布日期是 {date_info['date_line']}（{cal_ctx['lunar_str']}），对应节点/节气：【{theme} / {term}】。
核心采编风格：{cfg['editorial_style']}
重要要求：
1. 文案必须精炼、有干货、绝不重复标题！
2. 版块一的4条【养生小贴士】必须包含“时令食疗/茶饮 + 起居护养 + 穴位/运动”。
3. 版块三的 `cols` 数组必须填满 3 条不同的上海前沿临床/医院研究短讯，绝不能为空！
请严格输出合法的 JSON 对象（所有键名和字符串都用双引号，不要尾随逗号，不要 Markdown 代码块）：
{{
  "almanac_title": "【{theme} · 万年历】",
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
        fallback_sec3_cols = fallback["sec3"]["cols"]
        fallback.update(parsed)
        fallback["lunar_date"] = cal_ctx["lunar_str"]
        sec3 = fallback.get("sec3") or {}
        cols = sec3.get("cols") or []
        if len(cols) < 3:
            cols = cols + fallback_sec3_cols[len(cols):3]
            sec3["cols"] = cols
            fallback["sec3"] = sec3
        print(f"✅ 大模型精炼排版成功！精确农历：{cal_ctx['lunar_str']}")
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
        page.set_content(html, wait_until="networkidle")
        page.wait_for_timeout(800)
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
