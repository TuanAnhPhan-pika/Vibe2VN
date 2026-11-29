from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Mode = Literal["DRIVE", "TWO_WHEELER", "WALK"]
TicketMode = Literal["flight", "train", "bus", "ferry"]
IntercityMode = Literal["unspecified", "self_drive", "flight", "train", "bus", "ferry"]
DataStatus = Literal["live", "partial", "fixture"]
TripEnd = Literal["origin", "destination"]
VibeMode = Literal["strict", "balanced", "flexible"]
MAX_ROAD_KM = 3000


def plans_at_destination(mode: IntercityMode | None) -> bool:
    return mode is not None and mode != "self_drive"


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Location(Schema):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class TripPoint(Schema):
    id: str
    name: str
    location: Location


class Transport(Schema):
    method: Literal["self", "booked", "rental"]
    fuelLitersPer100Km: float | None = Field(default=None, gt=0, le=100)
    fuelVndPerLiter: int | None = Field(default=None, gt=0, le=1_000_000)
    fareVnd: int | None = Field(default=None, ge=0, le=1_000_000_000)
    fareVndPerKm: int | None = Field(default=None, gt=0, le=1_000_000)
    rentalVndPerDay: int | None = Field(default=None, gt=0, le=1_000_000_000)
    extraVnd: int = Field(default=0, ge=0, le=1_000_000_000)


class TripDistanceRequest(Schema):
    origin: str = Field(min_length=2, max_length=200)
    region: str = Field(min_length=2, max_length=200)
    travelMode: Mode


class TripDistance(Schema):
    distanceMeters: int = Field(ge=0)
    durationSeconds: float = Field(ge=0)
    source: str


class TicketSearchRequest(Schema):
    origin: str = Field(min_length=2, max_length=80, pattern=r"^[a-z]+(?:-[a-z]+)*$")
    destination: str = Field(min_length=2, max_length=80, pattern=r"^[a-z]+(?:-[a-z]+)*$")
    mode: TicketMode
    departureDate: date
    passengers: int = Field(default=1, ge=1, le=20)


class TicketOffer(Schema):
    id: str
    operator: str
    service: str | None = None
    departureStation: str
    arrivalStation: str
    departureAt: datetime
    arrivalAt: datetime
    durationMinutes: int = Field(gt=0)
    legs: int = Field(ge=1)
    priceFromVnd: int | None = Field(default=None, gt=0)
    bookingUrl: str | None = None


class TicketSearchResult(Schema):
    source: Literal["baolau", "fixture"]
    offers: list[TicketOffer]


PaceMode = Literal["relaxed", "balanced", "packed"]
SessionName = Literal["morning", "afternoon", "evening"]
MustVisitTimingMode = Literal["any", "morning", "lunch", "afternoon", "evening", "exact"]


class MustVisitTiming(Schema):
    mode: MustVisitTimingMode = "any"
    exactTime: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    day: int | None = Field(default=None, ge=1, le=5)
TimeSlotName = Literal["early_morning", "morning", "lunch", "afternoon", "sunset", "evening", "night", "any"]


class PartyComposition(Schema):
    adults: int = Field(default=2, ge=0, le=20)
    children: int = Field(default=0, ge=0, le=20)
    seniors: int = Field(default=0, ge=0, le=20)


class Weights(Schema):
    vibe: int = Field(default=45, ge=0, le=100)
    price: int = Field(default=15, ge=0, le=100)
    reviews: int = Field(default=25, ge=0, le=100)
    proximity: int = Field(default=15, ge=0, le=100)

    @model_validator(mode="after")
    def nonzero(self):
        if not sum(self.model_dump().values()):
            raise ValueError("Cần ít nhất một trọng số lớn hơn 0.")
        return self


