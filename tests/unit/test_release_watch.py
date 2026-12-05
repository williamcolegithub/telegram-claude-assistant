import os
from unittest.mock import MagicMock, patch

import pytest
import requests

from handlers.release_watch import (
    _key,
    build_message,
    lambda_handler,
    parse_feed,
    parse_shop_page,
    parse_sitemap,
)

MODULE = "handlers.release_watch"
SITEMAP_URL = "https://shop.example.com/sitemap.xml"


@pytest.fixture(autouse=True)
def _no_health_tracking(request):
    """Keep the failure counter out of tests about reading stores.

    The health tests, named test_health_*, run the real counter.
    """
    if request.node.name.startswith("test_health_"):
        yield
        return
    with patch(f"{MODULE}._track_health"):
        yield


def _url(loc, image_title=None):
    image = (
        f"<image:image><image:loc>https://img.example.com/a.png</image:loc>"
        f"<image:title>{image_title}</image:title></image:image>"
        if image_title
        else ""
    )
    return f"<url><loc>{loc}</loc><lastmod>2026-01-01</lastmod>{image}</url>"


def _sitemap(*urls):
    return '<?xml version="1.0"?><urlset>' + "".join(urls) + "</urlset>"


OLD_TEE = _url("https://shop.example.com/spring/p/old-tee", "Spring - Old Tee - old 1.png")
NEW_HAT = _url("https://shop.example.com/fall/p/new-hat", "Fall - New Hat - hat 1.png")
NEW_SOCKS = _url("https://shop.example.com/fall/p/new-socks-x1y2z", "Fall - New Socks - s.png")
FALL_PAGE = _url("https://shop.example.com/fall")


def _settings(sitemaps=SITEMAP_URL, owners="111222333"):
    return patch.dict(
        os.environ,
        {"RELEASE_WATCH_SITEMAPS": sitemaps, "TELEGRAM_ALLOWED_CHAT_IDS": owners},
        clear=False,
    )


def _response(text):
    response = MagicMock()
    response.content = text.encode("utf-8")
    return response


def _seen(*locs):
    return {"seen": {_key(loc) for loc in locs}}


def test_parse_sitemap_reads_urls_and_product_titles():
    pages = parse_sitemap(_sitemap(OLD_TEE, FALL_PAGE))

    assert pages == [
        ("https://shop.example.com/spring/p/old-tee", "Old Tee"),
        ("https://shop.example.com/fall", ""),
    ]


def test_parse_sitemap_unescapes_and_keeps_dashes_inside_a_title():
    pages = parse_sitemap(
        _sitemap(_url("https://shop.example.com/a/p/b", "A - Tom &amp; Co - Navy - b.png"))
    )

    assert pages[0][1] == "Tom & Co - Navy"


def test_parse_sitemap_handles_titles_without_a_file_name_and_spaces_in_urls():
    pages = parse_sitemap(
        _sitemap(
            _url("https://shop.example.com/a/p/odd deck", "A - Odd Deck"),
            _url("https://shop.example.com/a/p/c", "A - Sock - White"),
            _url("https://shop.example.com/a/p/d", "just-a-file.png"),
        )
    )

    assert pages == [
        ("https://shop.example.com/a/p/odd deck", "Odd Deck"),
        ("https://shop.example.com/a/p/c", "Sock - White"),
        ("https://shop.example.com/a/p/d", ""),
    ]


def test_flat_product_pages_use_the_whole_image_title():
    pages = parse_sitemap(
        _sitemap(_url("https://flat.example.com/products/gi-white", "A&amp;P x GI - WHITE"))
    )

    assert pages == [("https://flat.example.com/products/gi-white", "A&P x GI - WHITE")]


def test_flat_products_link_each_product():
    text = build_message(
        "flat.example.com",
        [
            ("https://flat.example.com/products/gi-white", "GI WHITE"),
            ("https://flat.example.com/collections/winter", ""),
        ],
    )

    assert text.splitlines()[0] == "New on flat.example.com: 1 item"
    assert "- GI WHITE" in text
    assert "- GI WHITE\nhttps://flat.example.com/products/gi-white" in text
    assert "https://flat.example.com/collections/winter" in text


