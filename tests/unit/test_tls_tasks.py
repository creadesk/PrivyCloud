
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from django.test import SimpleTestCase

from paas import tasks


class TLSRemotePathTests(SimpleTestCase):

    def test_remote_paths_for_deploy_user(self):

        host = SimpleNamespace(ssh_user="deploy")

        result = tasks._get_tls_remote_paths(host)

        self.assertEqual(
            result,
            {
                "base": "/home/deploy/privycloud-nginx",
                "certs": "/home/deploy/privycloud-nginx/certs",
                "conf": "/home/deploy/privycloud-nginx/conf.d",
                "lock": "/home/deploy/privycloud-nginx/.tls-operation.lock",
            },
        )

    def test_remote_paths_for_custom_user(self):

        host = SimpleNamespace(ssh_user="testuser")

        result = tasks._get_tls_remote_paths(host)

        self.assertTrue(
            result["base"].startswith("/home/testuser/")
        )

    def test_invalid_ssh_username_is_rejected(self):

        invalid_users = [
            "",
            "root;id",
            "../deploy",
            "deploy user",
            "deploy/path",
            "deploy\n",
        ]

        for username in invalid_users:

            with self.subTest(username=username):

                host = SimpleNamespace(
                    ssh_user=username
                )

                with self.assertRaises(ValueError):
                    tasks._get_tls_remote_paths(host)


class TLSRemoteCommandTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()

    @patch("paas.tasks._run_cmd")
    def test_tls_run_returns_output_on_success(self, run_cmd):

        run_cmd.return_value = (0, "OK", "")

        result = tasks._tls_run(
            self.ssh,
            "test-command",
        )

        self.assertEqual(result, "OK")

    @patch("paas.tasks._run_cmd")
    def test_tls_run_raises_on_command_error(self, run_cmd):

        run_cmd.return_value = (
            1,
            "",
            "Permission denied",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Permission denied",
        ):
            tasks._tls_run(
                self.ssh,
                "test-command",
            )

    @patch("paas.tasks._run_cmd")
    def test_tls_run_uses_output_if_error_is_empty(self, run_cmd):

        run_cmd.return_value = (
            1,
            "Command output",
            "",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Command output",
        ):
            tasks._tls_run(
                self.ssh,
                "test-command",
            )

    @patch("paas.tasks._run_cmd")
    def test_tls_mkdir_uses_private_permissions(self, run_cmd):

        run_cmd.return_value = (0, "", "")

        tasks._tls_mkdir(
            self.ssh,
            "/home/deploy/test",
        )

        command = run_cmd.call_args.args[1]

        self.assertIn("mkdir -p -m 700", command)
        self.assertIn("/home/deploy/test", command)

    @patch("paas.tasks._run_cmd")
    def test_tls_mkdir_accepts_custom_mode(self, run_cmd):

        run_cmd.return_value = (0, "", "")

        tasks._tls_mkdir(
            self.ssh,
            "/home/deploy/test",
            mode="755",
        )

        command = run_cmd.call_args.args[1]

        self.assertIn("-m 755", command)


class TLSLockTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()
        self.lock_path = (
            "/home/deploy/privycloud-nginx/.tls-operation.lock"
        )

    @patch("paas.tasks._run_cmd")
    def test_acquire_lock_success(self, run_cmd):

        run_cmd.return_value = (0, "", "")

        tasks._tls_acquire_lock(
            self.ssh,
            self.lock_path,
        )

        command = run_cmd.call_args.args[1]

        self.assertIn("mkdir", command)
        self.assertIn(self.lock_path, command)

    @patch("paas.tasks._run_cmd")
    def test_acquire_lock_fails_if_already_locked(self, run_cmd):

        run_cmd.return_value = (
            1,
            "",
            "File exists",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "bereits eine TLS-Operation",
        ):
            tasks._tls_acquire_lock(
                self.ssh,
                self.lock_path,
            )

    @patch("paas.tasks._tls_run")
    def test_release_lock(self, tls_run):

        tasks._tls_release_lock(
            self.ssh,
            self.lock_path,
        )

        command = tls_run.call_args.args[1]

        self.assertIn("rmdir", command)
        self.assertIn(self.lock_path, command)

    @patch("paas.tasks._tls_release_lock")
    @patch("paas.tasks._tls_acquire_lock")
    def test_host_lock_is_released_after_success(
        self,
        acquire,
        release,
    ):

        with tasks._tls_host_lock(
            self.ssh,
            self.lock_path,
        ):
            pass

        acquire.assert_called_once_with(
            self.ssh,
            self.lock_path,
        )

        release.assert_called_once_with(
            self.ssh,
            self.lock_path,
        )

    @patch("paas.tasks._tls_release_lock")
    @patch("paas.tasks._tls_acquire_lock")
    def test_host_lock_is_released_after_exception(
        self,
        acquire,
        release,
    ):

        with self.assertRaisesRegex(
            RuntimeError,
            "Testfehler",
        ):

            with tasks._tls_host_lock(
                self.ssh,
                self.lock_path,
            ):
                raise RuntimeError("Testfehler")

        acquire.assert_called_once()
        release.assert_called_once()

    @patch("paas.tasks._tls_release_lock")
    @patch("paas.tasks._tls_acquire_lock")
    def test_original_exception_survives_release_error(
        self,
        acquire,
        release,
    ):

        release.side_effect = RuntimeError(
            "Lock konnte nicht entfernt werden"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Ursprünglicher Fehler",
        ):

            with tasks._tls_host_lock(
                self.ssh,
                self.lock_path,
            ):
                raise RuntimeError(
                    "Ursprünglicher Fehler"
                )

    @patch("paas.tasks._tls_release_lock")
    @patch("paas.tasks._tls_acquire_lock")
    def test_release_error_after_success_is_propagated(
        self,
        acquire,
        release,
    ):

        release.side_effect = RuntimeError(
            "Lock konnte nicht entfernt werden"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Lock konnte nicht entfernt werden",
        ):

            with tasks._tls_host_lock(
                self.ssh,
                self.lock_path,
            ):
                pass


class TLSNginxTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()
        self.base = "/home/deploy/privycloud-nginx"

    @patch("paas.tasks._tls_run")
    def test_nginx_test_uses_correct_configuration(self, tls_run):

        tasks._tls_nginx_test(
            self.ssh,
            self.base,
        )

        command = tls_run.call_args.args[1]

        self.assertIn("/usr/sbin/nginx", command)
        self.assertIn("-t", command)
        self.assertIn(self.base, command)
        self.assertIn("-c nginx.conf", command)

    @patch("paas.tasks._tls_run")
    def test_nginx_reload_uses_user_service(self, tls_run):

        tasks._tls_nginx_reload(self.ssh)

        command = tls_run.call_args.args[1]

        self.assertIn(
            "systemctl --user reload privycloud-nginx",
            command,
        )


class TLSPortReservationTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()

    @patch("paas.tasks._run_cmd")
    def test_reserves_first_free_tls_port(self, run_cmd):

        run_cmd.return_value = (
            0,
            (
                "LISTEN 0 128 0.0.0.0:8443 0.0.0.0:*\n"
                "LISTEN 0 128 0.0.0.0:8444 0.0.0.0:*\n"
            ),
            "",
        )

        result = tasks._reserve_tls_port(self.ssh)

        self.assertEqual(result, 8445)

    @patch("paas.tasks._run_cmd")
    def test_reserves_first_port_if_range_is_free(self, run_cmd):

        run_cmd.return_value = (0, "", "")

        result = tasks._reserve_tls_port(self.ssh)

        self.assertEqual(
            result,
            tasks.TLS_PORT_START,
        )

    @patch("paas.tasks._run_cmd")
    def test_port_check_failure_raises_error(self, run_cmd):

        run_cmd.return_value = (
            1,
            "",
            "ss failed",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Portprüfung fehlgeschlagen",
        ):
            tasks._reserve_tls_port(self.ssh)

    @patch("paas.tasks._run_cmd")
    def test_no_free_tls_port_raises_error(self, run_cmd):

        output = "\n".join(
            (
                f"LISTEN 0 128 0.0.0.0:{port} 0.0.0.0:*"
            )
            for port in range(
                tasks.TLS_PORT_START,
                tasks.TLS_PORT_END + 1,
            )
        )

        run_cmd.return_value = (
            0,
            output,
            "",
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Keine freien TLS-Ports",
        ):
            tasks._reserve_tls_port(self.ssh)


class TLSBackupTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()
        self.conf_dir = (
            "/home/deploy/privycloud-nginx/conf.d"
        )

    @patch("paas.tasks._tls_read_remote_file")
    def test_backup_reads_all_three_service_configs(
        self,
        read_file,
    ):

        read_file.return_value = b"old nginx config"

        result = tasks._tls_backup_configs(
            self.ssh,
            self.conf_dir,
            123,
        )

        self.assertEqual(len(result), 3)

        expected_paths = [
            f"{self.conf_dir}/privycloud_123_web.conf",
            f"{self.conf_dir}/privycloud_123_api.conf",
            f"{self.conf_dir}/privycloud_123_api2.conf",
        ]

        self.assertEqual(
            list(result.keys()),
            expected_paths,
        )

        self.assertEqual(
            read_file.call_count,
            3,
        )

    @patch("paas.tasks._tls_run")
    @patch("paas.tasks._tls_write_remote_file")
    @patch("paas.tasks._tls_remove_remote_file")
    def test_restore_removes_files_that_did_not_exist_before(
        self,
        remove_file,
        write_file,
        tls_run,
    ):

        backups = {
            "/conf/web.conf": None,
        }

        tasks._tls_restore_configs(
            self.ssh,
            backups,
        )

        remove_file.assert_called_once_with(
            self.ssh,
            "/conf/web.conf",
        )

        write_file.assert_not_called()
        tls_run.assert_not_called()

    @patch("paas.tasks._tls_run")
    @patch("paas.tasks._tls_write_remote_file")
    @patch("paas.tasks._tls_remove_remote_file")
    def test_restore_recreates_existing_files(
        self,
        remove_file,
        write_file,
        tls_run,
    ):

        backups = {
            "/conf/web.conf": b"old configuration",
        }

        tasks._tls_restore_configs(
            self.ssh,
            backups,
        )

        write_file.assert_called_once_with(
            self.ssh,
            "/conf/web.conf.rollback",
            b"old configuration",
        )

        tls_run.assert_called_once()

        self.assertIn(
            "mv -f",
            tls_run.call_args.args[1],
        )

        remove_file.assert_not_called()


class TLSCertificateInstallationTests(SimpleTestCase):

    def setUp(self):
        self.ssh = Mock()
        self.cert_dir = (
            "/home/deploy/privycloud-nginx/certs/provision_123_test"
        )

    @patch("paas.tasks._tls_run")
    @patch("paas.tasks._tls_write_remote_file")
    @patch("paas.tasks._tls_mkdir")
    def test_certificate_installation(
        self,
        mkdir,
        write_file,
        tls_run,
    ):

        result = tasks._tls_install_certificates(
            self.ssh,
            self.cert_dir,
            b"PRIVATE KEY",
            b"SERVER CERTIFICATE",
            b"FULLCHAIN",
        )

        mkdir.assert_called_once_with(
            self.ssh,
            self.cert_dir,
        )

        self.assertEqual(
            write_file.call_count,
            3,
        )

        self.assertEqual(
            result,
            {
                "key": f"{self.cert_dir}/server.key.pem",
                "certificate": f"{self.cert_dir}/server.cert.pem",
                "fullchain": f"{self.cert_dir}/fullchain.cert.pem",
            },
        )

        permission_command = tls_run.call_args.args[1]

        self.assertIn("chmod 600", permission_command)
        self.assertIn("chmod 644", permission_command)

    @patch("paas.tasks._tls_run")
    @patch("paas.tasks._tls_write_remote_file")
    @patch("paas.tasks._tls_mkdir")
    def test_certificate_installation_propagates_write_error(
        self,
        mkdir,
        write_file,
        tls_run,
    ):

        write_file.side_effect = IOError(
            "SFTP write failed"
        )

        with self.assertRaisesRegex(
            IOError,
            "SFTP write failed",
        ):

            tasks._tls_install_certificates(
                self.ssh,
                self.cert_dir,
                b"PRIVATE KEY",
                b"SERVER CERTIFICATE",
                b"FULLCHAIN",
            )