class Preferences(Schema):
    origin: str = Field(min_length=2, max_length=200)
    region: str = Field(min_length=2, max_length=200)
    maxOneWayKm: float = Field(default=150, gt=0, le=MAX_ROAD_KM)
    startAt: datetime
    days: int = Field(default=1, ge=1, le=5)
    dayEndHour: int = Field(default=22, ge=12, le=26)
    vibeMode: VibeMode = "balanced"
    intercityMode: IntercityMode | None = None
    travelMode: Mode = "DRIVE"
    tripEnd: TripEnd = "origin"
    transport: Transport | None = None
    budgetVnd: int = Field(default=1500000, gt=0, le=1000000000)
    budgetHard: bool = False
    travelers: int = Field(default=2, ge=1, le=20)
    partyComposition: PartyComposition | None = None
    pace: PaceMode = "balanced"
    stopsPerDay: list[int | None] | None = None
    activeSessions: list[SessionName] = Field(default_factory=lambda: ["morning", "afternoon", "evening"])
    dietaryConstraints: list[str] = Field(default_factory=list, max_length=12)
    accessibilityNotes: list[str] = Field(default_factory=list, max_length=12)
    weights: Weights = Field(default_factory=Weights)
    wishes: str = Field(default="", max_length=2000)
    mustVisit: list[str] = Field(default_factory=list, max_length=8)
    mustVisitTimings: dict[str, MustVisitTiming] = Field(default_factory=dict)
    avoid: list[str] = Field(default_factory=list, max_length=20)
    useDemoVideo: bool = False

    @property
    def road_limit_meters(self) -> float | None:
        return None if plans_at_destination(self.intercityMode) else self.maxOneWayKm * 1000

    @model_validator(mode="after")
    def keep_intercity_itinerary_at_destination(self):
        if plans_at_destination(self.intercityMode):
            self.tripEnd = "origin"
        return self

    @field_validator("dietaryConstraints", "accessibilityNotes")
    @classmethod
    def sanitize_short_notes(cls, value):
        cleaned = []
        for item in value:
            text = " ".join(str(item).split()).strip()[:40]
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned

    @field_validator("stopsPerDay")
    @classmethod
    def valid_stops_per_day(cls, value):
        if value is not None:
            for item in value:
                if item is not None and (item < 3 or item > 10):
                    raise ValueError("Số địa điểm mỗi ngày phải từ 3 đến 10.")
        return value

    @field_validator("startAt")
    @classmethod
    def require_offset(cls, value):
        if value.utcoffset() is None:
            raise ValueError("Thời gian phải có múi giờ, ví dụ +07:00.")
        return value


MAX_VIDEO_SECONDS = 3 * 60 * 60


class VideoActivity(Schema):
    name: str
    startSeconds: float = Field(ge=0, le=MAX_VIDEO_SECONDS)
    endSeconds: float = Field(gt=0, le=MAX_VIDEO_SECONDS)
    features: list[str]
    tags: list[str]

    @model_validator(mode="after")
    def ordered_time(self):
        if self.endSeconds <= self.startSeconds:
            raise ValueError("Mốc kết thúc hoạt động phải sau mốc bắt đầu.")
        return self


class ExperienceGroup(Schema):
    title: str
    scope: Literal["same_venue", "same_service"]
    activityIndices: list[int] = Field(min_length=2, max_length=12)
    requiredIndices: list[int] = Field(min_length=1, max_length=12)
    status: Literal["confirmed", "unclear"]
    context: str
    evidence: str


class ExperienceDNA(Schema):
    scenes: list[str]
    mood: list[str]
    activityTags: list[str]
    aestheticTags: list[str]
    unknowns: list[str]
    confidence: float = Field(ge=0, le=1)
    activities: list[VideoActivity] = Field(default_factory=list, max_length=24)
    groups: list[ExperienceGroup] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def group_indices(self):
        assigned = set()
        for group in self.groups:
            indices = set(group.activityIndices)
            if (len(indices) != len(group.activityIndices) or assigned & indices or
                    not indices <= set(range(len(self.activities))) or not set(group.requiredIndices) <= indices):
                raise ValueError("Nhóm trải nghiệm phải dùng các hoạt động hợp lệ và không trùng nhau.")
            assigned.update(indices)
        return self


class GroupOffer(Schema):
    groupIndex: int = Field(ge=0)
    title: str
    url: str
    source: str
    matchedIndices: list[int]
    status: Literal["partial", "verified"]
    note: str
    startingPriceVnd: int | None = Field(default=None, ge=0)
    priceUnit: Literal["person", "group", "unknown"] = "unknown"
    rating: float | None = Field(default=None, ge=0, le=5)
    ratingCount: int | None = Field(default=None, ge=0)


class VideoSource(Schema):
    kind: Literal["upload", "direct_url", "youtube", "connector", "social_oembed", "demo", "wishes"]
    status: Literal["live", "fixture"]
    provider: str | None = None


class VideoAnalysis(Schema):
    dna: ExperienceDNA
    videoSource: VideoSource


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


class ReportedSpend(Price):
    unit: Literal["person"] = "person"
    matchedReviewCount: int = Field(ge=3)
    pricedReviewCount: int = Field(ge=3)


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
    authors: list[dict] = Field(default_factory=list)
    mapsUrl: str | None = None
    thumbnailUrl: str | None = None
    sourceUrl: str | None = None
    licenseLabel: str | None = None
    licenseUrl: str | None = None


