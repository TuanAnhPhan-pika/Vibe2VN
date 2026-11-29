export type Mode = 'DRIVE' | 'TWO_WHEELER' | 'WALK'
export type IntercityMode = 'self_drive' | 'flight' | 'train' | 'bus' | 'ferry'
export type TicketMode = Exclude<IntercityMode, 'self_drive'>
export type TicketSearchRequest = {
  origin: string; destination: string; mode: TicketMode; departureDate: string; passengers: number;
}
export type TicketOffer = {
  id: string; operator: string; service: string | null; departureStation: string; arrivalStation: string;
  departureAt: string; arrivalAt: string; durationMinutes: number; legs: number;
  priceFromVnd: number | null; bookingUrl: string | null;
}
export type TicketSearchResult = { source: 'baolau' | 'fixture'; offers: TicketOffer[] }
export type TripEnd = 'origin' | 'destination'
export type VibeMode = 'strict' | 'balanced' | 'flexible'
export type PaceMode = 'relaxed' | 'balanced' | 'packed'
export type SessionName = 'morning' | 'afternoon' | 'evening'
export type MustVisitTimingMode = 'any' | 'morning' | 'lunch' | 'afternoon' | 'evening' | 'exact'
export type MustVisitTiming = { mode: MustVisitTimingMode; exactTime?: string | null; day?: number | null }
export type PartyComposition = { adults: number; children: number; seniors: number }
export type Transport = {
  method: 'self' | 'booked' | 'rental'; fuelLitersPer100Km?: number | null; fuelVndPerLiter?: number | null;
  fareVnd?: number | null; fareVndPerKm?: number | null; rentalVndPerDay?: number | null; extraVnd?: number;
}
export type Location = { lat: number; lng: number }
export type TripPoint = { id: string; name: string; location: Location }
export type TripDistance = { distanceMeters: number; durationSeconds: number; source: string }
export type Weights = { vibe: number; price: number; reviews: number; proximity: number }
export type Draft = {
  origin: string | null; region: string | null; startAt: string | null; days: number | null;
  intercityMode: IntercityMode | 'unspecified' | null;
  travelMode: Mode | null; maxOneWayKm: number | null; budgetVnd: number | null; travelers: number | null;
  partyComposition?: PartyComposition | null; pace?: PaceMode; stopsPerDay?: (number | null)[] | null;
  activeSessions?: SessionName[]; dietaryConstraints?: string[]; accessibilityNotes?: string[];
  tripEnd: TripEnd; transport: Transport | null;
  wishes: string; mustVisit: string[]; mustVisitTimings?: Record<string, MustVisitTiming>; avoid: string[]; budgetHard: boolean; weights: Weights;
  useDemoVideo: boolean; dayEndHour: number; vibeMode: VibeMode;
}
export type Preferences = { [K in keyof Draft]: K extends 'intercityMode' | 'transport' | 'partyComposition' | 'stopsPerDay' | 'mustVisitTimings' ? Draft[K] : NonNullable<Draft[K]> }
export type Source = { provider: string; fetchedAt: string; status: string; attribution: string; url: string | null }
export type Attribution = { displayName?: string; uri?: string; photoUri?: string }
export type VideoActivity = { name: string; startSeconds: number; endSeconds: number; features: string[]; tags: string[] }
export type ExperienceGroup = { title: string; scope: 'same_venue' | 'same_service'; status: 'confirmed' | 'unclear'; context: string; evidence: string; activityIndices: number[]; requiredIndices: number[] }
export type GroupOffer = { groupIndex: number; title: string; url: string; source: string; status: 'partial' | 'verified'; note: string; matchedIndices: number[]; startingPriceVnd: number | null; priceUnit?: 'person' | 'group' | 'unknown'; rating: number | null; ratingCount: number | null }
export type VideoSource = { kind: 'upload' | 'direct_url' | 'youtube' | 'connector' | 'social_oembed' | 'demo' | 'wishes'; status: 'live' | 'fixture'; provider: string | null }
type Price = { minVnd: number | null; maxVnd: number | null; unit: string; confidence: string; source: string; fetchedAt: string | null }
export type Place = {
  canonicalId: string; name: string; category: string; location: { lat: number; lng: number }; address: string; streetAddress?: string;
  tags: string[]; businessStatus: string; openNow: boolean | null; openingHoursQuality: string;
  openWindows: { start: string; end: string }[]; rating: number | null; ratingCount: number | null;
  price: Price; priceLevel?: string | null;
  reportedSpend?: (Price & { matchedReviewCount: number; pricedReviewCount: number }) | null;
  menuPrice?: { minVnd: number | null; maxVnd: number | null; fetchedAt: string | null } | null;
  photos: { ref: string; attributions: string[]; authors?: Attribution[]; mapsUrl?: string | null;
    thumbnailUrl?: string | null; sourceUrl?: string | null; licenseLabel?: string | null; licenseUrl?: string | null }[];
  reviewHighlights: { text: string; author: string; sourceUrl: string | null; authorUrl?: string | null; authorPhoto?: string | null }[];
  mapsUrl: string | null; sources: Source[]; dataStatus: string; score: number; reasons: string[];
  distanceFromOriginMeters: number | null;
  scoreBreakdown: Record<string, number>;
  hoursFetchedAt: string | null;
  experienceFeatures?: string[];
  touristQuality?: number | null;
  activityMatches?: { activityIndex: number; score: number; matchedTags: string[] }[];
  groupOffer?: GroupOffer | null;
  preferredTimeSlot?: string | null;
  activityWeight?: number;
  aiMatchReason?: string | null;
}
export type RouteLeg = { fromPlaceId: string; toPlaceId: string; mode: Mode; durationSeconds: number | null; distanceMeters: number | null; routeStatus: string; source: string; departureTime: string; trafficAware: boolean; fetchedAt?: string | null; geometry?: Location[][] | null; encodedPolyline?: string | null }
export type Stop = { place: Place; arriveAt: string; departAt: string; visitDurationMinutes: number; locked: boolean; issues: string[]; leg: RouteLeg; openForFullVisit: boolean | null; matchedActivityIndex?: number | null }
export type BookingLink = {
  partner: string;
  label: string;
  url: string;
}
export type TimelineBookingMilestone = {
  stage: 'departure' | 'arrival_rental';
  category: 'bus' | 'flight' | 'car_rental';
  title: string;
  subtitle: string;
  links: BookingLink[];
}
export type StaySuggestion = {
  name: string;
  address: string;
  luxuryTier: 'Tiết kiệm' | 'Cân bằng' | 'Thoải mái' | 'Xa hoa';
  nightDay?: number | null;
  rating?: number | null;
  ratingCount?: number | null;
  thumbnailUrl?: string | null;
  mapsUrl?: string | null;
  otaSignals?: string[];
  dataStatus?: string;
  links: BookingLink[];
}
export type AffiliateOffer = {
  category: 'hotel' | 'bus' | 'car_rental' | 'flight' | 'ticket';
  partner: string;
  title: string;
  subtitle: string;
  url: string;
}
export type Plan = {
  itineraryVersion: number; preferences: Preferences; dna: { scenes: string[]; mood: string[]; activityTags: string[]; aestheticTags: string[]; unknowns: string[]; confidence: number; activities?: VideoActivity[]; groups?: ExperienceGroup[] };
  groupOffers?: GroupOffer[];
  affiliateOffers?: AffiliateOffer[];
  bookingMilestones?: TimelineBookingMilestone[];
  staySuggestions?: StaySuggestion[];
  candidates: Place[]; days: { day: number; date: string; stops: Stop[]; returnLeg: RouteLeg | null; endLeg?: RouteLeg | null }[];
  originPoint?: TripPoint | null; destinationPoint?: TripPoint | null;
  totals: { travelMinutes: number; distanceKm: number; costVndRange: [number, number] | null; transportCostVnd?: number | null; reportedSpendVndRange?: [number, number] | null; reportedSpendCount?: number; unknownPriceCount: number; costComplete: boolean };
  warnings: string[]; explanations: string[]; changes: { type: string; name?: string; reason: string; from?: string; to?: string }[];
  sources: Source[]; dataStatus: 'live' | 'partial' | 'fixture'; generatedAt: string; feasibility: string;
  videoSource?: VideoSource | null;
}
export type ChatField = 'origin' | 'region' | 'intercityMode' | 'startAt' | 'days' | 'travelMode' | 'transport' | 'maxOneWayKm' | 'budgetVnd' | 'travelers' | 'wishes' | `mustVisitTiming:${string}` | null
export type ReplanAction = { action: 'refresh' | 'set_mode' | 'remove' | 'lock' | 'unlock' | 'replace' | 'update_preferences'; placeId?: string; travelMode?: Mode; replacementPlaceId?: string; replacementQuery?: string; preferences?: Preferences; timing?: MustVisitTiming }
export type ChatReply = { reply: string; draft: Draft; nextField: ChatField; suggestions: string[]; readyToPlan: boolean; replanAction?: ReplanAction }
export type Providers = { demo: boolean; providers: { provider: string; status: string; message: string }[] }
export type Message = { id: string; role: 'assistant' | 'user'; text: string; plan?: Plan }
