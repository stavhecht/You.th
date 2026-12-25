-- Personal Configuration: the onboarding quiz's taxonomy, and what each reader picked.
--
-- 0002 is taken by the serverless branch (`0002_throttle_state.sql`); the runner
-- tracks files by name, so the gap is harmless in either merge order.
--
-- The quiz is drawn from `taxonomy_items`: a label, a picture, an order or an
-- on/off switch changes here, with no frontend release. Items are switched off
-- (`is_active`), never deleted: readers' selections point at them.
--
-- `metadata` holds what the feed matches an article with, and is never shown:
--   match     a `websearch_to_tsquery` string, checked against the title,
--             product, ingredients, claims and summary (weights A and B of
--             `articles.search_document`), not the body, where every article
--             mentions sleep or stress in passing.
--             Postgres compares word stems, so a bare "aging" also matches
--             "adults aged 50" and "cycling" matches "menstrual cycle": use a
--             phrase for any word like that.
--   subjects  editorial categories (`articles.subject`) that also count.
-- It orders the feed only. It says nothing about an article's evidence.
--
-- Steps 1-3 depend on each other: subtopics belong to one topic (`parent_id`),
-- and goals are offered by the topics and subtopics they are linked to
-- (`goal_taxonomy_map`). Trends stand alone, so nothing links them to a topic.
--
-- The seed is ON CONFLICT DO NOTHING throughout: running it again adds what is
-- missing and never reverts a label, picture or switch someone has changed.

BEGIN;

CREATE TYPE taxonomy_type AS ENUM ('topic', 'subtopic', 'goal', 'trend');
CREATE TYPE selection_source AS ENUM ('onboarding', 'explicit_edit', 'implicit_behavior');

CREATE TABLE taxonomy_items (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug        TEXT NOT NULL,
    type        taxonomy_type NOT NULL,
    label       TEXT NOT NULL,
    parent_id   UUID,
    -- The option's picture, from the media store; NULL draws the option without one.
    image       TEXT CHECK (image ~ '^/api/media/[0-9a-f]{2}/[0-9a-f]{62}\.(png|jpg|gif|webp)$'),
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- With the composite key below: a subtopic's parent is always a topic.
    parent_type taxonomy_type GENERATED ALWAYS AS (
        CASE WHEN type = 'subtopic' THEN 'topic'::taxonomy_type END
    ) STORED,

    UNIQUE (type, slug),
    UNIQUE (id, type),
    FOREIGN KEY (parent_id, parent_type) REFERENCES taxonomy_items (id, type),
    CONSTRAINT taxonomy_items_only_subtopics_have_a_parent
        CHECK ((type = 'subtopic') = (parent_id IS NOT NULL))
);

CREATE INDEX taxonomy_items_parent_idx ON taxonomy_items (parent_id);

CREATE TRIGGER taxonomy_items_touch_updated_at
    BEFORE UPDATE ON taxonomy_items
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- Which goals step 3 offers. A link to a topic offers the goal; a link to a
-- subtopic moves it up the list for a reader who picked that subtopic.
CREATE TABLE goal_taxonomy_map (
    goal_id  UUID NOT NULL REFERENCES taxonomy_items (id) ON DELETE CASCADE,
    item_id  UUID NOT NULL REFERENCES taxonomy_items (id) ON DELETE CASCADE,
    PRIMARY KEY (goal_id, item_id)
);

CREATE INDEX goal_taxonomy_map_item_idx ON goal_taxonomy_map (item_id);

-- `readers`, not `users`: that table is the reviewer roster (0001).
CREATE TABLE reader_taxonomy_selections (
    reader_id   UUID NOT NULL REFERENCES readers (id) ON DELETE CASCADE,
    item_id     UUID NOT NULL REFERENCES taxonomy_items (id),
    -- Multiplies the per-type weight in config.py, so changing a setting
    -- reaches selections already made.
    weight      DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (weight >= 0),
    source      selection_source NOT NULL,
    -- When this was picked. A trend's lift fades from here, so saving the same
    -- choice again must leave it alone; hence no touch_updated_at trigger.
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (reader_id, item_id)
);

CREATE INDEX reader_taxonomy_selections_item_idx ON reader_taxonomy_selections (item_id);

