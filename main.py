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
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com").strip()
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek-chat").strip()
PAGES_URL = os.environ.get("PAGES_URL", "").strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 版块一（民生健康）：中国风景 / 上海晨景 / 中式养生生活随机美图关键词
CN_SCENERY_KEYWORDS = [
    "上海 外滩 晨光 风景 摄影",
    "上海 梧桐树 阳光 街景",
    "中国 江南 园林 风景 摄影",
    "中式 养生 茶饮 温暖 摄影",
    "清晨 公园 阳光 散步 风景",
    "中国 二十四节气 风景 摄影",
]

# 二十四节气（公历近似日期）与专属中医养生要点
SOLAR_TERMS = [
    ((1, 5), "小寒", "小寒大寒，冷成冰团。重在温肾助阳，宜食羊肉汤、核桃、黑芝麻，护好头颈与足底。"),
    ((1, 20), "大寒", "大寒岁末，阴极阳生。饮食由大补转为平补，可饮陈皮生姜红枣茶，早睡晚起避风寒。"),
    ((2, 4), "立春", "立春阳气初生，重在疏肝理气。宜食韭菜、春芽、豆芽，少酸增甘，多去户外舒展筋骨。"),
    ((2, 19), "雨水", "雨水湿气渐起，重在健脾祛湿。宜食山药、薏米、红豆粥，注意“春捂”防倒春寒。"),
    ((3, 5), "惊蛰", "惊蛰春雷动，肝火易旺。宜食雪梨、百合、菠菜润肺清肝，规律作息忌熬夜动怒。"),
    ((3, 20), "春分", "春分昼夜平分，重在调和阴阳。饮食忌大热大寒，宜食春笋、荠菜，保持心情舒畅。"),
    ((4, 4), "清明", "清明踏青时节，重在柔肝护肺。过敏体质外出注意防护，饮食清淡，可饮菊花枸杞茶。"),
    ((4, 20), "谷雨", "谷雨雨生百谷，湿邪易困脾。宜食冬瓜、芡实、香椿，晚间热水泡脚助眠祛湿。"),
    ((5, 5), "立夏", "立夏入夏养心，重在清心降火。宜食莲子、红豆、苦瓜，午间小憩 20 分钟养心神。"),
    ((5, 21), "小满", "小满湿热渐盛，防皮肤与肠胃不适。宜食丝瓜、绿豆、赤小豆，忌贪食生冷冰饮。"),
    ((6, 5), "芒种", "芒种湿热交蒸，易感倦怠。宜食酸梅汤、冬瓜薏米汤生津解暑，勤补水忌大汗吹冷风。"),
    ((6, 21), "夏至", "夏至阳极阴生，护阳防暑并重。空调温度不低于 26℃，宜食凉面、荷叶粥、西红柿。"),
    ((7, 7), "小暑", "小暑入伏前奏，谨防中暑与情绪焦躁。宜食黄鳝、莲藕、绿豆汤，傍晚适度散步微汗。"),
    ((7, 22), "大暑", "大暑一年最热，重在清热益气。可饮西洋参麦冬茶，慢病人群高温时段减少外出。"),
    ((8, 7), "立秋", "立秋暑热未消、秋燥渐起。宜“平补润燥”，多食银耳、梨、蜂蜜，贴秋膘忌过于油腻。"),
    ((8, 23), "处暑", "处暑出暑，昼夜温差加大。重在滋阴润肺、防“秋乏”，早睡早起，多食百合、莲藕。"),
    ((9, 7), "白露", "白露身不露，早晚添衣护肚脐与脚踝。宜食白萝卜、山药、银耳羹，防呼吸道敏感。"),
    ((9, 23), "秋分", "秋分凉燥明显，重在润肺生津。宜食秋梨、芝麻、核桃、柚子，保持室内适宜湿度。"),
    ((10, 8), "寒露", "寒露脚不露，防心脑血管受冷收缩。宜睡前温水泡脚，饮食温润，多食南瓜、板栗。"),
    ((10, 23), "霜降", "霜降补冬不如补霜降，重在健脾养胃、防寒护膝。宜食柿子、白萝卜炖牛肉、山药。"),
    ((11, 7), "立冬", "立冬藏精蓄锐，重在温补肾阳。宜食黑豆、羊肉、栗子，晨练待日出后再出门。"),
    ((11, 22), "小雪", "小雪天寒易郁，多晒背补阳气。宜食黑木耳、菠菜、萝卜汤，防室内干燥多饮温水。"),
    ((12, 7), "大雪", "大雪进补正当时，护好心脑血管。宜食红枣桂圆粥、莲藕排骨汤，监测晨起血压。"),
    ((12, 21), "冬至", "冬至一阳生，进补与防寒并重。宜食饺子、汤圆、当归生姜羊肉汤，早睡养阴藏阳。"),
]