class TLSProvisionCleanupTests(SimpleTestCase):

    def setUp(self):

        self.ssh = Mock()

        self.provision = SimpleNamespace(
            id=123,
            host=SimpleNamespace(
                ssh_user="deploy",
            ),
        )

        self.paths = {
            "base": "/home/deploy/privycloud-nginx",
            "certs": "/home/deploy/privycloud-nginx/certs",
            "conf": "/home/deploy/privycloud-nginx/conf.d",
            "lock": (
                "/home/deploy/privycloud-nginx/"
                ".tls-operation.lock"
            ),
        }

    def setup_cleanup_mocks(self):

        return (
            patch(
                "paas.tasks._get_tls_remote_paths",
                return_value=self.paths,
            ),
            patch("paas.tasks._tls_mkdir"),
            patch("paas.tasks._tls_acquire_lock"),
            patch("paas.tasks._tls_release_lock"),
            patch("paas.tasks._run_cmd"),
            patch("paas.tasks._tls_run"),
            patch("paas.tasks._tls_nginx_test"),
            patch("paas.tasks._tls_nginx_reload"),
        )

    def test_cleanup_removes_all_three_configs_and_certificates(self):

        with (
            patch(
                "paas.tasks._get_tls_remote_paths",
                return_value=self.paths,
            ),
            patch("paas.tasks._tls_mkdir") as mkdir,
            patch("paas.tasks._tls_acquire_lock") as acquire,
            patch("paas.tasks._tls_release_lock") as release,
            patch(
                "paas.tasks._run_cmd",
                return_value=(0, "present", ""),
            ) as run_cmd,
            patch("paas.tasks._tls_run") as tls_run,
            patch("paas.tasks._tls_nginx_test") as nginx_test,
            patch("paas.tasks._tls_nginx_reload") as nginx_reload,
        ):

            tasks._cleanup_tls_for_provision(
                self.ssh,
                self.provision,
            )

        mkdir.assert_called_once_with(
            self.ssh,
            self.paths["base"],
        )

        acquire.assert_called_once_with(
            self.ssh,
            self.paths["lock"],
        )

        release.assert_called_once_with(
            self.ssh,
            self.paths["lock"],
        )

        self.assertEqual(run_cmd.call_count, 3)

        # Alle drei Konfigurationen werden aus conf.d verschoben.
        move_commands = [
            item.args[1]
            for item in tls_run.call_args_list
            if "mv --" in item.args[1]
        ]

        self.assertEqual(len(move_commands), 3)

        for service in ("web", "api", "api2"):
            self.assertTrue(
                any(
                    f"privycloud_123_{service}.conf" in command
                    for command in move_commands
                )
            )

        nginx_test.assert_called_once_with(
            self.ssh,
            self.paths["base"],
        )

        nginx_reload.assert_called_once_with(
            self.ssh,
        )

        # Zertifikatsverzeichnisse der Provision entfernen.
        self.assertTrue(
            any(
                "find " in item.args[1]
                and "provision_123_" in item.args[1]
                for item in tls_run.call_args_list
            )
        )

    def test_cleanup_without_existing_configs_does_not_reload_nginx(self):

        with (
            patch(
                "paas.tasks._get_tls_remote_paths",
                return_value=self.paths,
            ),
            patch("paas.tasks._tls_mkdir"),
            patch("paas.tasks._tls_acquire_lock"),
            patch("paas.tasks._tls_release_lock"),
            patch(
                "paas.tasks._run_cmd",
                return_value=(0, "absent", ""),
            ),
            patch("paas.tasks._tls_run") as tls_run,
            patch("paas.tasks._tls_nginx_test") as nginx_test,
            patch("paas.tasks._tls_nginx_reload") as nginx_reload,
        ):

            tasks._cleanup_tls_for_provision(
                self.ssh,
                self.provision,
            )

        nginx_test.assert_not_called()
        nginx_reload.assert_not_called()

        # Die Zertifikatsbereinigung wird trotzdem ausgeführt.
        self.assertTrue(
            any(
                "find " in item.args[1]
                for item in tls_run.call_args_list
            )
        )

    def test_cleanup_rolls_back_if_nginx_test_fails(self):

        with (
            patch(
                "paas.tasks._get_tls_remote_paths",
                return_value=self.paths,
            ),
            patch("paas.tasks._tls_mkdir"),
            patch("paas.tasks._tls_acquire_lock"),
            patch("paas.tasks._tls_release_lock"),
            patch(
                "paas.tasks._run_cmd",
                return_value=(0, "present", ""),
            ),
            patch("paas.tasks._tls_run") as tls_run,
            patch(
                "paas.tasks._tls_nginx_test",
                side_effect=[
                    RuntimeError("NGINX test failed"),
                    None,
                ],
            ) as nginx_test,
            patch("paas.tasks._tls_nginx_reload") as nginx_reload,
        ):

            with self.assertRaisesRegex(
                RuntimeError,
                "NGINX test failed",
            ):

                tasks._cleanup_tls_for_provision(
                    self.ssh,
                    self.provision,
                )

        # Erster Test schlägt fehl, zweiter Test gehört zum Rollback.
        self.assertEqual(
            nginx_test.call_count,
            2,
        )

        # Nach erfolgreichem Rollback wird NGINX erneut geladen.
        nginx_reload.assert_called_once_with(
            self.ssh,
        )

        # Die drei ursprünglichen Konfigurationen werden zurückverschoben.
        restore_commands = [
            item.args[1]
            for item in tls_run.call_args_list
            if "then mv --" in item.args[1]
        ]

        self.assertEqual(
            len(restore_commands),
            3,
        )

    def test_cleanup_releases_lock_after_error(self):

        with (
            patch(
                "paas.tasks._get_tls_remote_paths",
                return_value=self.paths,
            ),
            patch("paas.tasks._tls_mkdir"),
            patch("paas.tasks._tls_acquire_lock"),
            patch("paas.tasks._tls_release_lock") as release,
            patch(
                "paas.tasks._run_cmd",
                side_effect=RuntimeError("SSH failure"),
            ),
        ):

            with self.assertRaisesRegex(
                RuntimeError,
                "SSH failure",
            ):

                tasks._cleanup_tls_for_provision(
                    self.ssh,
                    self.provision,
                )

        release.assert_called_once_with(
            self.ssh,
            self.paths["lock"],
        )
