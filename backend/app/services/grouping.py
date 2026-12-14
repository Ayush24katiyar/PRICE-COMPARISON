"""Group per-platform offers into one entry per real product.

Platforms name the same carton differently ("Amul Taaza Toned Fresh Milk" vs
"Taaza Milk"), so grouping combines three conservative signals: a parsed pack
bucket, a brand hard block, and a strong variant-keyword check. A false merge
shows a cheaper price for the wrong product, which is worse than showing two
groups.
"""

import re
from collections.abc import Iterable, Iterator

from rapidfuzz import fuzz

from app.data.brands import canonical_brand, extract_brand, strip_brand
from app.models.search import Offer, PlatformResult, ProductGroup
from app.services.units import parse_pack_size

# Platform/listing noise that carries no product meaning. "fresh" is not here:
# it is part of many real product names.
_NOISE_WORDS = frozenset({"buy", "online", "combo", "new", "pack", "of"})

# Strong variant words; two titles may only merge when one set is a subset of
# the other. "double toned" and "long life" are matched as phrases so their
# component words are not counted separately.
_VARIANT_WORDS = frozenset(
    {
        "gold",
        "taaza",
        "toned",
        "cow",
        "buffalo",
        "skim",
        "slim",
        "a2",
        "standardised",
        "standardized",
        "moti",
        "special",
        "pasteurised",
        "homogenised",
        "homogenized",
        "oat",
        "almond",
        "soy",
    }
)
_VARIANT_PHRASES = frozenset({"full cream", "double toned", "long life"})

_UNIT_TOKENS = frozenset(
    {
        "ml",
        "l",
        "litre",
        "litres",
        "liter",
        "liters",
        "g",
        "gm",
        "gms",
        "gram",
        "grams",
        "kg",
        "kgs",
        "pc",
        "pcs",
        "piece",
        "pieces",
    }
)

_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)?$")
_NON_WORD_RE = re.compile(r"[^a-z0-9]+")
# Sizes appear both spaced ("500 ml") and glued ("500ml"); both are redundant
# once pack_size is parsed and must not affect the title match.
_SIZE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*"
    r"(?:ml|millilitres?|milliliters?|litres?|liters?|l|kgs?|kilograms?|"
    r"gms?|grams?|g|pcs|pieces?|pc)\b"
)

_PACK_TOLERANCE = 0.05
_MIN_SHARED_TOKENS = 2

# Words that describe a category or a selling point rather than the product.
# When only one side names a brand, sharing only these words is not evidence
# that the unbranded listing is that brand's product.
GENERIC_TITLE_WORDS = frozenset(
    {
        "milk",
        "curd",
        "paneer",
        "fresh",
        "pure",
        "toned",
        "cow",
        "buffalo",
        "homogenised",
        "pasteurised",
        "pasteurized",
        "full",
        "cream",
        "long",
        "life",
        "special",
        "daily",
        "pouch",
        "pack",
    }
)

# Brand and variant checks already remove most false merges, so title fuzz can
# be looser when brands agree. An unbranded title could be any brand, so it
# needs a much closer title match and a shared non-generic word.
_BOTH_BRANDS_CUTOFF = 80.0
_ONE_BRAND_CUTOFF = 94.0
_NO_BRAND_CUTOFF = 92.0


def _normalize_title(title: str) -> str:
    lowered = _SIZE_RE.sub(" ", title.lower())
    lowered = _NON_WORD_RE.sub(" ", lowered)
    tokens = [
        token
        for token in lowered.split()
        if token not in _NOISE_WORDS
        and token not in _UNIT_TOKENS
        and not _NUMBER_RE.match(token)
    ]
    return " ".join(tokens)


def _variant_keywords(normalized: str) -> frozenset[str]:
    tokens = strip_brand(normalized).split()
    found: set[str] = set()
    index = 0
    while index < len(tokens):
        if index + 1 < len(tokens):
            phrase = f"{tokens[index]} {tokens[index + 1]}"
            if phrase in _VARIANT_PHRASES:
                found.add(phrase)
                index += 2
                continue
        if tokens[index] in _VARIANT_WORDS:
            found.add(tokens[index])
        index += 1
    return frozenset(found)


def _variants_compatible(
    first: frozenset[str], second: frozenset[str]
) -> bool:
    """Subsets are compatible: "Taaza Toned" may merge with "Taaza"."""
    if not first or not second:
        return True
    return first <= second or second <= first


def _significant_tokens(normalized: str) -> frozenset[str]:
    # Brand tokens are safe to count now: the brand hard block stops different
    # brands from ever reaching the fuzzy comparison.
    return frozenset(token for token in normalized.split() if len(token) > 2)


def _non_generic_tokens(normalized: str) -> frozenset[str]:
    return frozenset(
        token
        for token in normalized.split()
        if len(token) > 2 and token not in GENERIC_TITLE_WORDS
    )


