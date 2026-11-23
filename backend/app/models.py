from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Site(Base):
    """One site per registrable scope root (e.g. example.org, covering www. and subdomains)."""
    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    host: Mapped[str] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CrawlRun(Base):
    __tablename__ = "crawl_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"), index=True)
    seed_url: Mapped[str] = mapped_column(String(1500))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|completed|stopped|failed
    stop_reason: Mapped[Optional[str]] = mapped_column(String(40))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Page(Base):
    """Every URL we have ever discovered for a site, with what happened to it.

    kind:  html | document | application_link | external
    state: queued | fetched | failed | skipped | discovered (not fetched by design: docs, links)
    """
    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("site_id", "url"),
        Index("ix_pages_site_run", "site_id", "last_seen_run_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    url: Mapped[str] = mapped_column(String(1500))
    kind: Mapped[str] = mapped_column(String(20), default="html")
    state: Mapped[str] = mapped_column(String(20), default="queued")
    skip_reason: Mapped[Optional[str]] = mapped_column(String(40))
    external: Mapped[bool] = mapped_column(Boolean, default=False)
    depth: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    discovered_from: Mapped[Optional[str]] = mapped_column(String(1500))
    anchor_text: Mapped[Optional[str]] = mapped_column(String(300))
    http_status: Mapped[Optional[int]] = mapped_column(Integer)
    content_type: Mapped[Optional[str]] = mapped_column(String(100))
    title: Mapped[Optional[str]] = mapped_column(String(500))
    text: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[Optional[str]] = mapped_column(String(64))
    links_count: Mapped[int] = mapped_column(Integer, default=0)
    rendered_js: Mapped[bool] = mapped_column(Boolean, default=False)
    changed: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[Optional[str]] = mapped_column(String(500))
    fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    first_seen_run_id: Mapped[Optional[int]] = mapped_column(Integer)
    last_seen_run_id: Mapped[Optional[int]] = mapped_column(Integer)


class CrawlLog(Base):
    __tablename__ = "crawl_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("crawl_runs.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    level: Mapped[str] = mapped_column(String(10), default="info")
    event: Mapped[str] = mapped_column(String(40))
    url: Mapped[Optional[str]] = mapped_column(String(1500))
    detail: Mapped[Optional[str]] = mapped_column(Text)