class ActivityMatch(Schema):
    activityIndex: int = Field(ge=0)
    score: float = Field(ge=0, le=10)
    matchedTags: list[str]


class Place(Schema):
    canonicalId: str
    name: str
    category: str
    location: Location
    address: str = ""
    streetAddress: str = Field(default="", exclude=True)
    tags: list[str] = Field(default_factory=list)
    businessStatus: str = "UNKNOWN"
    openNow: bool | None = None
    openingHoursQuality: Literal["CURRENT_NEXT_7_DAYS", "REGULAR_ONLY", "PUBLIC_ACCESS", "MISSING", "UNVERIFIED"] = "MISSING"
    openWindows: list[OpenWindow] = Field(default_factory=list)
    timezone: str = "Asia/Ho_Chi_Minh"
    hoursFetchedAt: datetime | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    ratingCount: int | None = Field(default=None, ge=0)
    priceLevel: str | None = None
    price: Price = Field(default_factory=Price)
    menuPrice: Price | None = None
    reportedSpend: ReportedSpend | None = None
    websiteUrl: str | None = None
    photos: list[Photo] = Field(default_factory=list)
    reviewHighlights: list[dict] = Field(default_factory=list)
    mapsUrl: str | None = None
    sources: list[Source]
    dataStatus: DataStatus
    visitDurationMinutes: int = Field(default=60, ge=10, le=720)
    distanceFromOriginMeters: int | None = Field(default=None, ge=0)
    distanceFromDestinationMeters: int | None = Field(default=None, ge=0)
    score: float = 0
    scoreBreakdown: dict[str, float] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    experienceFeatures: list[str] = Field(default_factory=list)
    touristQuality: float | None = Field(default=None, ge=0, le=10)
    activityMatches: list[ActivityMatch] = Field(default_factory=list)
    groupOffer: GroupOffer | None = None
    preferredTimeSlot: TimeSlotName | None = None
    activityWeight: int = Field(default=1, ge=1, le=3)
    aiMatchReason: str | None = None
    aiVenueKind: Literal["restaurant", "cafe", "attraction", "park", "market", "shopping", "nightlife", "beach"] | None = None
    mealRole: Literal["breakfast", "lunch", "dinner", "all_meals", "snack", "none"] | None = None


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
    fetchedAt: datetime | None = None
    encodedPolyline: str | None = None
    geometry: list[list[Location]] | None = None


RouteMatrix = dict[tuple[str, str], RouteLeg]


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
    matchedActivityIndex: int | None = Field(default=None, ge=0)


class DayPlan(Schema):
    day: int
    date: str
    stops: list[PlanStop]
    returnLeg: RouteLeg | None = None
    endLeg: RouteLeg | None = None


class Totals(Schema):
    travelMinutes: int
    distanceKm: float
    costVndRange: list[int] | None
    transportCostVnd: int | None = Field(default=None, ge=0)
    reportedSpendVndRange: list[int] | None = None
    reportedSpendCount: int = 0
    unknownPriceCount: int
    costComplete: bool


LuxuryTier = Literal["Tiết kiệm", "Cân bằng", "Thoải mái", "Xa hoa"]


class BookingLink(Schema):
    partner: str
    label: str
    url: str


class TimelineBookingMilestone(Schema):
    stage: Literal["departure", "arrival_rental"]
    category: Literal["bus", "flight", "car_rental"]
    title: str
    subtitle: str
    links: list[BookingLink] = Field(default_factory=list)


class StaySuggestion(Schema):
    name: str
    address: str = ""
    luxuryTier: LuxuryTier
    nightDay: int | None = Field(default=None, ge=1)
    rating: float | None = Field(default=None, ge=0, le=5)
    ratingCount: int | None = Field(default=None, ge=0)
    thumbnailUrl: str | None = None
    mapsUrl: str | None = None
    otaSignals: list[str] = Field(default_factory=list)
    dataStatus: DataStatus = "live"
    links: list[BookingLink] = Field(default_factory=list)


class AffiliateOffer(Schema):
    category: Literal["hotel", "bus", "car_rental", "flight", "ticket"]
    partner: str
    title: str
    subtitle: str
    url: str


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
    feasibility: Literal["VERIFIED", "PROVISIONAL", "INFEASIBLE", "MOCK"]
    videoSource: VideoSource | None = None
    groupOffers: list[GroupOffer] = Field(default_factory=list)
    affiliateOffers: list[AffiliateOffer] = Field(default_factory=list)
    bookingMilestones: list[TimelineBookingMilestone] = Field(default_factory=list)
    staySuggestions: list[StaySuggestion] = Field(default_factory=list)
    originPoint: TripPoint | None = None
    destinationPoint: TripPoint | None = None


