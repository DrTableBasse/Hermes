-- Hermes v2 — Database Schema
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ─── Core user table ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_voice_data (
    user_id       BIGINT PRIMARY KEY,
    username      VARCHAR(255) NOT NULL,
    nickname      VARCHAR(255),
    discord_avatar VARCHAR(500),
    total_time    INTEGER DEFAULT 0,
    is_member     BOOLEAN NOT NULL DEFAULT TRUE,
    last_seen     TIMESTAMPTZ,
    created_at    TIMESTAMPTZ DEFAULT NOW(),
    updated_at    TIMESTAMPTZ DEFAULT NOW(),
    left_at       TIMESTAMPTZ,  -- départ du serveur (NULL : présent ou inconnu), point de départ de la purge RGPD
    purged_at     TIMESTAMPTZ   -- étape 1 de la purge faite
);

CREATE INDEX IF NOT EXISTS idx_user_voice_username   ON user_voice_data(username);
CREATE INDEX IF NOT EXISTS idx_user_voice_total_time ON user_voice_data(total_time DESC);

-- ─── Warnings ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS warn (
    id           SERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    reason       TEXT NOT NULL,
    create_time  BIGINT NOT NULL,
    moderator_id BIGINT
);

CREATE INDEX IF NOT EXISTS idx_warn_user_id ON warn(user_id);

-- ─── Message stats ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_message_stats (
    user_id       BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    channel_id    BIGINT NOT NULL,
    message_count INTEGER DEFAULT 1,
    created_at    TIMESTAMPTZ DEFAULT NOW(),
    updated_at    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, channel_id)
);

CREATE INDEX IF NOT EXISTS idx_msg_stats_user ON user_message_stats(user_id);

-- ─── Command enable/disable ───────────────────────────────────
CREATE TABLE IF NOT EXISTS command_status (
    id               SERIAL PRIMARY KEY,
    command_name     VARCHAR(100) NOT NULL,
    guild_id         BIGINT,
    is_enabled       BOOLEAN DEFAULT TRUE,
    disabled_by_name VARCHAR(255),
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(command_name, guild_id)
);

CREATE INDEX IF NOT EXISTS idx_command_status_name_guild ON command_status(command_name, guild_id);

-- ─── OAuth2 sessions ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_sessions (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    access_token  TEXT NOT NULL,
    refresh_token TEXT,
    expires_at    TIMESTAMPTZ NOT NULL,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);

-- ─── Articles ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS articles (
    id              SERIAL PRIMARY KEY,
    author_id       BIGINT REFERENCES user_voice_data(user_id) ON DELETE SET NULL,
    title           VARCHAR(500) NOT NULL,
    slug            VARCHAR(500) UNIQUE NOT NULL,
    content         TEXT NOT NULL,
    cover_image_url TEXT,
    published       BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_articles_slug      ON articles(slug);
CREATE INDEX IF NOT EXISTS idx_articles_author    ON articles(author_id);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published, created_at DESC);

-- ─── Tags ─────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS tags (
    id    SERIAL PRIMARY KEY,
    name  VARCHAR(100) UNIQUE NOT NULL,
    slug  VARCHAR(100) UNIQUE NOT NULL,
    color VARCHAR(7) DEFAULT '#3b82f6'
);

CREATE TABLE IF NOT EXISTS article_tags (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (article_id, tag_id)
);

-- ─── Media uploads ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS media (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    uploaded_by   BIGINT REFERENCES user_voice_data(user_id) ON DELETE SET NULL,
    filename      TEXT NOT NULL,
    original_name TEXT NOT NULL,
    url           TEXT NOT NULL,
    size          INTEGER,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Achievements ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS achievements (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(255) NOT NULL,
    description     TEXT,
    icon            VARCHAR(10),
    condition_type  VARCHAR(50) NOT NULL,   -- 'messages' | 'voice_hours' | 'warn_free'
    condition_value INTEGER NOT NULL,
    points          INTEGER DEFAULT 10
);

CREATE TABLE IF NOT EXISTS user_achievements (
    user_id        BIGINT  NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    achievement_id INTEGER NOT NULL REFERENCES achievements(id) ON DELETE CASCADE,
    unlocked_at    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, achievement_id)
);

-- ─── Default achievements ─────────────────────────────────────
INSERT INTO achievements (name, description, icon, condition_type, condition_value, points) VALUES
    ('Premier message',   'Envoyer votre premier message',       '✉️', 'messages',    1,     10),
    ('Bavard',            'Envoyer 100 messages',                '💬', 'messages',    100,   25),
    ('Moulin à paroles',  'Envoyer 1 000 messages',              '🗣️', 'messages',    1000,  50),
    ('Légende du chat',   'Envoyer 10 000 messages',             '👑', 'messages',    10000, 100),
    ('Vocal débutant',    'Passer 1 heure en vocal',             '🎤', 'voice_hours', 1,     10),
    ('Vocal régulier',    'Passer 10 heures en vocal',           '🎙️', 'voice_hours', 10,    25),
    ('Vocal assidu',      'Passer 100 heures en vocal',          '📻', 'voice_hours', 100,   50),
    ('Voix du serveur',   'Passer 500 heures en vocal',          '🏆', 'voice_hours', 500,   100),
    ('Sans reproche',     'N''avoir aucun avertissement actif',  '✅', 'warn_free',   0,     20)
ON CONFLICT DO NOTHING;

-- ─── Extensions user_voice_data ──────────────────────────────
-- NOTE: nickname already exists in the base table above
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS longest_session_minutes INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS total_voice_sessions INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS unique_voice_channels_count INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS voice_night_minutes INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS voice_morning_minutes INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS consecutive_voice_days INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS max_streak_days INTEGER DEFAULT 0;
ALTER TABLE user_voice_data ADD COLUMN IF NOT EXISTS last_voice_date DATE;

