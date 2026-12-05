import hashlib
import html
import logging
import os
import re
from urllib.parse import urljoin, urlparse

import requests

from services.dynamo_client import get_user_data, put_user_data
from services.telegram_client import send_telegram_message
from utils.clock import now_utc

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# State lives in the user-data table under one row per watched site.
STATE_TYPE = "sitemap_seen"

FETCH_TIMEOUT_SECONDS = 20
USER_AGENT = "release-watch/1.0"

# Keep a big drop readable: a text lists this much and counts the rest.
MAX_GROUPS = 6
MAX_TITLES_PER_GROUP = 8

# A sitemap can be an index that points at child sitemaps. Follow this many.
MAX_CHILD_SITEMAPS = 25

# Stores that keep every product under /products/ have no section page to
# link, so the text links each new product directly.
FLAT_PRODUCT_SECTION = "products"

# Product pages opened per text to find the link that works in a browser.
MAX_LINK_LOOKUPS = 8

_URL_BLOCK = re.compile(r"<url>(.*?)</url>", re.S)
_LOC = re.compile(r"<loc>([^<]+)</loc>")
_IMAGE_FILE = re.compile(r"\.(png|jpe?g|gif|webp|avif|heic|tiff?)$", re.I)
_IMAGE_TITLE = re.compile(r"<image:title>(.*?)</image:title>", re.S)
_CHILD_SITEMAP = re.compile(r"<sitemap>\s*<loc>([^<]+)</loc>", re.S)
_FEED_ENTRY = re.compile(r"<entry>(.*?)</entry>", re.S)
_FEED_LINK = re.compile(r"<link\b[^>]*\bhref=[\"']([^\"']+)[\"']")
_FEED_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.S)
_SHOP_ITEM = re.compile(r"<div\s+class=\"(product-list-item(?:\s[^\"]*)?)\"")
_SHOP_LINK = re.compile(
    r"class=\"product-list-item-link\"\s+href=[\"']?([^\s\"'>]+)[\"']?"
    r"(?:\s+aria-label=\"([^\"]*)\")?"
)

# One row per watched address counts the runs in a row that could not read it.
HEALTH_TYPE = "watch_health"

# Six failed runs in a row, ten minutes apart, is about an hour.
FAILURE_ALERT_RUNS = 6

# Outcomes that mean the address could not be read. "send failed" is not one:
# the store was read fine.
READ_FAILURES = ("error", "empty")

# Added to a shop-page product's address while it can be bought, so a product
# shown early as sold out still counts as new the day it goes on sale.
BUYABLE_MARK = "#buyable"


def lambda_handler(event, context):
    """Text the owner when a watched store lists pages it did not list before.

    Runs on a schedule. Each watched address is a sitemap, a store's Atom
    feed (for example a "new releases" collection feed), or a shop page such
    as a store's home page. The first run for an address only records what is
    there; later runs report what was added. One address failing never stops
    the others.
    """
    results = {}
    for sitemap_url in _sitemap_urls():
        try:
            results[sitemap_url] = _check_site(sitemap_url)
        except Exception:
            logger.exception("Release watch failed for %s", sitemap_url)
            results[sitemap_url] = "error"
        try:
            _track_health(sitemap_url, results[sitemap_url])
        except Exception:
            logger.exception("Release watch health check failed for %s", sitemap_url)

    return {"statusCode": 200, "results": results}


def _sitemap_urls():
    raw = os.environ.get("RELEASE_WATCH_SITEMAPS", "")
    return [entry.strip() for entry in raw.split(",") if entry.strip()]


def _owner_chat_ids():
    """The chats on the allow list are the owners; they get the text."""
    raw = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "")
    chat_ids = [entry.strip() for entry in raw.split(",") if entry.strip()]
    if not chat_ids:
        logger.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty — nobody to notify")
    return chat_ids


def _track_health(watch_url, outcome):
    """Text the owners once when an address keeps failing, and once when it is back.

    Writes only when the stored count or flag changes.
    """
    state_id = _state_id(watch_url)
    row = get_user_data(state_id, HEALTH_TYPE) or {}
    failures = int(row.get("failures") or 0)
    alerted = bool(row.get("alerted"))
    place = _display_address(watch_url)

    if outcome not in READ_FAILURES:
        if alerted:
            _text_owners(f"Release watch is reading {place} again.")
        if failures or alerted:
            _save_health(state_id, 0, False)
        return

    # Already told; stay quiet and leave the row alone until it works again.
    if alerted:
        return

    failures += 1
    if failures >= FAILURE_ALERT_RUNS:
        message = (
            f"Release watch can't read {place}. It has failed {failures} checks "
            "in a row, about an hour. New items there may be missed until it "
            "works again."
        )
        # Only mark it once someone was told, so a failed send retries.
        alerted = _text_owners(message) > 0
    _save_health(state_id, failures, alerted)


def _text_owners(message):
    """Send one text to every owner. Returns how many sends worked."""
    sent = 0
    for chat_id in _owner_chat_ids():
        try:
            send_telegram_message(chat_id, message)
            sent += 1
        except Exception:
            logger.exception("Could not send release watch text to chat_id=%s", chat_id)
    return sent


