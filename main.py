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
                link = entry.get("link", "")
                if title and title not in seen:
                    seen.add(title)
                    items.append({
                        "title": title.strip(),
                        "summary": summary[:180],
                        "source": source.strip(),
                        "link": link,
                    })
        except Exception as e:
            print(f"Google News 抓取失败 ({q}): {e}")

    print(f"✅ 本次共抓取到 {len(items)} 条真实上海医疗资讯")
    return items[:limit]


def download_valid_image(url):
    """下载图片并验证是否为有效高清图片（过滤图标与防盗链失败）"""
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
    """尝试从新闻原文页面提取 og:image 配图"""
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
    """免 Key 从必应中国精准检索中文语境高清图（aspect: wide 横图 / tall 竖图）"""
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
    """终极保底：必应中国每日精选高清摄影"""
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
    """
    sec1（民生健康）：中国风景 / 上海晨景 / 中式生活美图随机
    sec2 & sec3（医疗动态/前沿）：优先抓新闻原文配图 -> 其次按中文新闻标题搜国内医疗实景图
    """
    web_imgs, data_uri_imgs = {}, {}
    os.makedirs("docs/assets", exist_
