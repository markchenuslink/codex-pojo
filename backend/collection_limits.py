"""Limits and admission criteria for marketplace list captures."""
from pydantic import BaseModel, Field


class Duration(BaseModel):
    max_minutes: int = Field(0, ge=0, le=1440)


class ScheduleLimits(BaseModel):
    max_runs: int = Field(0, ge=0, le=1440)
    interval_minutes: int = Field(2, ge=1, le=1440)


def reviewed(item):
    rating, reviews = item.get('rating'), item.get('reviews')
    return (type(rating) in (int, float) and 0 < rating <= 5
            and type(reviews) in (int, float) and 1 <= reviews < float('inf')
            and int(reviews) == reviews)
