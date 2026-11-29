
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

from core import settings


class LoadDjangoSecretKeyTests(TestCase):

    @patch.dict(os.environ, {"SECRET_KEY": "test-secret"}, clear=True)
    def test_secret_key_from_environment(self):
        self.assertEqual(
            settings.load_django_secret_key(),
            "test-secret"
        )

    @patch.dict(
        os.environ,
        {
            "SECRET_KEY": "",
            "OPENBAO_ENABLED": "false",
        },
        clear=True,
    )
    def test_secret_key_missing_raises_error(self):
        with self.assertRaises(RuntimeError) as context:
            settings.load_django_secret_key()

        self.assertIn("SECRET_KEY ist nicht gesetzt", str(context.exception))

    @patch.dict(
        os.environ,
        {
            "SECRET_KEY": "",
            "OPENBAO_ENABLED": "true",
        },
        clear=True,
    )
    @patch("paas.openbao_client.OpenBaoClient")
    def test_secret_key_from_openbao(self, mock_client_class):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {
            "SECRET_KEY": "openbao-secret"
        }

        result = settings.load_django_secret_key()

        self.assertEqual(result, "openbao-secret")
        mock_client.read_secret.assert_called_once_with(
            "privycloud/application/django"
        )
        mock_client.close.assert_called_once()

    @patch.dict(
        os.environ,
        {
            "SECRET_KEY": "",
            "OPENBAO_ENABLED": "true",
        },
        clear=True,
    )
    @patch("paas.openbao_client.OpenBaoClient")
    def test_secret_key_missing_in_openbao_secret(self, mock_client_class):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {}

        with self.assertRaises(RuntimeError) as context:
            settings.load_django_secret_key()

        self.assertIn("SECRET_KEY fehlt", str(context.exception))
        mock_client.close.assert_called_once()

    @patch.dict(
        os.environ,
        {
            "SECRET_KEY": "",
            "OPENBAO_ENABLED": "true",
        },
        clear=True,
    )
    @patch("paas.openbao_client.OpenBaoClient")
    def test_secret_key_openbao_error(self, mock_client_class):
        from paas.openbao_client import OpenBaoError

        mock_client = mock_client_class.return_value
        mock_client.read_secret.side_effect = OpenBaoError("connection error")

        with self.assertRaises(RuntimeError) as context:
            settings.load_django_secret_key()

        self.assertIn(
            "nicht aus OpenBAO geladen",
            str(context.exception)
        )
        mock_client.close.assert_called_once()


