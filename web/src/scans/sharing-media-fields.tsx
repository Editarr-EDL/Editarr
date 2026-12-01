import type { PublicMediaReference } from "../api/api-community-sharing";
import type { EntityType, IdentityProvider, MediaIdentity } from "../api/api-media-identity";

export type MediaReferenceFields = {
  provider: IdentityProvider;
  entity: EntityType;
  reference: string;
  series: string;
  season: string;
  episode: string;
};

export function fieldsFromMediaIdentity(identity: MediaIdentity | null, provider?: IdentityProvider): MediaReferenceFields {
  const entity = identity?.entity_type ?? "movie";
  const identifiers = identity?.identifiers.filter((item) => item.entity_type === entity) ?? [];
  const seriesIdentifiers = identity?.series_identifiers ?? [];
  const available = [...identifiers, ...seriesIdentifiers];
  const selected = provider ?? (available.some((item) => item.provider === "tmdb") ? "tmdb"
    : available.some((item) => item.provider === "tvdb") ? "tvdb" : "tmdb");
  const numbers = identity?.episode_span.length ? identity.episode_span : identity?.episode_numbers;
  const aired = numbers?.filter((number) => number.scheme === "aired");
  const episode = aired?.length === 1 ? aired[0] : undefined;
  const reference = identifiers.find((item) => item.provider === selected)?.value ?? "";
  return {
    provider: selected, entity,
    // The manual form represents one episode. Keep multi-episode associations in automatic mode.
    reference: entity === "episode" && (numbers?.length ?? 0) > 1 ? "" : reference,
    series: seriesIdentifiers.find((item) => item.provider === selected)?.value ?? "",
    season: episode?.season == null ? "" : String(episode.season),
    episode: episode ? String(episode.number) : "",
  };
}

export function explicitMediaReference({ provider, entity, reference, series, season, episode }: MediaReferenceFields): PublicMediaReference | null {
  if (!reference.trim()) return null;
  const airedEpisode = entity === "episode" && (season !== "" || episode !== "");
  if (airedEpisode && ![season, episode].every((number) => /^[0-9]+$/.test(number) && Number.isSafeInteger(Number(number)))) return null;
  return {
    provider, entity_type: entity, reference: reference.trim(),
    ...(entity === "episode" && series.trim() ? { series_reference: series.trim() } : {}),
    ...(airedEpisode ? { episode_numbers: [{ scheme: "aired", season: Number(season), number: Number(episode) }] } : {}),
  };
}

export function SharingMediaFields({ value, disabled, onChange, onProviderChange }: {
  value: MediaReferenceFields;
  disabled: boolean;
  onChange: (change: Partial<MediaReferenceFields>) => void;
  onProviderChange: (provider: IdentityProvider) => void;
}) {
  return <div className="sharing-fields">
    <label className="field"><span>Provider</span><select value={value.provider} disabled={disabled}
      onChange={(event) => onProviderChange(event.target.value as IdentityProvider)}><option value="tmdb">TMDB</option><option value="tvdb">TVDB</option></select></label>
    <label className="field"><span>Entity</span><select value={value.entity} disabled={disabled}
      onChange={(event) => onChange({ entity: event.target.value as EntityType, series: "", season: "", episode: "" })}><option value="movie">Movie</option><option value="series">Series</option><option value="episode">Episode</option></select></label>
    <label className="field sharing-wide"><span>TMDB/TVDB ID or URL</span><input value={value.reference} disabled={disabled} maxLength={2048}
      onChange={(event) => onChange({ reference: event.target.value })} /></label>
    {value.entity === "episode" && <>
      <label className="field sharing-wide"><span>{value.provider === "tvdb" ? "TVDB series ID" : "Series ID or URL"}</span><input value={value.series} disabled={disabled} maxLength={2048}
        onChange={(event) => onChange({ series: event.target.value })} /></label>
      <label className="field"><span>Aired season</span><input type="number" min={0} value={value.season} disabled={disabled}
        onChange={(event) => onChange({ season: event.target.value })} /></label>
      <label className="field"><span>Aired episode</span><input type="number" min={0} value={value.episode} disabled={disabled}
        onChange={(event) => onChange({ episode: event.target.value })} /></label>
    </>}
  </div>;
}
