"""Foro de cada cotizada. Todas las rutas exigen sesión, también las lecturas."""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import company_forum as forum
from app.services.thesis_comments import CommentError


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(dependencies=[Depends(_private)])
PostId = Annotated[int, Field(gt=0, le=2_147_483_647)]


class ForumPostIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=280)
    reply_to: PostId | None = None
    # P6: vínculo opcional a tesis publicada de la empresa y/o evidencia.
    thesis_version_id: PostId | None = None
    evidence_url: str | None = Field(default=None, max_length=500)
    attach_thesis: bool = False


class ForumReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=20)


class ForumModerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["restore", "remove", "suspend"]


class ForumPreview(BaseModel):
    id: int
    author: str
    body: str


class ForumPost(ForumPreview):
    created_at: datetime
    mine: bool
    hidden: bool
    can_report: bool
    reported: bool
    replies: int
    is_reply: bool
    reply_to: ForumPreview | None
    helpful: int
    voted: bool
    followed: bool = False
    author_points: int
    author_level: str
    thesis_version: int | None = None
    evidence_url: str | None = None


class ForumFeed(BaseModel):
    ticker: str
    parent: ForumPreview | None
    posts: list[ForumPost]
    next_before: int | None


class ForumReportResult(BaseModel):
    duplicate: bool
    hidden: bool


class ForumVoteResult(BaseModel):
    helpful: int
    voted: bool


class ForumFollowResult(BaseModel):
    followed: bool
    author: str | None = None


class ForumLeader(BaseModel):
    author: str
    points: int
    level: str
    posts: int
    mine: bool


class ForumMe(BaseModel):
    points: int
    level: str
    posts: int
    suspended_until: str | None


class ForumReviewItem(BaseModel):
    id: int
    body: str
    ticker: str
    company_id: int
    hidden_reason: str | None
    reports: dict[str, int]
    author: str
    author_points: int
    author_removed: int
    suspended_until: str | None
    created_at: datetime
    reports_total: int


class ForumReview(BaseModel):
    items: list[ForumReviewItem]
    more: bool


class ForumHubPost(BaseModel):
    id: int
    ticker: str
    author: str
    body: str
    created_at: datetime
    mine: bool
    is_reply: bool
    helpful: int
    author_points: int
    author_level: str
    thesis_version: int | None = None
    evidence_url: str | None = None


class ForumHubActive(BaseModel):
    ticker: str
    posts_30d: int
    authors_30d: int
    last_at: datetime | None


class ForumHubFollowed(BaseModel):
    ticker: str
    posts_30d: int
    posts_total: int
    last_at: datetime | None


class ForumHub(BaseModel):
    recent: list[ForumHubPost]
    active: list[ForumHubActive]
    followed: list[ForumHubFollowed]
    followed_recent: list[ForumHubPost]
    leaders: list[ForumLeader]
    me: ForumMe


def _run(fn, db: Session, *args) -> dict:
    try:
        return fn(db, *args)
    except CommentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/review", response_model=ForumReview)
def forum_review(db: Session = Depends(get_db)) -> dict:
    return _run(forum.review, db)


@router.post("/posts/{post_id}/moderate")
def forum_moderate(post_id: PostId, payload: ForumModerateIn, db: Session = Depends(get_db)) -> dict:
    return _run(forum.moderate, db, post_id, payload.action)



@router.get("/hub", response_model=ForumHub)
def forum_hub(tickers: str | None = Query(None, max_length=800), db: Session = Depends(get_db)) -> dict:
    return _run(forum.hub, db, tickers)

@router.get("/{ticker}/posts", response_model=ForumFeed)
def forum_feed(ticker: str, before: int | None = Query(None, gt=0, le=2_147_483_647),
               reply_to: int | None = Query(None, gt=0, le=2_147_483_647), db: Session = Depends(get_db)) -> dict:
    return _run(forum.feed, db, ticker, before, reply_to)


@router.post("/{ticker}/posts", status_code=201, response_model=ForumPost)
def forum_publish(ticker: str, payload: ForumPostIn, db: Session = Depends(get_db)) -> dict:
    return _run(forum.publish, db, ticker, payload.body, payload.reply_to,
                payload.thesis_version_id, payload.evidence_url, payload.attach_thesis)


@router.delete("/{ticker}/posts/{post_id}")
def forum_delete(ticker: str, post_id: PostId, db: Session = Depends(get_db)) -> dict:
    return _run(forum.remove_own, db, ticker, post_id)


@router.post("/{ticker}/posts/{post_id}/report", response_model=ForumReportResult)
def forum_report(ticker: str, post_id: PostId, payload: ForumReportIn, db: Session = Depends(get_db)) -> dict:
    return _run(forum.report, db, ticker, post_id, payload.reason)


@router.post("/{ticker}/posts/{post_id}/helpful", response_model=ForumVoteResult)
def forum_vote_helpful(ticker: str, post_id: PostId, db: Session = Depends(get_db)) -> dict:
    return _run(forum.vote_helpful, db, ticker, post_id)


@router.post("/{ticker}/posts/{post_id}/follow", response_model=ForumFollowResult)
def forum_follow_author(ticker: str, post_id: PostId, db: Session = Depends(get_db)) -> dict:
    return _run(forum.follow_post_author, db, ticker, post_id)


@router.delete("/{ticker}/posts/{post_id}/follow", response_model=ForumFollowResult)
def forum_unfollow_author(ticker: str, post_id: PostId, db: Session = Depends(get_db)) -> dict:
    return _run(forum.unfollow_post_author, db, ticker, post_id)
