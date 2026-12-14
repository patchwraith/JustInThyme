-- Psycopg runs this file in one transaction at application startup.
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The unique (user_id, id) pairs let foreign keys enforce common ownership.
CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users (id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, id)
);

-- Each row is a separate batch, even when the same user buys the same food twice.
CREATE TABLE IF NOT EXISTS pantry_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id),
    name TEXT NOT NULL CHECK (name ~ '[^[:space:]]'),
    quantity NUMERIC NOT NULL CHECK (quantity > 0 AND quantity < 'Infinity'::numeric),
    unit TEXT NOT NULL CHECK (unit ~ '[^[:space:]]'),
    expiry_date DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, id)
);

CREATE INDEX IF NOT EXISTS pantry_expiry_by_user
    ON pantry_items (user_id, expiry_date) WHERE expiry_date IS NOT NULL;

-- Keep the source and purchase date only for estimates the user confirms.
CREATE TABLE IF NOT EXISTS pantry_estimates (
    item_id BIGINT PRIMARY KEY REFERENCES pantry_items (id) ON DELETE CASCADE,
    details JSONB NOT NULL CHECK (jsonb_typeof(details) = 'object')
);

CREATE SCHEMA IF NOT EXISTS workflow;

CREATE OR REPLACE FUNCTION set_pantry_item_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER pantry_item_updated_at
    BEFORE UPDATE ON pantry_items
    FOR EACH ROW EXECUTE FUNCTION set_pantry_item_updated_at();

-- All alternative recipes from one model response share a generation_id.
CREATE TABLE IF NOT EXISTS recipes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id UUID NOT NULL,
    session_id UUID NOT NULL,
    generation_id UUID NOT NULL,
    title TEXT NOT NULL CHECK (title ~ '[^[:space:]]'),
    description TEXT NOT NULL CHECK (description ~ '[^[:space:]]'),
    servings INTEGER NOT NULL CHECK (servings > 0),
    preparation_time_minutes INTEGER NOT NULL CHECK (preparation_time_minutes >= 0),
    cooking_time_minutes INTEGER NOT NULL CHECK (cooking_time_minutes >= 0),
    instructions TEXT[] NOT NULL CHECK (cardinality(instructions) > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, session_id) REFERENCES sessions (user_id, id),
    UNIQUE (user_id, id)
);

CREATE INDEX IF NOT EXISTS recipe_history_by_user ON recipes (user_id, created_at DESC);

-- Keep the original ingredient details when the pantry batch changes or is deleted.
CREATE TABLE IF NOT EXISTS recipe_ingredients (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recipe_id BIGINT NOT NULL,
    pantry_item_id BIGINT,
    user_id UUID NOT NULL,
    name TEXT NOT NULL CHECK (name ~ '[^[:space:]]'),
    quantity NUMERIC NOT NULL CHECK (quantity > 0 AND quantity < 'Infinity'::numeric),
    unit TEXT NOT NULL CHECK (unit ~ '[^[:space:]]'),
    UNIQUE (recipe_id, pantry_item_id),
    FOREIGN KEY (user_id, recipe_id) REFERENCES recipes (user_id, id) ON DELETE CASCADE,
    FOREIGN KEY (user_id, pantry_item_id) REFERENCES pantry_items (user_id, id)
        ON DELETE SET NULL (pantry_item_id)
);

-- Old snapshots can also have a null batch ID when a user deletes an ingredient.
ALTER TABLE recipe_ingredients ADD COLUMN IF NOT EXISTS is_staple BOOLEAN NOT NULL DEFAULT FALSE;
