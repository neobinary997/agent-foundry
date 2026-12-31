CREATE TABLE skill (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(64) NOT NULL UNIQUE,
    description VARCHAR(1024) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    version INTEGER NOT NULL DEFAULT 1,
    resource_count INTEGER NOT NULL
);

CREATE TABLE skill_version (
    skill_id BIGINT NOT NULL,
    version INTEGER NOT NULL,
    markdown TEXT NOT NULL,
    PRIMARY KEY (skill_id, version)
);

CREATE TABLE skill_resource (
    skill_id BIGINT NOT NULL,
    version INTEGER NOT NULL,
    path VARCHAR(255) NOT NULL,
    content BYTEA NOT NULL,
    readable BOOLEAN NOT NULL,
    PRIMARY KEY (skill_id, version, path)
);

CREATE TABLE agent_skill_binding (
    agent_id BIGINT NOT NULL,
    skill_id BIGINT NOT NULL,
    PRIMARY KEY (agent_id, skill_id)
);
CREATE INDEX idx_agent_skill_binding_skill ON agent_skill_binding (skill_id);