# 中国节日为主 + 国际通用/健康节日为辅（支持公历固定日 + 2026-2027 农历大节）
FESTIVALS = {
    # 公历中国节日 & 国际通用/健康日 (月, 日)
    (1, 1): ("元旦", "中国法定节日", "新年伊始万象更新！节日期间聚餐增多，提醒市民饮食七分饱、少酒护肝，早睡调作息，以饱满状态开启健康新一年。"),
    (12, 31): ("跨年迎新", "岁末特别策划", "明日即将迎来元旦！岁末跨年谨防熬夜与降温受寒，心脑血管慢病人群注意保暖与按时服药，平安健康迎新年。"),
    (3, 8): ("国际妇女节", "国际节日", "关爱女性全周期健康：建议适龄女性定期关注两癌筛查、甲状腺及骨密度检查，日常注重补铁养血与情绪疏解。"),
    (3, 21): ("世界睡眠日", "国际健康日", "优质睡眠是最好的“补药”：建议睡前 1 小时远离手机蓝光，固定起床时间，长期失眠可至三甲医院睡眠门诊评估。"),
    (4, 7): ("世界卫生日", "国际健康日", "践行“每个人是自己健康第一责任人”理念，定期体检、控盐控油、戒烟限酒，把慢病防线前移。"),
    (5, 1): ("五一国际劳动节", "法定节日", "小长假出游或居家休整，注意防晒补水、劳逸结合；久坐伏案人群趁假期舒展颈肩腰背，远离“假日疲劳”。"),
    (6, 1): ("国际儿童节", "国际节日", "守护儿童健康成长：关注视力防控（每日户外 2 小时）、均衡营养与脊柱发育，做好夏季防蚊与手足口预防。"),
    (9, 29): ("世界心脏日", "国际健康日", "护心从日常做起：每周保持 150 分钟中等强度有氧运动，控制血压、血脂、血糖，出现胸闷胸痛及时就医。"),
    (10, 1): ("国庆节", "中国法定节日", "欢度国庆佳节！长假出行备好常用药，饮食切忌暴饮暴食与生冷混杂，老年群体长途乘车注意活动下肢防血栓。"),
    (11, 14): ("世界糖尿病日", "国际健康日", "科学控糖重在“管住嘴、迈开腿”：主食粗细搭配，餐后散步 20 分钟，高危人群定期监测空腹及餐后血糖。"),
    (12, 25): ("圣诞节", "国际通用节日", "岁末冬日聚会增多，室内外温差大，外出注意防风保暖，聚餐后适当饮用温热消食茶，呵护肠胃健康。"),
}