-- ─── XP et niveaux ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_xp (
    user_id       BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    total_xp      INTEGER DEFAULT 0,
    current_level INTEGER DEFAULT 1,
    weekly_xp     INTEGER DEFAULT 0,
    monthly_xp    INTEGER DEFAULT 0,
    week_start    DATE DEFAULT CURRENT_DATE,
    month_start   DATE DEFAULT DATE_TRUNC('month', CURRENT_DATE)::DATE,
    updated_at    TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_user_xp_level  ON user_xp(current_level DESC);
CREATE INDEX IF NOT EXISTS idx_user_xp_weekly ON user_xp(weekly_xp DESC);
CREATE INDEX IF NOT EXISTS idx_user_xp_total  ON user_xp(total_xp DESC);  -- migration 066

-- ─── Streaks vocaux ───────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_streaks (
    user_id          BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    current_streak   INTEGER DEFAULT 0,
    max_streak       INTEGER DEFAULT 0,
    last_active_date DATE,
    streak_type      VARCHAR(20) DEFAULT 'voice',
    xp_multiplier    NUMERIC(3,2) DEFAULT 1.00,
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Streaks messages ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_message_streaks (
    user_id           BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    current_streak    INTEGER DEFAULT 0,
    max_streak        INTEGER DEFAULT 0,
    last_message_date DATE,
    messages_today    INTEGER DEFAULT 0,
    updated_at        TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Weekly Quests ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS weekly_quests (
    id           SERIAL PRIMARY KEY,
    title        VARCHAR(255) NOT NULL,
    description  TEXT,
    quest_type   VARCHAR(50) NOT NULL,  -- 'messages' | 'voice_minutes' | 'bumps' | 'articles'
    target_value INTEGER NOT NULL,
    xp_reward    INTEGER DEFAULT 50,
    icon         VARCHAR(10) DEFAULT '📋',
    week_start   DATE NOT NULL,
    week_end     DATE NOT NULL,
    is_active    BOOLEAN DEFAULT TRUE,
    created_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_weekly_quests_active ON weekly_quests(is_active, week_start);

CREATE TABLE IF NOT EXISTS user_quest_progress (
    user_id        BIGINT   NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    quest_id       INTEGER  NOT NULL REFERENCES weekly_quests(id) ON DELETE CASCADE,
    progress_value INTEGER DEFAULT 0,
    completed      BOOLEAN DEFAULT FALSE,
    completed_at   TIMESTAMPTZ,
    xp_claimed     BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (user_id, quest_id)
);
CREATE INDEX IF NOT EXISTS idx_quest_progress_user ON user_quest_progress(user_id);

-- ─── Notifications ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_notifications (
    id          SERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    type        VARCHAR(50) NOT NULL,  -- 'achievement' | 'level_up' | 'quest_complete' | 'endorsement' | 'article_comment'
    title       VARCHAR(255) NOT NULL,
    description TEXT,
    related_id  INTEGER,
    read        BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON user_notifications(user_id, read);
CREATE INDEX IF NOT EXISTS idx_notifications_created     ON user_notifications(created_at DESC);

-- ─── Endorsements ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS endorsements (
    id           SERIAL PRIMARY KEY,
    from_user_id BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    to_user_id   BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    category     VARCHAR(20) NOT NULL CHECK (category IN ('helpful','funny','creative','inclusive')),
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(from_user_id, to_user_id, category)
);
CREATE INDEX IF NOT EXISTS idx_endorsements_to   ON endorsements(to_user_id);
CREATE INDEX IF NOT EXISTS idx_endorsements_from ON endorsements(from_user_id);

CREATE TABLE IF NOT EXISTS user_reputation (
    user_id         BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    helpful_count   INTEGER DEFAULT 0,
    funny_count     INTEGER DEFAULT 0,
    creative_count  INTEGER DEFAULT 0,
    inclusive_count INTEGER DEFAULT 0,
    total_count     INTEGER GENERATED ALWAYS AS (helpful_count + funny_count + creative_count + inclusive_count) STORED,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Leaderboard snapshots ────────────────────────────────────
CREATE TABLE IF NOT EXISTS leaderboard_snapshots (
    id           SERIAL PRIMARY KEY,
    period_type  VARCHAR(10) NOT NULL CHECK (period_type IN ('weekly','monthly')),
    period_start DATE NOT NULL,
    user_id      BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    metric_type  VARCHAR(20) NOT NULL CHECK (metric_type IN ('messages','voice','xp')),
    metric_value BIGINT DEFAULT 0,
    rank         INTEGER,
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(period_type, period_start, user_id, metric_type)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_period ON leaderboard_snapshots(period_type, period_start, metric_type);

-- ─── Article comments ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS article_comments (
    id                SERIAL PRIMARY KEY,
    article_id        INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    user_id           BIGINT  REFERENCES user_voice_data(user_id) ON DELETE SET NULL,
    parent_comment_id INTEGER REFERENCES article_comments(id) ON DELETE SET NULL,
    content           TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 2000),
    created_at        TIMESTAMPTZ DEFAULT NOW(),
    updated_at        TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_comments_article ON article_comments(article_id, created_at);
CREATE INDEX IF NOT EXISTS idx_comments_parent  ON article_comments(parent_comment_id);

CREATE TABLE IF NOT EXISTS article_votes (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    user_id    BIGINT  NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    vote_type  SMALLINT NOT NULL CHECK (vote_type IN (1, -1)),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (article_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_article_votes_article ON article_votes(article_id);

-- Votes sur les commentaires (migration 064)
CREATE TABLE IF NOT EXISTS comment_votes (
    comment_id INTEGER     NOT NULL REFERENCES article_comments(id) ON DELETE CASCADE,
    user_id    BIGINT      NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (comment_id, user_id)
);

-- ─── Extension articles ───────────────────────────────────────
ALTER TABLE articles ADD COLUMN IF NOT EXISTS view_count INTEGER DEFAULT 0;

-- ─── Auto-modération ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS automod_config (
    guild_id            BIGINT PRIMARY KEY,
    enabled             BOOLEAN DEFAULT TRUE,
    blocked_words       TEXT[] DEFAULT '{}',
    max_mentions        INTEGER DEFAULT 10,
    spam_threshold      INTEGER DEFAULT 6,
    spam_window_seconds INTEGER DEFAULT 2,
    log_channel_id      BIGINT,
    updated_at          TIMESTAMPTZ DEFAULT NOW(),
    words_enabled         BOOLEAN DEFAULT TRUE,
    spam_enabled          BOOLEAN DEFAULT TRUE,
    mentions_enabled      BOOLEAN DEFAULT TRUE,
    invites_enabled       BOOLEAN DEFAULT TRUE,
    raid_enabled          BOOLEAN DEFAULT TRUE,
    strike_threshold      INTEGER DEFAULT 5,
    strike_window_days    INTEGER DEFAULT 7,
    mute_role_id          BIGINT  DEFAULT 777129457227923456,
    invite_whitelist      TEXT[]  DEFAULT '{}',
    exempt_channel_ids    BIGINT[] DEFAULT '{}',
    exempt_role_ids       BIGINT[] DEFAULT '{}',
    raid_threshold        INTEGER DEFAULT 8,
    raid_window_seconds   INTEGER DEFAULT 60,
    raid_account_age_days INTEGER DEFAULT 7,
    reminder_hours        INTEGER DEFAULT 24,
    audit_excluded_category_ids BIGINT[] DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS automod_cases (
    id                SERIAL PRIMARY KEY,
    guild_id          BIGINT NOT NULL,
    user_id           BIGINT NOT NULL,
    ticket_channel_id BIGINT,
    status            VARCHAR(10) NOT NULL DEFAULT 'open',  -- open | lifted | kicked | closed
    opened_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at        TIMESTAMPTZ,
    decided_by        VARCHAR(100),
    decision          VARCHAR(20),
    last_reminder_at  TIMESTAMPTZ,
    locked_channel_ids BIGINT[] DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_automod_cases_status ON automod_cases(guild_id, status);
CREATE INDEX IF NOT EXISTS idx_automod_cases_user   ON automod_cases(user_id);

CREATE TABLE IF NOT EXISTS automod_logs (
    id         SERIAL PRIMARY KEY,
    guild_id   BIGINT NOT NULL,
    user_id    BIGINT NOT NULL,
    action     VARCHAR(50) NOT NULL,
    reason     TEXT,
    channel_id BIGINT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_automod_logs_guild ON automod_logs(guild_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_automod_logs_user  ON automod_logs(user_id);

-- ─── Quest templates (pool de quêtes disponibles) ───────────
CREATE TABLE IF NOT EXISTS quest_templates (
    id           SERIAL PRIMARY KEY,
    title        VARCHAR(255) NOT NULL,
    description  TEXT,
    quest_type   VARCHAR(50) NOT NULL,
    target_value INTEGER NOT NULL,
    xp_reward    INTEGER DEFAULT 50,
    icon         VARCHAR(10) DEFAULT '📋',
    is_enabled   BOOLEAN DEFAULT TRUE,
    created_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_quest_templates_type ON quest_templates(quest_type, is_enabled);

INSERT INTO quest_templates (title, description, quest_type, target_value, xp_reward, icon) VALUES
-- Messages (12 quêtes)
('Prise de parole',       'Envoyer 10 messages cette semaine',    'messages', 10,   10,  '🗣️'),
('Bavard débutant',       'Envoyer 30 messages cette semaine',    'messages', 30,   20,  '💬'),
('Actif du jour',         'Envoyer 50 messages cette semaine',    'messages', 50,   25,  '💬'),
('Causeur',               'Envoyer 75 messages cette semaine',    'messages', 75,   35,  '💬'),
('Grand bavard',          'Envoyer 150 messages cette semaine',   'messages', 150,  55,  '💬'),
('Super actif',           'Envoyer 200 messages cette semaine',   'messages', 200,  60,  '📢'),
('Moulin à paroles',      'Envoyer 300 messages cette semaine',   'messages', 300,  80,  '📢'),
('Hyper actif',           'Envoyer 400 messages cette semaine',   'messages', 400,  90,  '📢'),
('Incontournable',        'Envoyer 500 messages cette semaine',   'messages', 500,  100, '📢'),
('Verbeux',               'Envoyer 600 messages cette semaine',   'messages', 600,  115, '📢'),
('Champion du chat',      'Envoyer 750 messages cette semaine',   'messages', 750,  130, '🏆'),
('Légende du chat',       'Envoyer 1000 messages cette semaine',  'messages', 1000, 160, '👑'),
-- Vocal (12 quêtes)
('Premier pas vocal',     'Passer 10 minutes en vocal',           'voice_minutes', 10,  10,  '🎤'),
('Vocal régulier',        'Passer 30 minutes en vocal',           'voice_minutes', 30,  20,  '🎤'),
('Présence vocale',       'Passer 45 minutes en vocal',           'voice_minutes', 45,  25,  '🎤'),
('Voix d''or',            'Passer 1h en vocal',                   'voice_minutes', 60,  35,  '🎤'),
('Bavard vocal',          'Passer 1h30 en vocal',                 'voice_minutes', 90,  45,  '🎤'),
('Accro au vocal',        'Passer 2h en vocal',                   'voice_minutes', 120, 55,  '🎙️'),
('Vocaliste',             'Passer 3h en vocal',                   'voice_minutes', 180, 70,  '🎙️'),
('Voix du serveur',       'Passer 4h en vocal',                   'voice_minutes', 240, 80,  '🎙️'),
('Marathonien vocal',     'Passer 5h en vocal',                   'voice_minutes', 300, 90,  '🎙️'),
('Vocal assidu',          'Passer 6h en vocal',                   'voice_minutes', 360, 100, '📻'),
('Vocal de nuit',         'Passer 8h en vocal',                   'voice_minutes', 480, 120, '📻'),
('Vocal intense',         'Passer 10h en vocal',                  'voice_minutes', 600, 150, '📻'),
-- Bumps (8 quêtes)
('Premier bump',          'Bumper le serveur 1 fois',             'bumps', 1,  15,  '📣'),
('Bumper régulier',       'Bumper le serveur 3 fois',             'bumps', 3,  30,  '📣'),
('Supporter',             'Bumper le serveur 5 fois',             'bumps', 5,  50,  '📣'),
('Bumper de la semaine',  'Bumper le serveur 7 fois',             'bumps', 7,  65,  '📣'),
('Boosteur',              'Bumper le serveur 10 fois',            'bumps', 10, 80,  '📈'),
('Ambassadeur',           'Bumper le serveur 15 fois',            'bumps', 15, 100, '📈'),
('Super bumper',          'Bumper le serveur 20 fois',            'bumps', 20, 120, '📈'),
('Bump addict',           'Bumper le serveur 30 fois',            'bumps', 30, 150, '📈'),
-- Invitations (4 quêtes)
('Recruteur débutant',    'Inviter 1 personne sur le serveur',    'invites', 1, 30,  '🤝'),
('Recruteur',             'Inviter 2 personnes sur le serveur',   'invites', 2, 60,  '🤝'),
('Ambassadeur du serveur','Inviter 3 personnes sur le serveur',   'invites', 3, 100, '🤝'),
('Recruteur de l''année', 'Inviter 5 personnes sur le serveur',   'invites', 5, 150, '🏆'),
-- Images postées (7 quêtes)
('Photographe',           'Poster 1 image ou vidéo',              'images_posted', 1,  10,  '📸'),
('Galerie',               'Poster 3 images ou vidéos',            'images_posted', 3,  25,  '📸'),
('Partage visuel',        'Poster 5 images ou vidéos',            'images_posted', 5,  40,  '🖼️'),
('Artiste visuel',        'Poster 8 images ou vidéos',            'images_posted', 8,  55,  '🖼️'),
('Photographe fou',       'Poster 10 images ou vidéos',           'images_posted', 10, 65,  '🖼️'),
('Peintre numérique',     'Poster 15 images ou vidéos',           'images_posted', 15, 90,  '🎨'),
('Maître de la galerie',  'Poster 25 images ou vidéos',           'images_posted', 25, 130, '🎨'),
-- Réactions données (7 quêtes)
('Réactif',               'Donner 5 réactions à des messages',    'reactions_given', 5,   15,  '👍'),
('Expressif',             'Donner 15 réactions à des messages',   'reactions_given', 15,  30,  '😄'),
('Super réactif',         'Donner 20 réactions à des messages',   'reactions_given', 20,  40,  '😄'),
('Émotionnel',            'Donner 30 réactions à des messages',   'reactions_given', 30,  50,  '😄'),
('Réacteur pro',          'Donner 50 réactions à des messages',   'reactions_given', 50,  75,  '❤️'),
('Émoji master',          'Donner 75 réactions à des messages',   'reactions_given', 75,  95,  '❤️'),
('Roi des émojis',        'Donner 100 réactions à des messages',  'reactions_given', 100, 120, '🎭')
ON CONFLICT DO NOTHING;

-- ─── Statistiques de commandes (easter eggs) ─────────────────
CREATE TABLE IF NOT EXISTS user_command_stats (
    user_id      BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    command_name VARCHAR(100) NOT NULL,
    usage_count  INTEGER DEFAULT 0,
    last_used    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, command_name)
);
CREATE INDEX IF NOT EXISTS idx_cmd_stats_user ON user_command_stats(user_id);

-- ─── Tracking canaux vocaux uniques ──────────────────────────
CREATE TABLE IF NOT EXISTS user_voice_channels (
    user_id     BIGINT NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    channel_id  BIGINT NOT NULL,
    total_time  INTEGER DEFAULT 0,
    visit_count INTEGER DEFAULT 1,
    first_visit TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, channel_id)
);
CREATE INDEX IF NOT EXISTS idx_voice_channels_user ON user_voice_channels(user_id);

-- ─── 28 Nouveaux achievements ─────────────────────────────────
INSERT INTO achievements (name, description, icon, condition_type, condition_value, points) VALUES
-- Vocaux (7)
('Nocturne',               'Passer 60 min en vocal de nuit (22h-6h)',          '🌙', 'voice_night_minutes',    60,    15),
('Matinal',                'Passer 60 min en vocal le matin (6h-9h)',          '🌅', 'voice_morning_minutes',  60,    15),
('Sociale',                'Rester en vocal plus de 2h en une session',        '👥', 'longest_session_minutes',120,   20),
('Marathonien',            'Rester en vocal plus de 8h en une session',        '🏃', 'longest_session_minutes',480,   50),
('Présence Constante',     'Passer du vocal 10 jours consécutifs',             '📅', 'consecutive_voice_days', 10,    35),
('Pack des Vocaux',        'Être dans un vocal avec 3+ membres simultanément', '🎙️', 'max_concurrent_members', 3,     25),
('Voyageur des Canaux',    'Se connecter à 5 canaux vocaux différents',        '🧳', 'unique_voice_channels',  5,     20),
-- Messages (6)
('Spammer Responsable',    'Envoyer des messages dans 10+ canaux distincts',   '📢', 'messages_multi_channel', 10,    25),
('Streak Verbal',          'Envoyer au moins 1 message 7 jours consécutifs',   '🔥', 'message_streak_days',    7,     25),
('Marathonien du Chat',    'Envoyer 100 messages en une journée',              '⚡', 'messages_per_day',       100,   20),
('Influenceur',            'Être mentionné dans 10 messages différents',       '⭐', 'mention_count',          10,    20),
-- Communauté (6)
('Bumpeur Obsédé',         'Effectuer 50 bumps du serveur',                    '📈', 'bumps',                  50,    40),
('Bumpeur Légendaire',     'Effectuer 100 bumps du serveur',                   '🚀', 'bumps',                  100,   75),
('Connecté Web',           'Se connecter une première fois sur la plateforme', '🌐', 'login_count',            1,     10),
('Habitué Web',            'Se connecter 10 fois sur la plateforme',           '💻', 'login_count',            10,    25),
('Ancien du Serveur',      'Être membre depuis 6 mois',                        '🏛️', 'days_on_server',         180,   50),
('Légende du Serveur',     'Être membre depuis 1 an',                          '👑', 'days_on_server',         365,   100),
-- Articles (3)
('Première Plume',         'Publier son premier article',                      '✍️', 'articles_published',     1,     20),
('Auteur Prolifique',      'Publier 5 articles',                               '📚', 'articles_published',     5,     50),
('Scribe du Serveur',      'Publier 10 articles',                              '📖', 'articles_published',     10,    100),
-- Modération (3)
('Citoyen Exemplaire',     'Passer 90 jours sans avertissement',               '✨', 'warn_free_days',         90,    30),
('Champion de Discipline', 'Passer 180 jours sans avertissement',              '🛡️', 'warn_free_days',         180,   60),
('Rédemption',             'Avoir tous ses avertissements supprimés',          '🌟', 'warns_cleared',          1,     40),
-- Easter Eggs (2)
('Passionné Anime',        'Utiliser /blague 25 fois',                        '🎌', 'blague_count',           25,    15),
('Blagueur du Serveur',    'Utiliser /blague 50 fois',                        '😂', 'blague_count',           50,    15)
ON CONFLICT DO NOTHING;

-- ─── Bump stats ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_bump_stats (
    user_id     BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    bump_count  INTEGER DEFAULT 0,
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_bump_stats_count ON user_bump_stats(bump_count DESC);

-- ─── Rappels de bump (MP) ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS bump_reminder_subscribers (
    user_id     BIGINT PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS bump_reminder_state (
    id            SMALLINT PRIMARY KEY CHECK (id = 1),
    last_bump_at  TIMESTAMPTZ NOT NULL,
    reminded      BOOLEAN NOT NULL DEFAULT FALSE
);

-- ─── Invite stats ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS user_invite_stats (
    user_id       BIGINT PRIMARY KEY REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    invite_count  INTEGER DEFAULT 0,
    updated_at    TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_invite_stats_count ON user_invite_stats(invite_count DESC);

-- ─── Achievements de niveau ──────────────────────────────────────
INSERT INTO achievements (name, description, icon, condition_type, condition_value, points) VALUES
    ('Apprenti',    'Atteindre le niveau 5',   '🌱', 'level', 5,   20),
    ('Initié',      'Atteindre le niveau 10',  '⚡', 'level', 10,  40),
    ('Confirmé',    'Atteindre le niveau 20',  '🔥', 'level', 20,  75),
    ('Expert',      'Atteindre le niveau 50',  '💎', 'level', 50,  100),
    ('Légende XP',  'Atteindre le niveau 100', '👑', 'level', 100, 150)
ON CONFLICT DO NOTHING;

-- ─── Achievements invitations ────────────────────────────────────
INSERT INTO achievements (name, description, icon, condition_type, condition_value, points) VALUES
    ('Ambassadeur',          'Inviter 1 membre sur le serveur',   '🤝', 'invites', 1,   15),
    ('Recruteur',            'Inviter 5 membres sur le serveur',  '📨', 'invites', 5,   35),
    ('Roi des Invitations',  'Inviter 25 membres sur le serveur', '👑', 'invites', 25,  75)
ON CONFLICT DO NOTHING;

-- ─── BetterAuth tables (camelCase — required by better-auth v1.x) ──────────
CREATE TABLE IF NOT EXISTS "user" (
  "id"           TEXT PRIMARY KEY,
  "name"         TEXT NOT NULL,
  "email"        TEXT UNIQUE,
  "emailVerified" BOOLEAN NOT NULL DEFAULT FALSE,
  "image"        TEXT,
  "createdAt"    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  "updatedAt"    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  "discordId"    TEXT UNIQUE,
  "isAdmin"      BOOLEAN NOT NULL DEFAULT FALSE,
  "isRedacteur"  BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS "session" (
  "id"         TEXT PRIMARY KEY,
  "expiresAt"  TIMESTAMPTZ NOT NULL,
  "token"      TEXT NOT NULL UNIQUE,
  "createdAt"  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  "updatedAt"  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  "ipAddress"  TEXT,
  "userAgent"  TEXT,
  "userId"     TEXT NOT NULL REFERENCES "user"("id") ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS "account" (
  "id"                    TEXT PRIMARY KEY,
  "accountId"             TEXT NOT NULL,
  "providerId"            TEXT NOT NULL,
  "userId"                TEXT NOT NULL REFERENCES "user"("id") ON DELETE CASCADE,
  "accessToken"           TEXT,
  "refreshToken"          TEXT,
  "idToken"               TEXT,
  "accessTokenExpiresAt"  TIMESTAMPTZ,
  "refreshTokenExpiresAt" TIMESTAMPTZ,
  "scope"                 TEXT,
  "password"              TEXT,
  "createdAt"             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  "updatedAt"             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS "verification" (
  "id"         TEXT PRIMARY KEY,
  "identifier" TEXT NOT NULL,
  "value"      TEXT NOT NULL,
  "expiresAt"  TIMESTAMPTZ NOT NULL,
  "createdAt"  TIMESTAMPTZ DEFAULT NOW(),
  "updatedAt"  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_session_token   ON "session"("token");
CREATE INDEX IF NOT EXISTS idx_session_user_id ON "session"("userId");
CREATE INDEX IF NOT EXISTS idx_user_discord_id ON "user"("discordId");

-- ─── Admin action logs ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS admin_logs (
    id           SERIAL PRIMARY KEY,
    action_type  VARCHAR(50) NOT NULL,
    actor_id     BIGINT,
    actor_name   VARCHAR(255),
    target_id    BIGINT,
    target_name  VARCHAR(255),
    details      JSONB DEFAULT '{}',
    created_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_admin_logs_created ON admin_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_logs_type    ON admin_logs(action_type);
CREATE INDEX IF NOT EXISTS idx_admin_logs_actor   ON admin_logs(actor_id);

-- ─── Journal unique des évènements (migration 020) ────────────
CREATE TABLE IF NOT EXISTS audit_events (
    id            BIGSERIAL PRIMARY KEY,
    occurred_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    kind          VARCHAR(32)  NOT NULL,
    action        VARCHAR(100) NOT NULL,
    source        VARCHAR(16)  NOT NULL CHECK (source IN ('site', 'hermes', 'discord')),
    actor_id      BIGINT,
    actor_name    VARCHAR(255),
    target_id     BIGINT,
    target_name   VARCHAR(255),
    channel_id    BIGINT,
    channel_name  VARCHAR(255),
    success       BOOLEAN NOT NULL DEFAULT TRUE,
    details       JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_events_occurred ON audit_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_kind     ON audit_events(kind, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_actor    ON audit_events(actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_events_target   ON audit_events(target_id);
CREATE INDEX IF NOT EXISTS idx_audit_events_action   ON audit_events(action);

-- ─── Journal du site (migration 060) ──────────────────────────
-- Une ligne par requête API du site ; request_id relie une action du journal à sa requête.
CREATE TABLE IF NOT EXISTS site_requests (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    method       VARCHAR(8)   NOT NULL,
    path         TEXT         NOT NULL,
    route        TEXT,
    query        TEXT,
    status       SMALLINT     NOT NULL,
    duration_ms  INTEGER      NOT NULL,
    user_id      BIGINT,
    ip           VARCHAR(64),
    user_agent   VARCHAR(255),
    body         JSONB
);
CREATE INDEX IF NOT EXISTS idx_site_requests_occurred ON site_requests(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_site_requests_user     ON site_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_site_requests_route    ON site_requests(route);
ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS request_id UUID;
CREATE INDEX IF NOT EXISTS idx_audit_events_request ON audit_events(request_id) WHERE request_id IS NOT NULL;

-- ─── Réglages du serveur (migration 013) ──────────────────────
CREATE TABLE IF NOT EXISTS bot_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT,
    updated_by  BIGINT,
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Grades charcutiers (migration 014) ───────────────────────
CREATE TABLE IF NOT EXISTS grades (
    id         SERIAL PRIMARY KEY,
    level_min  INT  UNIQUE NOT NULL,
    name       TEXT NOT NULL,
    slug       TEXT UNIQUE NOT NULL,
    color      TEXT NOT NULL
);

INSERT INTO grades (level_min, name, slug, color) VALUES
    (1,  'Recrue Cocktail',      'recrue',     '#9A97B8'),
    (3,  'Caporal Chipolata',    'caporal',    '#3BD16F'),
    (8,  'Sergent Merguez',      'sergent',    '#FF8A3D'),
    (15, 'Lieutenant Toulouse',  'lieutenant', '#4D7CFF'),
    (25, 'Colonel Saucisson',    'colonel',    '#3FE0F0'),
    (45, 'Général Saucisse',     'general',    '#9B6BFF')
ON CONFLICT (level_min) DO NOTHING;

-- ─── Caserne en direct (migration 015) ────────────────────────
-- messages = nombre de messages depuis le relevé précédent
CREATE TABLE IF NOT EXISTS guild_stats_snapshots (
    taken_at  TIMESTAMPTZ PRIMARY KEY DEFAULT NOW(),
    members   INT NOT NULL,
    online    INT NOT NULL,
    in_voice  INT NOT NULL,
    messages  INT NOT NULL DEFAULT 0
);

-- Une ligne par minute où le bot est vivant
CREATE TABLE IF NOT EXISTS bot_heartbeats (
    minute TIMESTAMPTZ PRIMARY KEY
);

-- ─── Galerie (migration 016) ──────────────────────────────────
CREATE TABLE IF NOT EXISTS gallery_items (
    id            SERIAL PRIMARY KEY,
    message_id    BIGINT UNIQUE NOT NULL,
    channel_id    BIGINT,
    author_id     BIGINT NOT NULL,
    approved_by   BIGINT,
    kind          TEXT CHECK (kind IN ('image', 'clip')),
    file_name     TEXT,
    clip_url      TEXT,
    clip_provider TEXT,
    caption       TEXT,
    hidden        BOOLEAN DEFAULT FALSE,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_gallery_visible ON gallery_items (created_at DESC) WHERE hidden = FALSE;

-- ─── État-major (migration 017) ───────────────────────────────
CREATE TABLE IF NOT EXISTS staff_profiles (
    user_id    BIGINT PRIMARY KEY,
    motto      TEXT CHECK (char_length(motto) <= 140),
    games      TEXT[] DEFAULT '{}',
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Contenus éditables (migration 018) ───────────────────────
CREATE TABLE IF NOT EXISTS site_games (
    key              TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    color            TEXT NOT NULL,
    image            TEXT,
    discord_role_id  BIGINT,
    forum_channel_id BIGINT,
    position         INT NOT NULL,
    active           BOOLEAN DEFAULT TRUE
);

-- Migration 019 : accroche éditable des jeux (accueil), NULL tant que l'admin ne l'a pas saisie.
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS tagline TEXT;

-- Migration 023 : colonnes de provisionnement des jeux (étape 4).
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS emoji        VARCHAR(32);
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS command_name VARCHAR(32);
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS lfg_cooldown INT NOT NULL DEFAULT 3600;
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS provisioned  BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE site_games ADD COLUMN IF NOT EXISTS archived     BOOLEAN NOT NULL DEFAULT FALSE;
CREATE UNIQUE INDEX IF NOT EXISTS site_games_command_name_key ON site_games (command_name);

-- Modèles d'accès appliqués aux salons (migration 024)
CREATE TABLE IF NOT EXISTS channel_templates (
    channel_id BIGINT PRIMARY KEY,
    template   VARCHAR(20) NOT NULL,
    roles      BIGINT[] NOT NULL DEFAULT '{}',
    applied_by BIGINT,
    applied_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS command_permissions (
    command_name TEXT   NOT NULL,
    role_id      BIGINT NOT NULL,
    PRIMARY KEY (command_name, role_id)
);

-- Clés alignées sur GAMES de bot/cogs/fun/game_lfg.py ; War Dogs n'y figure pas.
INSERT INTO site_games (key, name, color, position) VALUES
    ('war-dogs',  'War Dogs',          '#A12D2F', 1),
    ('dbd',       'Dead by Daylight',  '#ED4245', 2),
    ('lol',       'League of Legends', '#F5A623', 3),
    ('warframe',  'Warframe',          '#5865F2', 4),
    ('overwatch', 'Overwatch',         '#FF9B50', 5),
    ('fortnite',  'Fortnite',          '#9B59B6', 6),
    ('minecraft', 'Minecraft',         '#57F287', 7)
ON CONFLICT (key) DO NOTHING;

UPDATE site_games g
SET emoji        = COALESCE(g.emoji, v.emoji),
    command_name = COALESCE(g.command_name, g.key),
    provisioned  = TRUE
FROM (VALUES ('dbd', '🔪'), ('lol', '⚔️'), ('warframe', '🚀'),
             ('overwatch', '🌀'), ('fortnite', '🏹'), ('minecraft', '⛏️')) AS v(key, emoji)
WHERE g.key = v.key;

CREATE TABLE IF NOT EXISTS site_pages (
    slug       TEXT PRIMARY KEY,
    title      TEXT,
    body_md    TEXT,
    updated_by BIGINT,
    updated_at TIMESTAMPTZ
);

INSERT INTO site_pages (slug, title, body_md) VALUES
    ('reglement',        'Règlement',        ''),
    ('mentions-legales', 'Mentions légales', '')
ON CONFLICT (slug) DO NOTHING;

-- ─── Accès partiels à l'admin (migration 021) ───────────────

CREATE TABLE IF NOT EXISTS site_permissions (
    discord_role_id BIGINT      NOT NULL,
    permission      VARCHAR(50) NOT NULL,
    granted_by      BIGINT,
    granted_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (discord_role_id, permission)
);

ALTER TABLE "user"
    ADD COLUMN IF NOT EXISTS "sitePermissions" TEXT[] NOT NULL DEFAULT '{}';

-- Comportement actuel préservé : le rôle rédacteur garde ses droits d'articles.
INSERT INTO site_permissions (discord_role_id, permission)
SELECT s.value::BIGINT, p.permission
FROM bot_settings s
CROSS JOIN (VALUES ('articles.write'), ('articles.publish')) AS p(permission)
WHERE s.key = 'redacteur_role' AND s.value ~ '^[0-9]+$'
ON CONFLICT DO NOTHING;

-- ─── Règles de rôles automatiques (migration 022) ───────────

CREATE TABLE IF NOT EXISTS role_rules (
    id                SERIAL PRIMARY KEY,
    condition_type    VARCHAR(20) NOT NULL,
    condition_value   TEXT        NOT NULL,
    role_id           BIGINT,
    create_role_name  VARCHAR(100),
    create_role_color INT,
    remove_when_lost  BOOLEAN     NOT NULL DEFAULT FALSE,
    exclusive_group   VARCHAR(50),
    active            BOOLEAN     NOT NULL DEFAULT TRUE,
    reconcile         BOOLEAN     NOT NULL DEFAULT FALSE,
    created_by        BIGINT,
    updated_at        TIMESTAMPTZ DEFAULT NOW(),
    CHECK (role_id IS NOT NULL
           OR (condition_type = 'achievement' AND create_role_name IS NOT NULL))
);

-- Ancien rôle visé, mémorisé quand un PATCH change role_id : seul rôle que
-- « appliquer » accepte de retirer à ses porteurs (remove_previous_role_id).
ALTER TABLE role_rules ADD COLUMN IF NOT EXISTS previous_role_id BIGINT;

-- Batman : heures de vocal >= voice_hours_for_role (100 par défaut).
INSERT INTO role_rules (condition_type, condition_value, role_id)
SELECT 'voice_hours',
       COALESCE((SELECT v.value FROM bot_settings v
                 WHERE v.key = 'voice_hours_for_role' AND v.value ~ '^[0-9]+$'), '100'),
       r.value::BIGINT
FROM bot_settings r
WHERE r.key = 'role_batman' AND r.value ~ '^[0-9]+$'
  AND NOT EXISTS (SELECT 1 FROM role_rules x
                  WHERE x.condition_type = 'voice_hours' AND x.role_id = r.value::BIGINT);

-- Rôles de niveau : seulement ceux réglés et numériques.
INSERT INTO role_rules (condition_type, condition_value, role_id)
SELECT 'level', substring(s.key FROM 12), s.value::BIGINT
FROM bot_settings s
WHERE s.key IN ('role_level_5', 'role_level_10', 'role_level_20', 'role_level_50')
  AND s.value ~ '^[0-9]+$'
  AND NOT EXISTS (SELECT 1 FROM role_rules x
                  WHERE x.condition_type = 'level' AND x.role_id = s.value::BIGINT);

-- Succès : « créer au premier déblocage », couleur selon le palier
-- (mêmes seuils et couleurs que achievements_notifier._tier).
INSERT INTO role_rules (condition_type, condition_value, create_role_name, create_role_color)
SELECT 'achievement', a.id::TEXT,
       COALESCE(NULLIF(a.icon, ''), '🏆') || ' ' || a.name,
       CASE WHEN a.points >= 100 THEN 16098851   -- Légendaire (or)
            WHEN a.points >= 50  THEN 5793266    -- Épique (bleu)
            WHEN a.points >= 25  THEN 16751440   -- Rare (orange)
            ELSE 9807270 END                     -- Commun (gris)
FROM achievements a
WHERE NOT EXISTS (SELECT 1 FROM role_rules x
                  WHERE x.condition_type = 'achievement' AND x.condition_value = a.id::TEXT);

-- ─── Annonces « Qui joue ce soir ? » (migration 026) ─────────
CREATE TABLE IF NOT EXISTS lfg_posts (
    id           BIGSERIAL PRIMARY KEY,
    game_key     TEXT NOT NULL REFERENCES site_games(key) ON DELETE CASCADE,
    user_id      BIGINT NOT NULL,
    starts_at    TIMESTAMPTZ NOT NULL,
    slots        SMALLINT NOT NULL CHECK (slots BETWEEN 1 AND 9),
    note         TEXT CHECK (note IS NULL OR char_length(note) <= 140),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_lfg_posts_starts ON lfg_posts (starts_at) WHERE cancelled_at IS NULL;
-- Une seule annonce non annulée par membre et par jeu (les expirées sont annulées avant l'insertion).
CREATE UNIQUE INDEX IF NOT EXISTS uq_lfg_one_active ON lfg_posts (user_id, game_key) WHERE cancelled_at IS NULL;

CREATE TABLE IF NOT EXISTS lfg_joins (
    post_id   BIGINT NOT NULL REFERENCES lfg_posts(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (post_id, user_id)
);

-- ─── Notifications push (migration 027) ─────────────────────
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    endpoint   TEXT NOT NULL UNIQUE,
    p256dh     TEXT NOT NULL,
    auth       TEXT NOT NULL,
    user_agent TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions (user_id);

CREATE TABLE IF NOT EXISTS push_preferences (
    user_id   BIGINT PRIMARY KEY,
    lfg       BOOLEAN NOT NULL DEFAULT TRUE,
    lfg_games TEXT[] NOT NULL DEFAULT '{}',
    bell      BOOLEAN NOT NULL DEFAULT FALSE,
    alerts    BOOLEAN NOT NULL DEFAULT FALSE
);

-- Curseur du dernier user_notifications poussé (une ligne par flux).
CREATE TABLE IF NOT EXISTS push_state (
    key   TEXT PRIMARY KEY,
    value BIGINT NOT NULL
);

-- ─── Modération : rapport, vérification, contestations (031) ───
CREATE TABLE IF NOT EXISTS moderation_reports (
    guild_id   BIGINT NOT NULL,
    week_start DATE NOT NULL,
    sent_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, week_start)
);

CREATE TABLE IF NOT EXISTS member_checks (
    id         SERIAL PRIMARY KEY,
    guild_id   BIGINT NOT NULL,
    user_id    BIGINT NOT NULL,
    reasons    TEXT[] NOT NULL DEFAULT '{}',
    message_id BIGINT,
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','kicked','left')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at TIMESTAMPTZ,
    decided_by VARCHAR(100)
);
CREATE INDEX IF NOT EXISTS idx_member_checks_user ON member_checks(guild_id, user_id);
CREATE INDEX IF NOT EXISTS idx_member_checks_created ON member_checks(guild_id, created_at DESC);

CREATE TABLE IF NOT EXISTS appeals (
    id                SERIAL PRIMARY KEY,
    guild_id          BIGINT NOT NULL,
    user_id           BIGINT NOT NULL,
    ticket_channel_id BIGINT,
    status            VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','rejected')),
    reason            TEXT NOT NULL DEFAULT '',
    opened_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at        TIMESTAMPTZ,
    decided_by        VARCHAR(100)
);
CREATE INDEX IF NOT EXISTS idx_appeals_user ON appeals(guild_id, user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_appeals_one_open ON appeals(guild_id, user_id) WHERE status = 'open';

-- Monnaie WafiPiece et boutique. Seuls wafi_move et wafi_buy modifient un solde.
CREATE TABLE IF NOT EXISTS wallets (
    user_id BIGINT PRIMARY KEY,
    balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0)
);

CREATE TABLE IF NOT EXISTS wafi_ledger (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    delta      INTEGER NOT NULL,
    kind       VARCHAR(16) NOT NULL,
    reason     TEXT NOT NULL,
    actor      VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_wafi_ledger_user ON wafi_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS shop_items (
    id            SERIAL PRIMARY KEY,
    kind          VARCHAR(16) NOT NULL CHECK (kind IN ('role', 'title', 'streak_shield')),
    name          VARCHAR(60) NOT NULL,
    description   VARCHAR(200) NOT NULL DEFAULT '',
    price         INTEGER NOT NULL CHECK (price > 0),
    role_id       BIGINT,
    duration_days INTEGER CHECK (duration_days > 0),
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK ((kind = 'role') = (role_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS shop_purchases (
    id         SERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    item_id    INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    kind       VARCHAR(16) NOT NULL,
    name       VARCHAR(60) NOT NULL,
    price      INTEGER NOT NULL,
    role_id    BIGINT,
    granted    BOOLEAN NOT NULL DEFAULT FALSE,
    status     VARCHAR(10) NOT NULL DEFAULT 'active'
               CHECK (status IN ('active', 'expired', 'used', 'refunded')),
    expires_at TIMESTAMPTZ,
    reminded_for TIMESTAMPTZ,  -- échéance dont le rappel est parti
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_shop_purchases_user ON shop_purchases (user_id, status);
-- Un même article ne peut être actif qu'une fois par membre (double clic, deux appareils).
CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_purchases_one_active
    ON shop_purchases (user_id, item_id) WHERE status = 'active';

-- Mouvement atomique. kind 'earn' : plafonné à p_cap par jour (Paris). Retourne le montant appliqué
-- (0 si le plafond est atteint ou le solde insuffisant) et le solde.
CREATE OR REPLACE FUNCTION wafi_move(p_user BIGINT, p_delta INTEGER, p_kind TEXT, p_reason TEXT,
                                     p_actor TEXT DEFAULT NULL, p_cap INTEGER DEFAULT NULL)
RETURNS TABLE (applied INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_delta   INTEGER := p_delta;
    v_today   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_kind = 'earn' AND p_cap IS NOT NULL THEN
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
        WHERE l.user_id = p_user AND l.kind = 'earn'
          AND l.created_at >= date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        v_delta := GREATEST(LEAST(v_delta, p_cap - v_today), 0);
    END IF;
    IF v_delta = 0 OR v_balance + v_delta < 0 THEN
        RETURN QUERY SELECT 0, v_balance;
        RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance + v_delta WHERE w.user_id = p_user;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason, actor)
    VALUES (p_user, v_delta, p_kind, p_reason, p_actor);
    RETURN QUERY SELECT v_delta, v_balance + v_delta;
END $$;

-- Achat atomique : statut 'bought', 'unavailable', 'owned' ou 'funds'.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id)) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_balance < v_item.price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance - v_item.price WHERE w.user_id = p_user;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason)
    VALUES (p_user, -v_item.price, 'purchase', 'Achat : ' || v_item.name);
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_item.price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_item.price;
END $$;

-- Portefeuille infini (rôle GroFlex) : achats gratuits. Le drapeau est tenu par le bot.
ALTER TABLE wallets ADD COLUMN IF NOT EXISTS infinite BOOLEAN NOT NULL DEFAULT FALSE;

-- Achat atomique : statut 'bought', 'unavailable', 'owned' ou 'funds'.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id)) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Achat : ' || v_item.name);
    END IF;
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_price;
END $$;

-- Boost d'XP (article) et dons entre membres.
ALTER TABLE shop_items DROP CONSTRAINT IF EXISTS shop_items_kind_check;
ALTER TABLE shop_items ADD CONSTRAINT shop_items_kind_check
    CHECK (kind IN ('role', 'title', 'streak_shield', 'xp_boost', 'voice_room'));  -- voice_room : 041, pour le rejeu

-- Achat atomique : statut 'bought', 'unavailable', 'owned' ou 'funds'.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id
                    OR (v_item.kind = 'xp_boost' AND s.kind = 'xp_boost' AND s.expires_at > NOW()))) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Achat : ' || v_item.name);
    END IF;
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_price;
END $$;

-- Don : une transaction, deux lignes 'gift'. Plafond quotidien (Paris) sur l'envoi ET la réception.
-- Les portefeuilles sont verrouillés dans l'ordre des identifiants (pas d'interblocage A→B / B→A).
CREATE OR REPLACE FUNCTION wafi_give(p_from BIGINT, p_to BIGINT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_since   TIMESTAMPTZ := date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
    v_sent    INTEGER;
    v_got     INTEGER;
BEGIN
    IF p_from = p_to OR p_amount <= 0 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, 0; RETURN;
    END IF;
    INSERT INTO wallets (user_id) VALUES (LEAST(p_from, p_to)), (GREATEST(p_from, p_to))
        ON CONFLICT (user_id) DO NOTHING;
    PERFORM 1 FROM wallets w WHERE w.user_id IN (p_from, p_to) ORDER BY w.user_id FOR UPDATE;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_from;
    IF v_balance < p_amount THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_balance; RETURN;
    END IF;
    SELECT COALESCE(-SUM(l.delta), 0) INTO v_sent FROM wafi_ledger l
        WHERE l.user_id = p_from AND l.kind = 'gift' AND l.delta < 0 AND l.created_at >= v_since;
    IF v_sent + p_amount > p_cap THEN
        RETURN QUERY SELECT 'send_cap'::TEXT, v_balance; RETURN;
    END IF;
    SELECT COALESCE(SUM(l.delta), 0) INTO v_got FROM wafi_ledger l
        WHERE l.user_id = p_to AND l.kind = 'gift' AND l.delta > 0 AND l.created_at >= v_since;
    IF v_got + p_amount > p_cap THEN
        RETURN QUERY SELECT 'receive_cap'::TEXT, v_balance; RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance - p_amount WHERE w.user_id = p_from;
    UPDATE wallets w SET balance = w.balance + p_amount WHERE w.user_id = p_to;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason) VALUES
        (p_from, -p_amount, 'gift', 'Don envoyé'), (p_to, p_amount, 'gift', 'Don reçu');
    RETURN QUERY SELECT 'sent'::TEXT, v_balance - p_amount;
END $$;

-- Compteurs quotidiens (Europe/Paris) : vocal au quart d'heure et plafond d'XP d'activité.
CREATE TABLE IF NOT EXISTS activity_daily (
    user_id       BIGINT  NOT NULL,
    day           DATE    NOT NULL,
    voice_minutes INTEGER NOT NULL DEFAULT 0,
    xp            INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);

-- p_source 'message' : p_amount = XP demandée, 1 pièce. 'voice' : p_amount = minutes ;
-- 10 XP par quart d'heure cumulé dans la journée, 1 pièce par 12 minutes (5 à l'heure).
-- L'XP est bornée à p_cap par jour ; les pièces ont leur propre plafond (wafi_move).
CREATE OR REPLACE FUNCTION activity_grant(p_user BIGINT, p_source TEXT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (granted_xp INTEGER, coins INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_day   DATE := (NOW() AT TIME ZONE 'Europe/Paris')::date;
    v_voice INTEGER;
    v_done  INTEGER;
    v_xp    INTEGER := p_amount;
    v_coins INTEGER := 1;
    v_add   INTEGER := 0;
BEGIN
    INSERT INTO activity_daily (user_id, day) VALUES (p_user, v_day) ON CONFLICT DO NOTHING;
    SELECT a.voice_minutes, a.xp INTO v_voice, v_done FROM activity_daily a
        WHERE a.user_id = p_user AND a.day = v_day FOR UPDATE;
    IF p_source = 'voice' THEN
        v_add := GREATEST(p_amount, 0);
        v_xp := 10 * ((v_voice + v_add) / 15 - v_voice / 15);
        v_coins := (v_voice + v_add) / 12 - v_voice / 12;
    END IF;
    v_xp := GREATEST(LEAST(v_xp, p_cap - v_done), 0);
    UPDATE activity_daily a SET voice_minutes = a.voice_minutes + v_add, xp = a.xp + v_xp
        WHERE a.user_id = p_user AND a.day = v_day;
    RETURN QUERY SELECT v_xp, v_coins;
END $$;

-- Les pièces se méritent : quêtes du jour et de la semaine par difficulté (3 / 6 / 10 pièces, hors plafonds),
-- gains passifs faibles (vocal 1/h, messages 1 pour 30, 5 par jour), bump 5 (2 par jour), 60/jour et 300/semaine.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'quest_templates' AND column_name = 'difficulty') THEN
        ALTER TABLE quest_templates ADD COLUMN difficulty VARCHAR(6) NOT NULL DEFAULT 'easy' CHECK (difficulty IN ('easy', 'medium', 'hard'));
        ALTER TABLE quest_templates ADD COLUMN period VARCHAR(6) NOT NULL DEFAULT 'weekly' CHECK (period IN ('daily', 'weekly'));
        ALTER TABLE weekly_quests ADD COLUMN difficulty VARCHAR(6) NOT NULL DEFAULT 'easy' CHECK (difficulty IN ('easy', 'medium', 'hard'));
        ALTER TABLE weekly_quests ADD COLUMN period VARCHAR(6) NOT NULL DEFAULT 'weekly' CHECK (period IN ('daily', 'weekly'));
        -- Classement initial d'après la récompense en XP ; réglable ensuite sur le site.
        UPDATE quest_templates SET difficulty = CASE WHEN xp_reward <= 30 THEN 'easy' WHEN xp_reward <= 80 THEN 'medium' ELSE 'hard' END;
        UPDATE weekly_quests SET difficulty = CASE WHEN xp_reward <= 30 THEN 'easy' WHEN xp_reward <= 80 THEN 'medium' ELSE 'hard' END;
        INSERT INTO quest_templates (title, description, quest_type, target_value, xp_reward, icon, difficulty, period) VALUES
        ('Bonjour tout le monde', 'Envoyer 5 messages', 'messages', 5, 10, '👋', 'easy', 'daily'),
        ('Petit passage vocal', 'Passer 15 minutes en vocal', 'voice_minutes', 15, 10, '🎤', 'easy', 'daily'),
        ('Un petit pouce', 'Donner 3 réactions', 'reactions_given', 3, 10, '👍', 'easy', 'daily'),
        ('Conversation du jour', 'Envoyer 25 messages', 'messages', 25, 20, '💬', 'medium', 'daily'),
        ('Une heure au chaud', 'Passer 1h en vocal', 'voice_minutes', 60, 20, '🎙️', 'medium', 'daily'),
        ('Coup de pouce', 'Bumper le serveur 1 fois', 'bumps', 1, 20, '📣', 'medium', 'daily'),
        ('Moulin du jour', 'Envoyer 75 messages', 'messages', 75, 35, '📢', 'hard', 'daily'),
        ('Pilier du vocal', 'Passer 3h en vocal', 'voice_minutes', 180, 35, '📻', 'hard', 'daily');
    END IF;
END $$;

-- Tire une quête par difficulté (modèles actifs de la période) et remplace les quêtes de cette période.
CREATE OR REPLACE FUNCTION quest_deploy(p_period TEXT, p_start DATE, p_end DATE)
RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE v_count INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('quest_deploy'));
    -- Désactiver d'abord : sans modèle actif, les anciennes quêtes ne doivent pas rester payables.
    UPDATE weekly_quests SET is_active = FALSE WHERE is_active AND period = p_period;
    INSERT INTO weekly_quests (title, description, quest_type, target_value, xp_reward, icon, week_start, week_end, difficulty, period)
    SELECT DISTINCT ON (t.difficulty) t.title, t.description, t.quest_type, t.target_value, t.xp_reward, t.icon,
           p_start, p_end, t.difficulty, t.period
    FROM quest_templates t WHERE t.is_enabled AND t.period = p_period
    ORDER BY t.difficulty, random();
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;

-- Mouvement atomique. kind 'earn' : plafonné à p_cap par jour (Paris). Retourne le montant appliqué
-- (0 si le plafond est atteint ou le solde insuffisant) et le solde.
CREATE OR REPLACE FUNCTION wafi_move(p_user BIGINT, p_delta INTEGER, p_kind TEXT, p_reason TEXT,
                                     p_actor TEXT DEFAULT NULL, p_cap INTEGER DEFAULT NULL)
RETURNS TABLE (applied INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_delta   INTEGER := p_delta;
    v_today   INTEGER;
    v_since   TIMESTAMPTZ;
    v_week    TIMESTAMPTZ;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance INTO v_balance FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    -- Hors quêtes : p_cap par jour et 300 par semaine (Paris), activité et bumps confondus.
    IF p_kind IN ('earn', 'bump') AND p_cap IS NOT NULL THEN
        v_since := date_trunc('day', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        v_week := date_trunc('week', NOW() AT TIME ZONE 'Europe/Paris') AT TIME ZONE 'Europe/Paris';
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
            WHERE l.user_id = p_user AND l.kind IN ('earn', 'bump') AND l.created_at >= v_since;
        v_delta := LEAST(v_delta, p_cap - v_today);
        SELECT COALESCE(SUM(l.delta), 0) INTO v_today FROM wafi_ledger l
            WHERE l.user_id = p_user AND l.kind IN ('earn', 'bump') AND l.created_at >= v_week;
        v_delta := GREATEST(LEAST(v_delta, 300 - v_today), 0);
        -- Deux bumps payés par membre et par jour.
        IF p_kind = 'bump' AND (SELECT count(*) FROM wafi_ledger l
                WHERE l.user_id = p_user AND l.kind = 'bump' AND l.created_at >= v_since) >= 2 THEN
            v_delta := 0;
        END IF;
    END IF;
    IF v_delta = 0 OR v_balance + v_delta < 0 THEN
        RETURN QUERY SELECT 0, v_balance;
        RETURN;
    END IF;
    UPDATE wallets w SET balance = w.balance + v_delta WHERE w.user_id = p_user;
    INSERT INTO wafi_ledger (user_id, delta, kind, reason, actor)
    VALUES (p_user, v_delta, p_kind, p_reason, p_actor);
    RETURN QUERY SELECT v_delta, v_balance + v_delta;
END $$;

-- Pièces de quête versées au moment (unique) où la récompense est marquée versée.
CREATE OR REPLACE FUNCTION pay_quest_coins() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM wafi_move(NEW.user_id,
        (SELECT CASE q.difficulty WHEN 'hard' THEN 10 WHEN 'medium' THEN 6 ELSE 3 END FROM weekly_quests q WHERE q.id = NEW.quest_id),
        'quest', (SELECT 'Quête : ' || q.title FROM weekly_quests q WHERE q.id = NEW.quest_id));
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS quest_coins ON user_quest_progress;
CREATE TRIGGER quest_coins AFTER UPDATE OF xp_claimed ON user_quest_progress
    FOR EACH ROW WHEN (NEW.xp_claimed AND NOT OLD.xp_claimed) EXECUTE FUNCTION pay_quest_coins();

ALTER TABLE activity_daily ADD COLUMN IF NOT EXISTS messages INTEGER NOT NULL DEFAULT 0;
ALTER TABLE activity_daily ADD COLUMN IF NOT EXISTS coins INTEGER NOT NULL DEFAULT 0;

-- XP : message = p_amount, vocal = 10 par quart d'heure cumulé, bornée à p_cap par jour.
-- Pièces passives : vocal 1 par heure cumulée, messages 1 pour 30 récompensés (2 au plus), 5 par jour en tout.
CREATE OR REPLACE FUNCTION activity_grant(p_user BIGINT, p_source TEXT, p_amount INTEGER, p_cap INTEGER)
RETURNS TABLE (granted_xp INTEGER, coins INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_day   DATE := (NOW() AT TIME ZONE 'Europe/Paris')::date;
    v_row   activity_daily%ROWTYPE;
    v_xp    INTEGER := p_amount;
    v_coins INTEGER := 0;
    v_add   INTEGER := 0;
    v_msg   INTEGER := 0;
BEGIN
    INSERT INTO activity_daily (user_id, day) VALUES (p_user, v_day) ON CONFLICT DO NOTHING;
    SELECT * INTO v_row FROM activity_daily a WHERE a.user_id = p_user AND a.day = v_day FOR UPDATE;
    IF p_source = 'voice' THEN
        v_add := GREATEST(p_amount, 0);
        v_xp := 10 * ((v_row.voice_minutes + v_add) / 15 - v_row.voice_minutes / 15);
        v_coins := (v_row.voice_minutes + v_add) / 60 - v_row.voice_minutes / 60;
    ELSE
        v_msg := 1;
        IF (v_row.messages + 1) % 30 = 0 AND v_row.messages + 1 <= 60 THEN v_coins := 1; END IF;
    END IF;
    v_xp := GREATEST(LEAST(v_xp, p_cap - v_row.xp), 0);
    v_coins := GREATEST(LEAST(v_coins, 5 - v_row.coins), 0);
    UPDATE activity_daily a SET voice_minutes = a.voice_minutes + v_add, messages = a.messages + v_msg,
        xp = a.xp + v_xp, coins = a.coins + v_coins
        WHERE a.user_id = p_user AND a.day = v_day;
    RETURN QUERY SELECT v_xp, v_coins;
END $$;

-- Tombolas et paris tenus par le staff. Pièces internes : rien ne s'achète ni ne se convertit.
CREATE TABLE IF NOT EXISTS wafi_events (
    id           SERIAL PRIMARY KEY,
    kind         VARCHAR(8) NOT NULL CHECK (kind IN ('raffle', 'bet')),
    title        VARCHAR(150) NOT NULL,
    options      TEXT[] NOT NULL DEFAULT '{}',
    item_id      INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    ticket_price INTEGER NOT NULL DEFAULT 1 CHECK (ticket_price BETWEEN 1 AND 100),
    max_per_user INTEGER NOT NULL CHECK (max_per_user BETWEEN 1 AND 100),
    status       VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'cancelled')),
    closes_at    TIMESTAMPTZ NOT NULL,
    created_by   BIGINT,
    channel_id   BIGINT NOT NULL,
    message_id   BIGINT,
    winner_id    BIGINT,
    winning      INTEGER,
    pot          INTEGER NOT NULL DEFAULT 0,
    announced    BOOLEAN NOT NULL DEFAULT FALSE,
    closed_shown BOOLEAN NOT NULL DEFAULT FALSE  -- annonce d'un pari clos déjà mise à jour
);
CREATE TABLE IF NOT EXISTS wafi_stakes (
    event_id INTEGER NOT NULL REFERENCES wafi_events(id) ON DELETE CASCADE,
    user_id  BIGINT NOT NULL,
    choice   INTEGER NOT NULL DEFAULT 0,
    qty      INTEGER NOT NULL CHECK (qty > 0),   -- billets (tombola) ou pièces (pari)
    paid     INTEGER NOT NULL CHECK (paid > 0),  -- pièces débitées
    PRIMARY KEY (event_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_wafi_stakes_user ON wafi_stakes(user_id);  -- migration 066

-- Ordre des verrous partout : l'événement, puis les portefeuilles.
-- Le débit passe par wafi_move sur le solde réel : le portefeuille infini ne vaut pas ici.
CREATE OR REPLACE FUNCTION wafi_stake(p_user BIGINT, p_event INTEGER, p_choice INTEGER, p_qty INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_event wafi_events%ROWTYPE;
    v_stake wafi_stakes%ROWTYPE;
    v_cost  INTEGER;
    v_move  RECORD;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' OR v_event.closes_at <= NOW() THEN
        RETURN QUERY SELECT 'closed'::TEXT, 0; RETURN;
    END IF;
    IF p_qty IS NULL OR p_qty <= 0 OR p_qty > v_event.max_per_user
       OR (v_event.kind = 'bet' AND (p_choice < 0 OR p_choice >= cardinality(v_event.options))) THEN
        RETURN QUERY SELECT 'invalid'::TEXT, 0; RETURN;
    END IF;
    IF v_event.kind = 'bet' AND v_event.created_by = p_user THEN
        RETURN QUERY SELECT 'creator'::TEXT, 0; RETURN;
    END IF;
    SELECT * INTO v_stake FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_user;
    IF FOUND AND v_event.kind = 'bet' AND v_stake.choice <> p_choice THEN
        RETURN QUERY SELECT 'other_choice'::TEXT, 0; RETURN;
    END IF;
    IF COALESCE(v_stake.qty, 0) + p_qty > v_event.max_per_user THEN
        RETURN QUERY SELECT 'max'::TEXT, 0; RETURN;
    END IF;
    v_cost := CASE WHEN v_event.kind = 'raffle' THEN p_qty * v_event.ticket_price ELSE p_qty END;
    SELECT * INTO v_move FROM wafi_move(p_user, -v_cost, 'stake',
        CASE WHEN v_event.kind = 'raffle' THEN 'Tombola : ' ELSE 'Pari : ' END || v_event.title);
    IF v_move.applied = 0 THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_move.new_balance; RETURN;
    END IF;
    INSERT INTO wafi_stakes (event_id, user_id, choice, qty, paid)
    VALUES (p_event, p_user, CASE WHEN v_event.kind = 'bet' THEN p_choice ELSE 0 END, p_qty, v_cost)
    ON CONFLICT (event_id, user_id) DO UPDATE SET qty = wafi_stakes.qty + EXCLUDED.qty,
        paid = wafi_stakes.paid + EXCLUDED.paid;
    UPDATE wafi_events e SET pot = e.pot + v_cost WHERE e.id = p_event;
    RETURN QUERY SELECT 'ok'::TEXT, v_move.new_balance;
END $$;

CREATE OR REPLACE FUNCTION wafi_refund_event(p_event INTEGER, p_title TEXT) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE s RECORD;
BEGIN
    FOR s IN SELECT user_id, paid FROM wafi_stakes WHERE event_id = p_event ORDER BY user_id LOOP
        PERFORM wafi_move(s.user_id, s.paid, 'refund', 'Remboursement : ' || p_title);
    END LOOP;
END $$;

-- Annulation : statut 'cancelled', 'closed' (déjà réglé) ou 'staked' (le staff qui agit a misé sur ce pari).
CREATE OR REPLACE FUNCTION wafi_cancel(p_event INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE v_event wafi_events%ROWTYPE;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF v_event.kind = 'bet' AND EXISTS (SELECT 1 FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    PERFORM wafi_refund_event(p_event, v_event.title);
    UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
    RETURN 'cancelled';
END $$;

-- Tirage ou résultat, une seule fois, versements compris.
-- 'done', 'refunded' (pari sans gagnant), 'empty' (personne), 'closed', 'staked', 'invalid'.
CREATE OR REPLACE FUNCTION wafi_settle(p_event INTEGER, p_actor BIGINT DEFAULT NULL, p_choice INTEGER DEFAULT NULL)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event   wafi_events%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_total   BIGINT;
    v_pick    BIGINT;
    v_winner  BIGINT;
    s         RECORD;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF v_event.kind = 'bet' THEN
        IF p_choice IS NULL OR p_choice < 0 OR p_choice >= cardinality(v_event.options) THEN RETURN 'invalid'; END IF;
        IF p_actor IS NULL OR EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
            RETURN 'staked';
        END IF;
        SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice;
        IF v_total = 0 THEN
            PERFORM wafi_refund_event(p_event, v_event.title);
            UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
            RETURN 'refunded';
        END IF;
        -- Au prorata, arrondi à l'inférieur : le reste disparaît, le pari ne crée jamais de pièces.
        FOR s IN SELECT user_id, qty FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice ORDER BY user_id LOOP
            PERFORM wafi_move(s.user_id, (v_event.pot::BIGINT * s.qty / v_total)::INTEGER, 'win', 'Pari gagné : ' || v_event.title);
        END LOOP;
        UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
        RETURN 'done';
    END IF;
    -- Qui détient des billets ne choisit pas le moment du tirage (le tirage automatique n'a pas d'acteur).
    IF EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event;
    IF v_total = 0 THEN
        UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
        RETURN 'empty';
    END IF;
    v_pick := floor(random() * v_total)::BIGINT;  -- chaque billet a la même chance
    SELECT t.user_id INTO v_winner FROM (
        SELECT user_id, SUM(qty) OVER (ORDER BY user_id) AS upto FROM wafi_stakes WHERE event_id = p_event
    ) t WHERE t.upto > v_pick ORDER BY t.upto LIMIT 1;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = v_event.item_id;
    IF v_item.id IS NULL THEN
        PERFORM wafi_move(v_winner, v_event.pot, 'win', 'Tombola gagnée : ' || v_event.title);
    ELSIF EXISTS (SELECT 1 FROM shop_purchases p WHERE p.user_id = v_winner AND p.status = 'active'
                  AND (p.item_id = v_item.id OR p.role_id = v_item.role_id)) THEN
        -- Il a déjà le lot : sa valeur en pièces, sans jamais dépasser le pot.
        PERFORM wafi_move(v_winner, LEAST(v_item.price, v_event.pot), 'win', 'Tombola gagnée : ' || v_event.title);
    ELSE
        -- Un rôle gagné est attribué par la reprise des achats non servis (`repair_ungranted`).
        INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at, created_at)
        VALUES (v_winner, v_item.id, v_item.kind, v_item.name,
                -- Un rôle impossible à donner est « remboursé » : le gagnant touche sa valeur, bornée au pot.
                CASE WHEN v_item.kind = 'role' THEN LEAST(v_item.price, v_event.pot) ELSE 0 END, v_item.role_id,
                CASE WHEN v_item.duration_days IS NULL THEN NULL ELSE NOW() + make_interval(days => v_item.duration_days) END,
                NOW() - INTERVAL '3 minutes');
    END IF;
    UPDATE wafi_events e SET status = 'done', winner_id = v_winner WHERE e.id = p_event;
    RETURN 'done';
END $$;

-- Salons vocaux loués. Seules voice_rent, voice_renew et voice_refund déplacent des pièces.
ALTER TABLE shop_items DROP CONSTRAINT IF EXISTS shop_items_kind_check;
ALTER TABLE shop_items ADD CONSTRAINT shop_items_kind_check
    CHECK (kind IN ('role', 'title', 'streak_shield', 'xp_boost', 'voice_room'));
CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_items_voice_room ON shop_items (kind) WHERE kind = 'voice_room';
INSERT INTO shop_items (kind, name, description, price, duration_days)
SELECT 'voice_room', 'Salon vocal personnel', 'Ton salon vocal pendant une semaine, renouvelable.', 50, 7
WHERE NOT EXISTS (SELECT 1 FROM shop_items WHERE kind = 'voice_room');

CREATE TABLE IF NOT EXISTS voice_rentals (
    id                 SERIAL PRIMARY KEY,
    user_id            BIGINT NOT NULL,
    item_id            INTEGER REFERENCES shop_items(id) ON DELETE SET NULL,
    paid               INTEGER NOT NULL DEFAULT 0,
    channel_id         BIGINT,
    control_message_id BIGINT,
    status             VARCHAR(8) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'ended')),
    end_reason         TEXT,
    expires_at         TIMESTAMPTZ NOT NULL,
    abandoned          BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_48        BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_24        BOOLEAN NOT NULL DEFAULT FALSE,
    reminded_2         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at           TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_voice_rentals_one_open ON voice_rentals (user_id) WHERE status <> 'ended';

CREATE TABLE IF NOT EXISTS voice_rental_bans (
    user_id    BIGINT PRIMARY KEY,
    banned_by  TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS voice_room_config (
    id          BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    category_id BIGINT,
    max_active  INTEGER NOT NULL DEFAULT 10 CHECK (max_active BETWEEN 0 AND 50)
);
INSERT INTO voice_room_config (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS voice_rental_messages (
    message_id       BIGINT PRIMARY KEY,
    rental_id        INTEGER NOT NULL REFERENCES voice_rentals(id) ON DELETE CASCADE,
    author_id        BIGINT NOT NULL,
    author_name      TEXT NOT NULL,
    original_content TEXT NOT NULL,
    content          TEXT NOT NULL,
    attachments      JSONB NOT NULL DEFAULT '[]',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    edited_at        TIMESTAMPTZ,
    deleted_at       TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_voice_rental_messages ON voice_rental_messages (rental_id, message_id);

-- Un salon ne peut pas être le lot d'une tombola : il serait « gagné » sans être créé.
CREATE OR REPLACE FUNCTION voice_room_not_a_prize() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM shop_items i WHERE i.id = NEW.item_id AND i.kind = 'voice_room') THEN
        RAISE EXCEPTION 'Un salon vocal ne peut pas être un lot' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS wafi_events_no_voice_room ON wafi_events;
CREATE TRIGGER wafi_events_no_voice_room BEFORE INSERT OR UPDATE OF item_id ON wafi_events
    FOR EACH ROW EXECUTE FUNCTION voice_room_not_a_prize();

-- Statuts : rented, invalid, unavailable, banned, owned, full, funds.
CREATE OR REPLACE FUNCTION voice_rent(p_user BIGINT, p_item INTEGER, p_weeks INTEGER)
RETURNS TABLE (status TEXT, rental_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_id      INTEGER;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('voice_rent'));  -- le plafond global se compte sous verrou
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_weeks IS NULL OR p_weeks < 1 OR p_weeks > 4 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.kind = 'voice_room' AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rental_bans b WHERE b.user_id = p_user) THEN
        RETURN QUERY SELECT 'banned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rentals v WHERE v.user_id = p_user AND v.status <> 'ended') THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF (SELECT count(*) FROM voice_rentals v WHERE v.status <> 'ended')
       >= (SELECT c.max_active FROM voice_room_config c) THEN
        RETURN QUERY SELECT 'full'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price * p_weeks END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Location : ' || v_item.name);
    END IF;
    INSERT INTO voice_rentals (user_id, item_id, paid, expires_at)
    VALUES (p_user, v_item.id, v_price, NOW() + make_interval(days => 7 * p_weeks))
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'rented'::TEXT, v_id, v_balance - v_price;
END $$;

-- Statuts : renewed, invalid, not_found, banned, unavailable, too_far, funds.
CREATE OR REPLACE FUNCTION voice_renew(p_user BIGINT, p_rental INTEGER, p_weeks INTEGER)
RETURNS TABLE (status TEXT, new_balance INTEGER, new_expires_at TIMESTAMPTZ) LANGUAGE plpgsql AS $$
DECLARE
    v_rental  voice_rentals%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_until   TIMESTAMPTZ;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    -- Ordre des verrous partout : la location, puis le portefeuille.
    SELECT * INTO v_rental FROM voice_rentals v
        WHERE v.id = p_rental AND v.user_id = p_user AND v.status = 'active' AND v.expires_at > NOW() FOR UPDATE;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF p_weeks IS NULL OR p_weeks < 1 OR p_weeks > 4 THEN
        RETURN QUERY SELECT 'invalid'::TEXT, v_balance, NULL::TIMESTAMPTZ; RETURN;
    END IF;
    IF v_rental.id IS NULL THEN
        RETURN QUERY SELECT 'not_found'::TEXT, v_balance, NULL::TIMESTAMPTZ; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM voice_rental_bans b WHERE b.user_id = p_user) THEN
        RETURN QUERY SELECT 'banned'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    SELECT * INTO v_item FROM shop_items i WHERE i.kind = 'voice_room' AND i.enabled;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    v_until := v_rental.expires_at + make_interval(days => 7 * p_weeks);
    IF v_until > NOW() + INTERVAL '28 days' THEN
        RETURN QUERY SELECT 'too_far'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price * p_weeks END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, v_balance, v_rental.expires_at; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Renouvellement : ' || v_item.name);
    END IF;
    UPDATE voice_rentals v SET expires_at = v_until, paid = v.paid + v_price, abandoned = FALSE,
        reminded_48 = FALSE, reminded_24 = FALSE, reminded_2 = FALSE WHERE v.id = p_rental;
    RETURN QUERY SELECT 'renewed'::TEXT, v_balance - v_price, v_until;
END $$;

-- Salon débité mais jamais créé : la location se termine et le prix est rendu, une seule fois.
CREATE OR REPLACE FUNCTION voice_refund(p_rental INTEGER) RETURNS BOOLEAN LANGUAGE plpgsql AS $$
DECLARE
    v_rental voice_rentals%ROWTYPE;
BEGIN
    UPDATE voice_rentals v SET status = 'ended', end_reason = 'refunded', ended_at = NOW()
        WHERE v.id = p_rental AND v.status = 'pending' RETURNING * INTO v_rental;
    IF v_rental.id IS NULL THEN
        RETURN FALSE;
    END IF;
    IF v_rental.paid > 0 THEN
        PERFORM wafi_move(v_rental.user_id, v_rental.paid, 'refund', 'Remboursement : salon vocal');
    END IF;
    RETURN TRUE;
END $$;

-- wafi_buy (version 037) refuse le salon : il se loue, il ne s'achète pas.
CREATE OR REPLACE FUNCTION wafi_buy(p_user BIGINT, p_item INTEGER)
RETURNS TABLE (status TEXT, purchase_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_item    shop_items%ROWTYPE;
    v_balance INTEGER;
    v_id      INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = p_item AND i.enabled AND i.kind <> 'voice_room';
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'unavailable'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    -- Aussi par rôle : deux articles ne font pas payer deux fois le même.
    IF EXISTS (SELECT 1 FROM shop_purchases s WHERE s.user_id = p_user AND s.status = 'active'
               AND (s.item_id = p_item OR s.role_id = v_item.role_id
                    OR (v_item.kind = 'xp_boost' AND s.kind = 'xp_boost' AND s.expires_at > NOW()))) THEN
        RETURN QUERY SELECT 'owned'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE v_item.price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, -v_price, 'purchase', 'Achat : ' || v_item.name);
    END IF;
    INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at)
    VALUES (p_user, v_item.id, v_item.kind, v_item.name, v_price, v_item.role_id,
            CASE WHEN v_item.duration_days IS NULL THEN NULL
                 ELSE NOW() + make_interval(days => v_item.duration_days) END)
    RETURNING id INTO v_id;
    RETURN QUERY SELECT 'bought'::TEXT, v_id, v_balance - v_price;
END $$;

-- Un seul paiement (XP et pièces) par membre pour chaque (period, week_start, difficulty) : un redéploiement crée de
-- nouvelles quêtes, qui ne doivent pas être repayées. week_start : le jour (quêtes du jour) ou le lundi (semaine).
CREATE TABLE IF NOT EXISTS quest_payouts (
    user_id    BIGINT     NOT NULL REFERENCES user_voice_data(user_id) ON DELETE CASCADE,
    period     VARCHAR(6) NOT NULL,
    week_start DATE       NOT NULL,
    difficulty VARCHAR(6) NOT NULL,
    PRIMARY KEY (user_id, period, week_start, difficulty)
);

-- Récompenses déjà versées avant cette migration.
INSERT INTO quest_payouts (user_id, period, week_start, difficulty)
SELECT p.user_id, q.period, q.week_start, q.difficulty
FROM user_quest_progress p JOIN weekly_quests q ON q.id = p.quest_id
WHERE p.xp_claimed
ON CONFLICT DO NOTHING;

-- Là où xp_claimed bascule (bot et site) : si la clé est déjà payée, la ligne n'est pas modifiée, donc rien n'est
-- renvoyé à l'appelant (pas d'XP) et le déclencheur `quest_coins` ne part pas.
CREATE OR REPLACE FUNCTION guard_quest_payout() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO quest_payouts (user_id, period, week_start, difficulty)
    SELECT NEW.user_id, q.period, q.week_start, q.difficulty FROM weekly_quests q WHERE q.id = NEW.quest_id
    ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS quest_payout_once ON user_quest_progress;
CREATE TRIGGER quest_payout_once BEFORE UPDATE OF xp_claimed ON user_quest_progress
    FOR EACH ROW WHEN (NEW.xp_claimed AND NOT OLD.xp_claimed) EXECUTE FUNCTION guard_quest_payout();

-- Correctifs des tombolas et paris. Aucune pièce n'est créée.

-- Lot gagné (et non acheté) : le bot ne suit jamais un rôle que le gagnant avait déjà, il en verse la valeur.
ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS prize BOOLEAN NOT NULL DEFAULT FALSE;
-- Posé juste avant de donner le rôle : à la reprise, un rôle détenu vient alors de cet achat.
ALTER TABLE shop_purchases ADD COLUMN IF NOT EXISTS grant_started BOOLEAN NOT NULL DEFAULT FALSE;

-- Supprimer l'article d'une tombola ouverte changerait le lot en pot : refusé.
CREATE OR REPLACE FUNCTION shop_item_in_open_raffle() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM wafi_events e WHERE e.item_id = OLD.id AND e.kind = 'raffle' AND e.status = 'open') THEN
        RAISE EXCEPTION 'Cet article est le lot d''une tombola ouverte' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
END $$;
DROP TRIGGER IF EXISTS shop_items_open_raffle ON shop_items;
CREATE TRIGGER shop_items_open_raffle BEFORE DELETE ON shop_items
    FOR EACH ROW EXECUTE FUNCTION shop_item_in_open_raffle();

-- Annulation : qui participe ne l'annule pas, tombola comme pari (l'annulation automatique n'a pas d'acteur).
CREATE OR REPLACE FUNCTION wafi_cancel(p_event INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE v_event wafi_events%ROWTYPE;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF EXISTS (SELECT 1 FROM wafi_stakes s WHERE s.event_id = p_event AND s.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    PERFORM wafi_refund_event(p_event, v_event.title);
    UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
    RETURN 'cancelled';
END $$;

-- Comme en 040, avec : boost d'XP prolongé, lot marqué `prize`.
CREATE OR REPLACE FUNCTION wafi_settle(p_event INTEGER, p_actor BIGINT DEFAULT NULL, p_choice INTEGER DEFAULT NULL)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event   wafi_events%ROWTYPE;
    v_item    shop_items%ROWTYPE;
    v_total   BIGINT;
    v_pick    BIGINT;
    v_winner  BIGINT;
    v_boost   INTEGER;
    s         RECORD;
BEGIN
    SELECT * INTO v_event FROM wafi_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND OR v_event.status <> 'open' THEN RETURN 'closed'; END IF;
    IF v_event.kind = 'bet' THEN
        IF p_choice IS NULL OR p_choice < 0 OR p_choice >= cardinality(v_event.options) THEN RETURN 'invalid'; END IF;
        IF p_actor IS NULL OR EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
            RETURN 'staked';
        END IF;
        SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice;
        IF v_total = 0 THEN
            PERFORM wafi_refund_event(p_event, v_event.title);
            UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
            RETURN 'refunded';
        END IF;
        -- Au prorata, arrondi à l'inférieur : le reste disparaît, le pari ne crée jamais de pièces.
        FOR s IN SELECT user_id, qty FROM wafi_stakes WHERE event_id = p_event AND choice = p_choice ORDER BY user_id LOOP
            PERFORM wafi_move(s.user_id, (v_event.pot::BIGINT * s.qty / v_total)::INTEGER, 'win', 'Pari gagné : ' || v_event.title);
        END LOOP;
        UPDATE wafi_events e SET status = 'done', winning = p_choice WHERE e.id = p_event;
        RETURN 'done';
    END IF;
    -- Qui détient des billets ne choisit pas le moment du tirage (le tirage automatique n'a pas d'acteur).
    IF EXISTS (SELECT 1 FROM wafi_stakes x WHERE x.event_id = p_event AND x.user_id = p_actor) THEN
        RETURN 'staked';
    END IF;
    SELECT COALESCE(SUM(qty), 0) INTO v_total FROM wafi_stakes WHERE event_id = p_event;
    IF v_total = 0 THEN
        UPDATE wafi_events e SET status = 'cancelled' WHERE e.id = p_event;
        RETURN 'empty';
    END IF;
    v_pick := floor(random() * v_total)::BIGINT;  -- chaque billet a la même chance
    SELECT t.user_id INTO v_winner FROM (
        SELECT user_id, SUM(qty) OVER (ORDER BY user_id) AS upto FROM wafi_stakes WHERE event_id = p_event
    ) t WHERE t.upto > v_pick ORDER BY t.upto LIMIT 1;
    SELECT * INTO v_item FROM shop_items i WHERE i.id = v_event.item_id;
    IF v_item.kind = 'xp_boost' THEN
        SELECT p.id INTO v_boost FROM shop_purchases p
        WHERE p.user_id = v_winner AND p.kind = 'xp_boost' AND p.status = 'active'
        ORDER BY p.expires_at DESC LIMIT 1 FOR UPDATE;
    END IF;
    IF v_item.id IS NULL THEN
        PERFORM wafi_move(v_winner, v_event.pot, 'win', 'Tombola gagnée : ' || v_event.title);
    ELSIF v_boost IS NOT NULL THEN
        -- Un boost court déjà : le lot s'ajoute à sa suite (ou repart de maintenant s'il vient d'échoir).
        UPDATE shop_purchases p SET expires_at = GREATEST(p.expires_at, NOW()) + make_interval(days => v_item.duration_days)
        WHERE p.id = v_boost;
    ELSIF EXISTS (SELECT 1 FROM shop_purchases p WHERE p.user_id = v_winner AND p.status = 'active'
                  AND (p.item_id = v_item.id OR p.role_id = v_item.role_id)) THEN
        -- Il a déjà le lot : sa valeur en pièces, sans jamais dépasser le pot.
        PERFORM wafi_move(v_winner, LEAST(v_item.price, v_event.pot), 'win', 'Tombola gagnée : ' || v_event.title);
    ELSE
        -- Un rôle gagné est attribué par la reprise des achats non servis (`repair_ungranted`).
        INSERT INTO shop_purchases (user_id, item_id, kind, name, price, role_id, expires_at, created_at, prize)
        VALUES (v_winner, v_item.id, v_item.kind, v_item.name,
                -- Un rôle impossible à donner est « remboursé » : le gagnant touche sa valeur, bornée au pot.
                CASE WHEN v_item.kind = 'role' THEN LEAST(v_item.price, v_event.pot) ELSE 0 END, v_item.role_id,
                CASE WHEN v_item.duration_days IS NULL THEN NULL ELSE NOW() + make_interval(days => v_item.duration_days) END,
                NOW() - INTERVAL '3 minutes', TRUE);
    END IF;
    UPDATE wafi_events e SET status = 'done', winner_id = v_winner WHERE e.id = p_event;
    RETURN 'done';
END $$;

-- Publicités payantes en pièces : débit au dépôt, remboursement au refus.
CREATE TABLE IF NOT EXISTS ad_config (
    id                BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    channel_id        BIGINT,
    review_channel_id BIGINT
);
CREATE TABLE IF NOT EXISTS ad_requests (
    id         SERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    body       VARCHAR(500) NOT NULL,
    link       VARCHAR(200),
    price      INTEGER NOT NULL CHECK (price >= 0),
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'publishing', 'published', 'rejected')),
    decided_by BIGINT,
    decided_at TIMESTAMPTZ,
    message_id BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE ad_requests ADD COLUMN IF NOT EXISTS review_channel_id BIGINT;
ALTER TABLE ad_requests ADD COLUMN IF NOT EXISTS review_message_id BIGINT;
-- Une seule demande en attente par membre.
CREATE UNIQUE INDEX IF NOT EXISTS idx_ad_requests_pending ON ad_requests (user_id) WHERE status IN ('pending', 'publishing');

-- Statuts : ok, pending, cooldown (une publication tous les 14 jours), funds.
CREATE OR REPLACE FUNCTION ad_submit(p_user BIGINT, p_body TEXT, p_link TEXT, p_price INTEGER)
RETURNS TABLE (status TEXT, ad_id INTEGER, new_balance INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_balance INTEGER;
    v_free    BOOLEAN;
    v_price   INTEGER;
    v_id      INTEGER;
BEGIN
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    -- Le verrou du portefeuille sérialise deux dépôts simultanés.
    SELECT w.balance, w.infinite INTO v_balance, v_free FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status IN ('pending', 'publishing')) THEN
        RETURN QUERY SELECT 'pending'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status = 'published'
               AND a.decided_at > NOW() - INTERVAL '14 days') THEN
        RETURN QUERY SELECT 'cooldown'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    v_price := CASE WHEN v_free THEN 0 ELSE p_price END;
    IF v_balance < v_price THEN
        RETURN QUERY SELECT 'funds'::TEXT, NULL::INTEGER, v_balance; RETURN;
    END IF;
    IF v_price > 0 THEN
        UPDATE wallets w SET balance = w.balance - v_price WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason) VALUES (p_user, -v_price, 'purchase', 'Publicité');
    END IF;
    INSERT INTO ad_requests (user_id, body, link, price) VALUES (p_user, p_body, p_link, v_price) RETURNING id INTO v_id;
    RETURN QUERY SELECT 'ok'::TEXT, v_id, v_balance - v_price;
END $$;

-- Refuse et rembourse en une fois ; FALSE si la demande n'était plus en attente.
CREATE OR REPLACE FUNCTION ad_reject(p_id INTEGER, p_actor BIGINT DEFAULT NULL) RETURNS BOOLEAN LANGUAGE plpgsql AS $$
DECLARE v_ad ad_requests%ROWTYPE;
BEGIN
    UPDATE ad_requests a SET status = 'rejected', decided_by = p_actor, decided_at = NOW()
        WHERE a.id = p_id AND a.status = 'pending' RETURNING * INTO v_ad;
    IF NOT FOUND THEN RETURN FALSE; END IF;
    IF v_ad.price > 0 THEN
        PERFORM wafi_move(v_ad.user_id, v_ad.price, 'refund', 'Remboursement : publicité');
    END IF;
    RETURN TRUE;
END $$;

-- Ancienneté des membres. Données personnelles : effaçable sur demande (RGPD) :
-- DELETE FROM member_tenure WHERE user_id = … (tenure_milestones, sans date d'arrivée, est gardée
-- pour ne pas féliciter à nouveau ; l'effacer aussi relancerait les annonces).
-- member_tenure : une ligne par membre, joined_at jamais écrasé (ON CONFLICT DO NOTHING côté bot).
CREATE TABLE IF NOT EXISTS member_tenure (
    user_id     BIGINT PRIMARY KEY,
    joined_at   TIMESTAMPTZ NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('discord_backfill', 'join_event')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- tenure_milestones : un palier (années pleines) atteint par membre, annoncé une seule fois.
CREATE TABLE IF NOT EXISTS tenure_milestones (
    user_id     BIGINT NOT NULL,
    years       SMALLINT NOT NULL CHECK (years > 0),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    announced   BOOLEAN NOT NULL,
    PRIMARY KEY (user_id, years)
);

-- Anniversaires : jour et mois seulement, jamais l'année. Effacement RGPD : DELETE FROM birthdays
-- (/anniversaire retirer) ; birthday_payouts et wafi_ledger restent (écritures comptables).
CREATE TABLE IF NOT EXISTS birthdays (
    user_id    BIGINT PRIMARY KEY,
    day        SMALLINT NOT NULL,
    month      SMALLINT NOT NULL,
    set_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT birthdays_date_check CHECK (
        month BETWEEN 1 AND 12 AND day >= 1 AND day <=
        CASE WHEN month = 2 THEN 29 WHEN month IN (4, 6, 9, 11) THEN 30 ELSE 31 END)
);

-- Dernier changement de date (sans la date) : gardé après un retrait, sinon retirer puis
-- redéfinir contournerait la limite des 30 jours.
CREATE TABLE IF NOT EXISTS birthday_changes (
    user_id    BIGINT PRIMARY KEY,
    changed_at TIMESTAMPTZ NOT NULL
);

-- Une ligne par membre et par année civile : un seul cadeau. Porte aussi le rôle à retirer et l'annonce.
CREATE TABLE IF NOT EXISTS birthday_payouts (
    user_id      BIGINT NOT NULL,
    year         SMALLINT NOT NULL,
    amount       INTEGER NOT NULL,
    paid_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    role_id      BIGINT,
    role_until   TIMESTAMPTZ,
    role_removed BOOLEAN NOT NULL DEFAULT FALSE,
    announced    BOOLEAN NOT NULL DEFAULT FALSE,
    role_given   BOOLEAN NOT NULL DEFAULT FALSE,
    notified     BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (user_id, year)
);

-- Statut 'invalid', 'unchanged', 'too_soon' ou 'ok' ; une date modifiable tous les 30 jours.
CREATE OR REPLACE FUNCTION birthday_set(p_user BIGINT, p_day INT, p_month INT)
RETURNS TABLE (status TEXT, next_change TIMESTAMPTZ) LANGUAGE plpgsql AS $$
DECLARE
    v_row     birthdays%ROWTYPE;
    v_found   BOOLEAN;
    v_changed TIMESTAMPTZ;
BEGIN
    IF p_day IS NULL OR p_month IS NULL OR p_month NOT BETWEEN 1 AND 12 OR p_day < 1
       OR p_day > (CASE WHEN p_month = 2 THEN 29 WHEN p_month IN (4, 6, 9, 11) THEN 30 ELSE 31 END) THEN
        RETURN QUERY SELECT 'invalid'::TEXT, NULL::TIMESTAMPTZ;
        RETURN;
    END IF;
    -- Le verrou de cette ligne sérialise les demandes d'un même membre.
    INSERT INTO birthday_changes (user_id, changed_at) VALUES (p_user, 'epoch')
    ON CONFLICT (user_id) DO NOTHING;
    SELECT c.changed_at INTO v_changed FROM birthday_changes c WHERE c.user_id = p_user FOR UPDATE;
    SELECT * INTO v_row FROM birthdays b WHERE b.user_id = p_user;
    v_found := FOUND;
    IF v_found AND v_row.day = p_day AND v_row.month = p_month THEN
        RETURN QUERY SELECT 'unchanged'::TEXT, v_changed + INTERVAL '30 days';
    ELSIF v_changed > now() - INTERVAL '30 days' THEN
        RETURN QUERY SELECT 'too_soon'::TEXT, v_changed + INTERVAL '30 days';
    ELSE
        INSERT INTO birthdays (user_id, day, month) VALUES (p_user, p_day, p_month)
        ON CONFLICT (user_id) DO UPDATE SET day = p_day, month = p_month, updated_at = now();
        UPDATE birthday_changes c SET changed_at = now() WHERE c.user_id = p_user;
        RETURN QUERY SELECT 'ok'::TEXT, now() + INTERVAL '30 days';
    END IF;
END $$;

-- Cadeau annuel, hors plafonds de wafi_move ; statut 'paid' ou 'already'. Portefeuille infini : 0 pièce.
CREATE OR REPLACE FUNCTION birthday_gift(p_user BIGINT, p_year INT, p_amount INT DEFAULT 100)
RETURNS TABLE (status TEXT, amount INTEGER) LANGUAGE plpgsql AS $$
DECLARE
    v_infinite BOOLEAN;
    v_amount   INTEGER := p_amount;
BEGIN
    INSERT INTO birthday_payouts AS p (user_id, year, amount) VALUES (p_user, p_year, p_amount)
    ON CONFLICT (user_id, year) DO NOTHING;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'already'::TEXT, p.amount FROM birthday_payouts p
            WHERE p.user_id = p_user AND p.year = p_year;
        RETURN;
    END IF;
    INSERT INTO wallets (user_id) VALUES (p_user) ON CONFLICT (user_id) DO NOTHING;
    SELECT w.infinite INTO v_infinite FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF v_infinite THEN
        v_amount := 0;
        UPDATE birthday_payouts p SET amount = 0 WHERE p.user_id = p_user AND p.year = p_year;
    ELSE
        UPDATE wallets w SET balance = w.balance + v_amount WHERE w.user_id = p_user;
        INSERT INTO wafi_ledger (user_id, delta, kind, reason)
        VALUES (p_user, v_amount, 'birthday', 'Anniversaire ' || p_year);
    END IF;
    RETURN QUERY SELECT 'paid'::TEXT, v_amount;
END $$;

-- Événements communautaires (chantier 4, livraison 3). `events` désigne déjà les tombolas et paris.
-- La base porte tout l'état ; le bot seul agit sur Discord et le rattrape après un redémarrage.
CREATE TABLE IF NOT EXISTS community_event_config (
    id                  BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    announce_channel_id BIGINT,
    category_id         BIGINT,
    max_minutes         INTEGER NOT NULL DEFAULT 240 CHECK (max_minutes BETWEEN 15 AND 240)
);
INSERT INTO community_event_config (id) VALUES (TRUE) ON CONFLICT (id) DO NOTHING;
-- Événements ouverts aux membres (migration 052) : limites réglables, le staff n'y est pas soumis.
ALTER TABLE community_event_config
    ADD COLUMN IF NOT EXISTS member_creation   BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS member_weekly_max INTEGER NOT NULL DEFAULT 3 CHECK (member_weekly_max >= 0),
    ADD COLUMN IF NOT EXISTS member_day_max    INTEGER NOT NULL DEFAULT 1 CHECK (member_day_max >= 0),
    ADD COLUMN IF NOT EXISTS day_max           INTEGER NOT NULL DEFAULT 3 CHECK (day_max >= 0);

CREATE TABLE IF NOT EXISTS community_events (
    id               SERIAL PRIMARY KEY,
    guild_id         BIGINT NOT NULL,
    title            TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 100),
    description      TEXT NOT NULL DEFAULT '' CHECK (char_length(description) <= 1000),
    game_key         TEXT REFERENCES site_games(key) ON DELETE SET NULL,
    starts_at        TIMESTAMPTZ NOT NULL,
    ends_at          TIMESTAMPTZ NOT NULL,
    capacity         INTEGER CHECK (capacity BETWEEN 1 AND 99),
    organizer_id     BIGINT,
    status           TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'done', 'cancelled')),
    channel_id       BIGINT,
    message_id       BIGINT,
    thread_id        BIGINT,
    voice_channel_id BIGINT,
    start_announced  BOOLEAN NOT NULL DEFAULT FALSE,
    warned           BOOLEAN NOT NULL DEFAULT FALSE,
    closed_at        TIMESTAMPTZ,
    report           JSONB,
    report_published BOOLEAN NOT NULL DEFAULT FALSE,
    transcript       JSONB,
    transcript_at    TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT community_events_range CHECK (
        ends_at - starts_at BETWEEN INTERVAL '15 minutes' AND INTERVAL '4 hours')
);
CREATE INDEX IF NOT EXISTS idx_community_events_status ON community_events (status, starts_at);

-- 'yes' = « Je viens » (compte dans les places), 'maybe' = « Peut-être ». « Je ne viens plus » efface la ligne.
-- signed_at : première réponse ; yes_at : passage à « Je viens » (un rappel déjà passé n'est pas envoyé).
CREATE TABLE IF NOT EXISTS community_event_signups (
    event_id  INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    answer    TEXT NOT NULL CHECK (answer IN ('yes', 'maybe')),
    signed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    yes_at    TIMESTAMPTZ,
    PRIMARY KEY (event_id, user_id)
);

-- Indépendante des inscriptions : se retirer puis revenir ne rejoue aucun rappel.
CREATE TABLE IF NOT EXISTS community_event_reminders (
    event_id INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id  BIGINT NOT NULL,
    kind     TEXT NOT NULL CHECK (kind IN ('day', 'hour', 'start')),
    sent_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, user_id, kind)
);

-- Présence seule : aucun message du salon n'est conservé.
CREATE TABLE IF NOT EXISTS community_event_presence (
    id        BIGSERIAL PRIMARY KEY,
    event_id  INTEGER NOT NULL REFERENCES community_events(id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL,
    left_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS community_event_presence_open
    ON community_event_presence (event_id, user_id) WHERE left_at IS NULL;

-- Réponse 'yes', 'maybe' ou 'no'. Statut : 'ok', 'invalid', 'not_found', 'cancelled', 'ended',
-- 'started' (les inscriptions ferment au début) ou 'full'. Le verrou de ligne sur l'événement
-- empêche le site et Discord de dépasser la capacité.
CREATE OR REPLACE FUNCTION community_event_signup(p_event INT, p_user BIGINT, p_answer TEXT)
RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE
    v_event community_events%ROWTYPE;
    v_taken INTEGER;
BEGIN
    IF p_answer IS NULL OR p_answer NOT IN ('yes', 'maybe', 'no') THEN
        RETURN 'invalid';
    END IF;
    SELECT * INTO v_event FROM community_events e WHERE e.id = p_event FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'not_found';
    ELSIF v_event.status = 'cancelled' THEN
        RETURN 'cancelled';
    ELSIF v_event.status = 'done' OR v_event.ends_at <= clock_timestamp() THEN
        RETURN 'ended';
    ELSIF v_event.starts_at <= clock_timestamp() THEN
        RETURN 'started';
    END IF;
    IF p_answer = 'no' THEN
        DELETE FROM community_event_signups s WHERE s.event_id = p_event AND s.user_id = p_user;
        RETURN 'ok';
    END IF;
    IF p_answer = 'yes' AND v_event.capacity IS NOT NULL THEN
        SELECT count(*) INTO v_taken FROM community_event_signups s
            WHERE s.event_id = p_event AND s.answer = 'yes' AND s.user_id <> p_user;
        IF v_taken >= v_event.capacity THEN
            RETURN 'full';
        END IF;
    END IF;
    INSERT INTO community_event_signups AS s (event_id, user_id, answer, signed_at, yes_at)
    VALUES (p_event, p_user, p_answer, clock_timestamp(),
            CASE WHEN p_answer = 'yes' THEN clock_timestamp() END)
    ON CONFLICT (event_id, user_id) DO UPDATE SET
        answer = EXCLUDED.answer,
        yes_at = CASE WHEN EXCLUDED.answer <> 'yes' THEN NULL
                      WHEN s.answer = 'yes' THEN s.yes_at
                      ELSE EXCLUDED.yes_at END;
    RETURN 'ok';
END $$;

-- Chantier 5 : suggestions avec votes. Idempotente.
CREATE TABLE IF NOT EXISTS suggestions (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT,
    content     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'considered', 'approved', 'rejected', 'done')),
    channel_id  BIGINT,
    message_id  BIGINT,
    thread_id   BIGINT,
    staff_note  TEXT,
    decided_by  BIGINT,
    decided_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_suggestions_user ON suggestions (user_id, created_at);

CREATE TABLE IF NOT EXISTS suggestion_votes (
    suggestion_id INTEGER NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    user_id       BIGINT NOT NULL,
    vote          SMALLINT NOT NULL CHECK (vote IN (1, -1)),
    PRIMARY KEY (suggestion_id, user_id)
);

-- Chantier 7 : alertes live Twitch / nouvelles vidéos YouTube. Idempotente.
CREATE TABLE IF NOT EXISTS live_sources (
    id                 SERIAL PRIMARY KEY,
    guild_id           BIGINT NOT NULL,
    platform           TEXT NOT NULL CHECK (platform IN ('twitch', 'youtube')),
    external_id        TEXT NOT NULL,           -- login Twitch (minuscules) ou identifiant de chaîne YouTube (UC…)
    display_name       TEXT NOT NULL,
    discord_channel_id BIGINT NOT NULL,
    ping_role_id       BIGINT,
    seeded             BOOLEAN NOT NULL DEFAULT FALSE,  -- YouTube : le premier passage note l'existant sans l'annoncer
    created_by         BIGINT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, external_id, discord_channel_id)
);

-- Une ligne par annonce faite : jamais deux fois la même diffusion ou la même vidéo.
CREATE TABLE IF NOT EXISTS live_announced (
    source_id    INTEGER NOT NULL REFERENCES live_sources(id) ON DELETE CASCADE,
    item_id      TEXT NOT NULL,
    announced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (source_id, item_id)
);

-- Streamers : message d'annonce dédié et pause par fiche, réglés sur le site (migration 059). Idempotente.
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS message    TEXT;                          -- NULL : message par défaut
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS enabled    BOOLEAN NOT NULL DEFAULT TRUE; -- FALSE : en pause, rien n'est annoncé
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS updated_by BIGINT;
ALTER TABLE live_sources ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'live_sources_message_len') THEN
        ALTER TABLE live_sources ADD CONSTRAINT live_sources_message_len CHECK (char_length(message) <= 1000);
    END IF;
END $$;

-- ─── Purge RGPD (migration 063) ─────────────────────────────────
-- Oubli des pièces d'un membre parti, appelé par la seule purge (web-api). Statuts :
-- 'ok', 'open_stake' (mise sur une tombola ou un pari ouvert), 'pending_ad' (publicité non tranchée).
-- Rien n'est modifié tant que le statut n'est pas 'ok'. Le portefeuille est verrouillé d'abord : un achat ou
-- une mise en cours se termine avant la vérification (même ordre que wafi_stake : l'événement n'est lu, pas verrouillé).
CREATE OR REPLACE FUNCTION wafi_forget(p_user BIGINT) RETURNS TEXT LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
    PERFORM 1 FROM wallets w WHERE w.user_id = p_user FOR UPDATE;
    IF EXISTS (SELECT 1 FROM wafi_stakes s JOIN wafi_events e ON e.id = s.event_id
                WHERE s.user_id = p_user AND e.status = 'open') THEN
        RETURN 'open_stake';
    END IF;
    IF EXISTS (SELECT 1 FROM ad_requests a WHERE a.user_id = p_user AND a.status IN ('pending', 'publishing')) THEN
        RETURN 'pending_ad';
    END IF;
    DELETE FROM wafi_stakes s WHERE s.user_id = p_user;
    DELETE FROM wafi_ledger l WHERE l.user_id = p_user;
    DELETE FROM birthday_payouts b WHERE b.user_id = p_user;
    UPDATE wafi_events e SET winner_id = NULL WHERE e.winner_id = p_user;
    DELETE FROM wallets w WHERE w.user_id = p_user;
    RETURN 'ok';
END $$;