INDEX = (
    "<sitemapindex>"
    "<sitemap><loc>https://flat.example.com/sitemap_products_1.xml?from=1&amp;to=2</loc></sitemap>"
    "<sitemap><loc>https://flat.example.com/sitemap_collections_1.xml</loc></sitemap>"
    "</sitemapindex>"
)
FLAT_SITEMAP_URL = "https://flat.example.com/sitemap.xml"


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_a_sitemap_index_is_followed_to_its_children(mock_get, mock_state, mock_put, mock_send):
    mock_get.side_effect = [
        _response(INDEX),
        _response(_sitemap(_url("https://flat.example.com/products/gi-white", "GI WHITE"))),
        _response(_sitemap(_url("https://flat.example.com/collections/winter"))),
    ]
    mock_state.return_value = _seen("https://flat.example.com/collections/winter")

    with _settings(sitemaps=FLAT_SITEMAP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {FLAT_SITEMAP_URL: "notified 1"}
    fetched = [call[0][0] for call in mock_get.call_args_list]
    assert fetched[0].startswith(FLAT_SITEMAP_URL + "?fresh=")
    assert fetched[1:] == [
        "https://flat.example.com/sitemap_products_1.xml?from=1&to=2",
        "https://flat.example.com/sitemap_collections_1.xml",
        # The new product's page, read for the link that works in a browser.
        "https://flat.example.com/products/gi-white",
    ]
    assert "- GI WHITE" in mock_send.call_args[0][1]
    assert len(mock_put.call_args[1]["seen"]) == 2


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
@patch(f"{MODULE}.requests.get")
def test_a_failed_child_sitemap_skips_the_site(mock_get, mock_state, mock_put, mock_send):
    mock_get.side_effect = [_response(INDEX), RuntimeError("timeout")]

    with _settings(sitemaps=FLAT_SITEMAP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {FLAT_SITEMAP_URL: "error"}
    mock_put.assert_not_called()
    mock_send.assert_not_called()


def test_build_message_groups_by_section_and_links_it():
    text = build_message(
        "shop.example.com",
        [
            ("https://shop.example.com/fall/p/new-hat", "New Hat"),
            ("https://shop.example.com/fall/p/new-hat-blue", "New Hat"),
            ("https://shop.example.com/fall/p/plain-slug", ""),
            ("https://shop.example.com/fall", ""),
        ],
    )

    assert text.splitlines()[0] == "New on shop.example.com: 3 items"
    assert "fall (3)" in text
    assert text.count("- New Hat") == 1
    assert "- plain slug" in text
    assert "https://shop.example.com/fall" in text
    assert "New pages:" in text


def test_build_message_caps_a_long_list():
    pages = [(f"https://shop.example.com/fall/p/item-{n}", f"Item {n}") for n in range(30)]

    text = build_message("shop.example.com", pages)

    assert "fall (30)" in text
    assert "and 22 more" in text
    assert "- Item 8" not in text


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
@patch(f"{MODULE}.requests.get")
def test_first_run_records_pages_and_sends_nothing(mock_get, _state, mock_put, mock_send):
    mock_get.return_value = _response(_sitemap(OLD_TEE, NEW_HAT))

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "seeded"}
    mock_send.assert_not_called()
    state_id, state_type = mock_put.call_args[0]
    assert (state_id, state_type) == ("watch#shop.example.com", "sitemap_seen")
    assert len(mock_put.call_args[1]["seen"]) == 2


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_new_products_are_texted_and_remembered(mock_get, mock_state, mock_put, mock_send):
    mock_get.return_value = _response(_sitemap(OLD_TEE, NEW_HAT, NEW_SOCKS))
    mock_state.return_value = _seen("https://shop.example.com/spring/p/old-tee")

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "notified 2"}
    chat_id, text = mock_send.call_args[0]
    assert chat_id == "111222333"
    assert "- New Hat" in text and "- New Socks" in text
    assert "Old Tee" not in text
    assert len(mock_put.call_args[1]["seen"]) == 3


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_nothing_new_sends_nothing(mock_get, mock_state, mock_put, mock_send):
    mock_get.return_value = _response(_sitemap(OLD_TEE))
    mock_state.return_value = _seen("https://shop.example.com/spring/p/old-tee")

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "no change"}
    mock_send.assert_not_called()
    mock_put.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_a_page_that_left_and_came_back_is_not_texted_again(
    mock_get, mock_state, mock_put, mock_send
):
    mock_get.return_value = _response(_sitemap(NEW_HAT))
    mock_state.return_value = _seen(
        "https://shop.example.com/spring/p/old-tee",
        "https://shop.example.com/fall/p/new-hat",
    )

    with _settings():
        lambda_handler({}, None)

    mock_send.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_removed_pages_stay_remembered_after_a_text(mock_get, mock_state, mock_put, mock_send):
    mock_get.return_value = _response(_sitemap(NEW_HAT))
    mock_state.return_value = _seen("https://shop.example.com/spring/p/old-tee")

    with _settings():
        lambda_handler({}, None)

    saved = mock_put.call_args[1]["seen"]
    assert _key("https://shop.example.com/spring/p/old-tee") in saved
    assert _key("https://shop.example.com/fall/p/new-hat") in saved


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_empty_sitemap_leaves_state_alone(mock_get, mock_state, mock_put, mock_send):
    mock_get.return_value = _response("<html>temporarily unavailable</html>")

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "empty"}
    mock_state.assert_not_called()
    mock_put.assert_not_called()
    mock_send.assert_not_called()


