#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def _is_local_runserver_command(argv):
    if len(argv) < 2 or argv[1] != 'runserver':
        return False

    address = next((arg for arg in argv[2:] if not arg.startswith('-')), None)
    if address is None or address.isdigit():
        return True

    host = address.rsplit(':', 1)[0] if address.count(':') == 1 else address
    return host.lower() in {'localhost', '127.0.0.1', '::1', '[::1]'}


def main():
    """Run administrative tasks."""
    if _is_local_runserver_command(sys.argv):
        os.environ['DJANGO_DEBUG'] = 'true'
        os.environ['HALLMASTER_DISABLE_AXES'] = 'true'

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'Hall_managemnet.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