class ReplanRequest(Schema):
    plan: Plan
    action: Literal["refresh", "set_mode", "remove", "lock", "unlock", "replace", "update_preferences"]
    placeId: str | None = None
    travelMode: Mode | None = None
    replacementPlaceId: str | None = None
    replacementQuery: str | None = Field(default=None, max_length=200)
    preferences: Preferences | None = None
    timing: MustVisitTiming | None = None


class MatrixRequest(Schema):
    origins: list[str] = Field(min_length=1, max_length=20)
    destinations: list[str] = Field(min_length=1, max_length=20)
    mode: Mode
    departureAt: datetime

    @field_validator("departureAt")
    @classmethod
    def aware(cls, value):
        return Preferences.require_offset(value)


class MatrixResult(Schema):
    elements: list[RouteLeg]
    mode: Mode
    dataStatus: DataStatus


class SearchRequest(Schema):
    preferences: Preferences
    query: str = Field(min_length=2, max_length=200)


class EnrichRequest(Schema):
    preferences: Preferences
    placeIds: list[str] = Field(min_length=1, max_length=20)


class PreviewRequest(EnrichRequest):
    dna: ExperienceDNA | None = None


class PlaceSearchResult(Schema):
    places: list[Place]
    warnings: list[str]


class PlaceEnrichmentResult(Schema):
    places: list[Place]
    unavailablePlaceIds: list[str]
    dataStatus: DataStatus
    warnings: list[str] = Field(default_factory=list)


class PhotoResult(Schema):
    url: str | None


class ChatDraft(Schema):
    origin: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=200)
    startAt: str | None = Field(default=None, max_length=60)
    days: int | None = Field(default=None, ge=1, le=5)
    intercityMode: IntercityMode | None = "self_drive"
    travelMode: Mode | None = None
    tripEnd: TripEnd | None = None
    transport: Transport | None = None
    maxOneWayKm: float | None = Field(default=None, gt=0, le=MAX_ROAD_KM)
    budgetVnd: int | None = Field(default=None, gt=0, le=1000000000)
    travelers: int | None = Field(default=None, ge=1, le=20)
    partyComposition: PartyComposition | None = None
    pace: PaceMode = "balanced"
    stopsPerDay: list[int | None] | None = None
    activeSessions: list[SessionName] = Field(default_factory=lambda: ["morning", "afternoon", "evening"])
    dietaryConstraints: list[str] = Field(default_factory=list, max_length=12)
    accessibilityNotes: list[str] = Field(default_factory=list, max_length=12)
    wishes: str = Field(default="", max_length=2000)
    mustVisit: list[str] = Field(default_factory=list, max_length=8)
    mustVisitTimings: dict[str, MustVisitTiming] = Field(default_factory=dict)
    avoid: list[str] = Field(default_factory=list, max_length=20)
    budgetHard: bool = False
    weights: Weights = Field(default_factory=Weights)
    useDemoVideo: bool = False
    dayEndHour: int = Field(default=22, ge=12, le=26)
    vibeMode: VibeMode = "balanced"

    @field_validator("intercityMode", mode="before")
    @classmethod
    def default_unselected_mode(cls, value):
        return "unspecified" if value is None else value

    @field_validator("dietaryConstraints", "accessibilityNotes")
    @classmethod
    def sanitize_draft_short_notes(cls, value):
        cleaned = []
        for item in value:
            text = " ".join(str(item).split()).strip()[:40]
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned

    @field_validator("startAt")
    @classmethod
    def valid_start(cls, value):
        if value is not None:
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise ValueError("Ngày giờ phải có múi giờ.")
        return value


class ChatTurn(Schema):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=500)


class ChatRequest(Schema):
    message: str = Field(min_length=1, max_length=2000)
    draft: ChatDraft
    field: str | None = Field(default=None, max_length=120)
    hasPlan: bool = False
    history: list[ChatTurn] = Field(default_factory=list, max_length=10)
    planSummary: str | None = Field(default=None, max_length=1000)

    @field_validator("field")
    @classmethod
    def valid_chat_field(cls, value):
        allowed = {"origin", "region", "intercityMode", "startAt", "days", "travelMode", "transport", "maxOneWayKm", "budgetVnd", "travelers", "wishes"}
        if value is not None and value not in allowed and not value.startswith("mustVisitTiming:"):
            raise ValueError("Trường hội thoại không hợp lệ.")
        return value