class DatabaseConfigTests(TestCase):

    @patch.object(settings, "DB_ENGINE", "django.db.backends.sqlite3")
    @patch.dict(os.environ, {"DB_NAME": "/tmp/test.sqlite3"}, clear=True)
    def test_sqlite_configuration(self):
        result = settings.get_database_config()

        self.assertEqual(
            result,
            {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": "/tmp/test.sqlite3",
            }
        )

    @patch.object(settings, "DB_ENGINE", "django.db.backends.sqlite3")
    @patch.dict(os.environ, {}, clear=True)
    def test_sqlite_default_database_path(self):
        result = settings.get_database_config()

        self.assertEqual(
            result["NAME"],
            settings.BASE_DIR / "db/db.sqlite3"
        )

    @patch.object(settings, "DB_ENGINE", "django.db.backends.postgresql")
    @patch.dict(
        os.environ,
        {
            "DB_NAME": "testdb",
            "DB_USER": "testuser",
            "DB_PASSWORD": "testpassword",
            "DB_HOST": "localhost",
            "DB_PORT": "5432",
        },
        clear=True,
    )
    def test_postgresql_configuration_from_environment(self):
        result = settings.get_database_config()

        self.assertEqual(result["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(result["NAME"], "testdb")
        self.assertEqual(result["USER"], "testuser")
        self.assertEqual(result["PASSWORD"], "testpassword")
        self.assertEqual(result["HOST"], "localhost")
        self.assertEqual(result["PORT"], "5432")
        self.assertEqual(result["CONN_MAX_AGE"], 60)
        self.assertEqual(result["OPTIONS"], {})

    @patch.object(settings, "DB_ENGINE", "django.db.backends.postgresql")
    @patch.object(settings, "is_openbao_enabled", return_value=False)
    @patch.dict(os.environ, {}, clear=True)
    def test_postgresql_missing_environment_variables(
        self, mock_openbao
    ):
        with self.assertRaises(RuntimeError) as context:
            settings.get_database_config()

        self.assertIn(
            "PostgreSQL-Konfiguration unvollständig",
            str(context.exception)
        )

    @patch.object(settings, "DB_ENGINE", "django.db.backends.postgresql")
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch.dict(os.environ, {}, clear=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_postgresql_configuration_from_openbao(
        self, mock_client_class, mock_openbao
    ):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {
            "DB_NAME": "testdb",
            "DB_USER": "testuser",
            "DB_PASSWORD": "secret",
            "DB_HOST": "postgres",
            "DB_PORT": 5432,
        }

        result = settings.get_database_config()

        self.assertEqual(result["NAME"], "testdb")
        self.assertEqual(result["USER"], "testuser")
        self.assertEqual(result["PASSWORD"], "secret")
        self.assertEqual(result["HOST"], "postgres")
        self.assertEqual(result["PORT"], "5432")
        mock_client.close.assert_called_once()

    @patch.object(settings, "DB_ENGINE", "django.db.backends.postgresql")
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch.dict(os.environ, {}, clear=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_postgresql_incomplete_openbao_secret(
        self, mock_client_class, mock_openbao
    ):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {
            "DB_NAME": "testdb"
        }

        with self.assertRaises(RuntimeError) as context:
            settings.get_database_config()

        self.assertIn("OpenBAO-Datenbank-Secret unvollständig", str(context.exception))
        mock_client.close.assert_called_once()

    @patch.object(settings, "DB_ENGINE", "django.db.backends.postgresql")
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch.dict(os.environ, {}, clear=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_postgresql_openbao_error(
        self, mock_client_class, mock_openbao
    ):
        from paas.openbao_client import OpenBaoError

        mock_client = mock_client_class.return_value
        mock_client.read_secret.side_effect = OpenBaoError("connection error")

        with self.assertRaises(RuntimeError) as context:
            settings.get_database_config()

        self.assertIn(
            "nicht aus OpenBAO geladen",
            str(context.exception)
        )
        mock_client.close.assert_called_once()

    @patch.object(settings, "DB_ENGINE", "unsupported.engine")
    def test_unsupported_database_engine(self):
        with self.assertRaises(RuntimeError) as context:
            settings.get_database_config()

        self.assertIn(
            "Nicht unterstützte Datenbank-Engine",
            str(context.exception)
        )


class RedisConfigTests(TestCase):

    @patch.dict(
        os.environ,
        {
            "REDIS_SERVER_IP": "127.0.0.1",
            "REDIS_SERVER_PORT": "6379",
            "REDIS_SERVER_DB": "2",
        },
        clear=True,
    )
    def test_redis_configuration_from_environment(self):
        result = settings.get_redis_config()

        self.assertEqual(
            result,
            {
                "REDIS_SERVER_IP": "127.0.0.1",
                "REDIS_SERVER_PORT": "6379",
                "REDIS_SERVER_DB": "2",
            }
        )

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(settings, "is_openbao_enabled", return_value=False)
    def test_redis_missing_environment_variables(self, mock_openbao):
        with self.assertRaises(RuntimeError) as context:
            settings.get_redis_config()

        self.assertIn(
            "Redis-Konfiguration unvollständig",
            str(context.exception)
        )

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_redis_configuration_from_openbao(
        self, mock_client_class, mock_openbao
    ):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {
            "REDIS_SERVER_IP": "redis",
            "REDIS_SERVER_PORT": 6379,
            "REDIS_SERVER_DB": 3,
        }

        result = settings.get_redis_config()

        self.assertEqual(
            result,
            {
                "REDIS_SERVER_IP": "redis",
                "REDIS_SERVER_PORT": "6379",
                "REDIS_SERVER_DB": "3",
            }
        )

        mock_client.close.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_redis_incomplete_openbao_secret(
        self, mock_client_class, mock_openbao
    ):
        mock_client = mock_client_class.return_value
        mock_client.read_secret.return_value = {
            "REDIS_SERVER_IP": "redis"
        }

        with self.assertRaises(RuntimeError) as context:
            settings.get_redis_config()

        self.assertIn(
            "OpenBAO-Redis-Secret unvollständig",
            str(context.exception)
        )
        mock_client.close.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(settings, "is_openbao_enabled", return_value=True)
    @patch("paas.openbao_client.OpenBaoClient")
    def test_redis_openbao_error(
        self, mock_client_class, mock_openbao
    ):
        from paas.openbao_client import OpenBaoError

        mock_client = mock_client_class.return_value
        mock_client.read_secret.side_effect = OpenBaoError("connection error")

        with self.assertRaises(RuntimeError) as context:
            settings.get_redis_config()

        self.assertIn(
            "nicht aus OpenBAO geladen",
            str(context.exception)
        )
        mock_client.close.assert_called_once()


class SettingsHelpersTests(TestCase):

    @patch.dict(os.environ, {"OPENBAO_ENABLED": "true"}, clear=True)
    def test_openbao_enabled_true(self):
        self.assertTrue(settings.is_openbao_enabled())

    @patch.dict(os.environ, {"OPENBAO_ENABLED": "1"}, clear=True)
    def test_openbao_enabled_numeric_true(self):
        self.assertTrue(settings.is_openbao_enabled())

    @patch.dict(os.environ, {"OPENBAO_ENABLED": "yes"}, clear=True)
    def test_openbao_enabled_yes(self):
        self.assertTrue(settings.is_openbao_enabled())

    @patch.dict(os.environ, {"OPENBAO_ENABLED": "on"}, clear=True)
    def test_openbao_enabled_on(self):
        self.assertTrue(settings.is_openbao_enabled())

    @patch.dict(os.environ, {"OPENBAO_ENABLED": "false"}, clear=True)
    def test_openbao_disabled(self):
        self.assertFalse(settings.is_openbao_enabled())

    @patch.dict(os.environ, {}, clear=True)
    def test_openbao_disabled_by_default(self):
        self.assertFalse(settings.is_openbao_enabled())


class StaticSettingsTests(TestCase):

    def test_allowed_hosts_are_list(self):
        self.assertIsInstance(settings.ALLOWED_HOSTS, list)

    def test_middleware_is_configured(self):
        self.assertIn(
            "django.middleware.security.SecurityMiddleware",
            settings.MIDDLEWARE
        )

        self.assertIn(
            "django_otp.middleware.OTPMiddleware",
            settings.MIDDLEWARE
        )

    def test_installed_apps_contains_required_apps(self):
        self.assertIn("django.contrib.admin", settings.INSTALLED_APPS)
        self.assertIn("django.contrib.auth", settings.INSTALLED_APPS)
        self.assertIn("django_otp", settings.INSTALLED_APPS)
        self.assertIn("two_factor", settings.INSTALLED_APPS)

    def test_timezone_configuration(self):
        self.assertEqual(settings.TIME_ZONE, "UTC")
        self.assertTrue(settings.USE_TZ)

    def test_static_configuration(self):
        self.assertEqual(settings.STATIC_URL, "static/")
        self.assertEqual(
            settings.STATIC_ROOT,
            os.path.join(settings.BASE_DIR, "staticfiles")
        )

    def test_media_configuration(self):
        self.assertEqual(settings.MEDIA_URL, "/media/")

    def test_celery_configuration(self):
        self.assertEqual(settings.CELERY_TIMEZONE, "UTC")
        self.assertEqual(settings.CELERY_TASK_SERIALIZER, "json")
        self.assertEqual(settings.CELERY_RESULT_SERIALIZER, "json")
        self.assertEqual(settings.CELERY_TASK_RESULT_EXPIRES, 3600)

    def test_celery_queues_have_message_ttl(self):
        for queue in settings.CELERY_TASK_QUEUES.values():
            self.assertEqual(
                queue["queue_arguments"]["x-message-ttl"],
                900_000
            )

    def test_celery_beat_schedule(self):
        schedule = settings.CELERY_BEAT_SCHEDULE

        self.assertIn(
            "cleanup-expired-provisions-every-1min",
            schedule
        )
        self.assertIn("update-remote-loads", schedule)

        self.assertEqual(
            schedule["cleanup-expired-provisions-every-1min"]["schedule"],
            settings.timedelta(minutes=1)
        )

    def test_logging_configuration(self):
        self.assertEqual(settings.LOGGING["version"], 1)
        self.assertIn("console", settings.LOGGING["handlers"])
        self.assertIn("celery_file", settings.LOGGING["handlers"])
        self.assertIn("django", settings.LOGGING["loggers"])
        self.assertIn("celery", settings.LOGGING["loggers"])
