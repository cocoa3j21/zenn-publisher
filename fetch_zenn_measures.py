"""Zenn の公開記事から反響数値（いいね・ブックマーク・コメント）を測って残す。

`https://zenn.dev/api/articles?username=<user>&page=<n>` は記事を新しい順に返し、
`next_page` が null ならそれが全数。**表示数（views）と売上はこの API の応答に含まれない**
（2026-12-23 実測：記事オブジェクトのキー 17 個、`price` は有料記事のみに入る）。

使い方:
    python fetch_zenn_measures.py cocoa3j21 results/zenn_measures_$(date +%Y%m%d).json
"""

import json
import pathlib
import sys
import urllib.error
import urllib.request

API = "https://zenn.dev/api/articles?username={user}&page={page}"
HEADERS = {"User-Agent": "Mozilla/5.0"}
SORTED_KEYS = ("liked_count", "bookmarked_count", "comments_count")


def fetch_page(user, page):
    url = API.format(user=user, page=page)
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch_all(user):
    articles = []
    page = 1
    while True:
        payload = fetch_page(user, page)
        rows = payload.get("articles") or []
        if page == 1 and not rows:
            raise SystemExit("1 ページ目が 0 件（未公開か取得失敗。全数とは解釈しない）")
        articles.extend(rows)
        if not payload.get("next_page"):
            return articles
        page = int(payload["next_page"])


def summarize(user, articles):
    rows = [
        {
            "slug": a["slug"],
            "title": a["title"],
            "path": a["path"],
            "published_at": a["published_at"],
            "article_type": a["article_type"],
            "price": a.get("price"),
            "body_letters_count": a["body_letters_count"],
            "liked_count": a["liked_count"],
            "bookmarked_count": a["bookmarked_count"],
            "comments_count": a["comments_count"],
        }
        for a in articles
    ]
    rows.sort(key=lambda r: r["published_at"] or "")
    totals = {key: sum(r[key] for r in rows) for key in SORTED_KEYS}
    priced = [r["slug"] for r in rows if r["price"]]
    return {
        "username": user,
        "measured_at_utc": _utc_now(),
        "source": f"https://zenn.dev/api/articles?username={user}",
        "article_count": len(rows),
        "totals": totals,
        "paid_articles": priced,
        "not_measured": ["views（表示数）", "売上", "フォロワー数"],
        "articles": rows,
    }


def _utc_now():
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def render_text(report):
    lines = [
        "Zenn 反響 初記録",
        f"計測日時(UTC): {report['measured_at_utc']}",
        f"ユーザー: {report['username']} / 記事数: {report['article_count']}",
        "いいね {liked} / ブックマーク {bookmarked} / コメント {comments}".format(
            liked=report["totals"]["liked_count"],
            bookmarked=report["totals"]["bookmarked_count"],
            comments=report["totals"]["comments_count"],
        ),
        f"有料記事: {len(report['paid_articles'])} 本（売上は未計測）",
        f"この計測器が取れないもの: {'、'.join(report['not_measured'])}",
        "",
        f"{'公開日':<11} {'いいね':>4} {'BM':>3} {'コメント':>6} {'字数':>6}  型    タイトル",
    ]
    for row in report["articles"]:
        lines.append(
            f"{row['published_at'][:10]:<11} {row['liked_count']:>4} "
            f"{row['bookmarked_count']:>3} {row['comments_count']:>6} "
            f"{row['body_letters_count']:>6}  {row['article_type']:<5} {row['title']}"
        )
    return "\n".join(lines)


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    user, out_path = argv[1], pathlib.Path(argv[2])
    try:
        articles = fetch_all(user)
    except urllib.error.URLError as error:
        raise SystemExit(f"取得失敗: {error}")
    report = summarize(user, articles)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text_path = out_path.with_suffix("").with_name(out_path.stem + "_summary.txt")
    text = render_text(report)
    text_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\n保存: {out_path} / {text_path}")


if __name__ == "__main__":
    main(sys.argv)