-- onboarding_version: the last quiz version this reader finished or skipped.
-- NULL means never asked. onboarding_completed_at is set only by finishing it.
ALTER TABLE readers
    ADD COLUMN onboarding_version      INTEGER,
    ADD COLUMN onboarding_completed_at TIMESTAMPTZ,
    ADD CONSTRAINT readers_onboarding_completed_has_version
        CHECK (onboarding_completed_at IS NULL OR onboarding_version IS NOT NULL);

-- Accounts from before the quiz are not interrupted by it. They did not
-- complete it either, so the completion date stays NULL.
UPDATE readers SET onboarding_version = 1;

-- ---------------------------------------------------------------------------
-- Seed
-- ---------------------------------------------------------------------------

INSERT INTO taxonomy_items (type, slug, label, sort_order, metadata)
SELECT 'topic', slug, label, sort_order,
       jsonb_strip_nulls(jsonb_build_object('match', match, 'subjects', to_jsonb(subjects)))
FROM (VALUES
    (10,  'nutrition',       'Nutrition',           ARRAY['nutrition'],
        'nutrition or diet or dietary or protein or fasting or fiber or food or eating'),
    (20,  'supplements',     'Dietary supplements', ARRAY['supplements'],
        'supplement or supplementation or vitamin or creatine or magnesium or collagen or ashwagandha or iron or zinc or electrolytes or "omega 3"'),
    (30,  'gut_health',      'Gut health',          NULL,
        'gut or microbiome or gastrointestinal or digestion or digestive or bloating or probiotic or prebiotic'),
    (40,  'fitness',         'Fitness & workouts',  ARRAY['fitness'],
        '"physical fitness" or "fitness training" or exercise or workout or gym or "strength training" or "resistance training" or marathon or jogging or pilates or "muscle strength" or "muscle mass"'),
    (50,  'recovery',        'Recovery',            NULL,
        '"muscle recovery" or "muscle soreness" or "exercise recovery" or "recovery routine" or "stretching exercises" or "static stretching" or "foam rolling" or "range of motion" or "cold water immersion" or sauna'),
    (60,  'skincare',        'Skincare',            NULL,
        'skin or skincare or acne or retinol or sunscreen or wrinkles or pigmentation or moisturizer or dermatology'),
    (70,  'body_treatments', 'Body treatments',     NULL,
        'sauna or massage or "ice bath" or "cold water immersion" or "cold plunge" or "lymphatic drainage" or "red light therapy" or photobiomodulation or cryotherapy'),
    (80,  'sleep',           'Sleep',               NULL,
        'sleep or insomnia or circadian or melatonin'),
    (90,  'stress',          'Stress',              NULL,
        'stress -"oxidative stress" or cortisol or burnout or breathwork or meditation'),
    (100, 'mental_health',   'Mental health',       NULL,
        '"mental health" or anxiety or depression or mood or mindfulness or "cognitive function" or "cognitive performance"'),
    (110, 'longevity',       'Longevity',           ARRAY['preventive_health'],
        'longevity or "healthy aging" or "healthy ageing" or "biological age" or lifespan or healthspan or biomarker or "VO2 max" or "blood pressure" or "bone density" or osteoporosis'),
    (120, 'hormones',        'Hormones',            NULL,
        'hormone or hormonal or thyroid or testosterone or menopause or perimenopause or menstrual or estrogen or cortisol'),
    (130, 'metabolism',      'Metabolism',          NULL,
        '"metabolic health" or "metabolic syndrome" or "metabolic rate" or "muscle metabolism" or insulin or "blood glucose" or "blood sugar" or "weight loss" or "body weight" or "body fat"')
) AS seed (sort_order, slug, label, subjects, match)
ON CONFLICT (type, slug) DO NOTHING;

INSERT INTO taxonomy_items (type, slug, label, parent_id, sort_order, metadata)
SELECT 'subtopic', seed.slug, seed.label, topic.id, seed.sort_order,
       jsonb_build_object('match', seed.match)