# 2026-2027 中国传统农历节日精确公历映射 (年, 月, 日)
LUNAR_FESTIVALS = {
    (2026, 2, 16): ("除夕", "中国传统节日", "辞旧迎新守岁夜，年夜饭丰盛切忌过饱过油，慢病人群勿忘按时服药，守岁量力而行，阖家安康！"),
    (2026, 2, 17): ("春节", "中国传统节日", "恭贺新春！春节走亲访友注意防寒防流感，饮食荤素搭配，可饮山楂陈皮茶解腻消食，祝您马年健康顺遂！"),
    (2026, 3, 3): ("元宵节", "中国传统节日", "元宵佳节团圆夜！汤圆糯米粘滞、糖油偏高，老人、儿童及控糖人群建议浅尝辄止（2-4颗），搭配温茶助消化。"),
    (2026, 6, 19): ("端午节", "中国传统节日", "端午安康！挂艾草、佩香囊有助芳香辟秽；粽子宜热食、忌与冰饮同吃，胃肠偏弱者建议选择清淡小粽。"),
    (2026, 8, 19): ("七夕节", "中国传统节日", "佳节良宵，愿身心皆安。夏末初秋注意早晚防凉，与家人伴侣共进清淡晚膳，保持愉悦平和好心态。"),
    (2026, 9, 25): ("中秋节", "中国传统节日", "但愿人长久，千里共婵娟！月饼高糖高脂，建议切块分享、搭配普洱或绿茶解腻，秋夜赏月记得添衣防露寒。"),
    (2026, 10, 18): ("重阳节", "中国传统节日", "九九重阳敬老安康！登高赏秋量力而行、护好膝关节，秋燥时节多陪长辈饮温润菊花茶、监测血压变化。"),
    (2027, 1, 15): ("腊八节", "中国传统节日", "过了腊八就是年！一碗热腾腾的腊八粥温补脾胃、益气养血，控糖人群可适当增加杂豆燕麦比例、不额外加糖。"),
    (2027, 2, 5): ("除夕", "中国传统节日", "除夕团圆夜，饮食有节、起居有常，切忌贪杯熬夜，愿您与家人平安健康迎新春！"),
    (2027, 2, 6): ("春节", "中国传统节日", "新春大吉！节日期间规律作息、适度散步，防范冬春季呼吸道传染病，祝全家安康！"),
    (2027, 2, 20): ("元宵节", "中国传统节日", "元宵佳节快乐！汤圆美味但难消化，建议白天食用、细嚼慢咽，搭配蔬菜水果更均衡。"),
}


