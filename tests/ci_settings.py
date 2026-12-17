"""Settings for ephemeral GitHub Actions tests only. Excluded from Railway images."""
import os
import sys

from config.settings import *  # noqa: F403

if (os.environ.get('GITHUB_ACTIONS') != 'true' or sys.argv[1:2] != ['test']
        or os.environ.get('PSL_ENV') != 'development'
        or DATABASES['default']['HOST'] != '127.0.0.1' or DATABASES['default']['NAME'] != 'psl'):
    raise RuntimeError('CI settings require an isolated GitHub test runner')

# Synthetic login fixtures only. Deploy checks use the production configuration.
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
TEST_RUNNER = 'tests.ci_runner.FactoryRunner'
