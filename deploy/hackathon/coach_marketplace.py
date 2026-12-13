"""Coach discovery and session enquiries; payment collection is deliberately disabled."""

import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, model_validator
from sqlalchemy import func, insert, or_, select, update

import platform_store as ps
from platform_auth import authorize, current_actor
from premium_api import StrictModel, store

router = APIRouter(prefix="/api/v1/workspace/marketplace", tags=["coach discovery"])

Disciplines = Literal["tennis", "gym", "chess", "basketball", "football"]
Country = Literal["IN", "US", "GB", "CA", "AU", "SG", "DE", "FR", "AE"]
PROVIDER_BY_COUNTRY = {"IN": ("razorpay", "INR"), "US": ("stripe", "USD"),
                       "GB": ("stripe", "GBP"), "CA": ("stripe", "CAD"),
                       "AU": ("stripe", "AUD"), "SG": ("stripe", "SGD"),
                       "DE": ("stripe", "EUR"), "FR": ("stripe", "EUR"),
                       "AE": ("stripe", "AED")}


class ListingInput(StrictModel):
    bio: str = Field(min_length=20, max_length=1000)
    location_mode: Literal["online", "in_person", "both"]
    city: str | None = Field(default=None, max_length=80)
    country: Country
    languages: str = Field(min_length=2, max_length=120)
    duration_minutes: Literal[30, 45, 60, 90]
    rate_minor: int = Field(ge=100, le=50000000)
    payment_provider: Literal["stripe", "razorpay"]
    published: bool = False

    @model_validator(mode="after")
    def check_market(self):
        if self.payment_provider != PROVIDER_BY_COUNTRY[self.country][0]:
            raise ValueError("Choose Razorpay for India or Stripe for a supported country outside India.")
        if self.location_mode != "online" and not (self.city or "").strip():
            raise ValueError("Add a city for in-person sessions.")
        return self


class EnquiryInput(StrictModel):
    listing_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    preferred_at: datetime
    note: str | None = Field(default=None, max_length=600)


class CoachReply(StrictModel):
    decision: Literal["responded", "declined"]
    response: str = Field(min_length=2, max_length=600)


def _listing_view(conn, row):
    profile = conn.execute(select(ps.coach_profiles).where(
        ps.coach_profiles.c.coach_uid == row["coach_uid"])).mappings().first()
    return {"id": row["id"], "discipline": row["discipline"], "bio": row["bio"],
            "location_mode": row["location_mode"], "city": row["city"],
            "country": row["country"], "languages": row["languages"],
            "duration_minutes": row["duration_minutes"], "rate_minor": row["rate_minor"],
            "platform_fee_minor": 0, "total_minor": row["rate_minor"],
            "currency": row["currency"], "payment_provider": row["payment_provider"],
            "published": bool(row["published"]),
            "coach_name": profile["public_name"] if profile else "Coach",
            "qualification_summary": profile["qualification_summary"] if profile else "",
            "payment_status": "not_collected", "payout_status": "not_started"}


def _enquiry_view(conn, row, role):
    result = {"id": row["id"], "listing_id": row["listing_id"],
              "discipline": row["discipline"], "preferred_at": row["preferred_at"],
              "note": row["note"], "coach_rate_minor": row["rate_minor"],
              "platform_fee_minor": row["platform_fee_minor"],
              "total_minor": row["rate_minor"] + row["platform_fee_minor"],
              "currency": row["currency"], "payment_provider": row["payment_provider"],
              "status": row["status"], "coach_response": row["coach_response"],
              "created_at": row["created_at"], "responded_at": row["responded_at"],
              "payment_status": "not_collected", "payout_status": "not_started"}
    if role == "coach":
        result["client_ref"] = ps.masked_ref(row["client_uid"])
    else:
        profile = conn.execute(select(ps.coach_profiles.c.public_name).where(
            ps.coach_profiles.c.coach_uid == row["coach_uid"])).first()
        result["coach_name"] = profile.public_name if profile else "Coach"
    return result


