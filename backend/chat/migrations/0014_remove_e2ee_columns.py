from django.db import migrations


def remove_e2ee_schema(apps, schema_editor):
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    cursor,
                    "chat_message",
                )
            }
            if "encrypted" in columns:
                cursor.execute("ALTER TABLE chat_message DROP COLUMN encrypted")
            if "encryption_iv" in columns:
                cursor.execute("ALTER TABLE chat_message DROP COLUMN encryption_iv")
        else:
            cursor.execute(
                "ALTER TABLE chat_message DROP COLUMN IF EXISTS encrypted"
            )
            cursor.execute(
                "ALTER TABLE chat_message DROP COLUMN IF EXISTS encryption_iv"
            )
        cursor.execute("DROP TABLE IF EXISTS chat_userencryptionkey")


class Migration(migrations.Migration):
    dependencies = [
        ("chat", "0012_callsession"),
    ]

    operations = [
        migrations.RunPython(
            remove_e2ee_schema,
            migrations.RunPython.noop,
        ),
    ]