FROM (VALUES
    ('nutrition', 10, 'protein_muscle',        'Protein & muscle building', 'protein or "muscle mass" or "muscle growth" or hypertrophy'),
    ('nutrition', 20, 'reducing_inflammation', 'Reducing inflammation',     'inflammation or inflammatory or antioxidant'),
    ('nutrition', 30, 'intermittent_fasting',  'Intermittent fasting',      'fasting or "time restricted eating"'),
    ('nutrition', 40, 'blood_sugar_balance',   'Blood sugar balance',       '"blood sugar" or "blood glucose" or glycemic'),

    ('supplements', 10, 'daily_essentials',         'Daily essentials & multivitamins',    'multivitamin or vitamin or "omega 3" or iron or zinc or calcium'),
    ('supplements', 20, 'workout_supplements',      'Performance & workout supplements',   'creatine or caffeine or "beta alanine" or "pre workout" or "whey protein" or citrulline'),
    ('supplements', 30, 'cognitive_support',        'Cognitive support & nootropics',      'nootropic or "lion''s mane" or theanine or bacopa or ginkgo'),
    ('supplements', 40, 'sleep_aids',               'Sleep & relaxation aids',             'melatonin or valerian or glycine or "magnesium sleep" or theanine or ashwagandha'),
    ('supplements', 50, 'personalized_supplements', 'Personalized supplement stacks',      '"supplement stack" or "personalized supplements" or "personalized nutrition"'),

    ('gut_health', 10, 'microbiome_balance',   'Microbiome balance',          'microbiome or microbiota or "gut bacteria"'),
    ('gut_health', 20, 'bloating_digestion',   'Bloating & digestion relief', 'bloating or digestion or constipation or "irritable bowel"'),
    ('gut_health', 30, 'probiotics_prebiotics','Probiotics & prebiotics',     'probiotic or prebiotic or oligosaccharides or inulin or "dietary fiber" or kefir or kombucha'),
    ('gut_health', 40, 'gut_brain',            'Gut-brain connection',        '"gut brain" or psychobiotic'),
    ('gut_health', 50, 'food_sensitivities',   'Food sensitivities',          '"food sensitivity" or "food intolerance" or gluten or lactose or FODMAP'),

    ('fitness', 10, 'strength_training', 'Strength training',   '"strength training" or "resistance training" or "muscle strength" or weightlifting'),
    ('fitness', 20, 'endurance_running', 'Endurance & running', 'endurance or marathon or jogging or runners or cyclists or "zone 2" or cardio'),
    ('fitness', 30, 'pilates_mobility',  'Pilates & mobility',  'pilates or mobility or flexibility or yoga or "range of motion"'),
    ('fitness', 40, 'injury_prevention', 'Injury prevention',   '"injury prevention" or "injury risk" or "prevents injury" or "sports injury"'),

    ('recovery', 10, 'muscle_soreness',      'Muscle soreness & repair',      '"muscle soreness" or DOMS or "muscle damage" or "muscle recovery"'),
    ('recovery', 20, 'stretching_mobility',  'Stretching & mobility',         '"stretching exercises" or "static stretching" or "foam rolling" or flexibility or "range of motion"'),
    ('recovery', 30, 'active_recovery',      'Active recovery routines',      '"active recovery" or "recovery routine" or "cool down"'),
    ('recovery', 40, 'contrast_therapy',     'Contrast therapy (hot/cold)',   '"contrast therapy" or "contrast water" or "cold water immersion" or "ice bath" or sauna'),
    ('recovery', 50, 'nervous_system_reset', 'Nervous system reset',          '"nervous system" or "vagus nerve" or "heart rate variability"'),

    ('skincare', 10, 'active_ingredients', 'Active ingredients',  'retinol or retinoid or niacinamide or "vitamin C serum" or "hyaluronic acid" or "salicylic acid" or "copper peptides"'),
    ('skincare', 20, 'anti_aging',         'Anti-aging',          'wrinkles or "skin aging" or "skin ageing" or "skin elasticity" or "anti aging"'),
    ('skincare', 30, 'skin_barrier',       'Skin barrier',        '"skin barrier" or ceramide or moisturizer or "skin hydration"'),
    ('skincare', 40, 'sun_protection',     'Sun protection',      'sunscreen or SPF or "sun protection" or "UV radiation"'),
    ('skincare', 50, 'pigmentation_acne',  'Pigmentation & acne', 'acne or pigmentation or hyperpigmentation or melasma'),

    ('body_treatments', 10, 'hot_cold_therapy',          'Hot & cold therapy (sauna/ice baths)', 'sauna or "ice bath" or "cold water immersion" or "cold plunge" or "cold shower" or cryotherapy'),
    ('body_treatments', 20, 'lymphatic_drainage',        'Lymphatic drainage',                   'lymphatic'),
    ('body_treatments', 30, 'sports_massage',            'Sports & deep tissue massage',         'massage or "foam rolling" or "percussive therapy"'),
    ('body_treatments', 40, 'red_light_therapy',         'Red light therapy',                    '"red light" or photobiomodulation'),
    ('body_treatments', 50, 'aesthetic_body_treatments', 'Aesthetic body treatments',            'cellulite or "body contouring" or cryolipolysis or "skin tightening"'),

    ('sleep', 10, 'falling_asleep',    'Falling asleep faster',           '"falling asleep" or "sleep onset" or "sleep latency" or insomnia or melatonin'),
    ('sleep', 20, 'deep_sleep',        'Staying asleep & deep sleep',     '"deep sleep" or "sleep quality" or "slow wave sleep" or "sleep apnea" or awakenings'),
    ('sleep', 30, 'circadian_rhythm',  'Circadian rhythm optimization',   'circadian or chronotype or "jet lag" or "morning light"'),
    ('sleep', 40, 'wind_down',         'Evening wind-down routines',      '"bedtime routine" or "wind down" or "blue light" or "sleep hygiene"'),
    ('sleep', 50, 'sleep_environment', 'Sleep environment & tracking',    '"sleep tracker" or "sleep tracking" or "smart ring" or "bedroom temperature" or "weighted blanket" or "white noise"'),

    ('stress', 10, 'nervous_system_regulation', 'Nervous system regulation', '"nervous system" or "vagus nerve" or vagal or "heart rate variability"'),
    ('stress', 20, 'cortisol_management',       'Cortisol management',       'cortisol'),
    ('stress', 30, 'breathwork_meditation',     'Breathwork & meditation',   'breathwork or "breathing exercises" or "slow breathing" or "deep breathing" or meditation'),
    ('stress', 40, 'burnout_prevention',        'Burnout prevention',        'burnout or "emotional exhaustion"'),
    ('stress', 50, 'stress_resilience',         'Daily stress resilience',   '"reduces stress" or "stress resilience" or "perceived stress" or "stress management"'),

    ('mental_health', 10, 'focus_clarity',          'Focus & cognitive clarity',    '"mental focus" or "improves focus" or attention or "brain fog" or "cognitive function" or "cognitive performance"'),
    ('mental_health', 20, 'mood_balance',           'Mood & emotional balance',     'mood or depression or "emotional balance"'),
    ('mental_health', 30, 'anxiety_management',     'Anxiety management',           'anxiety'),
    ('mental_health', 40, 'mindfulness_journaling', 'Mindfulness & journaling',     'mindfulness or journaling or gratitude'),
    ('mental_health', 50, 'mental_energy',          'Mental energy & motivation',   '"mental energy" or "mental fatigue" or motivation'),

    ('longevity', 10, 'cellular_health',       'Cellular health & healthy aging',      '"cellular health" or "cellular aging" or mitochondria or NAD or autophagy or "healthy aging" or "oxidative stress"'),
    ('longevity', 20, 'preventive_biomarkers', 'Preventive biomarkers & bloodwork',    'biomarker or "blood test" or cholesterol or "bone density" or osteoporosis'),
    ('longevity', 30, 'cardiovascular_vo2',    'Cardiovascular & VO2 max health',      'cardiovascular or "VO2 max" or "heart health" or "blood pressure"'),
    ('longevity', 40, 'cognitive_longevity',   'Cognitive longevity',                  'dementia or "cognitive decline" or alzheimer or "brain aging" or "memory loss" or "improves memory"'),
    ('longevity', 50, 'habit_optimization',    'Daily habit optimization',             'habit or "daily steps" or "daily routine" or sedentary'),

    ('hormones', 10, 'energy_thyroid',      'Energy & thyroid balance',          'thyroid or iodine or hypothyroidism'),
    ('hormones', 20, 'womens_health',       'Cycle syncing & women''s health',   '"menstrual cycle" or "cycle syncing" or "women''s health" or PMS or PCOS'),
    ('hormones', 30, 'testosterone',        'Testosterone & vitality',           'testosterone or libido'),
    ('hormones', 40, 'menopause_support',   'Perimenopause & menopause support', 'menopause or perimenopause or postmenopausal or "hot flashes"'),
    ('hormones', 50, 'cortisol_hormones',   'Stress & cortisol hormones',        'cortisol or adrenal'),

    ('metabolism', 10, 'metabolic_flexibility', 'Metabolic flexibility',             '"metabolic flexibility" or "metabolic health" or "metabolic syndrome" or ketosis'),
    ('metabolism', 20, 'insulin_sensitivity',   'Blood sugar & insulin sensitivity', 'insulin or "blood sugar" or "blood glucose" or glycemic'),
    ('metabolism', 30, 'weight_management',     'Sustainable weight management',     '"weight loss" or "weight management" or "body weight" or "body fat" or "body composition" or obesity'),
    ('metabolism', 40, 'energy_fat_oxidation',  'Energy levels & fat oxidation',     '"fat oxidation" or "energy levels" or "energy expenditure"'),
    ('metabolism', 50, 'metabolic_rate',        'Metabolic rate optimization',       '"metabolic rate" or thermogenesis or "brown fat"')
) AS seed (topic_slug, sort_order, slug, label, match)
JOIN taxonomy_items topic ON topic.type = 'topic' AND topic.slug = seed.topic_slug
ON CONFLICT (type, slug) DO NOTHING;

