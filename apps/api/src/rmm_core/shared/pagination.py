from __future__ import annotations

import math
from typing import Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel

from rmm_core.shared.errors import correlation_id_var

T = TypeVar("T")


class PageMeta(BaseModel):
    page: int
    page_size: int
    total_items: int
    total_pages: int
    correlation_id: str


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    meta: PageMeta


class PageParams:
    def __init__(
        self,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=100),
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def build_paginated(items: list[T], total_items: int, params: PageParams) -> PaginatedResponse[T]:
    total_pages = math.ceil(total_items / params.page_size) if total_items > 0 else 0
    return PaginatedResponse(
        items=items,
        meta=PageMeta(
            page=params.page,
            page_size=params.page_size,
            total_items=total_items,
            total_pages=total_pages,
            correlation_id=correlation_id_var.get(),
        ),
    )