@router.get("/public/listings")
def public_listings(discipline: Disciplines | None = None, country: Country | None = None,
                    q: str = Query(default="", max_length=80)):
    """Read-only directory; never expose test accounts or private client records."""
    with store().engine.connect() as conn:
        query = select(ps.coach_listings).join(
            ps.users, ps.users.c.uid == ps.coach_listings.c.coach_uid).join(
            ps.coach_profiles, ps.coach_profiles.c.coach_uid == ps.coach_listings.c.coach_uid).where(
            ps.coach_listings.c.published == 1, ps.users.c.role == "coach",
            ps.users.c.status == "active", ps.users.c.is_test == 0,
            ps.coach_profiles.c.accepting == 1)
        if discipline:
            query = query.where(ps.coach_listings.c.discipline == discipline)
        if country:
            query = query.where(ps.coach_listings.c.country == country)
        term = q.strip().lower()
        if term:
            query = query.where(or_(
                func.lower(ps.coach_profiles.c.public_name).contains(term),
                func.lower(ps.coach_listings.c.city).contains(term),
                func.lower(ps.coach_listings.c.languages).contains(term)))
        rows = conn.execute(query.order_by(
            ps.coach_listings.c.updated_at.desc(), ps.coach_listings.c.id).limit(40)).mappings().all()
        listings = [_listing_view(conn, row) for row in rows]
    return {"listings": listings, "payment_collection_enabled": False}


@router.get("/listings")
def discover(discipline: Disciplines | None = None, actor=Depends(current_actor)):
    authorize(actor, "marketplace.client")
    with store().engine.connect() as conn:
        query = select(ps.coach_listings).join(
            ps.users, ps.users.c.uid == ps.coach_listings.c.coach_uid).where(
            ps.coach_listings.c.published == 1, ps.users.c.role == "coach",
            ps.users.c.status == "active")
        if discipline:
            query = query.where(ps.coach_listings.c.discipline == discipline)
        rows = conn.execute(query.order_by(ps.coach_listings.c.updated_at.desc())).mappings().all()
        listings = [_listing_view(conn, row) for row in rows]
    return {"listings": listings, "payment_collection_enabled": False}


@router.get("/coach/listings")
def my_listings(actor=Depends(current_actor)):
    authorize(actor, "marketplace.coach")
    with store().engine.connect() as conn:
        rows = conn.execute(select(ps.coach_listings).where(
            ps.coach_listings.c.coach_uid == actor.uid)).mappings().all()
        listings = [_listing_view(conn, row) for row in rows]
    return {"listings": listings, "payment_collection_enabled": False}


@router.put("/coach/listings/{discipline}")
def save_listing(discipline: Disciplines, payload: ListingInput, actor=Depends(current_actor)):
    authorize(actor, "marketplace.coach")
    now = time.time()
    values = payload.model_dump()
    values["city"] = (values["city"] or "").strip() or None
    values["bio"] = values["bio"].strip()
    values["languages"] = values["languages"].strip()
    values["currency"] = PROVIDER_BY_COUNTRY[payload.country][1]
    values["published"] = int(payload.published)
    values["updated_at"] = now
    with store().engine.begin() as conn:
        existing = conn.execute(select(ps.coach_listings).where(
            ps.coach_listings.c.coach_uid == actor.uid,
            ps.coach_listings.c.discipline == discipline)).mappings().first()
        if existing:
            conn.execute(update(ps.coach_listings).where(ps.coach_listings.c.id == existing["id"])
                         .values(**values))
            listing_id = existing["id"]
        else:
            listing_id = ps.new_id()
            conn.execute(insert(ps.coach_listings).values(
                id=listing_id, coach_uid=actor.uid, discipline=discipline, **values))
        row = conn.execute(select(ps.coach_listings).where(
            ps.coach_listings.c.id == listing_id)).mappings().one()
        result = _listing_view(conn, row)
    return result


