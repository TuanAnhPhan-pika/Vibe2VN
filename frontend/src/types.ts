export type Mode = 'DRIVE' | 'TWO_WHEELER' | 'WALK'
export type Weights = { vibe: number; price: number; reviews: number; proximity: number }
export type Draft = {
  origin: string | null; region: string | null; startAt: string | null; days: number | null;
  travelMode: Mode | null; maxOneWayKm: number | null; budgetVnd: number | null; travelers: number | null;
  wishes: string; mustVisit: string[]; avoid: string[]; budgetHard: boolean; weights: Weights;
  useDemoVideo: boolean; dayEndHour: number;
}
export type Preferences = { [K in keyof Draft]: NonNullable<Draft[K]> }
export type Source = { provider: string; fetchedAt: string; status: string; attribution: string; url: string | null }
export type Place = {
  canonicalId: string; name: string; category: string; location: { lat: number; lng: number }; address: string;
  tags: string[]; businessStatus: string; openNow: boolean | null; openingHoursQuality: string;
  openWindows: { start: string; end: string }[]; rating: number | null; ratingCount: number | null;
  price: { minVnd: number | null; maxVnd: number | null; unit: string; confidence: string; source: string; fetchedAt: string | null };
  photos: { ref: string; attributions: string[] }[]; reviewHighlights: { text: string; author: string; sourceUrl: string | null }[];
  mapsUrl: string | null; sources: Source[]; dataStatus: string; score: number; reasons: string[];
  distanceFromOriginMeters: number | null;
}
export type RouteLeg = { mode: Mode; durationSeconds: number | null; distanceMeters: number | null; routeStatus: string; source: string; departureTime: string }
export type Stop = { place: Place; arriveAt: string; departAt: string; visitDurationMinutes: number; locked: boolean; issues: string[]; leg: RouteLeg; openForFullVisit: boolean | null }
export type Plan = {
  itineraryVersion: number; preferences: Preferences; dna: { scenes: string[]; mood: string[]; activityTags: string[]; aestheticTags: string[]; unknowns: string[]; confidence: number };
  candidates: Place[]; days: { day: number; date: string; stops: Stop[]; returnLeg: RouteLeg | null }[];
  totals: { travelMinutes: number; distanceKm: number; costVndRange: [number, number] | null; unknownPriceCount: number; costComplete: boolean };
  warnings: string[]; explanations: string[]; changes: { type: string; name?: string; reason: string; from?: string; to?: string }[];
  sources: Source[]; dataStatus: 'live' | 'partial' | 'fixture'; generatedAt: string; feasibility: string;
}
export type ChatField = 'origin' | 'region' | 'startAt' | 'days' | 'travelMode' | 'maxOneWayKm' | 'budgetVnd' | 'travelers' | 'wishes' | null
export type ReplanAction = { action: 'refresh' | 'set_mode' | 'remove' | 'lock' | 'unlock'; placeId?: string; travelMode?: Mode }
export type ChatReply = { reply: string; draft: Draft; nextField: ChatField; suggestions: string[]; readyToPlan: boolean; replanAction?: ReplanAction }
export type Providers = { demo: boolean; providers: { provider: string; status: string; message: string }[] }
export type Message = { id: string; role: 'assistant' | 'user'; text: string; plan?: Plan }
