from app.extract import Extracted, extract, needs_js
from app.robots import RobotsEntry
from app.scoring import is_pagination, score_link
from app.sitemap import parse_sitemap
from app import urls as U
from protego import Protego


def test_normalize_dedupes_tracking_fragments_ports_and_order():
    a = U.normalize_url("HTTP://Example.org:80/a//b/?utm_source=x&b=2&a=1#frag")
    b = U.normalize_url("http://example.org/a/b/?a=1&b=2")
    assert a == b == "http://example.org/a/b/?a=1&b=2"
    assert U.normalize_url("mailto:x@y.org") is None
    assert U.normalize_url("/rel", "https://x.org/a/") == "https://x.org/rel"
    assert "jsessionid" not in U.normalize_url("https://x.org/p;jsessionid=ABC123?x=1")


def test_scope_rules():
    root = U.scope_root("www.example.org")
    assert U.host_in_scope("example.org", root)
    assert U.host_in_scope("iks.example.org", root)
    assert not U.host_in_scope("evilexample.org", root)
    assert not U.host_in_scope("example.org.evil.com", root)


def test_classify_blocked_traps_patterns():
    assert U.classify("https://a.org/x.PDF") == "document"
    assert U.classify("https://a.org/x.png") == "asset"
    assert U.is_blocked("https://a.org/wp-login.php") and U.is_blocked("https://a.org/news/feed/")
    assert not U.is_blocked("https://a.org/login-to-apply-for-fellowship")  # not a login page
    assert U.looks_like_trap("https://a.org/a/b/a/b/a/b")
    assert U.pattern_key("https://a.org/events/2021/05") == U.pattern_key("https://a.org/events/2022/11")
    assert U.pattern_key("https://a.org/news?page=2") == U.pattern_key("https://a.org/news?page=9")


def test_application_and_external_detection():
    assert U.is_application_link("https://forms.gle/abc")
    assert U.is_application_link("https://docs.google.com/forms/d/1/viewform")
    assert U.is_application_link("https://other.org/x", "Apply now")
    assert not U.is_application_link("https://other.org/x", "Home")


def test_link_scoring_prefers_opportunity_links_but_never_zero():
    hi = score_link("https://a.org/careers/openings", "Careers")
    mid = score_link("https://a.org/our-work/tribal-knowledge", "Tribal knowledge documentation")
    low = score_link("https://a.org/privacy-policy", "Privacy")
    unknown = score_link("https://a.org/xyz", "Xyz")
    assert hi > mid > unknown > low > 0
    assert is_pagination("Next", "https://a.org/x") and is_pagination("3", "https://a.org/x?page=3")
    assert not is_pagination("3", "https://a.org/about")


def test_extract_links_context_and_js_detection():
    ex = extract("<html><head><title>T</title></head><body><div id='root'></div>"
                 "<script></script><script></script><script></script></body></html>", "https://a.org/")
    assert ex.title == "T" and needs_js(ex, 400)
    ex2 = extract("<body><p>Intro</p><a href='/x' title='T'>Go</a><link rel='next' href='/p2'></body>", "https://a.org/d/")
    urls = {l.url: l for l in ex2.links}
    assert "https://a.org/x" in urls and urls["https://a.org/p2"].rel_next
    assert not needs_js(Extracted(text="x" * 500), 400)


def test_robots_wildcards_and_failure_modes():
    p = Protego.parse("User-agent: *\nDisallow: /*.pdf$\nDisallow: /tmp/\nCrawl-delay: 3")
    e = RobotsEntry(p, False, "Bot/1", 10)
    assert not e.allowed("https://a.org/x.pdf") and not e.allowed("https://a.org/tmp/a")
    assert e.allowed("https://a.org/x.pdf.html") and e.delay == 3
    assert not RobotsEntry(None, True, "Bot", 10).allowed("https://a.org/")


def test_sitemap_index_and_malicious_xml():
    kind, locs = parse_sitemap(b"<sitemapindex xmlns='x'><sitemap><loc>https://a.org/s1.xml</loc></sitemap></sitemapindex>")
    assert kind == "index" and locs == ["https://a.org/s1.xml"]
    bomb = b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><urlset><url><loc>&b;</loc></url></urlset>'
    try:
        parse_sitemap(bomb)
        assert False, "entity expansion must be rejected"
    except Exception:
        pass