def get_calendar_context(now):
    """计算当前节气与节日特别策划（中国节日为主，国际节日为辅，节气必有）"""
    y, m, d = now.year, now.month, now.day
    md = (m, d)

    # 1. 查找当前所处节气 & 是否正好轮到节气当天（前后1天内均触发节气特辑）
    current_term = SOLAR_TERMS[-1]
    exact_term = None
    for term_md, name, tip in SOLAR_TERMS:
        term_dt = datetime.date(y, term_md[0], term_md[1])
        diff = (now.date() - term_dt).days
        if diff >= 0:
            current_term = (term_md, name, tip)
        if abs(diff) <= 1:
            exact_term = (name, tip, diff)

    # 2. 查找节日（优先中国农历大节，其次公历中国/国际节日）
    fest_info = LUNAR_FESTIVALS.get((y, m, d)) or FESTIVALS.get(md)

    special = None
    if fest_info:
        fname, ftype, fbody = fest_info
        special = {
            "title": f"🎊 【{fname} · 特别健康策划】",
            "tag": ftype,
            "body": fbody,
            "name": fname,
        }
    elif exact_term:
        tname, ttip, diff = exact_term
        prefix = "今日节气" if diff == 0 else ("明日节气" if diff == -1 else "节气特辑")
        special = {
            "title": f"🌿 【二十四节气 · {tname}养生特辑】",
            "tag": prefix,
            "body": ttip,
            "name": tname,
        }

    return {
        "current_term_name": current_term[1],
        "current_term_tip": current_term[2],
        "special": special,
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
                # 清理摘要里重复的标题与媒体名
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
    bad_hosts = ("gstatic.com", "googleusercontent.com", "google.com")
    if any(h in url for h in bad_hosts):
        return None
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        ctype = r.headers.get("Content-Type", "").lower()
        if r.status_code == 200 and "image" in ctype and len(r.content) > 12000:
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


def fetch_bing_cn_image(query, aspect="wide"):
    qft = "+filterui:aspect-wide" if aspect == "wide" else "+filterui:aspect-tall"
    url = f"https://cn.bing.com/images/search?q={urllib.parse.quote(query)}&qft={urllib.parse.quote(qft)}&form=HDRSC2"
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        murls = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', r.text)
        if not murls:
            murls = re.findall(r'"murl":"(https?://[^"]+?)"', r.text)
        candidates = murls[:10]
        random.shuffle(candidates)
        for img_url in candidates[:5]:
            img = download_valid_image(img_url)
            if img:
                print(f"🖼️ 必应中国抓图成功: {query}")
                return img
    except Exception as e:
        print(f"必应中国抓图失败 ({query}): {e}")
    return None


def fetch_bing_cn_wallpaper():
    try:
        url = "https://cn.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8&mkt=zh-CN"
        imgs = requests.get(url, headers=HEADERS, timeout=10).json().get("images", [])
        if imgs:
            img_url = "https://cn.bing.com" + random.choice(imgs)["url"]
            return download_valid_image(img_url)
    except Exception:
        pass
    return None


def prepare_images(data, raw_items, day_index):
    web_imgs, data_uri_imgs = {}, {}
    os.makedirs("docs/assets", exist_ok=True)

    s1_bytes = (
        fetch_bing_cn_image(random.choice(CN_SCENERY_KEYWORDS), aspect="tall")
        or fetch_bing_cn_wallpaper()
    )

    s2_title = (data.get("sec2") or [{}])[0].get("title", "上海三甲医院 临床医生")
    s2_link = raw_items[1]["link"] if len(raw_items) > 1 else ""
    s2_bytes = (
        fetch_article_og_image(s2_link)
        or fetch_bing_cn_image(s2_title, aspect="wide")
        or fetch_bing_cn_image("上海 三甲医院 医生 手术室 实景", aspect="wide")
    )

    s3_title = data.get("sec3", {}).get("lead", {}).get("title", "上海医院 医学科研 实验室")
    s3_link = raw_items[4]["link"] if len(raw_items) > 4 else ""
    s3_bytes = (
        fetch_article_og_image(s3_link)
        or fetch_bing_cn_image(s3_title, aspect="tall")
        or fetch_bing_cn_image("中国 医学科研 医生 临床研究", aspect="tall")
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


def build_fallback(cfg, raw_items, date_info, cal_ctx):
    def get_item(idx, default_title, min_desc):
        if idx < len(raw_items):
            r = raw_items[idx]
            body = r["summary"] if len(r["summary"]) > 28 else f"据{r['source']}报道，{r['title']}。{min_desc}"
            return {"title": r["title"][:32], "body": body[:95], "source": r["source"], "tags": ["沪医动态"]}
        return {"title": default_title, "body": min_desc, "source": "上海卫健", "tags": ["健康资讯"]}

    term_name = cal_ctx["current_term_name"]
    term_tip = cal_ctx["current_term_tip"]

    return {
        "masthead": cfg["masthead"],
        "edition": cfg["edition"],
        "solar_badge": f"{term_name}时令",
        "issue_no": f"第 {date_info['day_of_year']:03d} 期",
        "almanac_title": f"【{term_name} · 养生历】",
        "date_line": date_info["date_line"],
        "lunar_date": f"当前节气：{term_name}",
        "yiji": "宜：顺时调养 规律作息\n忌：熬夜劳累 贪凉受风",
        "ribbon": f"{date_info['cn_date']} · {cfg['subtitle']}",
        "festival_special": cal_ctx["special"] or {},
        "sec1": {
            "title": get_item(0, "沪上三甲医院发布近期健康防病提示", "")["title"],
            "body": get_item(0, "", "建议市民关注本地医疗资源布局与便民就医政策，结合季节变化做好日常健康防护。")["body"],
            "source": get_item(0, "", "")["source"],
            "tips_title": f"【{term_name}防护与起居指南】",
            "tips": [
                "① 起居有常：顺应节气早睡晚起，重点护好头颈、腰腹与足底；",
                "② 膳食均衡：温热易消化为主，少油少盐，适量补充优质蛋白；",
                "③ 适度运动：待阳光充足时户外散步 20-30 分钟，微汗即止；",
                "④ 慢病监测：高血压、糖尿病等群体按时服药，留意指标波动。"
            ],
            "tags": ["防病提醒", f"{term_name}养生", "健康上海"],
            "sidebar": {
                "title": "市疾控中心近期家庭防护要点",
                "points": [
                    "重点人群按建议及时接种季节性疫苗，降低重症风险；",
                    "室内每日开窗通风 2-3 次，每次 20 分钟保持空气流通；",
                    "勤洗手、注意饮食卫生，出现持续发热或不适及时就医。"
                ],
                "source": "上海市疾控中心"
            }
        },
        "sec2": [
            get_item(1, "三甲医院微创新技术动态", "该项进展将进一步提升沪上疑难杂症诊疗效率，为患者带来更精准、微创的临床获益。"),
            get_item(2, "智慧医疗与便民服务升级", "通过多院区联动与数字化升级，助力市民就近享受同质化的优质三甲医疗服务。"),
            get_item(3, "重点专科诊疗新进展", "上海各大三甲医院持续推进重点专科建设，在临床规范化诊疗与患者康复管理方面不断突破。")
        ],
        "sec3": {
            "lead": get_item(4, "上海临床研究最新成果发布", "上海临床科研团队依托多中心协作优势，持续推动医学前沿成果向临床一线转化落地。"),
            "cols": [
                get_item(5, "前沿突破一", "聚焦临床痛点与创新诊疗方案，为业内提供重要循证参考。"),
                get_item(6, "前沿突破二", "完善区域医疗资源配置，提升疑难重症救治与康复水平。"),
                get_item(7, "前沿突破三", "探索多元化医疗服务模式，兼顾专业质量与患者就医体验。")
            ]
        },
        "sec4_wellness": [
            {
                "tag": f"{term_name} · 岁时调养",
                "title": f"{term_name}时节顺时养生要点",
                "body": term_tip
            },
            {
                "tag": "食疗 · 时令茶饮",
                "title": "陈皮红枣山药温润方",
                "body": "取山药半根、红枣 3 颗、陈皮 3 克煮粥或代茶饮，健脾益气、温中散寒，老少皆宜（控糖人群可减红枣）。"
            },
            {
                "tag": "经络 · 居家微运动",
                "title": "睡前揉按涌泉与足三里",
                "body": "晚间温水泡脚 15 分钟后，搓热掌心揉按足底涌泉穴与膝下足三里各 2 分钟，有助引火归元、改善睡眠质量。"
            }
        ],
        "footer_note": cfg["footer_note"]
    }


def curate_with_llm(cfg, raw_items, date_info, cal_ctx):
    fallback = build_fallback(cfg, raw_items, date_info, cal_ctx)
    if not LLM_API_KEY or not raw_items:
        print("⚠️ 未检测到 LLM_API_KEY，当前使用增强保底模式（建议在 Secrets 配置免费 Gemini Key 以获得更丰富专业的文章内容）")
        return fallback

    special_hint = ""
    if cal_ctx["special"]:
        special_hint = f"特别注意：今日涉及重要节点【{cal_ctx['special']['name']}】，请务必在 festival_special 中写出应景、温暖且有实用价值的节日/节气特别健康内容！"

    prompt = f"""你是《{cfg['masthead']}·{cfg['edition']}》主编。今天是 {date_info['date_line']}，当前节气为【{cal_ctx['current_term_name']}】。
{special_hint}
核心采编风格：{cfg['editorial_style']}
重要要求：内容要饱满充实、有干货、不空洞，避免直接重复标题！
请从以下原始资讯中去重精选，严格按下方 JSON 结构输出（不要输出 Markdown 代码块）：
{{
  "almanac_title": "【{cal_ctx['current_term_name']} · 养生历】",
  "lunar_date": "写明当天的农历日期与节气",
  "yiji": "宜：6-10字\\n忌：6-10字",
  "festival_special": {{
    "title": "若有节日或节气则填如【🎊 元旦 · 特别健康策划】，否则留空字符串",
    "tag": "中国传统节日 / 法定节日 / 二十四节气 / 国际节日",
    "body": "60-90字应景的节日/节气健康特别提醒与祝福（无节日/节气时留空）"
  }},
  "sec1": {{
    "title": "16-24字市民健康主标题（通俗易懂）",
    "body": "80-110字充实正文（讲清背景、重点人群与实用动作）",
    "source": "精简来源",
    "tips_title": "【{cal_ctx['current_term_name']}防护与起居指南】",
    "tips": ["① ...", "② ...", "③ ...", "④ ..."],
    "tags": ["4字标签1", "4字标签2", "4字标签3"],
    "sidebar": {{
      "title": "14-20字疾控/家庭防护标题",
      "points": ["要点1（22字内）", "要点2（22字内）", "要点3（22字内）"],
      "source": "上海市疾控中心"
    }}
  }},
  "sec2": [
    {{"title": "16-24字临床技术头条", "body": "75-100字（专业术式/亮点 + 患者实际获益）", "source": "医院/媒体名", "tags": ["专业标签", "大众标签"]}},
    {{"title": "14-22字医院动态次条", "body": "65-85字（专业亮点 + 就医便利）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}},
    {{"title": "18-28字重磅通栏标题", "body": "80-110字（兼顾临床价值与大众通俗解读）", "source": "医院/媒体名", "tags": ["标签1", "标签2"]}}
  ],
  "sec3": {{
    "lead": {{"title": "18-28字前沿研究头条", "body": "80-110字（保留核心数据/团队 + 临床意义）", "source": "医院/媒体名"}},
    "cols": [
      {{"title": "12-18字短题1", "body": "55-70字（专业干货+临床意义）", "source": "来源1"}},
      {{"title": "12-18字短题2", "body": "55-70字（专业干货+临床意义）", "source": "来源2"}},
      {{"title": "12-18字短题3", "body": "55-70字（专业干货+临床意义）", "source": "来源3"}}
    ]
  }},
  "sec4_wellness": [
    {{"tag": "{cal_ctx['current_term_name']} · 岁时调养", "title": "10-14字标题", "body": "50-65字当季中医起居与情志调养建议"}},
    {{"tag": "食疗 · 时令茶饮", "title": "10-14字食疗方名", "body": "50-65字具体食材、做法与功效，注明禁忌人群"}},
    {{"tag": "经络 · 居家微运动", "title": "10-14字穴位或动作名", "body": "50-65字居家可做的穴位按揉或导引动作"}}
  ]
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
        # 如果日历引擎判定今日有节日/节气，而模型漏填，则用引擎自带的兜底
        if cal_ctx["special"] and not (parsed.get("festival_special") or {}).get("title"):
            parsed["festival_special"] = cal_ctx["special"]
        fallback.update(parsed)
        return fallback
    except Exception as e:
        print(f"LLM 填版失败，使用增强保底排版: {e}")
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
        page = browser.new_page(viewport={"width": 780, "height": 1280}, device_scale_factor=2)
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
        "day_of_year": now.timetuple().tm_yday,
    }

    cal_ctx = get_calendar_context(now)
    cfg = load_config()
    raw = fetch_news(cfg["search_queries"])
    data = curate_with_llm(cfg, raw, date_info, cal_ctx)
    img_file = render_newspaper(data, raw, date_info["day_of_year"])
    push_to_wecom(img_file, cn_date)