def _save_health(state_id, failures, alerted):
    put_user_data(
        state_id, HEALTH_TYPE,
        failures=failures, alerted=alerted, updated_at=now_utc().isoformat(),
    )


def _display_address(watch_url):
    """The address as host and path, without the scheme."""
    parsed = urlparse(watch_url)
    return f"{parsed.netloc}{parsed.path}"


def _check_site(sitemap_url):
    """Compare one sitemap with what was seen before. Returns a short outcome."""
    host = urlparse(sitemap_url).netloc
    state_id = _state_id(sitemap_url)

    pages = fetch_pages(sitemap_url)

    # An empty or broken sitemap must never be read as "everything is new later".
    if not pages:
        logger.warning("No pages found in %s; leaving state alone", sitemap_url)
        return "empty"

    current = {_key(url): (url, title) for url, title in pages}
    state = get_user_data(state_id, STATE_TYPE)

    if state is None:
        _save(state_id, set(current))
        logger.info("First run for %s: recorded %d pages", host, len(current))
        return "seeded"

    seen = set(state.get("seen") or [])
    # A product that is both new and buyable shows up twice; text it once.
    new_pages = list({
        url.removesuffix(BUYABLE_MARK): (url.removesuffix(BUYABLE_MARK), title)
        for key, (url, title) in current.items() if key not in seen
    }.values())
    if not new_pages:
        return "no change"

    logger.info("%d new pages on %s", len(new_pages), host)
    message = build_message(host, _with_store_links(new_pages))

    sent = 0
    for chat_id in _owner_chat_ids():
        try:
            send_telegram_message(chat_id, message)
            sent += 1
        except Exception:
            logger.exception("Could not send release text to chat_id=%s", chat_id)

    # Only remember the pages once someone was told, so a failed send retries.
    if sent:
        _save(state_id, seen | set(current))
        return f"notified {len(new_pages)}"
    return "send failed"


def _state_id(watch_url):
    """The table row for one watched address.

    A site's sitemap keeps the bare host. Anything else, such as a feed, gets
    its own row: a store can list a product page in its sitemap days before
    the product shows up in its release feed, and the two must not share
    one memory or the release would look old.
    """
    parsed = urlparse(watch_url)
    if parsed.path.rstrip("/").endswith("sitemap.xml"):
        return f"watch#{parsed.netloc}"
    return f"watch#{parsed.netloc}{parsed.path}"