def _one_brand_guard(branded: str, unknown: str) -> bool:
    """An unbranded title must share a real product word with the branded one."""
    return bool(_non_generic_tokens(branded) & _non_generic_tokens(unknown))


def _offer_brand(offer: Offer) -> str | None:
    if offer.brand:
        return canonical_brand(offer.brand)
    return extract_brand(offer.title)


def _cutoff(first: str | None, second: str | None) -> float:
    if first and second:
        return _BOTH_BRANDS_CUTOFF
    if first or second:
        return _ONE_BRAND_CUTOFF
    return _NO_BRAND_CUTOFF


def _pack_bucket(
    offer: Offer, buckets: dict[str, list[float]]
) -> tuple[str, str, int] | tuple[str, str]:
    """Map an offer to a comparable pack bucket.

    Parsed packs bucket by base unit and amounts within 5%. Unparsable packs
    only bucket with an identical normalized title.
    """
    parsed = parse_pack_size(offer.pack_size)
    if parsed is None:
        return ("raw", _normalize_title(offer.title))

    amount, base_unit = parsed
    known = buckets.setdefault(base_unit, [])
    for index, representative in enumerate(known):
        if representative > 0 and abs(amount - representative) / representative <= (
            _PACK_TOLERANCE
        ):
            return ("pack", base_unit, index)

    known.append(amount)
    return ("pack", base_unit, len(known) - 1)


class _Cluster:
    def __init__(
        self,
        bucket: tuple[str, str, int] | tuple[str, str],
        normalized: str,
        brand: str | None,
        variants: frozenset[str],
        significant: frozenset[str],
        offer: Offer,
    ) -> None:
        self.bucket = bucket
        self.representative = normalized
        self.brand = brand
        self.variants = variants
        self.significant = significant
        self.offers: list[Offer] = [offer]


class _Prepared:
    __slots__ = ("normalized", "brand", "variants", "significant")

    def __init__(self, offer: Offer) -> None:
        self.normalized = _normalize_title(offer.title)
        self.brand = _offer_brand(offer)
        self.variants = _variant_keywords(self.normalized)
        self.significant = _significant_tokens(self.normalized)


def _matches(cluster: _Cluster, offer: _Prepared) -> bool:
    if cluster.brand and offer.brand and cluster.brand != offer.brand:
        return False
    if not _variants_compatible(cluster.variants, offer.variants):
        return False
    # Identical titles are the same listing text; cross-pack equality is
    # handled by the caller.
    if cluster.representative == offer.normalized:
        return True
    if len(cluster.significant & offer.significant) < _MIN_SHARED_TOKENS:
        return False
    if cluster.brand and not offer.brand:
        if not _one_brand_guard(cluster.representative, offer.normalized):
            return False
    elif offer.brand and not cluster.brand:
        if not _one_brand_guard(offer.normalized, cluster.representative):
            return False
    score = fuzz.token_set_ratio(cluster.representative, offer.normalized)
    return score >= _cutoff(cluster.brand, offer.brand)


def _buckets_comparable(
    cluster: _Cluster, bucket: tuple[str, str, int] | tuple[str, str], offer: _Prepared
) -> bool:
    """Allow an unparsed pack to join an identical-title parsed pack (and back)."""
    if cluster.bucket == bucket:
        return True

    cluster_is_raw = cluster.bucket[0] == "raw"
    offer_is_raw = bucket[0] == "raw"
    if cluster_is_raw == offer_is_raw:
        return False

    return (
        cluster.representative == offer.normalized
        and _variants_compatible(cluster.variants, offer.variants)
    )


def _iter_offers(items: Iterable[PlatformResult | Offer]) -> Iterator[Offer]:
    for item in items:
        if isinstance(item, PlatformResult):
            yield from item.offers
        else:
            yield item


def _offer_sort_key(offer: Offer) -> tuple[int, float, float]:
    if offer.unit_price_value is not None:
        return 0, offer.unit_price_value, offer.price
    return 1, offer.price, offer.price


def _slug(text: str) -> str:
    return _NON_WORD_RE.sub("-", text.lower()).strip("-")


def _pack_slug(pack_size: str | None) -> str:
    if not pack_size:
        return ""
    return re.sub(r"[^a-z0-9]+", "", pack_size.lower())


def _group_brand(offers: list[Offer]) -> str | None:
    counts: dict[str, int] = {}
    for offer in offers:
        brand = _offer_brand(offer)
        if brand:
            counts[brand] = counts.get(brand, 0) + 1
    if not counts:
        return None
    return min(counts.items(), key=lambda item: (-item[1], item[0]))[0]


