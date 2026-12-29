"""Configure an encrypted profile interactively on the application host."""
import argparse
import getpass
import sys

from .credential_store import CredentialProfile, CredentialStore
from .paths import state_root
from .settings import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=('primary', 'secondary'))
    args = parser.parse_args(argv)
    if not sys.stdin.isatty():
        parser.error('an interactive terminal is required')
    try:
        settings = Settings.load(state_root())
        store = CredentialStore.from_environment(settings.data_dir / 'credentials.sqlite3')
        # Reject a wrong key before it can overwrite any existing profile.
        for name in store.configured_profiles():
            store.get(name)
        username = input('Username: ').strip()
        password = getpass.getpass('SSH password: ')
        enable_secret = getpass.getpass('Enable secret (optional): ')
        store.save(CredentialProfile(args.profile, username, password, enable_secret))
    except (ValueError, RuntimeError, OSError) as exc:
        print(f'Unable to configure profile: {exc}', file=sys.stderr)
        return 1
    print('Encrypted profile saved.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
