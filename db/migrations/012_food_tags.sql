-- Per-food facts for the gut score and absorption, stored WITH the food so a
-- food added from the app (deployed or local) can be tagged without a code
-- change. Scoring rules stay in config/*.json.
--
-- tags keys: plants (list of plant names), group (legumes / vegetables /
-- fruits / nuts_seeds / grains), tags (legume / whole_grain / polyphenol),
-- serving_g, fermented_servings_per_100g, absorption_group, reviewed.
-- {} means "not tagged yet"; reviewed=true means someone checked it, even
-- when nothing else applies (milk, oil, water).
alter table public.foods add column if not exists tags jsonb not null default '{}'::jsonb;
comment on column public.foods.tags is 'Per-food facts used by the gut score and absorption: plants (list), group, tags (legume / whole_grain / polyphenol), serving_g, fermented_servings_per_100g, absorption_group. Empty object = not tagged yet.';