@patch(f"{MODULE}.send_telegram_message", side_effect=RuntimeError("telegram down"))
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_failed_send_is_retried_next_run(mock_get, mock_state, mock_put, _send):
    mock_get.return_value = _response(_sitemap(OLD_TEE, NEW_HAT))
    mock_state.return_value = _seen("https://shop.example.com/spring/p/old-tee")

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "send failed"}
    mock_put.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
@patch(f"{MODULE}.requests.get")
def test_one_site_failing_does_not_stop_the_next(mock_get, _state, mock_put, _send):
    mock_get.side_effect = [RuntimeError("timeout"), _response(_sitemap(OLD_TEE))]

    with _settings(sitemaps="https://down.example.com/sitemap.xml, " + SITEMAP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {
        "https://down.example.com/sitemap.xml": "error",
        SITEMAP_URL: "seeded",
    }


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
@patch(f"{MODULE}.requests.get")
def test_a_store_that_rejects_the_fresh_query_is_read_plainly(mock_get, _state, mock_put, _send):
    mock_get.side_effect = [requests.HTTPError("400"), _response(_sitemap(OLD_TEE))]

    with _settings():
        result = lambda_handler({}, None)

    assert result["results"] == {SITEMAP_URL: "seeded"}
    fetched = [call[0][0] for call in mock_get.call_args_list]
    assert fetched[0].startswith(SITEMAP_URL + "?fresh=")
    assert fetched[1] == SITEMAP_URL


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_accented_titles_are_read_as_utf8(mock_get, mock_state, mock_put, mock_send):
    mock_get.return_value = _response(
        _sitemap(_url("https://flat.example.com/products/hoodie", "APPLIQUÉ HOODIE"))
    )
    mock_state.return_value = _seen("https://flat.example.com/products/other")

    with _settings(sitemaps=FLAT_SITEMAP_URL):
        lambda_handler({}, None)

    assert "- APPLIQUÉ HOODIE" in mock_send.call_args[0][1]


FEED_URL = "https://flat.example.com/collections/new.atom"


def _entry(handle, title):
    return (
        "<entry>"
        f"<id>https://flat.example.com/products/123</id>"
        f'<link rel="alternate" type="text/html" href="https://flat.example.com/products/{handle}"/>'
        f"<title>{title}</title>"
        "<s:variant><title>Plum / Small</title></s:variant>"
        "</entry>"
    )


def _feed(*entries):
    return '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' + "".join(entries) + "</feed>"


def test_parse_feed_reads_links_and_the_entry_title():
    pages = parse_feed(_feed(_entry("grapple-tee", "A&amp;P GRAPPLE TEE")))

    assert pages == [("https://flat.example.com/products/grapple-tee", "A&P GRAPPLE TEE")]


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_a_feed_keeps_its_own_memory_apart_from_the_sitemap(
    mock_get, mock_state, mock_put, mock_send
):
    # The sitemap already knows this page, but the feed has never shown it.
    sitemap_seen = _seen("https://flat.example.com/products/grapple-tee")
    feed_seen = _seen("https://flat.example.com/products/old-tee")
    mock_state.side_effect = lambda state_id, _type: {
        "watch#flat.example.com": sitemap_seen,
        "watch#flat.example.com/collections/new.atom": feed_seen,
    }.get(state_id)
    mock_get.return_value = _response(
        _feed(_entry("grapple-tee", "GRAPPLE TEE"), _entry("old-tee", "OLD TEE"))
    )

    with _settings(sitemaps=FEED_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {FEED_URL: "notified 1"}
    text = mock_send.call_args[0][1]
    assert "- GRAPPLE TEE\nhttps://flat.example.com/products/grapple-tee" in text
    assert "OLD TEE" not in text
    assert mock_put.call_args[0][0] == "watch#flat.example.com/collections/new.atom"


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data", return_value=None)
@patch(f"{MODULE}.requests.get")
def test_first_run_for_a_feed_records_and_sends_nothing(mock_get, _state, mock_put, mock_send):
    mock_get.return_value = _response(_feed(_entry("grapple-tee", "GRAPPLE TEE")))

    with _settings(sitemaps=FEED_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {FEED_URL: "seeded"}
    mock_send.assert_not_called()


@patch(f"{MODULE}.requests.get")
def test_no_sites_configured_does_nothing(mock_get):
    with _settings(sitemaps=""):
        result = lambda_handler({}, None)

    assert result == {"statusCode": 200, "results": {}}
    mock_get.assert_not_called()


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_text_uses_the_link_the_product_page_gives_itself(
    mock_get, mock_state, mock_put, mock_send
):
    # The sitemap address bounces to the home page in a browser on some stores.
    product = "https://flat.example.com/products/ranch-tee"
    mock_state.return_value = _seen("https://flat.example.com/products/other")
    mock_get.side_effect = [
        _response(_sitemap(_url(product, "RANCH TEE"))),
        _response('<a href="/us/products/ranch-tee?Size=S&amp;Color=BLUE">Blue</a>'),
    ]

    with _settings(sitemaps="https://flat.example.com/sitemap.xml"):
        result = lambda_handler({}, None)

    assert result["results"] == {"https://flat.example.com/sitemap.xml": "notified 1"}
    text = mock_send.call_args[0][1]
    assert "- RANCH TEE\nhttps://flat.example.com/us/products/ranch-tee?Size=S&Color=BLUE" in text


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_text_keeps_the_sitemap_link_when_the_product_page_will_not_load(
    mock_get, mock_state, mock_put, mock_send
):
    product = "https://flat.example.com/products/ranch-tee"
    mock_state.return_value = _seen("https://flat.example.com/products/other")
    mock_get.side_effect = [
        _response(_sitemap(_url(product, "RANCH TEE"))),
        requests.ConnectionError("blocked"),
    ]

    with _settings(sitemaps="https://flat.example.com/sitemap.xml"):
        result = lambda_handler({}, None)

    assert result["results"] == {"https://flat.example.com/sitemap.xml": "notified 1"}
    assert f"- RANCH TEE\n{product}" in mock_send.call_args[0][1]


SHOP_URL = "https://shop.example.com/"


def _item(slug, title, sold_out=False):
    classes = "product-list-item sold-out" if sold_out else "product-list-item"
    return (
        f'<div   class="{classes}"   data-product-id="1" >'
        f'<a class="product-list-item-link" href=/fall/p/{slug} aria-label="{title}">'
        f'<div class="product-list-item-title">{title}</div></a>'
        f'<a href="/fall/p/{slug}" class="sqs-add-to-cart-button-wrapper">View</a></div>'
    )


def _shop(*items):
    return "<html><body>" + "".join(items) + "</body></html>"


def test_parse_shop_page_lists_products_and_marks_the_buyable_ones():
    pages = parse_shop_page(
        _shop(_item("tee", "Logo Tee", sold_out=True), _item("hat", "Wool &amp; Hat")), SHOP_URL
    )

    assert pages == [
        ("https://shop.example.com/fall/p/tee", "Logo Tee"),
        ("https://shop.example.com/fall/p/hat", "Wool & Hat"),
        ("https://shop.example.com/fall/p/hat#buyable", "Wool & Hat"),
    ]


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_shop_page_texts_when_a_product_shown_early_goes_on_sale(
    mock_get, mock_state, mock_put, mock_send
):
    # Both products were on the page before, shown as sold out.
    mock_state.return_value = _seen(
        "https://shop.example.com/fall/p/tee", "https://shop.example.com/fall/p/hat"
    )
    mock_get.return_value = _response(
        _shop(_item("tee", "Logo Tee", sold_out=True), _item("hat", "Wool Hat"))
    )

    with _settings(sitemaps=SHOP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {SHOP_URL: "notified 1"}
    text = mock_send.call_args[0][1]
    assert "New on shop.example.com: 1 item" in text
    assert "- Wool Hat" in text
    assert "Logo Tee" not in text
    assert "#buyable" not in text
    assert mock_put.call_args[0][0] == "watch#shop.example.com/"


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_shop_page_counts_a_new_buyable_product_once(mock_get, mock_state, mock_put, mock_send):
    mock_state.return_value = _seen("https://shop.example.com/fall/p/tee")
    mock_get.return_value = _response(
        _shop(_item("tee", "Logo Tee", sold_out=True), _item("hat", "Wool Hat"))
    )

    with _settings(sitemaps=SHOP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {SHOP_URL: "notified 1"}
    assert "New on shop.example.com: 1 item" in mock_send.call_args[0][1]


@patch(f"{MODULE}.send_telegram_message")
@patch(f"{MODULE}.put_user_data")
@patch(f"{MODULE}.get_user_data")
@patch(f"{MODULE}.requests.get")
def test_shop_page_stays_quiet_when_a_product_sells_out(mock_get, mock_state, mock_put, mock_send):
    mock_state.return_value = _seen(
        "https://shop.example.com/fall/p/hat", "https://shop.example.com/fall/p/hat#buyable"
    )
    mock_get.return_value = _response(_shop(_item("hat", "Wool Hat", sold_out=True)))

    with _settings(sitemaps=SHOP_URL):
        result = lambda_handler({}, None)

    assert result["results"] == {SHOP_URL: "no change"}
    mock_send.assert_not_called()


# Failure alerts. Each test runs the handler once against a stored health row.

HEALTH_ID = "watch#shop.example.com"


def _health_run(outcome_response, row, send_side_effect=None):
    """Run the handler once with the given health row. Returns the mocks."""
    with patch(f"{MODULE}.requests.get") as mock_get, \
            patch(f"{MODULE}.get_user_data") as mock_state, \
            patch(f"{MODULE}.put_user_data") as mock_put, \
            patch(f"{MODULE}.send_telegram_message",
                  side_effect=send_side_effect) as mock_send, \
            _settings():
        if isinstance(outcome_response, Exception):
            mock_get.side_effect = outcome_response
        else:
            mock_get.return_value = _response(outcome_response)
        seen = _seen("https://shop.example.com/spring/p/old-tee")
        mock_state.side_effect = lambda _id, data_type: (
            row if data_type == "watch_health" else seen
        )
        result = lambda_handler({}, None)
    health_puts = [c for c in mock_put.call_args_list if c[0][1] == "watch_health"]
    return result, health_puts, mock_send


def test_health_a_healthy_run_sends_and_writes_nothing():
    result, puts, send = _health_run(_sitemap(OLD_TEE), None)
    assert result["results"] == {SITEMAP_URL: "no change"}
    assert puts == []
    send.assert_not_called()


def test_health_failures_one_to_five_are_counted_quietly():
    for before in range(5):
        row = {"failures": before, "alerted": False} if before else None
        result, puts, send = _health_run(RuntimeError("timeout"), row)
        assert result["results"] == {SITEMAP_URL: "error"}
        assert len(puts) == 1
        assert puts[0][0][0] == HEALTH_ID
        assert puts[0][1]["failures"] == before + 1
        assert puts[0][1]["alerted"] is False
        send.assert_not_called()


def test_health_the_sixth_failure_texts_once_and_marks_alerted():
    _, puts, send = _health_run(RuntimeError("timeout"), {"failures": 5, "alerted": False})
    send.assert_called_once()
    text = send.call_args[0][1]
    assert "can't read shop.example.com/sitemap.xml" in text
    assert "failed 6 checks in a row" in text
    assert puts[0][1]["failures"] == 6
    assert puts[0][1]["alerted"] is True


def test_health_a_seventh_failure_stays_quiet():
    _, puts, send = _health_run(RuntimeError("timeout"), {"failures": 6, "alerted": True})
    send.assert_not_called()
    assert puts == []


def test_health_a_failed_alert_send_is_tried_again_next_run():
    _, puts, send = _health_run(
        RuntimeError("timeout"), {"failures": 5, "alerted": False},
        send_side_effect=RuntimeError("telegram down"),
    )
    send.assert_called_once()
    assert puts[0][1]["failures"] == 6
    assert puts[0][1]["alerted"] is False

    _, puts, send = _health_run(RuntimeError("timeout"), {"failures": 6, "alerted": False})
    send.assert_called_once()
    assert puts[0][1]["alerted"] is True


def test_health_working_again_after_an_alert_texts_and_resets():
    result, puts, send = _health_run(_sitemap(OLD_TEE), {"failures": 9, "alerted": True})
    assert result["results"] == {SITEMAP_URL: "no change"}
    send.assert_called_once()
    assert send.call_args[0][1] == "Release watch is reading shop.example.com/sitemap.xml again."
    assert puts[0][1]["failures"] == 0
    assert puts[0][1]["alerted"] is False


def test_health_working_again_before_an_alert_resets_quietly():
    _, puts, send = _health_run(_sitemap(OLD_TEE), {"failures": 3, "alerted": False})
    send.assert_not_called()
    assert puts[0][1]["failures"] == 0
    assert puts[0][1]["alerted"] is False


def test_health_an_empty_read_counts_as_a_failure():
    result, puts, _ = _health_run("<html>temporarily unavailable</html>", None)
    assert result["results"] == {SITEMAP_URL: "empty"}
    assert puts[0][1]["failures"] == 1


def test_health_a_failed_release_text_is_not_a_read_failure():
    result, puts, _ = _health_run(
        _sitemap(OLD_TEE, NEW_HAT), {"failures": 2, "alerted": False},
        send_side_effect=RuntimeError("telegram down"),
    )
    assert result["results"] == {SITEMAP_URL: "send failed"}
    assert puts[0][1]["failures"] == 0


def test_health_a_broken_health_row_does_not_change_the_result():
    with patch(f"{MODULE}.requests.get") as mock_get, \
            patch(f"{MODULE}.get_user_data") as mock_state, \
            patch(f"{MODULE}.put_user_data"), \
            patch(f"{MODULE}.send_telegram_message"), \
            _settings():
        mock_get.return_value = _response(_sitemap(OLD_TEE))
        seen = _seen("https://shop.example.com/spring/p/old-tee")

        def state(_id, data_type):
            if data_type == "watch_health":
                raise RuntimeError("table down")
            return seen

        mock_state.side_effect = state
        result = lambda_handler({}, None)
    assert result["results"] == {SITEMAP_URL: "no change"}
