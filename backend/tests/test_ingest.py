import httpx
import pytest

from app.ingest import fetch_html, parse_arxiv_url


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://arxiv.org/abs/1706.03762", "1706.03762"),
        ("https://arxiv.org/abs/1706.03762v5", "1706.03762v5"),
        ("https://arxiv.org/pdf/1706.03762", "1706.03762"),
        ("https://arxiv.org/pdf/1706.03762.pdf", "1706.03762"),
        ("https://arxiv.org/pdf/1706.03762v5.pdf", "1706.03762v5"),
        ("https://arxiv.org/html/1706.03762", "1706.03762"),
        ("https://arxiv.org/html/1706.03762v5", "1706.03762v5"),
        ("https://arxiv.org/abs/cs/0701129", "cs/0701129"),
        ("https://arxiv.org/abs/cs.LG/0701129", "cs.LG/0701129"),
        ("http://arxiv.org/abs/1706.03762", "1706.03762"),
        ("arxiv.org/abs/1706.03762", "1706.03762"),
    ],
)
def test_parse_arxiv_url_valid(url, expected):
    assert parse_arxiv_url(url) == expected


def test_parse_arxiv_url_empty():
    with pytest.raises(ValueError):
        parse_arxiv_url("")


def test_parse_arxiv_url_unrelated():
    with pytest.raises(ValueError):
        parse_arxiv_url("https://example.com/foo")


def test_parse_arxiv_url_bare_root():
    with pytest.raises(ValueError):
        parse_arxiv_url("https://arxiv.org/")


def test_fetch_html_arxiv_success(httpx_mock):
    body = "<html>" + ("x" * 600) + "</html>"
    httpx_mock.add_response(
        url="https://arxiv.org/html/1706.03762",
        status_code=200,
        text=body,
    )
    assert fetch_html("1706.03762") == body


def test_fetch_html_arxiv_404_fallback_ar5iv(httpx_mock):
    httpx_mock.add_response(
        url="https://arxiv.org/html/1706.03762",
        status_code=404,
        text="not found",
    )
    body = "<html>" + ("y" * 600) + "</html>"
    httpx_mock.add_response(
        url="https://ar5iv.labs.arxiv.org/html/1706.03762",
        status_code=200,
        text=body,
    )
    assert fetch_html("1706.03762") == body


def test_fetch_html_arxiv_tiny_fallback_ar5iv(httpx_mock):
    httpx_mock.add_response(
        url="https://arxiv.org/html/1706.03762",
        status_code=200,
        text="<html>not available</html>",
    )
    body = "<html>" + ("z" * 600) + "</html>"
    httpx_mock.add_response(
        url="https://ar5iv.labs.arxiv.org/html/1706.03762",
        status_code=200,
        text=body,
    )
    assert fetch_html("1706.03762") == body


def test_fetch_html_both_fail(httpx_mock):
    httpx_mock.add_response(
        url="https://arxiv.org/html/1706.03762",
        status_code=404,
        text="nope",
    )
    httpx_mock.add_response(
        url="https://ar5iv.labs.arxiv.org/html/1706.03762",
        status_code=404,
        text="nope",
    )
    with pytest.raises(RuntimeError, match="Could not fetch HTML"):
        fetch_html("1706.03762")