@router.post("/client/enquiries")
def request_session(payload: EnquiryInput, actor=Depends(current_actor)):
    authorize(actor, "marketplace.client")
    if payload.preferred_at.tzinfo is None:
        raise HTTPException(422, "Choose a date and time with a time zone.")
    when = payload.preferred_at.astimezone(timezone.utc).timestamp()
    now = time.time()
    if not now + 3600 <= when <= now + 180 * 86400:
        raise HTTPException(422, "Choose a time between one hour and six months from now.")
    with store().engine.begin() as conn:
        adult = conn.execute(select(ps.users.c.age_confirmed).where(
            ps.users.c.uid == actor.uid)).scalar()
        if not adult:
            raise HTTPException(403, "Session enquiries are currently for adults only.")
        listing = conn.execute(select(ps.coach_listings).join(
            ps.users, ps.users.c.uid == ps.coach_listings.c.coach_uid).where(
            ps.coach_listings.c.id == payload.listing_id,
            ps.coach_listings.c.published == 1, ps.users.c.status == "active",
            ps.users.c.role == "coach")).mappings().first()
        if not listing:
            raise HTTPException(404, "Coach listing is not available.")
        if conn.execute(select(ps.session_enquiries.c.id).where(
            ps.session_enquiries.c.client_uid == actor.uid,
            ps.session_enquiries.c.listing_id == payload.listing_id,
            ps.session_enquiries.c.preferred_at == when,
            ps.session_enquiries.c.status.in_(("requested", "responded")))).first():
            raise HTTPException(409, "You already requested this session time.")
        enquiry_id = ps.new_id()
        conn.execute(insert(ps.session_enquiries).values(
            id=enquiry_id, listing_id=listing["id"], client_uid=actor.uid,
            coach_uid=listing["coach_uid"], discipline=listing["discipline"],
            preferred_at=when, note=(payload.note or "").strip() or None,
            rate_minor=listing["rate_minor"], platform_fee_minor=0,
            currency=listing["currency"], payment_provider=listing["payment_provider"],
            status="requested", created_at=now))
    return {"id": enquiry_id, "status": "requested", "payment_status": "not_collected",
            "payout_status": "not_started"}


@router.get("/client/enquiries")
def client_enquiries(actor=Depends(current_actor)):
    authorize(actor, "marketplace.client")
    with store().engine.connect() as conn:
        rows = conn.execute(select(ps.session_enquiries).where(
            ps.session_enquiries.c.client_uid == actor.uid).order_by(
            ps.session_enquiries.c.created_at.desc())).mappings().all()
        result = [_enquiry_view(conn, row, "client") for row in rows]
    return {"enquiries": result}


@router.get("/coach/enquiries")
def coach_enquiries(actor=Depends(current_actor)):
    authorize(actor, "marketplace.coach")
    with store().engine.connect() as conn:
        rows = conn.execute(select(ps.session_enquiries).where(
            ps.session_enquiries.c.coach_uid == actor.uid).order_by(
            ps.session_enquiries.c.created_at.desc())).mappings().all()
        result = [_enquiry_view(conn, row, "coach") for row in rows]
    return {"enquiries": result, "paid_minor": 0, "payment_collection_enabled": False}


@router.put("/coach/enquiries/{enquiry_id}/reply")
def reply(enquiry_id: str, payload: CoachReply, actor=Depends(current_actor)):
    authorize(actor, "marketplace.coach")
    with store().engine.begin() as conn:
        row = conn.execute(select(ps.session_enquiries).where(
            ps.session_enquiries.c.id == enquiry_id,
            ps.session_enquiries.c.coach_uid == actor.uid)).mappings().first()
        if not row:
            raise HTTPException(404, "Enquiry not found.")
        if row["status"] != "requested":
            raise HTTPException(409, "This enquiry has already been answered or closed.")
        conn.execute(update(ps.session_enquiries).where(
            ps.session_enquiries.c.id == enquiry_id).values(
            status=payload.decision, coach_response=payload.response.strip(),
            responded_at=time.time()))
    return {"status": payload.decision, "payment_status": "not_collected"}


@router.put("/client/enquiries/{enquiry_id}/close")
def close_enquiry(enquiry_id: str, actor=Depends(current_actor)):
    authorize(actor, "marketplace.client")
    with store().engine.begin() as conn:
        row = conn.execute(select(ps.session_enquiries).where(
            ps.session_enquiries.c.id == enquiry_id,
            ps.session_enquiries.c.client_uid == actor.uid)).mappings().first()
        if not row:
            raise HTTPException(404, "Enquiry not found.")
        if row["status"] == "closed":
            return {"status": "closed"}
        conn.execute(update(ps.session_enquiries).where(
            ps.session_enquiries.c.id == enquiry_id).values(status="closed"))
    return {"status": "closed"}
