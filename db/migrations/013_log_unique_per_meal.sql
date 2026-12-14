-- A food can now appear once per day PER MEAL (or once on its own), not once
-- per day overall. The old UNIQUE (date, food_id) blocked logging a meal such
-- as butter garlic bread on a day its bread, butter or garlic was already
-- logged separately: "duplicate key value violates unique constraint".
alter table public.daily_logs drop constraint if exists unique_food_per_day;
create unique index if not exists daily_logs_date_food_recipe_key
    on public.daily_logs (date, food_id, recipe_id) nulls not distinct;
