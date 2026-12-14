from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field, HttpUrl

class CrawlCreate(BaseModel):
    url: HttpUrl
    maxDepth: int = Field(default=3,ge=0,le=20)
    maxPages: int = Field(default=100,ge=1,le=10000)
    includeDocuments: bool = True
    inspectJavaScript: bool = True
    inspectInteractive: bool = True
    sameDomainOnly: bool = True
    includeSubdomains: bool = False
    allowExternal: bool = False
    requestDelay: Optional[float] = Field(default=None,ge=0.25,le=30)
    maxInteractionCount: int = Field(default=20,ge=0,le=100)
    maxPageLoadTime: int = Field(default=12,ge=3,le=60)
    dynamicWaitTime: float = Field(default=1.5,ge=0,le=10)
    maxPageBytes: int = Field(default=2_000_000,ge=100_000,le=25_000_000)
    ocrEnabled: bool = False
    ocrLanguages: str = Field(default='eng',min_length=3,max_length=40,pattern=r'^[a-z]{3}(\+[a-z]{3})*$')
    maxDocumentBytes: int = Field(default=25_000_000,ge=100_000,le=100_000_000)

class CrawlSummary(BaseModel):
    id: str
    start_url: str
    domain: str
    status: Literal['queued','running','paused','cancelled','complete','failed']
    stage: str
    pages_discovered: int
    documents_discovered: int
    errors_count: int
    options: dict
    activity: list[dict]