-- A goal's words are compared with an article's claims only, and only lift an
-- article that already matches a topic or trend.
INSERT INTO taxonomy_items (type, slug, label, sort_order, metadata)
SELECT 'goal', slug, label, sort_order, jsonb_build_object('match', match)
FROM (VALUES
    (10, 'energy_focus',               'More daily energy and focus',                      'energy or fatigue or "improves focus" or attention or "cognitive function" or "cognitive performance" or alertness'),
    (20, 'physical_performance',       'Improved physical performance and faster recovery','strength or endurance or "athletic performance" or "physical performance" or "exercise performance" or recovery or "muscle mass" or "physical fitness"'),
    (30, 'skin_body_appearance',       'Improved skin and body appearance',                'skin or wrinkles or acne or "body composition" or "body fat" or cellulite'),
    (40, 'better_sleep',               'Deeper, more uninterrupted sleep',                 'sleep or insomnia'),
    (50, 'less_strain_pain',           'Reducing physical strain, tension, and pain',      'pain or soreness or "muscle tension" or stiffness or "range of motion" or injury'),
    (60, 'hormonal_metabolic_balance', 'Hormonal and metabolic balance',                   'hormone or cortisol or insulin or "blood glucose" or "blood sugar" or metabolic or "body weight" or testosterone or thyroid'),
    (70, 'long_term_health',           'Prevention and maintaining long-term health',      'prevents or "reduces risk" or "lowers risk" or "blood pressure" or "bone density" or "healthy aging" or cardiovascular or mortality')
) AS seed (sort_order, slug, label, match)
ON CONFLICT (type, slug) DO NOTHING;

