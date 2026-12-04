BEGIN;

CREATE TABLE review_thematic_material (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    domain text NOT NULL
);

CREATE TABLE review_thematic_revision (
    material_id integer NOT NULL REFERENCES review_thematic_material,
    revision integer NOT NULL CHECK (revision > 0),
    status text NOT NULL CHECK (status IN ('draft', 'approved')),
    content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
    actor_id uuid REFERENCES learner_account,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (material_id, revision),
    CHECK (status <> 'approved' OR actor_id IS NOT NULL)
);

COMMIT;
