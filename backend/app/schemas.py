from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Mode = Literal["DRIVE", "TWO_WHEELER", "WALK"]
DataStatus = Literal["live", "partial", "fixture"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Location(Schema):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Weights(Schema):
    vibe: int = Field(default=50, ge=0, le=100)
    price: int = Field(default=20, ge=0, le=100)
    reviews: int = Field(default=15, ge=0, le=100)
    proximity: int = Field(default=15, ge=0, le=100)

    @model_validator(mode="after")
    def nonzero(self):
        if not sum(self.model_dump().values()):
            raise ValueError("Cần ít nhất một trọng số lớn hơn 0.")
        return self


class Preferences(Schema):
    origin: str = Field(min_length=2, max_length=200)
    region: str = Field(min_length=2, max_length=200)
    maxOneWayKm: float = Field(default=150, gt=0, le=1500)
    startAt: datetime
    days: int = Field(default=1, ge=1, le=5)
    dayEndHour: int = Field(default=20, ge=12, le=23)
    travelMode: Mode = "DRIVE"
    budgetVnd: int = Field(default=1500000, gt=0, le=1000000000)
    budgetHard: bool = False
    travelers: int = Field(default=2, ge=1, le=20)
    weights: Weights = Field(default_factory=Weights)
    wishes: str = Field(default="", max_length=2000)
    mustVisit: list[str] = Field(default_factory=list, max_length=8)
    avoid: list[str] = Field(default_factory=list, max_length=20)
    useDemoVideo: bool = False

    @field_validator("startAt")
    @classmethod
    def require_offset(cls, value):
        if value.utcoffset() is None:
            raise ValueError("Thời gian phải có múi giờ, ví dụ +07:00.")
        return value


class ExperienceDNA(Schema):
    # All fields required, with no POI/price/ETA fields, for strict Structured Outputs.
    scenes: list[str]
    mood: list[str]
    activityTags: list[str]
    aestheticTags: list[str]
    unknowns: list[str]
    confidence: float = Field(ge=0, le=1)


class Source(Schema):
    provider: str
    fetchedAt: datetime
    status: DataStatus
    attribution: str = ""
    url: str | None = None


class Price(Schema):
    minVnd: int | None = Field(default=None, ge=0)
    maxVnd: int | None = Field(default=None, ge=0)
    unit: str = "person"
    confidence: Literal["unknown", "reference", "fixture"] = "unknown"
    source: str = "unavailable"
    fetchedAt: datetime | None = None

    @model_validator(mode="after")
    def ordered(self):
        if (self.minVnd is None) != (self.maxVnd is None):
            raise ValueError("Price bounds must both be known or both unknown")
        if self.minVnd is not None and self.maxVnd < self.minVnd:
            raise ValueError("Invalid price range")
        return self


class OpenWindow(Schema):
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def valid(self):
        if self.start.utcoffset() is None or self.end.utcoffset() is None or self.end <= self.start:
            raise ValueError("Opening windows require ordered timezone-aware times")
        return self


class Photo(Schema):
    ref: str
    attributions: list[str] = Field(default_factory=list)


class Place(Schema):
    canonicalId: str
    name: str
    category: str
    location: Location
    address: str = ""
    tags: list[str] = Field(default_factory=list)
    businessStatus: str = "UNKNOWN"
    openNow: bool | None = None
    openingHoursQuality: Literal["CURRENT_NEXT_7_DAYS", "REGULAR_ONLY", "MISSING", "UNVERIFIED"] = "MISSING"
    openWindows: list[OpenWindow] = Field(default_factory=list)
    timezone: str = "Asia/Ho_Chi_Minh"
    hoursFetchedAt: datetime | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    ratingCount: int | None = Field(default=None, ge=0)
    price: Price = Field(default_factory=Price)
    photos: list[Photo] = Field(default_factory=list)
    reviewHighlights: list[dict] = Field(default_factory=list)
    mapsUrl: str | None = None
    sources: list[Source]
    dataStatus: DataStatus
    visitDurationMinutes: int = Field(default=60, ge=10, le=240)
    distanceFromOriginMeters: int | None = Field(default=None, ge=0)
    score: float = 0
    scoreBreakdown: dict[str, float] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)


class RouteLeg(Schema):
    fromPlaceId: str
    toPlaceId: str
    mode: Mode
    departureTime: datetime
    distanceMeters: int | None = Field(default=None, ge=0)
    durationSeconds: float | None = Field(default=None, ge=0)
    routeStatus: Literal["OK", "NO_ROUTE"] = "NO_ROUTE"
    source: str
    trafficAware: bool = False
    fallbackInfo: dict | None = None


class PlanStop(Schema):
    place: Place
    arriveAt: datetime
    departAt: datetime
    visitDurationMinutes: int
    openAtArrival: bool | None
    openForFullVisit: bool | None
    locked: bool
    leg: RouteLeg
    issues: list[str] = Field(default_factory=list)


class DayPlan(Schema):
    day: int
    date: str
    stops: list[PlanStop]
    returnLeg: RouteLeg | None = None


class Totals(Schema):
    travelMinutes: int
    distanceKm: float
    costVndRange: list[int] | None
    unknownPriceCount: int
    costComplete: bool


class Plan(Schema):
    itineraryVersion: int = Field(ge=1, le=1000)
    preferences: Preferences
    dna: ExperienceDNA
    candidates: list[Place]
    days: list[DayPlan]
    totals: Totals
    warnings: list[str]
    explanations: list[str]
    changes: list[dict] = Field(default_factory=list)
    sources: list[Source]
    dataStatus: DataStatus
    generatedAt: datetime
    feasibility: Literal["VERIFIED", "PROVISIONAL", "MOCK"]


class ReplanRequest(Schema):
    plan: Plan
    action: Literal["refresh", "set_mode", "remove", "lock", "unlock"]
    placeId: str | None = None
    travelMode: Mode | None = None


class MatrixRequest(Schema):
    origins: list[str] = Field(min_length=1, max_length=20)
    destinations: list[str] = Field(min_length=1, max_length=20)
    mode: Mode
    departureAt: datetime

    @field_validator("departureAt")
    @classmethod
    def aware(cls, value):
        return Preferences.require_offset(value)


class SearchRequest(Schema):
    preferences: Preferences
    query: str = Field(min_length=2, max_length=200)


class ChatDraft(Schema):
    origin: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=200)
    startAt: str | None = Field(default=None, max_length=60)
    days: int | None = Field(default=None, ge=1, le=5)
    travelMode: Mode | None = None
    maxOneWayKm: float | None = Field(default=None, gt=0, le=1500)
    budgetVnd: int | None = Field(default=None, gt=0, le=1000000000)
    travelers: int | None = Field(default=None, ge=1, le=20)
    wishes: str = Field(default="", max_length=2000)
    mustVisit: list[str] = Field(default_factory=list, max_length=8)
    avoid: list[str] = Field(default_factory=list, max_length=20)
    budgetHard: bool = False
    weights: Weights = Field(default_factory=Weights)
    useDemoVideo: bool = False
    dayEndHour: int = Field(default=20, ge=12, le=23)

    @field_validator("startAt")
    @classmethod
    def valid_start(cls, value):
        if value is not None:
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise ValueError("Ngày giờ phải có múi giờ.")
        return value


class ChatRequest(Schema):
    message: str = Field(min_length=1, max_length=2000)
    draft: ChatDraft
    field: Literal["origin", "region", "startAt", "days", "travelMode", "maxOneWayKm", "budgetVnd", "travelers", "wishes"] | None = None
    hasPlan: bool = False