INSERT INTO taxonomy_items (type, slug, label, sort_order, metadata)
SELECT 'trend', slug, label, sort_order, jsonb_build_object('match', match)
FROM (VALUES
    (10, 'collagen',                'Collagen',                                      'collagen'),
    (20, 'creatine',                'Creatine',                                      'creatine'),
    (30, 'magnesium_electrolytes',  'Magnesium & electrolytes',                      'magnesium or electrolytes'),
    (40, 'retinol_peptides',        'Retinol & peptides',                            'retinol or retinoid or "copper peptides" or "skin peptides"'),
    (50, 'ice_baths_sauna',         'Ice baths & sauna',                             'sauna or "ice bath" or "cold water immersion" or "cold plunge" or "cold shower"'),
    (60, 'lymphatic_fascia',        'Lymphatic drainage & fascia treatments',        'lymphatic or fascia or myofascial or "foam rolling"'),
    (70, 'probiotics_microbiome',   'Probiotics & microbiome health',                'probiotic or prebiotic or microbiome or microbiota'),
    (80, 'trackers_body_metrics',   'Trackers & body metrics (HRV, sleep, glucose)', 'tracker or wearable or "smart ring" or "smart watch" or "heart rate variability" or "glucose monitor"')
) AS seed (sort_order, slug, label, match)
ON CONFLICT (type, slug) DO NOTHING;