def _fetch(url):
    response = requests.get(
        url, headers={"User-Agent": USER_AGENT}, timeout=FETCH_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    # Sitemaps are UTF-8. Some stores send no charset, and then requests
    # guesses one; a wrong guess would garble titles and change fingerprints.
    return response.content.decode("utf-8", errors="replace")


def _fetch_fresh(url):
    """Fetch a sitemap past the store's page cache.

    Some stores serve a sitemap copy that is hours old, and skip that cache
    when the address carries a query. If a store rejects the extra query,
    fall back to the plain address.
    """
    separator = "&" if "?" in url else "?"
    try:
        return _fetch(f"{url}{separator}fresh={int(now_utc().timestamp())}")
    except requests.RequestException:
        logger.warning("Fresh fetch failed for %s; trying the plain address", url)
        return _fetch(url)


def fetch_pages(sitemap_url):
    """Every (url, title) a sitemap lists, following one level of index.

    A child sitemap that fails raises, so the whole site is skipped this run.
    A partial read on the first run would make the missing pages look new later.
    """
    text = _fetch_fresh(sitemap_url)
    if "<feed" in text and "<entry>" in text:
        return parse_feed(text)
    if _SHOP_ITEM.search(text):
        return parse_shop_page(text, sitemap_url)
    children = [html.unescape(loc).strip() for loc in _CHILD_SITEMAP.findall(text)]
    if not children:
        return parse_sitemap(text)

    if len(children) > MAX_CHILD_SITEMAPS:
        logger.warning(
            "%s lists %d child sitemaps; reading the first %d",
            sitemap_url, len(children), MAX_CHILD_SITEMAPS,
        )
    pages = []
    for child in children[:MAX_CHILD_SITEMAPS]:
        pages.extend(parse_sitemap(_fetch(child)))
    return pages


def _with_store_links(pages):
    """Swap sitemap product addresses for the links the store itself uses.

    Only the first few products are looked up, so a big drop stays quick.
    """
    linked = []
    lookups = 0
    for url, title in pages:
        if _is_flat_product(url) and lookups < MAX_LINK_LOOKUPS:
            lookups += 1
            url = _store_link(url)
        linked.append((url, title))
    return linked


def _store_link(url):
    """The address a product page uses for itself, or the given one.

    Some stores list /products/name in the sitemap, but in a browser that
    address bounces to the home page. Only the form the store links to
    itself, such as /us/products/name?Size=S, opens the product.
    """
    parsed = urlparse(url)
    own_link = re.compile(
        r"href=[\"']([^\"'#]*" + re.escape(parsed.path) + r"(?:\?[^\"'#]*)?)[\"'#]"
    )
    try:
        match = own_link.search(_fetch(url))
    except Exception:
        logger.warning("Could not read %s; texting the sitemap address", url)
        return url
    if not match:
        return url
    link = urljoin(url, html.unescape(match.group(1)))
    return link if urlparse(link).netloc == parsed.netloc else url


def _save(state_id, keys):
    put_user_data(state_id, STATE_TYPE, seen=keys, updated_at=now_utc().isoformat())


def _key(url):
    """A short fingerprint, so a few thousand pages fit in one table row."""
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def parse_sitemap(xml_text):
    """Return (url, title) for every page in a sitemap. Title may be ""."""
    pages = []
    for block in _URL_BLOCK.findall(xml_text or ""):
        loc = _LOC.search(block)
        if not loc:
            continue
        url = html.unescape(loc.group(1)).strip()
        title = _IMAGE_TITLE.search(block)
        pages.append((url, _product_title(url, title.group(1) if title else "")))
    return pages


def parse_feed(xml_text):
    """Return (url, title) for every entry in an Atom feed."""
    pages = []
    for entry in _FEED_ENTRY.findall(xml_text or ""):
        link = _FEED_LINK.search(entry)
        if not link:
            continue
        # The entry's own title comes first; variant titles follow it.
        title = _FEED_TITLE.search(entry)
        text = " ".join(html.unescape(title.group(1)).split()) if title else ""
        pages.append((html.unescape(link.group(1)).strip(), text))
    return pages


def parse_shop_page(page_html, page_url):
    """Return (url, title) for every product shown on a shop page.

    A store can put product pages in its sitemap days before the drop, so the
    sitemap alone misses the release. The shop page shows what is on sale
    now. A product that can be bought is listed a second time with a mark on
    its address, so going from sold out to on sale also counts as new.
    """
    pages = []
    chunks = _SHOP_ITEM.split(page_html or "")
    # split() gives: text, classes, text, classes, text, ...
    for classes, chunk in zip(chunks[1::2], chunks[2::2]):
        link = _SHOP_LINK.search(chunk)
        if not link:
            continue
        url = urljoin(page_url, html.unescape(link.group(1)))
        title = " ".join(html.unescape(link.group(2) or "").split())
        pages.append((url, title))
        if "sold-out" not in classes.split():
            pages.append((url + BUYABLE_MARK, title))
    return pages


def _is_flat_product(url):
    # A store's own link can carry a region first, as in /us/products/name.
    return f"/{FLAT_PRODUCT_SECTION}/" in urlparse(url).path


def _product_title(url, image_title):
    """Pull the product name out of a store image title.

    Stores with /products/ pages label the image with the product name alone.
    Stores with sections label images "Collection - Product name - file.png",
    and sometimes leave the file name off. Anything in another shape gives "",
    and the caller falls back to the URL.
    """
    text = " ".join(html.unescape(image_title).split())
    if _is_flat_product(url):
        return text
    parts = [part.strip() for part in text.split(" - ")]
    if len(parts) > 2 and _IMAGE_FILE.search(parts[-1]):
        parts = parts[:-1]
    if len(parts) < 2:
        return ""
    return " - ".join(parts[1:])


def _title_from_url(url):
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return slug.replace("-", " ").strip()


def build_message(host, new_pages):
    """One text for everything new on a site, grouped by store section."""
    groups = {}
    other_pages = []
    for url, title in new_pages:
        path = urlparse(url).path.strip("/")
        if _is_flat_product(url) or "/p/" in f"/{path}/":
            section = FLAT_PRODUCT_SECTION if _is_flat_product(url) else path.split("/", 1)[0]
            groups.setdefault(section, []).append((title or _title_from_url(url), url))
        else:
            other_pages.append(url)

    product_count = sum(len(items) for items in groups.values())
    if product_count:
        noun = "item" if product_count == 1 else "items"
        lines = [f"New on {host}: {product_count} {noun}"]
    else:
        lines = [f"New on {host}"]

    shown = sorted(groups.items(), key=lambda pair: -len(pair[1]))
    for section, items in shown[:MAX_GROUPS]:
        flat = section == FLAT_PRODUCT_SECTION
        lines.append("")
        lines.append(f"{section} ({len(items)})")
        # One line per product name; the first page with that name is linked.
        distinct = list({title: url for title, url in reversed(items)}.items())[::-1]
        for title, url in distinct[:MAX_TITLES_PER_GROUP]:
            lines.append(f"- {title}")
            if flat:
                lines.append(url)
        if len(distinct) > MAX_TITLES_PER_GROUP:
            lines.append(f"and {len(distinct) - MAX_TITLES_PER_GROUP} more")
        if not flat:
            lines.append(f"https://{host}/{section}")
    if len(shown) > MAX_GROUPS:
        lines.append("")
        lines.append(f"Plus {len(shown) - MAX_GROUPS} more sections.")

    if other_pages:
        lines.append("")
        lines.append("New pages:")
        lines.extend(other_pages[:MAX_TITLES_PER_GROUP])
        if len(other_pages) > MAX_TITLES_PER_GROUP:
            lines.append(f"and {len(other_pages) - MAX_TITLES_PER_GROUP} more")

    return "\n".join(lines)
