from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('core', '0010_client_workspace_link_synthetic')]
    operations = [migrations.RunSQL("""
        CREATE TABLE core_auth_throttle (
            bucket varchar(96) PRIMARY KEY,
            attempts integer NOT NULL CHECK (attempts >= 0),
            cleared integer NOT NULL DEFAULT 0 CHECK (cleared BETWEEN 0 AND attempts),
            expires_at timestamptz NOT NULL
        );
        CREATE INDEX core_auth_throttle_expiry ON core_auth_throttle (expires_at);
    """, "DROP TABLE core_auth_throttle;")]
