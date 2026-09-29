from alembic import op

revision = "0021"
down_revision = "0020"


def upgrade():
    op.execute("""
CREATE TABLE instagram_accounts (
	id UUID NOT NULL,
	user_id UUID NOT NULL,
	ig_id VARCHAR(100) NOT NULL,
	oauth_user_id VARCHAR(100) NOT NULL,
	username VARCHAR(150) NOT NULL,
	token_encrypted TEXT NOT NULL,
	token_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	token_refreshed_at TIMESTAMP WITH TIME ZONE NOT NULL,
	status VARCHAR(30) NOT NULL,
	error TEXT,
	last_webhook_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id),
	UNIQUE (ig_id)
)
""")
    op.execute("""
CREATE INDEX ix_instagram_accounts_user_id ON instagram_accounts (user_id)
""")
    op.execute("""
CREATE TABLE instagram_oauth_states (
	state_hash VARCHAR(64) NOT NULL,
	user_id UUID NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (state_hash),
	FOREIGN KEY(user_id) REFERENCES users (id)
)
""")
    op.execute("""
CREATE TABLE instagram_rules (
	id UUID NOT NULL,
	user_id UUID NOT NULL,
	account_id UUID NOT NULL,
	name VARCHAR(150) NOT NULL,
	media_id VARCHAR(100) NOT NULL,
	media_label TEXT NOT NULL,
	keywords JSONB NOT NULL,
	match_mode VARCHAR(20) NOT NULL,
	message_template TEXT NOT NULL,
	offer_id UUID,
	link_url TEXT,
	marketplace VARCHAR(50) NOT NULL,
	affiliate_generated_at TIMESTAMP WITH TIME ZONE,
	active BOOLEAN NOT NULL,
	deleted BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id),
	FOREIGN KEY(account_id) REFERENCES instagram_accounts (id),
	FOREIGN KEY(offer_id) REFERENCES offers (id)
)
""")
    op.execute("""
CREATE INDEX ix_instagram_rules_user_id ON instagram_rules (user_id)
""")
    op.execute("""
CREATE TABLE instagram_replies (
	id UUID NOT NULL,
	user_id UUID NOT NULL,
	account_id UUID NOT NULL,
	rule_id UUID,
	comment_id VARCHAR(100) NOT NULL,
	media_id VARCHAR(100) NOT NULL,
	comment_text TEXT NOT NULL,
	commenter_id VARCHAR(100) NOT NULL,
	status VARCHAR(30) NOT NULL,
	message_text TEXT,
	message_id VARCHAR(500),
	error TEXT,
	available_at TIMESTAMP WITH TIME ZONE NOT NULL,
	attempts INTEGER NOT NULL,
	sent_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (account_id, comment_id),
	FOREIGN KEY(user_id) REFERENCES users (id),
	FOREIGN KEY(account_id) REFERENCES instagram_accounts (id),
	FOREIGN KEY(rule_id) REFERENCES instagram_rules (id)
)
""")
    op.execute("""
CREATE INDEX ix_instagram_replies_status ON instagram_replies (status)
""")
    op.execute("""
CREATE INDEX ix_instagram_replies_user_id ON instagram_replies (user_id)
""")


def downgrade():
    op.drop_table("instagram_replies")
    op.drop_table("instagram_rules")
    op.drop_table("instagram_oauth_states")
    op.drop_table("instagram_accounts")
