"""database tools

Tools can now be HTTP requests or database queries, told apart by a "kind" in their spec. Specs
stored before (tools, frozen agent versions, call configurations) are HTTP tools and get
"kind": "http". Agent definitions and call configurations name the organization's tools
"custom_tools" instead of "http_tools", since they are no longer only HTTP tools.

Downgrading removes database tools (the earlier schema cannot express them) and drops them from
agent definitions.

Revision ID: 4e7688eb203f
Revises: e1f911a42a71
Create Date: 2026-12-26 18:53:17.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "4e7688eb203f"
down_revision: str | None = "e1f911a42a71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""UPDATE tools SET spec = spec || '{"kind": "http"}'::jsonb""")
    op.execute(
        """
        UPDATE agent_versions SET tool_snapshots = COALESCE(
            (SELECT jsonb_agg(
                        jsonb_set(s, '{spec}', (s -> 'spec') || '{"kind": "http"}'::jsonb)
                        ORDER BY position)
             FROM jsonb_array_elements(tool_snapshots) WITH ORDINALITY AS item(s, position)),
            '[]'::jsonb)
        WHERE tool_snapshots IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE agent_versions
        SET definition = (definition - 'http_tools')
            || jsonb_build_object('custom_tools', definition -> 'http_tools')
        WHERE definition ? 'http_tools'
        """
    )
    op.execute(
        """
        UPDATE call_config_snapshots
        SET config = (config - 'http_tools') || jsonb_build_object('custom_tools', COALESCE(
            (SELECT jsonb_agg(
                        jsonb_set(s, '{spec}', (s -> 'spec') || '{"kind": "http"}'::jsonb)
                        ORDER BY position)
             FROM jsonb_array_elements(config -> 'http_tools')
                  WITH ORDINALITY AS item(s, position)),
            '[]'::jsonb))
        WHERE config ? 'http_tools'
        """
    )


def downgrade() -> None:
    # Database tools cannot be expressed before this revision: drop them from definitions,
    # frozen versions and call configurations, then delete them.
    op.execute(
        """
        UPDATE agent_versions SET definition = jsonb_set(definition, '{custom_tools}', COALESCE(
            (SELECT jsonb_agg(item.tool_id ORDER BY item.position)
             FROM jsonb_array_elements(definition -> 'custom_tools')
                  WITH ORDINALITY AS item(tool_id, position)
             WHERE NOT EXISTS (
                 SELECT 1 FROM tools
                 WHERE tools.id::text = item.tool_id #>> '{}'
                   AND tools.spec ->> 'kind' = 'database')),
            '[]'::jsonb))
        WHERE definition ? 'custom_tools'
        """
    )
    op.execute("DELETE FROM tools WHERE spec ->> 'kind' = 'database'")
    op.execute("UPDATE tools SET spec = spec - 'kind'")
    op.execute(
        """
        UPDATE agent_versions SET tool_snapshots = COALESCE(
            (SELECT jsonb_agg(jsonb_set(s, '{spec}', (s -> 'spec') - 'kind') ORDER BY position)
             FROM jsonb_array_elements(tool_snapshots) WITH ORDINALITY AS item(s, position)
             WHERE s #>> '{spec,kind}' = 'http'),
            '[]'::jsonb)
        WHERE tool_snapshots IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE agent_versions
        SET definition = (definition - 'custom_tools')
            || jsonb_build_object('http_tools', definition -> 'custom_tools')
        WHERE definition ? 'custom_tools'
        """
    )
    op.execute(
        """
        UPDATE call_config_snapshots
        SET config = (config - 'custom_tools') || jsonb_build_object('http_tools', COALESCE(
            (SELECT jsonb_agg(jsonb_set(s, '{spec}', (s -> 'spec') - 'kind') ORDER BY position)
             FROM jsonb_array_elements(config -> 'custom_tools')
                  WITH ORDINALITY AS item(s, position)
             WHERE s #>> '{spec,kind}' = 'http'),
            '[]'::jsonb))
        WHERE config ? 'custom_tools'
        """
    )