def _pick_title(offers: list[Offer], brand: str | None) -> str:
    def key(offer: Offer) -> tuple[int, int, str]:
        has_brand = 0 if brand and _offer_brand(offer) == brand else 1
        return has_brand, -len(offer.title), offer.title

    return min(offers, key=key).title


def _build_group(cluster: _Cluster) -> ProductGroup:
    # One offer per platform: a platform listing the same pack twice would
    # otherwise double-count it. The better unit rate wins, not the lower
    # sticker price, because a smaller pack can be cheaper up front.
    best_by_platform: dict[str, Offer] = {}
    for offer in cluster.offers:
        current = best_by_platform.get(offer.platform)
        if current is None or _offer_sort_key(offer) < _offer_sort_key(current):
            best_by_platform[offer.platform] = offer

    offers = sorted(best_by_platform.values(), key=_offer_sort_key)
    cheapest = offers[0]
    # Both extremes must come from the same ordering. An offer with an
    # unparseable pack sorts last, so it must never win "costliest" when a
    # unit rate is available.
    comparable = [offer for offer in offers if offer.unit_price_value is not None]
    costliest = comparable[-1] if comparable else offers[-1]

    pack_size = next((offer.pack_size for offer in offers if offer.pack_size), None)
    unit_basis = next(
        (offer.unit_basis for offer in offers if offer.unit_basis is not None), None
    )

    # Prices are compared at the unit-rate extremes because group packs differ
    # by up to 5%, so a sticker comparison could contradict the ranking.
    difference = costliest.price - cheapest.price
    if (
        cheapest.unit_price_value is not None
        and costliest.unit_price_value is not None
        and cheapest.unit_basis == costliest.unit_basis
        and costliest.unit_price_value > 0
    ):
        saving_pct = (
            costliest.unit_price_value - cheapest.unit_price_value
        ) / costliest.unit_price_value * 100
    else:
        saving_pct = difference / costliest.price * 100 if costliest.price > 0 else 0.0
    saving_pct = max(0.0, round(saving_pct, 1))

    title = _pick_title(offers, _group_brand(offers))
    base_key = _slug(_normalize_title(title))
    pack_part = _pack_slug(pack_size)
    key = f"{base_key}-{pack_part}" if pack_part else base_key

    return ProductGroup(
        key=key,
        title=title,
        pack_size=pack_size,
        unit_basis=unit_basis,
        offers=offers,
        cheapest=cheapest,
        costliest=costliest,
        spread=max(0.0, round(difference, 2)),
        platform_count=len(offers),
        saving_pct=saving_pct,
    )


def _group_sort_key(group: ProductGroup) -> tuple[int, float, str]:
    if group.cheapest.unit_price_value is not None:
        return 0, group.cheapest.unit_price_value, group.title.lower()
    return 1, group.cheapest.price, group.title.lower()


def group_offers(items: Iterable[PlatformResult | Offer]) -> list[ProductGroup]:
    """Cluster offers by product and rank each group's offers.

    Accepts platform results (the API shape) or bare offers (tests). Ordering
    is deterministic: offers are sorted first, clusters keep their first
    representative, and groups are sorted by unit price then title.
    """
    offers = sorted(
        _iter_offers(items),
        key=lambda offer: (offer.platform, offer.title, offer.price, offer.product_url),
    )
    if not offers:
        return []

    buckets: dict[str, list[float]] = {}
    clusters: list[_Cluster] = []

    for offer in offers:
        prepared = _Prepared(offer)
        bucket = _pack_bucket(offer, buckets)

        best: _Cluster | None = None
        best_score = -1.0
        for cluster in clusters:
            if not _buckets_comparable(cluster, bucket, prepared):
                continue
            if not _matches(cluster, prepared):
                continue
            score = fuzz.token_set_ratio(
                cluster.representative, prepared.normalized
            )
            if score > best_score:
                best_score = score
                best = cluster

        if best is None:
            clusters.append(
                _Cluster(
                    bucket,
                    prepared.normalized,
                    prepared.brand,
                    prepared.variants,
                    prepared.significant,
                    offer,
                )
            )
        else:
            best.offers.append(offer)
            # Union seen variants: subset checks vs a stale seed let siblings accumulate.
            best.variants = best.variants | prepared.variants
            # An unparsed representative adopts the parsed pack so later offers
            # of a different size are not merged into this group.
            if best.bucket[0] == "raw" and bucket[0] == "pack":
                best.bucket = bucket

    groups = sorted((_build_group(cluster) for cluster in clusters), key=_group_sort_key)

    # Slugs can collide after punctuation stripping; suffix deterministically.
    seen: dict[str, int] = {}
    deduped: list[ProductGroup] = []
    for group in groups:
        count = seen.get(group.key, 0) + 1
        seen[group.key] = count
        if count > 1:
            group = group.model_copy(update={"key": f"{group.key}-{count}"})
        deduped.append(group)

    return deduped