INSERT INTO goal_taxonomy_map (goal_id, item_id)
SELECT goal.id, item.id
FROM (VALUES
    ('energy_focus', 'topic', ARRAY['nutrition', 'supplements', 'sleep', 'stress', 'mental_health',
                                    'longevity', 'hormones', 'metabolism']),
    ('energy_focus', 'subtopic', ARRAY['blood_sugar_balance', 'cognitive_support', 'circadian_rhythm',
                                       'burnout_prevention', 'focus_clarity', 'mental_energy',
                                       'cognitive_longevity', 'energy_thyroid', 'energy_fat_oxidation']),
    ('physical_performance', 'topic', ARRAY['nutrition', 'supplements', 'fitness', 'recovery',
                                            'body_treatments']),
    ('physical_performance', 'subtopic', ARRAY['protein_muscle', 'workout_supplements',
                                               'strength_training', 'endurance_running',
                                               'muscle_soreness', 'active_recovery',
                                               'contrast_therapy', 'hot_cold_therapy',
                                               'sports_massage']),
    ('skin_body_appearance', 'topic', ARRAY['fitness', 'skincare', 'body_treatments', 'metabolism']),
    ('skin_body_appearance', 'subtopic', ARRAY['active_ingredients', 'anti_aging', 'skin_barrier',
                                               'sun_protection', 'pigmentation_acne',
                                               'lymphatic_drainage', 'red_light_therapy',
                                               'aesthetic_body_treatments', 'weight_management']),
    ('better_sleep', 'topic', ARRAY['supplements', 'recovery', 'sleep', 'stress', 'mental_health']),
    ('better_sleep', 'subtopic', ARRAY['sleep_aids', 'nervous_system_reset', 'falling_asleep',
                                       'deep_sleep', 'circadian_rhythm', 'wind_down',
                                       'sleep_environment', 'breathwork_meditation',
                                       'anxiety_management']),
    ('less_strain_pain', 'topic', ARRAY['fitness', 'recovery', 'body_treatments', 'stress']),
    ('less_strain_pain', 'subtopic', ARRAY['pilates_mobility', 'injury_prevention', 'muscle_soreness',
                                           'stretching_mobility', 'nervous_system_reset',
                                           'sports_massage', 'nervous_system_regulation']),
    ('hormonal_metabolic_balance', 'topic', ARRAY['nutrition', 'gut_health', 'stress', 'hormones',
                                                  'metabolism']),
    ('hormonal_metabolic_balance', 'subtopic', ARRAY['intermittent_fasting', 'blood_sugar_balance',
                                                     'cortisol_management', 'energy_thyroid',
                                                     'womens_health', 'testosterone',
                                                     'menopause_support', 'cortisol_hormones',
                                                     'metabolic_flexibility', 'insulin_sensitivity',
                                                     'metabolic_rate']),
    -- Offered with every topic, so step 3 never has fewer than two goals.
    ('long_term_health', 'topic', ARRAY['nutrition', 'supplements', 'gut_health', 'fitness', 'recovery',
                                        'skincare', 'body_treatments', 'sleep', 'stress',
                                        'mental_health', 'longevity', 'hormones', 'metabolism']),
    ('long_term_health', 'subtopic', ARRAY['reducing_inflammation', 'daily_essentials',
                                           'sun_protection', 'cellular_health',
                                           'preventive_biomarkers', 'cardiovascular_vo2',
                                           'cognitive_longevity', 'habit_optimization'])
) AS seed (goal_slug, item_type, item_slugs)
JOIN taxonomy_items goal ON goal.type = 'goal' AND goal.slug = seed.goal_slug
JOIN taxonomy_items item ON item.type = seed.item_type::taxonomy_type AND item.slug = ANY (seed.item_slugs)
ON CONFLICT DO NOTHING;

-- The subjects readers picked on the old sign-up form become areas, where one means
-- the same thing. Nothing reads readers.interests any more; it stays until a later
-- migration drops it, so code from before this one still runs on this database.
INSERT INTO reader_taxonomy_selections (reader_id, item_id, source)
SELECT reader.id, topic.id, 'explicit_edit'
FROM (VALUES
    ('nutrition',         'nutrition'),
    ('supplements',       'supplements'),
    ('fitness',           'fitness'),
    ('sleep_recovery',    'sleep'),
    ('preventive_health', 'longevity')
) AS old (subject, topic_slug)
JOIN readers reader ON old.subject::subject = ANY (reader.interests)
JOIN taxonomy_items topic ON topic.type = 'topic' AND topic.slug = old.topic_slug
ON CONFLICT DO NOTHING;

COMMIT;
